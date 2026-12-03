/* irq_driver.c - 7.1-style UART driver with a classic ISR. */
#include <stdio.h>
#include <stdint.h>
#include <sys/neutrino.h>
#include <hw/inout.h>
#include <sys/mman.h>

#define UART_IRQ  4
#define UART_BASE 0x3f8

static struct sigevent isr_event;
static uintptr_t port;
static volatile uint8_t last_byte;

static const struct sigevent *uart_isr(void *area, int id)
{
    last_byte = in8(port);          /* read RBR, clears the interrupt */
    return &isr_event;
}

int main(void)
{
    int id;
    struct sched_param sp;
    pthread_attr_t attr;

    ThreadCtl(_NTO_TCTL_IO, 0);
    port = mmap_device_io(8, UART_BASE);

    pthread_attr_init(&attr);
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    sp.sched_priority = 254;
    pthread_attr_setschedparam(&attr, &sp);

    SIGEV_INTR_INIT(&isr_event);
    id = InterruptAttach(UART_IRQ, uart_isr, NULL, 0, _NTO_INTR_FLAGS_TRK_MSK);

    for (;;) {
        InterruptWait(0, NULL);
        printf("rx: %c\n", last_byte);
    }
    return 0;
}
