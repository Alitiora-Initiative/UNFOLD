CMAKE ?= cmake

all: test

build:
	$(CMAKE) -S . -B build
	$(CMAKE) --build build --parallel

test: build
	python3 test_gguf_loader.py

clean:
	rm -rf build

.PHONY: all build test clean
