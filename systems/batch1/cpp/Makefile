CXX ?= g++
CXXFLAGS ?= -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror
INCLUDES = -I../include

.PHONY: all test clean
all: gguf-mmap-loader gguf-parser-test

gguf-mmap-loader: gguf_mmap_loader.cpp gguf_parser.hpp
	$(CXX) $(CXXFLAGS) $(INCLUDES) gguf_mmap_loader.cpp -o $@

gguf-parser-test: gguf_parser_test.cpp gguf_parser.hpp ../include/unfold_ipc.h
	$(CXX) $(CXXFLAGS) $(INCLUDES) gguf_parser_test.cpp -o $@

test: all
	./gguf-parser-test

clean:
	rm -f gguf-mmap-loader gguf-parser-test
