# QNX SDP 8.0 makefile (ported from examples/legacy71/Makefile)
ARCH ?= x86_64
ifeq ($(ARCH),aarch64le)
VARIANT := gcc_ntoaarch64le
else
VARIANT := gcc_ntox86_64
endif
CC       = qcc -V$(VARIANT)
CFLAGS   = -O2 -Wall
CXXFLAGS = -std=c++17
LDLIBS   =

all: sensor_server sensor_client irq_driver devnull_resmgr

%: %.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)

clean:
	rm -f sensor_server sensor_client irq_driver devnull_resmgr
