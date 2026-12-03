"""A compact, hand-curated index of QNX SDP 8.0 APIs that QNX developers look up most.

Summaries are our own one-liners; the authoritative text is the linked QNX 8.0 page
(`fetch_doc()` retrieves it live when network access is available).
"""

from __future__ import annotations

import html
import re
import urllib.request

from .rules import DISCONTINUED, MIG_CAPPS, MIG_KERNEL, lib_url

# name: (header, library, summary, status, replacement)
_API = {
    # message passing
    "ChannelCreate": ("sys/neutrino.h", "libc", "Create a channel that threads MsgReceive() on.", "ok", None),
    "ChannelDestroy": ("sys/neutrino.h", "libc", "Destroy a channel.", "ok", None),
    "ConnectAttach": ("sys/neutrino.h", "libc", "Connect to a channel (pass _NTO_SIDE_CHANNEL as index).", "ok", None),
    "ConnectDetach": ("sys/neutrino.h", "libc", "Close a connection (also used on scoid after a disconnect pulse).", "ok", None),
    "MsgSend": ("sys/neutrino.h", "libc", "Send a message and block until the server replies (SEND then REPLY blocked).", "ok", None),
    "MsgSendv": ("sys/neutrino.h", "libc", "MsgSend() with IOV scatter/gather buffers.", "ok", None),
    "MsgSendPulse": ("sys/neutrino.h", "libc", "Send a non-blocking 8-bit-code + value pulse.", "ok", None),
    "MsgReceive": ("sys/neutrino.h", "libc", "Wait for a message or pulse; returns rcvid_t (0 = pulse, -1 = error).", "ok", None),
    "MsgReceivev": ("sys/neutrino.h", "libc", "MsgReceive() into an IOV.", "ok", None),
    "MsgReceivePulse": ("sys/neutrino.h", "libc", "Wait for pulses only.", "ok", None),
    "MsgReply": ("sys/neutrino.h", "libc", "Reply to a received message, unblocking the client with a status.", "ok", None),
    "MsgReplyv": ("sys/neutrino.h", "libc", "MsgReply() from an IOV.", "ok", None),
    "MsgError": ("sys/neutrino.h", "libc", "Unblock the client with an errno (its MsgSend returns -1).", "ok", None),
    "MsgRead": ("sys/neutrino.h", "libc", "Read more of a client's message (beyond what MsgReceive got).", "ok", None),
    "MsgWrite": ("sys/neutrino.h", "libc", "Write into the client's reply buffer before replying.", "ok", None),
    "MsgInfo": ("sys/neutrino.h", "libc", "Get information (pid, tid, scoid...) about a received message.", "ok", None),
    "MsgDeliverEvent": ("sys/neutrino.h", "libc", "Deliver a client-supplied (registered) sigevent to it.", "ok", None),
    "MsgRegisterEvent": ("sys/neutrino.h", "libc", "Register a sigevent so a given server may deliver it (required in 8.0).", "ok", None),
    "MsgUnregisterEvent": ("sys/neutrino.h", "libc", "Unregister a secure event.", "ok", None),
    "name_attach": ("sys/dispatch.h", "libc", "Create a channel and register a name under /dev/name/local.", "ok", None),
    "name_detach": ("sys/dispatch.h", "libc", "Remove a name registered with name_attach().", "ok", None),
    "name_open": ("sys/dispatch.h", "libc", "Open a connection to a server by name.", "ok", None),
    "name_close": ("sys/dispatch.h", "libc", "Close a name_open() connection.", "ok", None),
    "pulse_attach": ("sys/dispatch.h", "libc", "Attach a handler for a pulse code to a dispatch handle.", "ok", None),
    # resource managers
    "dispatch_create": ("sys/dispatch.h", "libc", "Allocate a dispatch handle (resource manager / message loop).", "ok", None),
    "resmgr_attach": ("sys/dispatch.h", "libc", "Attach a path name (e.g. /dev/foo) to a resource manager.", "ok", None),
    "iofunc_func_init": ("sys/iofunc.h", "libc", "Fill connect/io function tables with POSIX defaults.", "ok", None),
    "iofunc_attr_init": ("sys/iofunc.h", "libc", "Initialize the attribute structure of a device/file.", "ok", None),
    "iofunc_read_verify": ("sys/iofunc.h", "libc", "Validate a read request (permissions, xtype).", "ok", None),
    "iofunc_write_verify": ("sys/iofunc.h", "libc", "Validate a write request.", "ok", None),
    "resmgr_msgreply": ("sys/resmgr.h", "libc", "Reply from inside a resource-manager handler (then return _RESMGR_NOREPLY).", "ok", None),
    "thread_pool_create": ("sys/dispatch.h", "libc", "Create a pool of receive threads for a dispatch handle.", "ok", None),
    # interrupts / hardware
    "InterruptAttachThread": ("sys/neutrino.h", "libc", "Turn the calling thread into an Interrupt Service Thread (8.0 way).", "ok", None),
    "InterruptAttachEvent": ("sys/neutrino.h", "libc", "Deliver a sigevent on interrupt (kept for 7.x source compatibility; adds latency).", "ok", None),
    "InterruptWait": ("sys/neutrino.h", "libc", "Block an IST until its interrupt fires (_NTO_INTR_WAIT_FLAGS_UNMASK).", "ok", None),
    "InterruptUnmask": ("sys/neutrino.h", "libc", "Unmask an interrupt after servicing.", "ok", None),
    "InterruptMask": ("sys/neutrino.h", "libc", "Mask an interrupt source.", "ok", None),
    "InterruptDetach": ("sys/neutrino.h", "libc", "Detach from an interrupt.", "ok", None),
    "InterruptLock": ("sys/neutrino.h", "libc", "Disable interrupts and take a spinlock (SMP-safe).", "ok", None),
    "InterruptDisable": ("sys/neutrino.h", "libc", "Disable interrupts on the current CPU only.", "ok", None),
    "ThreadCtl": ("sys/neutrino.h", "libc", "Thread control; _NTO_TCTL_IO_LEVEL requests I/O privilege.", "ok", None),
    "mmap_device_memory": ("sys/mman.h", "libc", "Map physical device memory (use PROT_NOCACHE for registers).", "ok", None),
    "mmap_device_io": ("hw/inout.h", "libc", "Gain access to device I/O ports.", "ok", None),
    "in8": ("hw/inout.h", "libc", "Read an 8-bit port (needs I/O privilege).", "ok", None),
    "out8": ("hw/inout.h", "libc", "Write an 8-bit port (needs I/O privilege).", "ok", None),
    "procmgr_ability": ("sys/procmgr.h", "libc", "Manage process abilities (PROCMGR_AID_*).", "ok", None),
    # time
    "clock_gettime_ns": ("time.h", "libc", "Read a clock as a 64-bit nanosecond count (replaces qtime->nsec).", "ok", None),
    "timer_create": ("time.h", "libc", "Create a POSIX timer that delivers a sigevent (pulse).", "ok", None),
    "TimerTimeout": ("sys/neutrino.h", "libc", "Arm a kernel timeout for the next blocking call (e.g. MsgSend).", "ok", None),
    "delay": ("unistd.h", "libc", "Sleep for milliseconds (replaces nap/napms).", "ok", None),
    "ClockPeriod": ("sys/neutrino.h", "libc", "Get the clock period; setting it at run time is unsupported in 8.0.", "changed",
                    "procnto -C option"),
    # logging
    "slog2_register": ("sys/slog2.h", "libslog2", "Register a slogger2 buffer set.", "ok", None),
    "slog2f": ("sys/slog2.h", "libslog2", "Log a formatted message to slogger2.", "ok", None),
    # removed / deprecated in 8.0
    "InterruptAttach": ("sys/neutrino.h", "-", "Attach a kernel ISR (removed: ISRs are not supported in 8.0).",
                        "removed", "InterruptAttachThread() / InterruptAttachEvent()"),
    "InterruptAttachArray": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", "InterruptAttachThread()"),
    "InterruptHookIdle2": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", None),
    "InterruptHookTrace": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", None),
    "MsgKeyData": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", None),
    "MsgReceivePulsev": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", "MsgReceivePulse()"),
    "MsgPause": ("sys/neutrino.h", "libc", "Deprecated in 8.0.", "deprecated", None),
    "SyncMutexEvent": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", "robust mutexes"),
    "SyncMutexRevive": ("sys/neutrino.h", "-", "Removed in 8.0.", "removed", "robust mutexes"),
    "ThreadCreate": ("sys/neutrino.h", "libc", "Kernel thread create; deprecated, needs pre-allocated stack.", "deprecated", "pthread_create()"),
    "nap": ("unix.h", "-", "Removed in 8.0.", "removed", "delay()"),
    "napms": ("unix.h", "-", "Removed in 8.0.", "removed", "delay()"),
    "itoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "ltoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "utoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "ultoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "lltoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "ulltoa": ("stdlib.h", "-", "Removed in 8.0.", "removed", "snprintf()"),
    "_smalloc": ("malloc.h", "-", "Removed in 8.0.", "removed", "malloc()"),
    "_sfree": ("malloc.h", "-", "Removed in 8.0.", "removed", "free()"),
    "sigblock": ("signal.h", "-", "Removed in 8.0.", "removed", "sigprocmask()"),
    "sigsetmask": ("signal.h", "-", "Removed in 8.0.", "removed", "sigprocmask()"),
    "sigunblock": ("signal.h", "-", "Removed in 8.0.", "removed", "sigprocmask()"),
    "pthread_sleepon_lock": ("pthread.h", "-", "Removed in 8.0.", "removed", "pthread_mutex_lock()"),
    "pthread_sleepon_wait": ("pthread.h", "-", "Removed in 8.0.", "removed", "pthread_cond_wait()"),
    "pthread_sleepon_signal": ("pthread.h", "-", "Removed in 8.0.", "removed", "pthread_cond_signal()"),
    "pthread_rwlockattr_setclock": ("pthread.h", "-", "Removed in 8.0.", "removed",
                                    "pthread_rwlock_clockrdlock()/clockwrlock()"),
    "posix_spawnattr_setrunmask": ("spawn.h", "libc", "Deprecated in 8.0.", "deprecated",
                                   "pthread_spawnattr_setrunmask_np()"),
    "inotify_init": ("sys/inotify.h", "libfsnotify", "Moved out of libc in 8.0: link -lfsnotify.", "changed", "-lfsnotify"),
    "inotify_add_watch": ("sys/inotify.h", "libfsnotify", "Moved out of libc in 8.0: link -lfsnotify.", "changed", "-lfsnotify"),
}

