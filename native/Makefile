.PHONY: c cpp asm clean

c:
	$(MAKE) -C c clean all

cpp:
	$(MAKE) -C cpp clean test

asm:
	$(MAKE) -C x86_64 clean all

clean:
	$(MAKE) -C c clean
	$(MAKE) -C x86_64 clean
	rm -rf cpp/build
