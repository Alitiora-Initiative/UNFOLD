CC ?= gcc
CFLAGS ?= -std=c17 -O2 -Wall -Wextra -Wpedantic -Werror -fstack-protector-strong
SHARED_FLAGS ?= -fPIC -shared -Wl,-z,relro,-z,now
INCLUDES = -I.
BINDIR ?= $(if $(TMPDIR),$(TMPDIR),/tmp)

.PHONY: all test install-rootfs clean
all: $(BINDIR)/sandbox-seccomp-runner $(BINDIR)/unfold-ipc-test \
     $(BINDIR)/libunfold-seccomp.so $(BINDIR)/seccomp-probe \
     $(BINDIR)/seccomp-bootstrap-test

$(BINDIR)/sandbox-seccomp-runner: sandbox_seccomp_runner.c unfold_seccomp_filter.h unfold_elf_validator.h
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) sandbox_seccomp_runner.c -o $@

$(BINDIR)/unfold-ipc-test: unfold_ipc_test.c unfold_ipc.h
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) $(INCLUDES) unfold_ipc_test.c -o $@

$(BINDIR)/libunfold-seccomp.so: unfold_seccomp_bootstrap.c unfold_seccomp_filter.h
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) $(SHARED_FLAGS) unfold_seccomp_bootstrap.c -o $@

$(BINDIR)/seccomp-probe: seccomp_probe.c
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) seccomp_probe.c -o $@

$(BINDIR)/seccomp-bootstrap-test: seccomp_bootstrap_test.c
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) seccomp_bootstrap_test.c -o $@

install-rootfs: $(BINDIR)/libunfold-seccomp.so
	test -n "$(ROOTFS)"
	install -D -m 0555 $(BINDIR)/libunfold-seccomp.so "$(ROOTFS)/lib/libunfold-seccomp.so"

test: all
	$(BINDIR)/unfold-ipc-test
	$(BINDIR)/sandbox-seccomp-runner --self-test-seccomp
	$(BINDIR)/seccomp-bootstrap-test $(BINDIR)/libunfold-seccomp.so $(BINDIR)/seccomp-probe

clean:
	rm -f $(BINDIR)/sandbox-seccomp-runner $(BINDIR)/unfold-ipc-test \
	      $(BINDIR)/libunfold-seccomp.so $(BINDIR)/seccomp-probe \
	      $(BINDIR)/seccomp-bootstrap-test
