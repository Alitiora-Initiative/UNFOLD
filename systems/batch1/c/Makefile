CC ?= gcc
CFLAGS ?= -std=c17 -O2 -Wall -Wextra -Wpedantic -Werror -fstack-protector-strong
INCLUDES = -I../include

.PHONY: all test clean
all: sandbox-seccomp-runner unfold-ipc-test

sandbox-seccomp-runner: sandbox_seccomp_runner.c
	$(CC) $(CFLAGS) sandbox_seccomp_runner.c -o $@

unfold-ipc-test: unfold_ipc_test.c ../include/unfold_ipc.h
	$(CC) $(CFLAGS) $(INCLUDES) unfold_ipc_test.c -o $@

test: all
	./unfold-ipc-test
	./sandbox-seccomp-runner --self-test-seccomp

clean:
	rm -f sandbox-seccomp-runner unfold-ipc-test