# libraries for common link errors (symbol prefix -> library)
LINK_HINTS = [
    (r"^(socket|connect|bind|listen|accept|getaddrinfo|inet_\w+|gethostbyname|setsockopt|recvfrom|sendto)$",
     "socket", "BSD sockets live in libsocket on QNX: add -lsocket (LIBS += socket)."),
    (r"^(sin|cos|tan|sqrt|pow|exp|log|floor|ceil|fabs|atan2|round|fmod)f?$", "m",
     "Math functions are in libm: add -lm."),
    (r"^slog2", "slog2", "slogger2 API: add -lslog2."),
    (r"^inotify_", "fsnotify", "QNX 8.0 moved inotify_*() to libfsnotify: add -lfsnotify."),
    (r"^screen_", "screen", "Screen graphics API: add -lscreen."),
    (r"^(pci_|pci_device)", "pci", "PCI server API: add -lpci."),
    (r"^(dlopen|dlsym|dlclose)$", "c", "dlopen() is in libc on QNX; no -ldl needed (remove it if the linker "
                                       "complains about -ldl)."),
    (r"^(mq_\w+)$", "c", "Message queues are in libc / the kernel on 8.0; do not link -lmq."),
]


def _entry(name: str) -> dict:
    header, lib, summary, status, repl = _API[name]
    docs = lib_url(name)
    if status == "removed":
        docs = MIG_KERNEL if not name.endswith("toa") and not name.startswith("_s") else MIG_CAPPS
        if name.startswith(("nap", "pthread_sleepon", "sig", "Sync")):
            docs = DISCONTINUED
    return {"name": name, "header": f"<{header}>", "library": lib, "summary": summary, "status": status,
            "replacement": repl, "docs": docs}


