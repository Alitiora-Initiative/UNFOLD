#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <limits.h>
#include <sched.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#if defined(__x86_64__)
#define UNFOLD_AUDIT_ARCH AUDIT_ARCH_X86_64
#elif defined(__aarch64__)
#define UNFOLD_AUDIT_ARCH AUDIT_ARCH_AARCH64
#else
#error "UNFOLD seccomp runner supports x86_64 and aarch64 Linux only"
#endif

#define DENY_SYSCALL(number) \
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (number), 0, 1), \
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS)

static int install_job_filter(void) {
    struct sock_filter code[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, UNFOLD_AUDIT_ARCH, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
#ifdef __NR_socket
        DENY_SYSCALL(__NR_socket),
#endif
#ifdef __NR_socketpair
        DENY_SYSCALL(__NR_socketpair),
#endif
#ifdef __NR_connect
        DENY_SYSCALL(__NR_connect),
#endif
#ifdef __NR_bind
        DENY_SYSCALL(__NR_bind),
#endif
#ifdef __NR_listen
        DENY_SYSCALL(__NR_listen),
#endif
#ifdef __NR_accept
        DENY_SYSCALL(__NR_accept),
#endif
#ifdef __NR_accept4
        DENY_SYSCALL(__NR_accept4),
#endif
#ifdef __NR_fork
        DENY_SYSCALL(__NR_fork),
#endif
#ifdef __NR_vfork
        DENY_SYSCALL(__NR_vfork),
#endif
#ifdef __NR_clone
        DENY_SYSCALL(__NR_clone),
#endif
#ifdef __NR_clone3
        DENY_SYSCALL(__NR_clone3),
#endif
#ifdef __NR_ptrace
        DENY_SYSCALL(__NR_ptrace),
#endif
#ifdef __NR_bpf
        DENY_SYSCALL(__NR_bpf),
#endif
#ifdef __NR_perf_event_open
        DENY_SYSCALL(__NR_perf_event_open),
#endif
#ifdef __NR_userfaultfd
        DENY_SYSCALL(__NR_userfaultfd),
#endif
#ifdef __NR_mount
        DENY_SYSCALL(__NR_mount),
#endif
#ifdef __NR_umount2
        DENY_SYSCALL(__NR_umount2),
#endif
#ifdef __NR_pivot_root
        DENY_SYSCALL(__NR_pivot_root),
#endif
#ifdef __NR_setns
        DENY_SYSCALL(__NR_setns),
#endif
#ifdef __NR_unshare
        DENY_SYSCALL(__NR_unshare),
#endif
#ifdef __NR_keyctl
        DENY_SYSCALL(__NR_keyctl),
#endif
#ifdef __NR_io_uring_setup
        DENY_SYSCALL(__NR_io_uring_setup),
#endif
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog program = {
        .len = (unsigned short)(sizeof(code) / sizeof(code[0])),
        .filter = code,
    };
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) return -1;
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}

static int write_proc_value(const char *path, const char *value) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    const size_t length = strlen(value);
    const ssize_t written = write(fd, value, length);
    const int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    return written == (ssize_t)length ? 0 : -1;
}

static int enter_user_namespace(void) {
    char mapping[96];
    const uid_t uid = getuid();
    const gid_t gid = getgid();
    if (unshare(CLONE_NEWUSER) != 0) return -1;
    if (write_proc_value("/proc/self/setgroups", "deny") != 0 && errno != ENOENT) return -1;
    if (snprintf(mapping, sizeof(mapping), "0 %u 1\n", (unsigned)uid) < 0) return -1;
    if (write_proc_value("/proc/self/uid_map", mapping) != 0) return -1;
    if (snprintf(mapping, sizeof(mapping), "0 %u 1\n", (unsigned)gid) < 0) return -1;
    if (write_proc_value("/proc/self/gid_map", mapping) != 0) return -1;
    return 0;
}

static int set_limits(void) {
    struct rlimit core = {0, 0};
    struct rlimit files = {64, 64};
    struct rlimit memory = {UINT64_C(1073741824), UINT64_C(1073741824)};
    struct rlimit cpu = {30, 30};
    return setrlimit(RLIMIT_CORE, &core) || setrlimit(RLIMIT_NOFILE, &files)
        || setrlimit(RLIMIT_AS, &memory) || setrlimit(RLIMIT_CPU, &cpu) ? -1 : 0;
}

