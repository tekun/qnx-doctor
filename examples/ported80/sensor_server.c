/*
 * sensor_server.c - examples/legacy71/sensor_server.c ported to QNX OS 8.0
 * with qnx-doctor (`qnx-doctor fix` + the manual fixes listed in its report).
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/mman.h>
#include <sys/neutrino.h>

#define SENSOR_GET    (_IO_MAX + 1)     /* QD205: own types above the system range */
#define SENSOR_NOTIFY (_IO_MAX + 2)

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

static rcvid_t notify_rcvid;             /* QD118: rcvid_t is 64-bit in 8.0 */
static int notify_valid;
static struct sigevent notify_ev;
static struct shared_state *state;

static void format_value(char *out, size_t len, int v)
{
    snprintf(out, len, "%d", v);         /* QD105: itoa() removed */
}

static int init_shared_state(void)
{
    int fd = shm_open("/sensor_state", O_RDWR | O_CREAT, 0666);
    if (fd == -1 || ftruncate(fd, sizeof(*state)) == -1) {
        perror("shm_open/ftruncate");
        return -1;
    }
    state = mmap(NULL, sizeof(*state), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (state == MAP_FAILED) {
        perror("mmap");
        return -1;
    }
    /* QD122: sync objects are process-private by default in 8.0 */
    pthread_mutexattr_t ma;
    pthread_mutexattr_init(&ma);
    pthread_mutexattr_setpshared(&ma, PTHREAD_PROCESS_SHARED);
    pthread_mutex_init(&state->lock, &ma);
    pthread_mutexattr_destroy(&ma);
    return 0;
}

int main(void)
{
    name_attach_t *att;
    recv_buf_t buf;
    char text[16];
    rcvid_t rcvid;

    if (init_shared_state() == -1) {
        return EXIT_FAILURE;
    }
    att = name_attach(NULL, "sensor", 0);
    if (att == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }

    for (;;) {
        rcvid = MsgReceive(att->chid, &buf, sizeof(buf), NULL);
        if (rcvid == -1) {                       /* QD203 */
            if (errno == EINTR) {
                continue;
            }
            perror("MsgReceive");
            break;
        }
        if (rcvid == 0) {                        /* QD202: pulses */
            if (buf.pulse.code == _PULSE_CODE_DISCONNECT) {   /* QD206 */
                notify_valid = 0;
                ConnectDetach(buf.pulse.scoid);
            }
            continue;
        }
        if (buf.type == _IO_CONNECT) {           /* QD205: name_open() handshake */
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        if (buf.type <= _IO_MAX) {
            MsgError(rcvid, ENOSYS);
            continue;
        }

        switch (buf.type) {
        case SENSOR_GET:
            pthread_mutex_lock(&state->lock);
            format_value(text, sizeof(text), state->value);
            pthread_mutex_unlock(&state->lock);
            MsgReply(rcvid, EOK, text, strlen(text) + 1);
            break;
        case SENSOR_NOTIFY:
            notify_rcvid = rcvid;
            notify_ev = buf.msg.ev;              /* registered by the client (QD127) */
            notify_valid = 1;
            MsgReply(rcvid, EOK, NULL, 0);
            break;
        default:
            MsgError(rcvid, ENOSYS);
            break;
        }
        if (notify_valid && state->value > 100) {
            if (MsgDeliverEvent(notify_rcvid, &notify_ev) == -1) {
                notify_valid = 0;
            }
        }
    }
    name_detach(att, 0);
    return EXIT_SUCCESS;
}
