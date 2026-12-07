#ifndef UNFOLD_SECCOMP_FILTER_H
#define UNFOLD_SECCOMP_FILTER_H

#include <stddef.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sys/prctl.h>
#include <sys/syscall.h>

#if defined(__x86_64__)
#define UNFOLD_AUDIT_ARCH AUDIT_ARCH_X86_64
#elif defined(__aarch64__)
#define UNFOLD_AUDIT_ARCH AUDIT_ARCH_AARCH64
#else
#error "UNFOLD seccomp runner supports x86_64 and aarch64 Linux only"
#endif

#define ALLOW_SYSCALL(number) \
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (number), 0, 1), \
    BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)

static int unfold_install_job_filter(void) {
    struct sock_filter code[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, UNFOLD_AUDIT_ARCH, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
#ifdef __NR_read
        ALLOW_SYSCALL(__NR_read),
#endif
#ifdef __NR_write
        ALLOW_SYSCALL(__NR_write),
#endif
#ifdef __NR_readv
        ALLOW_SYSCALL(__NR_readv),
#endif
#ifdef __NR_writev
        ALLOW_SYSCALL(__NR_writev),
#endif
#ifdef __NR_pread64
        ALLOW_SYSCALL(__NR_pread64),
#endif
#ifdef __NR_openat
        ALLOW_SYSCALL(__NR_openat),
#endif
#ifdef __NR_close
        ALLOW_SYSCALL(__NR_close),
#endif
#ifdef __NR_fstat
        ALLOW_SYSCALL(__NR_fstat),
#endif
#ifdef __NR_newfstatat
        ALLOW_SYSCALL(__NR_newfstatat),
#endif
#ifdef __NR_statx
        ALLOW_SYSCALL(__NR_statx),
#endif
#ifdef __NR_lseek
        ALLOW_SYSCALL(__NR_lseek),
#endif
#ifdef __NR_readlink
        ALLOW_SYSCALL(__NR_readlink),
#endif
#ifdef __NR_readlinkat
        ALLOW_SYSCALL(__NR_readlinkat),
#endif
#ifdef __NR_access
        ALLOW_SYSCALL(__NR_access),
#endif
#ifdef __NR_faccessat
        ALLOW_SYSCALL(__NR_faccessat),
#endif
#ifdef __NR_faccessat2
        ALLOW_SYSCALL(__NR_faccessat2),
#endif
#ifdef __NR_mmap
        ALLOW_SYSCALL(__NR_mmap),
#endif
#ifdef __NR_mprotect
        ALLOW_SYSCALL(__NR_mprotect),
#endif
#ifdef __NR_munmap
        ALLOW_SYSCALL(__NR_munmap),
#endif
#ifdef __NR_mremap
        ALLOW_SYSCALL(__NR_mremap),
#endif
#ifdef __NR_madvise
        ALLOW_SYSCALL(__NR_madvise),
#endif
#ifdef __NR_brk
        ALLOW_SYSCALL(__NR_brk),
#endif
#ifdef __NR_rt_sigaction
        ALLOW_SYSCALL(__NR_rt_sigaction),
#endif
#ifdef __NR_rt_sigprocmask
        ALLOW_SYSCALL(__NR_rt_sigprocmask),
#endif
#ifdef __NR_rt_sigreturn
        ALLOW_SYSCALL(__NR_rt_sigreturn),
#endif
#ifdef __NR_sigaltstack
        ALLOW_SYSCALL(__NR_sigaltstack),
#endif
#ifdef __NR_arch_prctl
        ALLOW_SYSCALL(__NR_arch_prctl),
#endif
#ifdef __NR_set_tid_address
        ALLOW_SYSCALL(__NR_set_tid_address),
#endif
#ifdef __NR_set_robust_list
        ALLOW_SYSCALL(__NR_set_robust_list),
#endif
#ifdef __NR_rseq
        ALLOW_SYSCALL(__NR_rseq),
#endif
#ifdef __NR_futex
        ALLOW_SYSCALL(__NR_futex),
#endif
#ifdef __NR_prlimit64
        ALLOW_SYSCALL(__NR_prlimit64),
#endif
#ifdef __NR_getrandom
        ALLOW_SYSCALL(__NR_getrandom),
#endif
#ifdef __NR_clock_gettime
        ALLOW_SYSCALL(__NR_clock_gettime),
#endif
#ifdef __NR_clock_nanosleep
        ALLOW_SYSCALL(__NR_clock_nanosleep),
#endif
#ifdef __NR_gettimeofday
        ALLOW_SYSCALL(__NR_gettimeofday),
#endif
#ifdef __NR_getpid
        ALLOW_SYSCALL(__NR_getpid),
#endif
#ifdef __NR_gettid
        ALLOW_SYSCALL(__NR_gettid),
#endif
#ifdef __NR_getuid
        ALLOW_SYSCALL(__NR_getuid),
#endif
#ifdef __NR_geteuid
        ALLOW_SYSCALL(__NR_geteuid),
#endif
#ifdef __NR_getgid
        ALLOW_SYSCALL(__NR_getgid),
#endif
#ifdef __NR_getegid
        ALLOW_SYSCALL(__NR_getegid),
#endif
#ifdef __NR_execve
        ALLOW_SYSCALL(__NR_execve),
#endif
#ifdef __NR_exit
        ALLOW_SYSCALL(__NR_exit),
#endif
#ifdef __NR_exit_group
        ALLOW_SYSCALL(__NR_exit_group),
#endif
#ifdef __NR_fcntl
        ALLOW_SYSCALL(__NR_fcntl),
#endif
#ifdef __NR_dup
        ALLOW_SYSCALL(__NR_dup),
#endif
#ifdef __NR_dup2
        ALLOW_SYSCALL(__NR_dup2),
#endif
#ifdef __NR_dup3
        ALLOW_SYSCALL(__NR_dup3),
#endif
#ifdef __NR_poll
        ALLOW_SYSCALL(__NR_poll),
#endif
#ifdef __NR_ppoll
        ALLOW_SYSCALL(__NR_ppoll),
#endif
#ifdef __NR_getcwd
        ALLOW_SYSCALL(__NR_getcwd),
#endif
#ifdef __NR_getdents64
        ALLOW_SYSCALL(__NR_getdents64),
#endif
#ifdef __NR_uname
        ALLOW_SYSCALL(__NR_uname),
#endif
#ifdef __NR_sysinfo
        ALLOW_SYSCALL(__NR_sysinfo),
#endif
#ifdef __NR_mkdirat
        ALLOW_SYSCALL(__NR_mkdirat),
#endif
#ifdef __NR_unlinkat
        ALLOW_SYSCALL(__NR_unlinkat),
#endif
#ifdef __NR_renameat
        ALLOW_SYSCALL(__NR_renameat),
#endif
#ifdef __NR_renameat2
        ALLOW_SYSCALL(__NR_renameat2),
#endif
#ifdef __NR_ftruncate
        ALLOW_SYSCALL(__NR_ftruncate),
#endif
#ifdef __NR_fsync
        ALLOW_SYSCALL(__NR_fsync),
#endif
#ifdef __NR_fdatasync
        ALLOW_SYSCALL(__NR_fdatasync),
#endif
#ifdef __NR_flock
        ALLOW_SYSCALL(__NR_flock),
#endif
#ifdef __NR_umask
        ALLOW_SYSCALL(__NR_umask),
#endif
#ifdef __NR_sched_yield
        ALLOW_SYSCALL(__NR_sched_yield),
#endif
#ifdef __NR_sched_getaffinity
        ALLOW_SYSCALL(__NR_sched_getaffinity),
#endif
#ifdef __NR_restart_syscall
        ALLOW_SYSCALL(__NR_restart_syscall),
#endif
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
    };
    struct sock_fprog program = {
        .len = (unsigned short)(sizeof(code) / sizeof(code[0])),
        .filter = code,
    };
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) return -1;
    return prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program);
}

#undef ALLOW_SYSCALL
#endif