static int valid_executable(const char *path) {
    if (path == NULL || path[0] != '/' || strstr(path, "//") != NULL) return 0;
    const char *segment = path + 1;
    for (const char *cursor = segment;; ++cursor) {
        if (*cursor == '/' || *cursor == '\\0') {
            const size_t length = (size_t)(cursor - segment);
            if ((length == 1 && segment[0] == '.') ||
                (length == 2 && segment[0] == '.' && segment[1] == '.')) return 0;
            if (*cursor == '\\0') break;
            segment = cursor + 1;
        }
    }
    return 1;
}

static int prepare_readonly_rootfs(const char *rootfs) {
    char temporary_path[PATH_MAX];
    struct stat status;
    if (snprintf(temporary_path, sizeof(temporary_path), "%s/tmp", rootfs) < 0
        || strlen(temporary_path) >= sizeof(temporary_path)) return -1;
    if (lstat(temporary_path, &status) != 0) {
        if (errno != ENOENT || mkdir(temporary_path, 01777) != 0) return -1;
    } else if (!S_ISDIR(status.st_mode) || S_ISLNK(status.st_mode)) {
        errno = EINVAL;
        return -1;
    }
    if (mount(rootfs, rootfs, NULL, MS_BIND | MS_REC, NULL) != 0) return -1;
    if (mount(NULL, rootfs, NULL, MS_BIND | MS_REMOUNT | MS_RDONLY, NULL) != 0) return -1;
    if (mount("tmpfs", temporary_path, "tmpfs", MS_NOSUID | MS_NODEV,
              "size=64m,mode=1777") != 0) return -1;
    return 0;
}

static int run_isolated(const char *rootfs, char **command) {
    struct stat status;
    char resolved[4096];
    if (realpath(rootfs, resolved) == NULL || stat(resolved, &status) != 0
        || !S_ISDIR(status.st_mode) || strcmp(resolved, "/") == 0) {
        fprintf(stderr, "sandbox rootfs must be an existing non-root directory\n");
        return 64;
    }
    if (!valid_executable(command[0])) {
        fprintf(stderr, "sandbox executable must be an absolute path without parent traversal\n");
        return 64;
    }
    if (enter_user_namespace() != 0) {
        perror("unprivileged user namespace setup failed");
        return 70;
    }
    if (unshare(CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWPID) != 0) {
        perror("mount/network/PID namespace setup failed");
        return 70;
    }
    pid_t child = fork();
    if (child < 0) { perror("sandbox namespace fork failed"); return 70; }
    if (child == 0) {
        if (mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) != 0) _exit(71);
        if (prepare_readonly_rootfs(resolved) != 0) _exit(71);
        if (chroot(resolved) != 0 || chdir("/") != 0) _exit(71);
        if (set_limits() != 0 || prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0) _exit(71);
        alarm(35);
        umask(077);
        if (clearenv() != 0 || setenv("PATH", "/usr/bin:/bin", 1) != 0
            || setenv("HOME", "/", 1) != 0 || setenv("LANG", "C", 1) != 0) _exit(71);
        if (install_job_filter() != 0) _exit(72);
        execv(command[0], command);
        _exit(errno == ENOENT ? 127 : 126);
    }
    int child_status = 0;
    while (waitpid(child, &child_status, 0) < 0) {
        if (errno == EINTR) continue;
        perror("waitpid failed");
        return 70;
    }
    if (WIFEXITED(child_status)) return WEXITSTATUS(child_status);
    if (WIFSIGNALED(child_status)) return 128 + WTERMSIG(child_status);
    return 70;
}

static int self_test_filter(void) {
    pid_t child = fork();
    if (child < 0) return 70;
    if (child == 0) {
        if (install_job_filter() != 0) _exit(72);
        (void)socket(AF_INET, SOCK_STREAM, 0);
        _exit(0);
    }
    int status = 0;
    if (waitpid(child, &status, 0) < 0) return 70;
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGSYS) {
        puts("seccomp network syscall denial passed");
        return 0;
    }
    fprintf(stderr, "seccomp self-test failed: child status=%d\n", status);
    return 1;
}

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--self-test-seccomp") == 0) return self_test_filter();
    if (argc < 5 || strcmp(argv[1], "--rootfs") != 0 || strcmp(argv[3], "--") != 0) {
        fprintf(stderr, "usage: sandbox-seccomp-runner --rootfs ROOTFS -- /absolute/program [args...]\n");
        fprintf(stderr, "       sandbox-seccomp-runner --self-test-seccomp\n");
        return 64;
    }
    return run_isolated(argv[2], &argv[4]);
}
