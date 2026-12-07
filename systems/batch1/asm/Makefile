CC ?= gcc
CFLAGS ?= -std=c17 -O2 -Wall -Wextra -Wpedantic -Werror -mavx2 -mfma

.PHONY: all test clean
all: avx2-cosine-test

avx2-cosine-test: avx2_cosine_test.c avx2_cosine_sim.S
	$(CC) $(CFLAGS) avx2_cosine_test.c avx2_cosine_sim.S -lm -o $@

test: all
	./avx2-cosine-test

clean:
	rm -f avx2-cosine-test
