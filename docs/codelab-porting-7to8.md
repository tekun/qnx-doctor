id: porting-qnx71-ipc-isr-to-qnx8
title: Porting a QNX 7.1 message-passing server and ISR driver to QNX 8.0
summary: Take a small QNX 7.1 code base (a name_attach server and client, a UART driver with an ISR, a resource manager) and port it to QNX OS 8.0. You replace the ISR with an Interrupt Service Thread, switch to 64-bit receive IDs, register events, and check the result with a linter.
categories: Getting Started, Drivers & Low-level
tags: intermediate
platforms: QEMU
published: 2026-12-03
featured: false
status: draft
authors: qnx-doctor contributors
feedback_link: https://github.com/tekun/qnx-doctor/issues

# Porting a QNX 7.1 message-passing server and ISR driver to QNX 8.0

## Overview
Duration: 3:00

QNX OS 8.0 is free for non-commercial use, so a lot of QNX 7.x code is about to be rebuilt
for it. Most of that code still compiles. Some of it then fails on the target, because
8.0 changed a few things that matter to message-passing servers and drivers:

* **ISRs are gone.** `InterruptAttach()` was removed. Drivers use Interrupt Service Threads (ISTs).
* **Receive IDs are 64-bit.** `int rcvid = MsgReceive(...)` truncates the value.
* **Events sent across processes must be registered** with `MsgRegisterEvent()`, or the
  server's `MsgDeliverEvent()` fails.
* **Sync objects in shared memory are process-private by default.**
* `itoa()`, `nap()`/`napms()`, `libmq`, 32-bit targets and C++11/14 are gone.

