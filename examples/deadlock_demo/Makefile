ARCH ?= x86_64
ifeq ($(ARCH),aarch64le)
VARIANT := gcc_ntoaarch64le
else
VARIANT := gcc_ntox86_64
endif
deadlock: deadlock.c
	qcc -V$(VARIANT) -O2 -g -Wall -o $@ $<
clean:
	rm -f deadlock
