#define _GNU_SOURCE
#include <errno.h>
#include <grp.h>
#include <limits.h>
#include <stddef.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#if !defined(__x86_64__) || !defined(__linux__)
#error "UNFOLD sandbox launcher requires Linux x86-64"
#endif

#define DENY_SYSCALL(number) \
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (number), 0, 1), \
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA))

static const struct sock_filter sandbox_filter[] = {
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
    DENY_SYSCALL(__NR_socket),
    DENY_SYSCALL(__NR_socketpair),
    DENY_SYSCALL(__NR_connect),
    DENY_SYSCALL(__NR_accept),
    DENY_SYSCALL(__NR_accept4),
    DENY_SYSCALL(__NR_bind),
    DENY_SYSCALL(__NR_listen),
    DENY_SYSCALL(__NR_sendto),
    DENY_SYSCALL(__NR_recvfrom),
    DENY_SYSCALL(__NR_sendmsg),
    DENY_SYSCALL(__NR_recvmsg),
    DENY_SYSCALL(__NR_fork),
    DENY_SYSCALL(__NR_vfork),
    DENY_SYSCALL(__NR_clone),
#ifdef __NR_clone3
    DENY_SYSCALL(__NR_clone3),
#endif
    DENY_SYSCALL(__NR_unshare),
    DENY_SYSCALL(__NR_setns),
    DENY_SYSCALL(__NR_ptrace),
    DENY_SYSCALL(__NR_mount),
    DENY_SYSCALL(__NR_umount2),
    DENY_SYSCALL(__NR_pivot_root),
#ifdef __NR_io_uring_setup
    DENY_SYSCALL(__NR_io_uring_setup),
#endif
#ifdef __NR_bpf
    DENY_SYSCALL(__NR_bpf),
#endif
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
};

static int install_filter(void) {
    struct sock_fprog program = {
        .len = (unsigned short)(sizeof(sandbox_filter) / sizeof(sandbox_filter[0])),
        .filter = (struct sock_filter *)sandbox_filter,
    };
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) return -1;
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}

static int apply_limits(void) {
    const struct rlimit core = {0, 0};
    const struct rlimit files = {64, 64};
    const struct rlimit file_size = {
        1024UL * 1024UL * 1024UL, 1024UL * 1024UL * 1024UL
    };
    return setrlimit(RLIMIT_CORE, &core) ||
           setrlimit(RLIMIT_NOFILE, &files) ||
           setrlimit(RLIMIT_FSIZE, &file_size) ? -1 : 0;
}

static void failure(const char *operation) {
    fprintf(stderr, "sandbox setup failed at %s: %s\n", operation, strerror(errno));
}

static int enter_child(char **argv) {
    char *const clean_env[] = {
        "PATH=/usr/bin:/bin", "LANG=C", "LC_ALL=C", "HOME=/nonexistent", NULL
    };
    if (apply_limits() != 0) { failure("resource limits"); return 125; }
    if (prctl(PR_SET_PDEATHSIG, SIGKILL, 0, 0, 0) != 0) {
        failure("parent death signal");
        return 125;
    }
    if (prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0) {
        failure("disable core dumps");
        return 125;
    }
#ifdef SYS_close_range
    if (syscall(SYS_close_range, 3U, UINT_MAX, 0U) != 0) {
        failure("close inherited descriptors");
        return 125;
    }
#else
    for (int fd = 3; fd < 1024; ++fd) close(fd);
#endif
    if (geteuid() == 0) {
        if (setgroups(0, NULL) != 0 ||
            setresgid(65534, 65534, 65534) != 0 ||
            setresuid(65534, 65534, 65534) != 0) {
            failure("drop sandbox privileges");
            return 125;
        }
    } else if (setresgid(getgid(), getgid(), getgid()) != 0 ||
               setresuid(getuid(), getuid(), getuid()) != 0) {
        failure("lock sandbox identity");
        return 125;
    }
    umask(077);
    if (install_filter() != 0) { failure("install seccomp filter"); return 125; }
    execve(argv[1], &argv[1], clean_env);
    failure("execve build command");
    return errno == ENOENT ? 127 : 126;
}

int main(int argc, char **argv) {
    if (argc < 2 || argv[1][0] != '/') {
        fprintf(stderr, "usage: sandbox-seccomp-runner /absolute/executable [argument ...]\n");
        return 64;
    }
    const int namespaces = CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWPID;
    if (unshare(namespaces) != 0) {
        failure("unshare mount/network/PID namespaces");
        return 125;
    }
    if (mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) != 0) {
        failure("make mount propagation private");
        return 125;
    }
    pid_t child = fork();
    if (child < 0) { failure("enter PID namespace"); return 125; }
    if (child == 0) _exit(enter_child(argv));
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {
        if (errno == EINTR) continue;
        failure("waitpid");
        return 125;
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 125;
}
