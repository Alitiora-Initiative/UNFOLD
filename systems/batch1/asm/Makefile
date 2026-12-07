CC ?= gcc
CFLAGS ?= -std=c17 -O2 -Wall -Wextra -Wpedantic -Werror -mavx2 -mfma
BINDIR ?= $(if $(TMPDIR),$(TMPDIR),/tmp)

.PHONY: all test clean
all: $(BINDIR)/avx2-cosine-test

$(BINDIR)/avx2-cosine-test: avx2_cosine_test.c avx2_cosine_sim.S
	mkdir -p $(BINDIR)
	$(CC) $(CFLAGS) avx2_cosine_test.c avx2_cosine_sim.S -lm -o $@

test: all
	$(BINDIR)/avx2-cosine-test

clean:
	rm -f $(BINDIR)/avx2-cosine-test
