#define _GNU_SOURCE
#include <unistd.h>

int main(void) {
    char *arguments[] = {"/bin/true", NULL};
    char *environment[] = {NULL};
    (void)execve("/bin/true", arguments, environment);
    return 0;
}
