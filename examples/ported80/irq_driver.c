/*
 * irq_driver.c - examples/legacy71/irq_driver.c ported to QNX OS 8.0:
 * the ISR (removed in 8.0, QD101) becomes an Interrupt Service Thread.
 */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <hw/inout.h>
#include <sys/mman.h>
#include <sys/neutrino.h>

#define UART_IRQ  4
#define UART_BASE 0x3f8
#define PULSE_RX  (_PULSE_CODE_MINAVAIL + 1)

static uintptr_t port;
static int worker_coid;

static void *uart_ist(void *arg)
{
    (void)arg;
    /* QD121/QD303: request I/O privilege in the thread that touches the port */
    ThreadCtl(_NTO_TCTL_IO_LEVEL, (void *)(uintptr_t)_NTO_IO_LEVEL_1);
    int id = InterruptAttachThread(UART_IRQ, _NTO_INTR_FLAGS_END);
    if (id == -1) {
        perror("InterruptAttachThread");
        return NULL;
    }
    for (;;) {
        if (InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL) == -1) {   /* QD301 */
            break;
        }
        uint8_t byte = in8(port);        /* read RBR, clears the interrupt */
        MsgSendPulse(worker_coid, 21, PULSE_RX, byte);  /* QD302: no printf in the IST */
    }
    InterruptDetach(id);
    return NULL;
}

int main(void)
{
    pthread_t tid;
    pthread_attr_t attr;
    struct sched_param sp;

    ThreadCtl(_NTO_TCTL_IO_LEVEL, (void *)(uintptr_t)_NTO_IO_LEVEL_1);
    port = mmap_device_io(8, UART_BASE);

    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    worker_coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);

    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);       /* QD501 */
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    memset(&sp, 0, sizeof(sp));
    sp.sched_priority = 21;                                            /* QD502: not 254 */
    pthread_attr_setschedparam(&attr, &sp);
    pthread_create(&tid, &attr, uart_ist, NULL);

    for (;;) {
        struct _pulse pulse;
        if (MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL) == -1) {
            break;
        }
        if (pulse.code == PULSE_RX) {
            printf("rx: %c\n", (char)pulse.value.sival_int);
        }
    }
    return 0;
}
