CC ?= gcc
CFLAGS ?= -std=c17 -O2 -Wall -Wextra -Wpedantic -Werror -fstack-protector-strong
INCLUDES = -I.
BINDIR ?= $(if $(TMPDIR),$(TMPDIR),/tmp)

.PHONY: all test clean
all: $(BINDIR)/sandbox-seccomp-runner $(BINDIR)/unfold-ipc-test

$(BINDIR)/sandbox-seccomp-runner: sandbox_seccomp_runner.c unfold_seccomp_filter.h
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) sandbox_seccomp_runner.c -o $@

$(BINDIR)/unfold-ipc-test: unfold_ipc_test.c unfold_ipc.h
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) $(INCLUDES) unfold_ipc_test.c -o $@

test: all
	$(BINDIR)/unfold-ipc-test
	$(BINDIR)/sandbox-seccomp-runner --self-test-seccomp

clean:
	rm -f $(BINDIR)/sandbox-seccomp-runner $(BINDIR)/unfold-ipc-test
