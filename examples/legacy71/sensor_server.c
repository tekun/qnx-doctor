/*
 * sensor_server.c - a typical QNX 7.1-era message-passing server.
 * Clients name_open("sensor") and send SENSOR_GET; the server can push a
 * notification event back when new data arrives.
 * NOTE: intentionally contains QNX 8.0 migration issues (demo input for qnx-doctor).
 */
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include <sys/mman.h>
#include <pthread.h>

#define SENSOR_GET    1
#define SENSOR_NOTIFY 2

typedef struct {
    uint16_t type;
    struct sigevent ev;
} sensor_msg_t;

typedef union {
    uint16_t type;
    struct _pulse pulse;
    sensor_msg_t msg;
} recv_buf_t;

struct shared_state {
    pthread_mutex_t lock;
    int value;
};

static int notify_rcvid;                 /* saved client for notification */
static struct sigevent notify_ev;
static struct shared_state *state;

static void format_value(char *out, int v)
{
    itoa(v, out, 10);
}

int main(void)
{
    name_attach_t *att;
    recv_buf_t buf;
    char text[16];
    int rcvid;
    int fd;

    fd = shm_open("/sensor_state", O_RDWR | O_CREAT, 0666);
    ftruncate(fd, sizeof(*state));
    state = mmap(NULL, sizeof(*state), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    pthread_mutex_init(&state->lock, NULL);

    att = name_attach(NULL, "sensor", 0);
    if (att == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }

    for (;;) {
        rcvid = MsgReceive(att->chid, &buf, sizeof(buf), NULL);

        switch (buf.type) {
        case SENSOR_GET:
            pthread_mutex_lock(&state->lock);
            format_value(text, state->value);
            pthread_mutex_unlock(&state->lock);
            MsgReply(rcvid, EOK, text, strlen(text) + 1);
            break;
        case SENSOR_NOTIFY:
            notify_rcvid = rcvid;
            notify_ev = buf.msg.ev;
            MsgReply(rcvid, EOK, NULL, 0);
            break;
        default:
            MsgError(rcvid, ENOSYS);
            break;
        }
        if (state->value > 100) {
            MsgDeliverEvent(notify_rcvid, &notify_ev);
        }
    }
    return 0;
}
