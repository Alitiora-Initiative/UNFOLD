#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <linux/ptrace.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/ptrace.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/types.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <unistd.h>

#if !defined(__linux__) || !defined(__x86_64__)
#error "UNFOLD seccomp launcher currently requires Linux x86-64"
#endif

#define ARRAY_COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define MAX_EXEC_PATH 4096U

static struct sock_filter sandbox_filter[] = {
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
#define TRACE_SYSCALL(nr) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (nr), 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_TRACE)
#define ALLOW_SYSCALL(nr) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (nr), 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
    TRACE_SYSCALL(__NR_execve),
    ALLOW_SYSCALL(__NR_read),
    ALLOW_SYSCALL(__NR_write),
    ALLOW_SYSCALL(__NR_close),
    ALLOW_SYSCALL(__NR_exit),
    ALLOW_SYSCALL(__NR_exit_group),
    ALLOW_SYSCALL(__NR_brk),
    ALLOW_SYSCALL(__NR_mmap),
    ALLOW_SYSCALL(__NR_munmap),
    ALLOW_SYSCALL(__NR_mprotect),
    ALLOW_SYSCALL(__NR_mremap),
    ALLOW_SYSCALL(__NR_rt_sigaction),
    ALLOW_SYSCALL(__NR_rt_sigprocmask),
    ALLOW_SYSCALL(__NR_rt_sigreturn),
    ALLOW_SYSCALL(__NR_sigaltstack),
    ALLOW_SYSCALL(__NR_arch_prctl),
    ALLOW_SYSCALL(__NR_set_tid_address),
    ALLOW_SYSCALL(__NR_set_robust_list),
    ALLOW_SYSCALL(__NR_prlimit64),
    ALLOW_SYSCALL(__NR_getrandom),
    ALLOW_SYSCALL(__NR_clock_gettime),
    ALLOW_SYSCALL(__NR_futex),
    ALLOW_SYSCALL(__NR_getpid),
    ALLOW_SYSCALL(__NR_gettid),
    ALLOW_SYSCALL(__NR_lseek),
    ALLOW_SYSCALL(__NR_newfstatat),
    ALLOW_SYSCALL(__NR_fstat),
    ALLOW_SYSCALL(__NR_openat),
    ALLOW_SYSCALL(__NR_readlink),
    ALLOW_SYSCALL(__NR_access),
    ALLOW_SYSCALL(__NR_ioctl),
    ALLOW_SYSCALL(__NR_pread64),
    ALLOW_SYSCALL(__NR_readv),
    ALLOW_SYSCALL(__NR_writev),
    ALLOW_SYSCALL(__NR_uname),
    ALLOW_SYSCALL(__NR_madvise),
    ALLOW_SYSCALL(__NR_statx),
    ALLOW_SYSCALL(__NR_getcwd),
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS)
#undef TRACE_SYSCALL
#undef ALLOW_SYSCALL
};

static int install_filter(void) {
    struct sock_fprog program = {
        .len = (unsigned short)ARRAY_COUNT(sandbox_filter),
        .filter = sandbox_filter
    };
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) return -1;
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}

static int set_limit(int resource, rlim_t soft, rlim_t hard) {
    struct rlimit value = { .rlim_cur = soft, .rlim_max = hard };
    return setrlimit(resource, &value);
}

static int set_worker_limits(void) {
    return set_limit(RLIMIT_CORE, 0, 0) ||
           set_limit(RLIMIT_CPU, 30, 30) ||
           set_limit(RLIMIT_NOFILE, 64, 64) ||
           set_limit(RLIMIT_FSIZE, 64U * 1024U * 1024U, 64U * 1024U * 1024U) ||
           set_limit(RLIMIT_NPROC, 1, 1) ||
           set_limit(RLIMIT_AS, 2ULL * 1024U * 1024U * 1024U,
                     2ULL * 1024U * 1024U * 1024U);
}

static int remote_string(pid_t child, uintptr_t address, char *output, size_t capacity) {
    struct iovec local = { .iov_base = output, .iov_len = capacity };
    struct iovec remote = { .iov_base = (void *)address, .iov_len = capacity };
    ssize_t count = process_vm_readv(child, &local, 1, &remote, 1, 0);
    if (count <= 0 || (size_t)count == capacity) return -1;
    output[(size_t)count] = '\0';
    return memchr(output, '\0', (size_t)count) == NULL ? -1 : 0;
}

