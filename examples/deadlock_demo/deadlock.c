/*
 * deadlock.c - INTENTIONALLY BROKEN demo for `qnx-doctor pidin` (QNX SDP 8.0).
 *
 * Two processes that send to each other, which breaks QNX's first message-passing rule:
 *   ./deadlock nav &    # "nav": receives a request, then asks "hmi" before replying
 *   ./deadlock hmi &    # "hmi": sends a request to "nav"
 * Result: hmi is REPLY-blocked on nav, nav is SEND-blocked on hmi, and nobody receives.
 *   pidin | qnx-doctor pidin -      (or: qnx-doctor pidin --ssh root@<vm>)
 * `qnx-doctor lint` also flags it statically (QD209 send-from-server-loop).
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>

#define MSG_QUERY (_IO_MAX + 1)

typedef union {
    uint16_t type;
    struct _pulse pulse;
} msg_t;

static int open_retry(const char *name)
{
    int coid;
    while ((coid = name_open(name, 0)) == -1) {
        sleep(1);
    }
    return coid;
}

static int run_nav(void)
{
    name_attach_t *att = name_attach(NULL, "nav", 0);
    if (att == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }
    for (;;) {
        msg_t msg;
        rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof(msg), NULL);
        if (rcvid == -1) {
            break;
        }
        if (rcvid == 0) {
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT) {
                ConnectDetach(msg.pulse.scoid);
            }
            continue;
        }
        if (msg.type == _IO_CONNECT) {
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        /* BUG: before replying, call back "up" into our own client. */
        int hmi = open_retry("hmi");
        uint16_t q = MSG_QUERY;
        MsgSend(hmi, &q, sizeof(q), NULL, 0);
        MsgReply(rcvid, EOK, NULL, 0);
        name_close(hmi);
    }
    return EXIT_SUCCESS;
}

static int run_hmi(void)
{
    /* registers a name but never receives on it: the only thread is busy sending */
    name_attach_t *att = name_attach(NULL, "hmi", 0);
    if (att == NULL) {
        perror("name_attach");
        return EXIT_FAILURE;
    }
    int nav = open_retry("nav");
    uint16_t q = MSG_QUERY;
    printf("hmi: sending to nav (this never returns)\n");
    fflush(stdout);
    MsgSend(nav, &q, sizeof(q), NULL, 0);
    name_close(nav);
    name_detach(att, 0);
    return EXIT_SUCCESS;
}

int main(int argc, char *argv[])
{
    if (argc == 2 && strcmp(argv[1], "nav") == 0) {
        return run_nav();
    }
    if (argc == 2 && strcmp(argv[1], "hmi") == 0) {
        return run_hmi();
    }
    fprintf(stderr, "usage: %s nav|hmi\n", argv[0]);
    return EXIT_FAILURE;
}