In this codelab you port a small QNX 7.1 code base, step by step. You use
[QNX Doctor](https://github.com/tekun/qnx-doctor), an open-source host tool, to find the problems
and apply the mechanical fixes. You make the other changes by hand, and the codelab explains
why each one is needed.

### What you'll learn

* How to turn an ISR into an Interrupt Service Thread with `InterruptAttachThread()`
* Why `rcvid_t` matters, and how a server should handle pulses and system messages
* How to register a pulse event so that a server can deliver it in 8.0
* How to share a mutex between processes in 8.0
* How to check a port automatically, in your terminal and in CI

### What you'll need

* A QNX Everywhere license and **QNX SDP 8.0** (for the build and run steps)
* A QNX 8.0 x86_64 **QEMU** target made with `mkqnximage`
* Python 3.9+ on your host (Windows, Linux or macOS) for QNX Doctor

> **About the outputs in this codelab.** The QNX Doctor outputs below are real. They were copied
> from a run on a Windows host. The `qcc` and QEMU steps are marked **Run on your SDP 8.0 host**.
> The codelab does not show output for them. It tells you what to look for instead.

## Get the code
Duration: 3:00

```sh
git clone https://github.com/tekun/qnx-doctor
cd qnx-doctor
pip install -e .        # or run it without installing: python -m qnx_doctor ...
```

The code you will port is in `examples/legacy71`:

| File | What it is |
|---|---|
| `sensor_server.c` | `name_attach("sensor")` server. It replies to `SENSOR_GET` and keeps a client event for later notification |
| `sensor_client.c` | Client. It asks the server to notify it with a pulse |
| `irq_driver.c` | 16550 UART driver with a classic ISR (`InterruptAttach`) |
| `devnull_resmgr.c` | Small resource manager |
| `Makefile` | 7.1 makefile (`-Vgcc_ntox86`, `-std=c++14`, `-lmq`) |

`examples/ported80` holds the finished port. Use it to check your work.

## Find what breaks in 8.0
Duration: 5:00

Run the linter on the 7.1 tree:

```sh
qnx-doctor lint examples/legacy71
```

The output ends with:

```
26 finding(s): 10 error(s), 15 warning(s), 1 note(s); 7 auto-fixable (qnx-doctor fix).
```

Each finding has a location, a rule ID, a fix and a link to the QNX 8.0 documentation. Here is
the one for the driver:

```
examples/legacy71/irq_driver.c:36:10: error: [QD101 removed-isr-api] InterruptAttach() was removed in QNX OS 8.0: interrupt service routines (ISRs) are no longer supported.
    | id = InterruptAttach(UART_IRQ, uart_isr, NULL, 0, _NTO_INTR_FLAGS_TRK_MSK);
    = fix: Attach an Interrupt Service Thread instead: call InterruptAttachThread() in a dedicated thread and loop on InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL). Move the ISR body into the loop (it now runs in thread context and may call normal functions). Run `qnx-doctor new ist` for a template.
    = docs: https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/kernel.html
```

The 26 findings fall into three groups:

* **Removed in 8.0** (errors): ISR, `itoa()`, `napms()`, `int` receive IDs, 32-bit variant,
  `-std=c++14`, `-lmq`.
* **Changed behavior in 8.0**: unregistered event (QD127), shared-memory mutex without
  `PTHREAD_PROCESS_SHARED` (QD122), `SIGEV_INTR` (QD102), priority 254 reserved (QD502).
* **Message-passing bugs that were already there in 7.1**: no pulse handling (QD202), no
  `MsgReceive()` error check (QD203), no handling of system messages such as `_IO_CONNECT`
  (QD205), no disconnect pulse handling (QD206), and a resource-manager handler that replies twice (QD403).

For a plan you can share with your team, generate the report:

```sh
qnx-doctor report examples/legacy71 -o migration.md
```

```
# QNX 8.0 migration report

Scanned **5** file(s) with qnx-doctor 0.1.0: **10 error(s)**, 15 warning(s), 1 note(s). 7 finding(s) can be fixed automatically with `qnx-doctor fix`.

Rough manual effort for the rest: **~16.8 engineer-hours** (S=15 min, M=1.5 h, L=6 h per finding).
```

## Apply the mechanical fixes
Duration: 4:00

Some fixes are mechanical and don't need any judgment. Preview them first. Without `--write`,
`fix` only prints a diff:

```sh
qnx-doctor fix examples/legacy71
```

```diff
--- a/legacy71/sensor_server.c
+++ b/legacy71/sensor_server.c
@@ -46,7 +46,7 @@
     name_attach_t *att;
     recv_buf_t buf;
     char text[16];
-    int rcvid;
+    rcvid_t rcvid;
     int fd;
```

Apply them. Work on a copy (or commit first), because `--write` edits files in place:

```sh
mkdir work && cp -r examples/legacy71 work/ && cd work
qnx-doctor fix --write legacy71
```

```
fixed legacy71\Makefile: QD124, QD125
fixed legacy71\devnull_resmgr.c: QD113
fixed legacy71\irq_driver.c: QD121
fixed legacy71\sensor_client.c: QD104
fixed legacy71\sensor_server.c: QD118
```

(The backslashes are there because this run was on Windows.)

Lint again:

```
19 finding(s): 5 error(s), 13 warning(s), 1 note(s); 0 auto-fixable (qnx-doctor fix).
```

The other 19 need a person to decide. The next steps cover them.

## Replace the ISR with an Interrupt Service Thread
Duration: 10:00

This is the most important change. In 7.1 the driver ran `uart_isr()` in interrupt context and
woke `main()` with `SIGEV_INTR`:

```c
static const struct sigevent *uart_isr(void *area, int id)
{
    last_byte = in8(port);          /* read RBR, clears the interrupt */
    return &isr_event;
}
...
SIGEV_INTR_INIT(&isr_event);
id = InterruptAttach(UART_IRQ, uart_isr, NULL, 0, _NTO_INTR_FLAGS_TRK_MSK);
for (;;) {
    InterruptWait(0, NULL);
    printf("rx: %c\n", last_byte);
}
```

In 8.0 the ISR body moves into a **thread** that the kernel wakes on each interrupt:

```c
static void *uart_ist(void *arg)
{
    (void)arg;
    ThreadCtl(_NTO_TCTL_IO_LEVEL, (void *)(uintptr_t)_NTO_IO_LEVEL_1);
    int id = InterruptAttachThread(UART_IRQ, _NTO_INTR_FLAGS_END);
    if (id == -1) {
        perror("InterruptAttachThread");
        return NULL;
    }
    for (;;) {
        if (InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL) == -1) {
            break;
        }
        uint8_t byte = in8(port);        /* read RBR, clears the interrupt */
        MsgSendPulse(worker_coid, 21, PULSE_RX, byte);
    }
    InterruptDetach(id);
    return NULL;
}
```

Each line has a reason:

1. **`InterruptAttachThread()`** makes the *calling* thread the IST, so it must run in the thread
   that will wait. You don't pass a handler function.
2. **`_NTO_INTR_WAIT_FLAGS_UNMASK`**: the kernel masks the interrupt before it wakes the IST.
   If you never unmask it, the driver handles exactly one interrupt and then goes silent
   (rule QD301). Passing the flag to `InterruptWait()` unmasks it as you go back to waiting.
3. **I/O privilege per thread.** `_NTO_TCTL_IO_LEVEL` with `_NTO_IO_LEVEL_1` asks only for
   port and interrupt access. Unlike the legacy `_NTO_TCTL_IO`, it is not inherited, so you call it in the IST
   (QD121).
4. **No `printf()` in the IST** (QD302). It can block. The IST hands the byte to a normal
   thread with a pulse on a private channel, and `main()` prints it:

```c
int chid = ChannelCreate(_NTO_CHF_PRIVATE);
worker_coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
...
for (;;) {
    struct _pulse pulse;
    if (MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL) == -1) break;
    if (pulse.code == PULSE_RX) printf("rx: %c\n", (char)pulse.value.sival_int);
}
```

5. **Scheduling.** The 7.1 code set `SCHED_FIFO` at priority 254 on an attribute object but never
   called `pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED)`. Without that call the
   policy and priority are silently ignored (QD501). Also, in 8.0, 254 is used by the clock
   IST and 255 by inter-processor interrupts (QD502). The port uses priority 21 and explicit
   scheduling.

If you are writing a new driver, `qnx-doctor new ist mydrv` generates this structure. The
generated driver has a `--simulate` mode for QEMU, where no real device is available.

## Fix the message-passing server
Duration: 8:00

The `fix` step already changed `int rcvid` to `rcvid_t`. In 8.0 a receive ID is a 64-bit
signed value. With `int`, `MsgReply()` can hit the wrong client or fail. Now make the receive loop
handle everything that can arrive on a `name_attach()` channel:

```c
rcvid = MsgReceive(att->chid, &buf, sizeof(buf), NULL);
if (rcvid == -1) {                       /* QD203: errors */
    if (errno == EINTR) continue;
    perror("MsgReceive");
    break;
}
if (rcvid == 0) {                        /* QD202: a pulse, not a message */
    if (buf.pulse.code == _PULSE_CODE_DISCONNECT) {   /* QD206 */
        notify_valid = 0;
        ConnectDetach(buf.pulse.scoid);
    }
    continue;
}
if (buf.type == _IO_CONNECT) {           /* QD205: sent by name_open() */
    MsgReply(rcvid, EOK, NULL, 0);
    continue;
}
if (buf.type <= _IO_MAX) {
    MsgError(rcvid, ENOSYS);
    continue;
}
```

Also give your own message types numbers above the system range, so they can't collide with
`_IO_*` messages:

```c
#define SENSOR_GET    (_IO_MAX + 1)
#define SENSOR_NOTIFY (_IO_MAX + 2)
```

Replace `itoa()` with `snprintf(out, len, "%d", v)` (QD105). Then check the result of
`MsgDeliverEvent()`. If the client has gone away, stop notifying it.

## Register the client's event
Duration: 5:00

This change is easy to miss, because both sides still compile and the client still gets a
reply. In 8.0 the kernel refuses to deliver a `sigevent` to another process unless the
receiving process registered it first. The 7.1 client built a pulse event and sent it
to the server directly. The fix is one call before the send:

```c
SIGEV_PULSE_INIT(&msg.ev, self_coid, SIGEV_PULSE_PRIO_INHERIT, _PULSE_CODE_MINAVAIL + 1, 0);
if (MsgRegisterEvent(&msg.ev, coid) == -1) {      /* coid = name_open("sensor", 0) */
    perror("MsgRegisterEvent");
    return EXIT_FAILURE;
}
msg.type = SENSOR_NOTIFY;
MsgSend(coid, &msg, sizeof(msg), NULL, 0);
...
MsgUnregisterEvent(&msg.ev);
name_close(coid);                                 /* QD207 */
```

Two related client fixes: open the self-connection with `_NTO_SIDE_CHANNEL` so it doesn't take a
file-descriptor slot (QD204), and use the pulse code range that starts at `_PULSE_CODE_MINAVAIL`.

## Share the mutex correctly
Duration: 3:00

The server puts a `pthread_mutex_t` in `shm_open()` memory. In 8.0 a mutex is process-private
unless you say otherwise. Other processes that map the same memory can't use it safely (QD122):

```c
pthread_mutexattr_t ma;
pthread_mutexattr_init(&ma);
pthread_mutexattr_setpshared(&ma, PTHREAD_PROCESS_SHARED);
pthread_mutex_init(&state->lock, &ma);
pthread_mutexattr_destroy(&ma);
```

## Fix the Makefile and the resource manager
Duration: 3:00

`fix` already changed `-std=c++14` to `-std=c++17` and removed `-lmq`. Message queues are in
libc in 8.0. You still need to change the 32-bit variant (QD126), because SDP 8.0 targets only
x86_64 and aarch64le:

```make
ARCH ?= x86_64
ifeq ($(ARCH),aarch64le)
VARIANT := gcc_ntoaarch64le
else
VARIANT := gcc_ntox86_64
endif
CC = qcc -V$(VARIANT)
```

In `devnull_resmgr.c`, call `iofunc_read_verify()` / `iofunc_write_verify()` (QD401/QD402). Also make
sure a handler that replies itself returns `_RESMGR_NOREPLY`, so the client doesn't get two replies
(QD403). `fix` already replaced `_RESMGR_ERRNO(EFBIG)` with `EFBIG`.

## Verify the port
Duration: 2:00

```sh
qnx-doctor lint examples/ported80
```

```
0 finding(s): 0 error(s), 0 warning(s), 0 note(s); 0 auto-fixable (qnx-doctor fix).
```

A clean lint does not prove the code builds or runs. The next two steps check that on
QNX 8.0.

## Build with qcc (Run on your SDP 8.0 host)
Duration: 5:00

**Run on your SDP 8.0 host.** These commands need QNX SDP 8.0. They were not run for this codelab.

```sh
source ~/qnx800/qnxsdp-env.sh
make -C examples/ported80                  # qcc -Vgcc_ntox86_64
make -C examples/ported80 ARCH=aarch64le   # e.g. Raspberry Pi 4/5
```

What to look for: four binaries and no errors. If `qcc` reports an error, explain it in QNX terms:

```sh
make -C examples/ported80 2>&1 | tee build.log
qnx-doctor buildlog build.log
```

As a check, build the **unported** tree with the 8.0 compiler too:
`make -C examples/legacy71 -k CC="qcc -Vgcc_ntox86_64"`. You should see errors for
the removed APIs. Some of the changes above, such as event registration and `rcvid_t`, cause no compile error
at all. Those are the ones the linter is for.

## Run on a QNX 8.0 QEMU target (Run on your SDP 8.0 host)
Duration: 8:00

**Run on your SDP 8.0 host.** This step was not run for this codelab.

```sh
mkdir -p ~/qnxvm && cd ~/qnxvm && mkqnximage --type=qemu --arch=x86_64 --run
# check the options for your SDP version with: mkqnximage --help
scp examples/ported80/sensor_server examples/ported80/sensor_client root@<vm-ip>:/tmp/
ssh root@<vm-ip> '/tmp/sensor_server & sleep 1; /tmp/sensor_client & sleep 1; pidin -p sensor_server -p sensor_client'
```

What to look for: the server waits in `RECEIVE`. The client prints no `MsgRegisterEvent` or
`MsgSend` error, and it waits in `RECEIVE` on its own channel for the notification pulse.
If the client were stuck in `REPLY`, the server would never have replied.

Don't run `irq_driver` on the default QEMU image: the console driver (`devc-ser8250`) already
owns COM1, IRQ 4. To try the IST pattern on QEMU, use `qnx-doctor new ist demo` and run it with `--simulate`.

## Diagnose a running system
Duration: 5:00

Bugs in message-passing systems usually show up at run time as threads that stay blocked.
`qnx-doctor pidin` builds a wait-for graph from `pidin` output. It can read a saved dump, or a live
target over ssh with `--ssh root@<vm-ip>`. Here is the output for the `pidin` dump in
`tests/fixtures/pidin_deadlock.txt`:

```sh
qnx-doctor pidin tests/fixtures/pidin_deadlock.txt
```

```
pidin: 12 processes, 24 threads, 7 send/reply dependencies. States: CONDVAR=2, DEAD=2, INTR=1, MUTEX=2, READY=1, RECEIVE=7, REPLY=6, RUNNING=1, SEND=2

[ERROR] ipc-deadlock: Message-passing deadlock: hmi_app(45060) -> nav_server(45061) -> hmi_app(45060). Every thread of these processes is SEND/REPLY/otherwise blocked, so none can MsgReceive() the other's message.
  fix: Enforce a send hierarchy (never have two threads send to each other); use pulses/MsgDeliverEvent for upward notifications, or give the server a dedicated receive thread / thread pool.

[ERROR] stalled-server: can_logger(45063) has 2 blocked client thread(s) (2 SEND-blocked = not even received) but no thread in RECEIVE. Its threads are: MUTEX, REPLY on devc-ser8250(28676).
```

The output also includes a Mermaid graph (`-f mermaid`) that you can paste into a pull request.
To reproduce a real deadlock on your QEMU target, **run on your SDP 8.0 host**:
`make -C examples/deadlock_demo`, then copy `deadlock` to the VM and run `./deadlock nav & ./deadlock hmi &`
there. Then run `qnx-doctor pidin --ssh root@<vm-ip>` on your host.

## Keep it fixed in CI
Duration: 3:00

To stop 7.x patterns from coming back, run the linter on every pull request and upload SARIF:

```sh
qnx-doctor lint . -f sarif -o qnx-doctor.sarif --fail-on never
```

`examples/github-code-scanning.yml` is a ready-made GitHub Actions job. It shows each finding as a
code-scanning alert on the changed line, with a link to the 8.0 documentation. If you use an AI coding
assistant, `claude mcp add qnx-doctor -- python -m qnx_doctor mcp` gives it the same rules.

## Summary
Duration: 1:00

You ported a QNX 7.1 server, client and driver to QNX OS 8.0:

* ISR → Interrupt Service Thread with `InterruptAttachThread()` and `_NTO_INTR_WAIT_FLAGS_UNMASK`
* `int` → `rcvid_t`, with pulses, errors and system messages handled in the receive loop
* `MsgRegisterEvent()` before handing a `sigevent` to a server
* `PTHREAD_PROCESS_SHARED` for mutexes in shared memory
* 64-bit `qcc` variants, C++17, no `libmq`

Further reading: the
[QNX SDP 8.0 Migration Guide](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/kernel.html),
[InterruptAttachThread()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/interruptattachthread.html)
and [MsgRegisterEvent()](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgregisterevent.html).
