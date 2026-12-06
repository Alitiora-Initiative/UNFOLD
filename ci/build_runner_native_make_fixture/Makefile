CC := gcc
CFLAGS := -std=c17 -Wall -Wextra -Werror
BUILD_DIR := build
PROGRAM := $(BUILD_DIR)/unfold-make-fixture

.PHONY: all test clean

all: $(PROGRAM)

$(PROGRAM): main.c
	mkdir -p $(BUILD_DIR)
	$(CC) $(CFLAGS) main.c -o $(PROGRAM)

test: all
	$(PROGRAM)

clean:
	rm -rf $(BUILD_DIR)
