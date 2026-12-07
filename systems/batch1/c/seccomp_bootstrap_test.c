#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: seccomp-bootstrap-test PRELOAD_LIBRARY PROBE_EXECUTABLE\\n");
        return 64;
    }
    pid_t child = fork();
    if (child < 0) return 70;
    if (child == 0) {
        if (setenv("LD_PRELOAD", argv[1], 1) != 0) _exit(70);
        execl(argv[2], argv[2], (char *)NULL);
        _exit(errno == ENOENT ? 127 : 126);
    }
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {
        if (errno == EINTR) continue;
        perror("waitpid");
        return 70;
    }
    if (!WIFSIGNALED(status) || WTERMSIG(status) != SIGSYS) {
        fprintf(stderr, "preloaded seccomp constructor did not kill execve (status=%d)\\n", status);
        return 1;
    }
    puts("preloaded seccomp constructor blocked execve before program entry");
    return 0;
}