def lookup(query: str, limit: int = 5) -> list[dict]:
    q = query.strip().rstrip("()").lower()
    if not q:
        return []
    names = list(_API)
    exact = [n for n in names if n.lower() == q]
    prefix = [n for n in names if n.lower().startswith(q) and n not in exact]
    sub = [n for n in names if q in n.lower() and n not in exact + prefix]
    words = [n for n in names if n not in exact + prefix + sub and
             all(w in (n + " " + _API[n][2]).lower() for w in q.split())]
    return [_entry(n) for n in (exact + prefix + sub + words)[:limit]]


def status_of(name: str) -> dict | None:
    return _entry(name) if name in _API else None


def fetch_doc(name: str, timeout: float = 10.0) -> dict:
    """Fetch the live QNX 8.0 reference page and return its plain text (network required)."""
    url = lib_url(name)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (qnx-doctor)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001 - report to caller
        return {"url": url, "error": str(e), "text": ""}
    body = re.search(r"(?s)<body.*</body>", raw)
    t = body.group(0) if body else raw
    t = re.sub(r"(?s)<script.*?</script>|<style.*?</style>|<nav.*?</nav>|<header.*?</header>", "", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t).strip()
    start = t.find("Synopsis")
    return {"url": url, "text": t[max(0, start - 200):][:8000] if start >= 0 else t[:8000]}
