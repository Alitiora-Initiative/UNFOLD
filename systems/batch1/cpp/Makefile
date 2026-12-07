CXX ?= g++
CXXFLAGS ?= -std=c++20 -O2 -Wall -Wextra -Wpedantic -Werror
INCLUDES = -I.
BINDIR ?= $(if $(TMPDIR),$(TMPDIR),/tmp)

.PHONY: all test clean
all: $(BINDIR)/gguf-mmap-loader $(BINDIR)/gguf-parser-test

$(BINDIR)/gguf-mmap-loader: gguf_mmap_loader.cpp gguf_parser.hpp
	mkdir -p $(BINDIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) gguf_mmap_loader.cpp -o $@

$(BINDIR)/gguf-parser-test: gguf_parser_test.cpp gguf_parser.hpp unfold_ipc.h
	mkdir -p $(BINDIR)
	$(CXX) $(CXXFLAGS) $(INCLUDES) gguf_parser_test.cpp -o $@

test: all
	$(BINDIR)/gguf-parser-test $(BINDIR)/gguf-known-answer.gguf
	$(BINDIR)/gguf-mmap-loader --inspect $(BINDIR)/gguf-known-answer.gguf

clean:
	rm -f $(BINDIR)/gguf-mmap-loader $(BINDIR)/gguf-parser-test $(BINDIR)/gguf-known-answer.gguf