static int deny_current_exec(pid_t child) {
    struct user_regs_struct regs;
    if (ptrace(PTRACE_GETREGS, child, NULL, &regs) != 0) return -1;
    regs.orig_rax = (unsigned long long)-1;
    regs.rax = (unsigned long long)-EPERM;
    return ptrace(PTRACE_SETREGS, child, NULL, &regs) == 0 ? 0 : -1;
}

static int trace_child(pid_t child, const char *approved_path) {
    int status;
    int approved_execs = 0;
    if (waitpid(child, &status, 0) != child || !WIFSTOPPED(status)) return -1;
    if (ptrace(PTRACE_SETOPTIONS, child, NULL,
               (void *)(uintptr_t)(PTRACE_O_TRACESECCOMP | PTRACE_O_TRACEEXEC | PTRACE_O_EXITKILL)) != 0)
        return -1;
    if (ptrace(PTRACE_CONT, child, NULL, NULL) != 0) return -1;

    for (;;) {
        if (waitpid(child, &status, 0) < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (WIFEXITED(status)) return WEXITSTATUS(status);
        if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
        if (!WIFSTOPPED(status)) continue;

        const unsigned event = (unsigned)status >> 16U;
        if (event == PTRACE_EVENT_SECCOMP) {
            struct user_regs_struct regs;
            char requested[MAX_EXEC_PATH + 1U];
            if (ptrace(PTRACE_GETREGS, child, NULL, &regs) != 0) return -1;
            if (regs.orig_rax == (unsigned long long)__NR_execve &&
                approved_execs == 0 &&
                remote_string(child, (uintptr_t)regs.rdi, requested, sizeof(requested)) == 0 &&
                strcmp(requested, approved_path) == 0) {
                ++approved_execs;
            } else {
                if (deny_current_exec(child) != 0) return -1;
            }
        }
        if (ptrace(PTRACE_CONT, child, NULL, NULL) != 0) return -1;
    }
}

static int self_test_filter(void) {
    pid_t child = fork();
    int status;
    if (child < 0) return 1;
    if (child == 0) {
        if (install_filter() != 0) _exit(90);
        (void)syscall(__NR_socket, AF_INET, SOCK_STREAM, 0);
        _exit(91);
    }
    if (waitpid(child, &status, 0) != child) return 1;
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGSYS) {
        puts("PASS: seccomp terminated a network socket syscall");
        return 0;
    }
    fprintf(stderr, "FAIL: forbidden socket syscall was not killed (status=%d)\n", status);
    return 1;
}

int main(int argc, char **argv) {
    char resolved[MAX_EXEC_PATH];
    pid_t child;
    int result;
    if (argc == 2 && strcmp(argv[1], "--self-test") == 0) return self_test_filter();
    if (argc < 3 || strcmp(argv[1], "--") != 0) {
        fprintf(stderr, "usage: sandbox_seccomp_runner --self-test | -- /absolute/program [args...]\n");
        return 64;
    }
    if (argv[2][0] != '/' || realpath(argv[2], resolved) == NULL) {
        fprintf(stderr, "sandbox command must be an existing absolute executable path\n");
        return 64;
    }
    if (access(resolved, X_OK) != 0) {
        perror("sandbox executable is not executable");
        return 64;
    }
    if (unshare(CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWPID) != 0) {
        perror("unshare(CLONE_NEWNS|CLONE_NEWNET|CLONE_NEWPID) failed closed");
        return 70;
    }
    if (mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL) != 0) {
        perror("mount propagation isolation failed");
        return 70;
    }
    argv[2] = resolved;
    child = fork();
    if (child < 0) {
        perror("fork inside PID namespace");
        return 70;
    }
    if (child == 0) {
        if (set_worker_limits() != 0 || ptrace(PTRACE_TRACEME, 0, NULL, NULL) != 0) _exit(126);
        raise(SIGSTOP);
        if (install_filter() != 0) _exit(126);
        execve(resolved, &argv[2], environ);
        _exit(errno == ENOENT ? 127 : 126);
    }
    result = trace_child(child, resolved);
    if (result < 0) {
        (void)kill(child, SIGKILL);
        (void)waitpid(child, NULL, 0);
        perror("ptrace/seccomp supervision failed");
        return 70;
    }
    return result;
}
