CC ?= cc
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wpedantic -Werror

all: sandbox-seccomp-runner

sandbox-seccomp-runner: sandbox_seccomp_runner.c
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -f sandbox-seccomp-runner

.PHONY: all clean
