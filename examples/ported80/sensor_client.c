/* sensor_client.c - examples/legacy71/sensor_client.c ported to QNX OS 8.0. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>

#define SENSOR_NOTIFY (_IO_MAX + 2)

typedef struct {
    uint16_t type;
    struct sigevent ev;
} sensor_msg_t;

int main(void)
{
    sensor_msg_t msg;
    struct _pulse pulse;
    int chid, coid, self_coid;

    chid = ChannelCreate(_NTO_CHF_PRIVATE);
    self_coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);   /* QD204 */
    coid = name_open("sensor", 0);
    if (chid == -1 || self_coid == -1 || coid == -1) {
        perror("setup");
        return EXIT_FAILURE;
    }

    SIGEV_PULSE_INIT(&msg.ev, self_coid, SIGEV_PULSE_PRIO_INHERIT, _PULSE_CODE_MINAVAIL + 1, 0);
    if (MsgRegisterEvent(&msg.ev, coid) == -1) {                 /* QD127: 8.0 secure events */
        perror("MsgRegisterEvent");
        return EXIT_FAILURE;
    }
    msg.type = SENSOR_NOTIFY;
    if (MsgSend(coid, &msg, sizeof(msg), NULL, 0) == -1) {
        perror("MsgSend");
        return EXIT_FAILURE;
    }
    MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL);
    printf("sensor above threshold\n");
    delay(10);                                                   /* QD104 */
    MsgUnregisterEvent(&msg.ev);
    name_close(coid);                                            /* QD207 */
    return EXIT_SUCCESS;
}
