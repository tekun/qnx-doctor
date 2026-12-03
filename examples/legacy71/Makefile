# QNX 7.1 makefile
CC      = qcc -Vgcc_ntox86
CXX     = q++ -Vgcc_ntox86_cxx
CFLAGS  = -O2 -Wall
CXXFLAGS = -std=c++14
LDLIBS  = -lmq

all: sensor_server sensor_client irq_driver devnull_resmgr

%: %.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)
