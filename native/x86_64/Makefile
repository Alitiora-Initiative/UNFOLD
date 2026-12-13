CC ?= cc
CFLAGS ?= -O2 -Wall -Wextra -Wpedantic -Werror -mavx2 -mfma

all: test-cosine

test-cosine: avx2_cosine_sim.s test_cosine.c
	$(CC) $(CFLAGS) -o $@ test_cosine.c avx2_cosine_sim.s -lm
	./test-cosine

clean:
	rm -f test-cosine

.PHONY: all clean
