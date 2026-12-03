/* sensor_client.c - 7.1-style client: asks the server to notify it with a pulse. */
#include <stdio.h>
#include <stdlib.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>

#define SENSOR_NOTIFY 2

typedef struct {
    uint16_t type;
    struct sigevent ev;
} sensor_msg_t;

int main(void)
{
    sensor_msg_t msg;
    struct _pulse pulse;
    int chid, coid, self_coid;

    chid = ChannelCreate(0);
    self_coid = ConnectAttach(0, 0, chid, 0, 0);
    coid = name_open("sensor", 0);

    SIGEV_PULSE_INIT(&msg.ev, self_coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    msg.type = SENSOR_NOTIFY;
    if (MsgSend(coid, &msg, sizeof(msg), NULL, 0) == -1) {
        perror("MsgSend");
        return 1;
    }
    MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL);
    printf("sensor above threshold\n");
    napms(10);
    return 0;
}
