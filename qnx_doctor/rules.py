"""QNX Doctor rule catalogue.

Every rule is grounded in public QNX SDP 8.0 documentation (Migration Guide, Discontinuation
and Deprecation Notice, C Library Reference). Rule IDs:

  QD1xx  QNX 7.x -> 8.0 migration (removed / deprecated / changed APIs and build settings)
  QD2xx  Message passing (MsgReceive/MsgReply, pulses, name_attach, connections)
  QD3xx  Interrupt service threads and hardware access
  QD4xx  Resource managers (iofunc / resmgr)
  QD5xx  Real-time scheduling pitfalls
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .source import Source

DOCS = "https://www.qnx.com/developers/docs/8.0"
LIB = f"{DOCS}/com.qnx.doc.neutrino.lib_ref/topic"
MIG_KERNEL = f"{DOCS}/com.qnx.doc.qnxsdp.migration/topic/kernel.html"
MIG_CAPPS = f"{DOCS}/com.qnx.doc.qnxsdp.migration/topic/c_apps.html"
MIG_TOOLCHAIN = f"{DOCS}/com.qnx.doc.qnxsdp.migration/topic/toolchain.html"
DISCONTINUED = "https://www.qnx.com/developers/docs/relnotes8.0/com.qnx.doc.discontinuation_notice/topic/kernel.html"


def lib_url(func: str) -> str:
    f = func.strip("_").lower()
    return f"{LIB}/{f[0]}/{f}.html"


@dataclass
class Hit:
    offset: int
    message: str | None = None  # overrides the rule's default message
    length: int = 0


@dataclass
class Rule:
    id: str
    name: str
    severity: str  # error | warning | note
    category: str  # migration | ipc | interrupts | resmgr | realtime
    message: str
    fix: str
    docs: list[str]
    check: Callable[[Source], Iterable[Hit]]
    applies_to: str = "c"  # c | build
    autofix: list[tuple[str, str]] = field(default_factory=list)  # (regex, replacement)
    effort: str = "S"  # migration effort estimate per finding: S (<15 min) / M (<2h) / L (design change)


RULES: list[Rule] = []


def rule(**kw):
    def deco(fn):
        RULES.append(Rule(check=fn, **kw))
        return fn
    return deco


def calls(src: Source, names: str) -> Iterable[re.Match]:
    """Find calls to any of the '|'-separated function names (word boundary + '(')."""
    return src.find(rf"\b(?:{names})\s*\(")


def simple(src: Source, pattern: str, msg: Callable[[re.Match], str] | None = None) -> Iterable[Hit]:
    for m in src.find(pattern):
        yield Hit(m.start(), msg(m) if msg else None, m.end() - m.start())


# ---------------------------------------------------------------------------------------
# QD1xx  migration 7.x -> 8.0
# ---------------------------------------------------------------------------------------

@rule(id="QD101", name="removed-isr-api", severity="error", category="migration", effort="L",
      message="{0}() was removed in QNX OS 8.0: interrupt service routines (ISRs) are no longer supported.",
      fix="Attach an Interrupt Service Thread instead: call InterruptAttachThread() in a dedicated "
          "thread and loop on InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL). Move the ISR body into "
          "the loop (it now runs in thread context and may call normal functions). "
          "Run `qnx-doctor new ist` for a template.",
      docs=[MIG_KERNEL, lib_url("InterruptAttachThread"), DISCONTINUED])
def _qd101(src):
    return simple(src, r"\b(InterruptAttach|InterruptAttachArray|InterruptHookIdle2|InterruptHookTrace)\s*\(",
                  lambda m: f"{m.group(1)}() was removed in QNX OS 8.0: interrupt service routines (ISRs) "
                            f"are no longer supported.")


@rule(id="QD102", name="deprecated-sigev-intr", severity="warning", category="migration", effort="M",
      message="SIGEV_INTR is deprecated in QNX OS 8.0.",
      fix="Use InterruptAttachThread() + InterruptWait() (an IST) instead of InterruptAttachEvent() with a "
          "SIGEV_INTR event; InterruptAttachEvent() now spawns a hidden IST and adds latency.",
      docs=[DISCONTINUED, lib_url("InterruptAttachEvent")])
def _qd102(src):
    return simple(src, r"\bSIGEV_INTR(_INIT)?\b")


_SLEEPON = {
    "pthread_sleepon_lock": "pthread_mutex_lock", "pthread_sleepon_unlock": "pthread_mutex_unlock",
    "pthread_sleepon_wait": "pthread_cond_wait", "pthread_sleepon_timedwait": "pthread_cond_timedwait",
    "pthread_sleepon_signal": "pthread_cond_signal", "pthread_sleepon_broadcast": "pthread_cond_broadcast",
    "_sleepon_lock": "pthread_mutex_lock", "_sleepon_unlock": "pthread_mutex_unlock",
    "_sleepon_wait": "pthread_cond_wait", "_sleepon_signal": "pthread_cond_signal",
    "_sleepon_broadcast": "pthread_cond_broadcast", "_sleepon_init": "pthread_cond_init + pthread_mutex_init",
    "_sleepon_destroy": "pthread_cond_destroy + pthread_mutex_destroy",
}


@rule(id="QD103", name="removed-sleepon", severity="error", category="migration", effort="M",
      message="sleepon functions were discontinued in QNX OS 8.0.",
      fix="Replace the sleepon with an explicit pthread mutex + condition variable pair.",
      docs=[DISCONTINUED])
def _qd103(src):
    return simple(src, r"\b(pthread_sleepon_\w+|_sleepon_\w+)\s*\(",
                  lambda m: f"{m.group(1)}() was discontinued in QNX OS 8.0; use "
                            f"{_SLEEPON.get(m.group(1), 'a pthread mutex/condvar')}() instead.")


@rule(id="QD104", name="removed-nap", severity="error", category="migration",
      message="nap()/napms() were discontinued in QNX OS 8.0; use delay().",
      fix="Replace with delay(ms) (milliseconds) or nanosleep()/clock_nanosleep().",
      docs=[DISCONTINUED, lib_url("delay")], autofix=[(r"\bnapms\s*\(", "delay(")])
def _qd104(src):
    return simple(src, r"\b(nap|napms)\s*\(")


@rule(id="QD105", name="removed-itoa", severity="error", category="migration",
      message="{0}() was removed from <stdlib.h> in QNX OS 8.0.",
      fix="Use snprintf(buf, sizeof buf, \"%d\", value) (or %ld / %lu / %x for other radixes).",
      docs=[MIG_CAPPS, lib_url("snprintf")])
def _qd105(src):
    return simple(src, r"\b(itoa|ltoa|lltoa|ultoa|ulltoa|utoa)\s*\(",
                  lambda m: f"{m.group(1)}() was removed from <stdlib.h> in QNX OS 8.0; use snprintf().")


@rule(id="QD106", name="removed-smalloc", severity="error", category="migration",
      message="_smalloc()/_scalloc()/_srealloc()/_sfree() were removed from libc in QNX OS 8.0.",
      fix="Use malloc()/calloc()/realloc()/free() and track the size yourself.",
      docs=[MIG_CAPPS])
def _qd106(src):
    return simple(src, r"\b(_smalloc|_scalloc|_srealloc|_sfree)\s*\(")


@rule(id="QD107", name="threadcreate", severity="warning", category="migration", effort="M",
      message="Direct ThreadCreate() is deprecated in QNX OS 8.0 and now requires a pre-allocated stack.",
      fix="Use pthread_create() (unaffected by the change).",
      docs=[MIG_KERNEL, DISCONTINUED])
def _qd107(src):
    return simple(src, r"\bThreadCreate(_r)?\s*\(")


@rule(id="QD108", name="removed-mutex-events", severity="error", category="migration", effort="M",
      message="SyncMutexEvent()/SyncMutexRevive() were discontinued in QNX OS 8.0.",
      fix="Use POSIX robust mutexes: pthread_mutexattr_setrobust(PTHREAD_MUTEX_ROBUST) and handle "
          "EOWNERDEAD with pthread_mutex_consistent().",
      docs=[DISCONTINUED, lib_url("pthread_mutexattr_setrobust")])
def _qd108(src):
    return simple(src, r"\b(SyncMutexEvent|SyncMutexRevive)(_r)?\s*\(")


@rule(id="QD109", name="removed-msg-apis", severity="error", category="migration", effort="M",
      message="{0}() was discontinued in QNX OS 8.0.",
      fix="MsgKeyData(): remove (no replacement). MsgReceivePulsev(): use MsgReceivePulse() with a "
          "single buffer.",
      docs=[DISCONTINUED, MIG_KERNEL])
def _qd109(src):
    return simple(src, r"\b(MsgKeyData|MsgReceivePulsev)(_r)?\s*\(",
                  lambda m: f"{m.group(1)}() was discontinued in QNX OS 8.0.")


@rule(id="QD110", name="deprecated-msgpause", severity="warning", category="migration",
      message="MsgPause() is deprecated in QNX OS 8.0.",
      fix="Restructure so the message is handled (or queued) without pausing it in the kernel.",
      docs=[DISCONTINUED])
def _qd110(src):
    return simple(src, r"\bMsgPause(_r)?\s*\(")


_ABIL = {"INTERRUPTEVENT": "use PROCMGR_AID_INTERRUPT (sufficient in 8.0)",
         "CLOCKPERIOD": "the clock period is set with the procnto -C option",
         "XTHREAD_THREADCTL": "ThreadCtlExt() no longer needs it; drop it",
         "KEYDATA": "MsgKeyData() was removed; drop it",
         "V86": "x86 32-bit is not supported; drop it"}


@rule(id="QD111", name="removed-ability", severity="error", category="migration",
      message="PROCMGR_AID_{0} was discontinued in QNX OS 8.0.",
      fix="See message.", docs=[MIG_KERNEL, lib_url("procmgr_ability")],
      autofix=[(r"\bPROCMGR_AID_INTERRUPTEVENT\b", "PROCMGR_AID_INTERRUPT")])
def _qd111(src):
    return simple(src, r"\bPROCMGR_AID_(INTERRUPTEVENT|CLOCKPERIOD|XTHREAD_THREADCTL|KEYDATA|V86)\b",
                  lambda m: f"PROCMGR_AID_{m.group(1)} was discontinued in QNX OS 8.0: {_ABIL[m.group(1)]}.")


@rule(id="QD112", name="deprecated-spawn-runmask", severity="warning", category="migration",
      message="posix_spawnattr_{0}runmask() is deprecated in QNX OS 8.0.",
      fix="Use pthread_spawnattr_getrunmask_np() / pthread_spawnattr_setrunmask_np().",
      docs=[DISCONTINUED, lib_url("pthread_spawnattr_setrunmask_np")],
      autofix=[(r"\bposix_spawnattr_(get|set)runmask\s*\(", r"pthread_spawnattr_\1runmask_np(")])
def _qd112(src):
    return simple(src, r"\bposix_spawnattr_(get|set)runmask\s*\(",
                  lambda m: f"posix_spawnattr_{m.group(1)}runmask() is deprecated in QNX OS 8.0.")


@rule(id="QD113", name="deprecated-resmgr-errno", severity="warning", category="migration",
      message="_RESMGR_ERRNO() is deprecated in QNX OS 8.0; return the errno value directly.",
      fix="return EINVAL;  instead of  return _RESMGR_ERRNO(EINVAL);",
      docs=[DISCONTINUED], autofix=[(r"\b_RESMGR_ERRNO\s*\(\s*([^()]*?)\s*\)", r"\1")])
def _qd113(src):
    return simple(src, r"\b_RESMGR_ERRNO\s*\(")


@rule(id="QD114", name="removed-bsd-signals", severity="error", category="migration",
      message="{0}() (BSD, 32-bit signal masks) was discontinued in QNX OS 8.0.",
      fix="Use sigprocmask()/pthread_sigmask() with a sigset_t.",
      docs=[DISCONTINUED])
def _qd114(src):
    return simple(src, r"\b(sigblock|sigpause|sigsetmask|sigunblock)\s*\(",
                  lambda m: f"{m.group(1)}() (BSD, 32-bit signal masks) was discontinued in QNX OS 8.0; "
                            f"use sigprocmask().")


@rule(id="QD115", name="dev-mem", severity="error", category="migration", effort="M",
      message="/dev/mem was discontinued in QNX OS 8.0.",
      fix="Map device registers with mmap_device_memory(NULL, len, PROT_READ|PROT_WRITE|PROT_NOCACHE, 0, "
          "phys_addr) (needs the PROCMGR_AID_MEM_PHYS ability).",
      docs=[DISCONTINUED, lib_url("mmap_device_memory")])
def _qd115(src):
    for off, s in src.strings:
        if s.strip() == "/dev/mem":
            yield Hit(off, None, len(s) + 2)


@rule(id="QD116", name="clockperiod-runtime", severity="warning", category="migration", effort="M",
      message="Changing the clock period at run time with ClockPeriod() is not supported in QNX OS 8.0 "
              "(the kernel is tickless).",
      fix="Remove the call; if you need a different timer resolution, set it with the procnto -C option "
          "in the buildfile. Use high-resolution timers (timer_create/timer_settime) for periodic work.",
      docs=[MIG_KERNEL, lib_url("ClockPeriod")])
def _qd116(src):
    for m in calls(src, "ClockPeriod|ClockPeriod_r"):
        args, _ = src.call_args(m.end() - 1)
        if len(args) >= 2 and args[1] not in ("NULL", "0", "nullptr"):
            yield Hit(m.start(), None, m.end() - m.start())


@rule(id="QD117", name="unregistered-events-flag", severity="error", category="migration", effort="M",
      message="_NTO_COF_UNREGEVENTS was removed: QNX OS 8.0 does not deliver unregistered events "
              "between processes.",
      fix="Remove the flag; have each client register its sigevent with MsgRegisterEvent(&ev, server_coid) "
          "before handing it to the server.",
      docs=[MIG_KERNEL, lib_url("MsgRegisterEvent")])
def _qd117(src):
    return simple(src, r"\b_NTO_COF_UNREGEVENTS\b")


@rule(id="QD118", name="rcvid-int", severity="error", category="migration",
      message="Receive ID stored in an int: rcvid_t is a 64-bit signed type in QNX OS 8.0, so the value "
              "is truncated and MsgReply()/MsgError() hit the wrong client (or fail).",
      fix="Declare it as rcvid_t. For code shared with 7.x add:  #ifndef __RCVID_T_SIZE / typedef int "
          "rcvid_t; / #endif",
      docs=[MIG_KERNEL, lib_url("MsgReceive")],
      autofix=[(r"\b(?:unsigned\s+)?int(\s+\**\s*)(\w*rcvid\w*)\b", r"rcvid_t\1\2")])
def _qd118(src):
    seen = set()
    for m in src.find(r"\b(?:unsigned\s+)?int\s+\**\s*(\w*rcvid\w*)\b"):
        seen.add(m.start())
        yield Hit(m.start(), None, m.end() - m.start())
    # int x = MsgReceive(...)
    for m in src.find(r"\bint\s+(\w+)\s*=\s*(MsgReceive|MsgReceivev)\s*\("):
        if m.start() not in seen:
            yield Hit(m.start(), f"'{m.group(1)}' holds a receive ID in an int; rcvid_t is 64-bit in QNX OS 8.0.")


@rule(id="QD119", name="qtime-nsec", severity="error", category="migration",
      message="The qtime nsec field is obsolete in QNX OS 8.0.",
      fix="Use clock_gettime_ns(), clock_gettime_mon_ns() or clock_gettime_rt_ns().",
      docs=[MIG_KERNEL, lib_url("clock_gettime_ns")])
def _qd119(src):
    return simple(src, r"\bqtime\b\s*(->|\.)\s*nsec\b|SYSPAGE_ENTRY\s*\(\s*qtime\s*\)\s*->\s*nsec\b")


@rule(id="QD120", name="rwlock-clock-attr", severity="error", category="migration",
      message="pthread_rwlockattr_{0}clock() was replaced in QNX OS 8.0.",
      fix="Pass the clock per call with pthread_rwlock_clockrdlock() / pthread_rwlock_clockwrlock().",
      docs=[MIG_KERNEL])
def _qd120(src):
    return simple(src, r"\bpthread_rwlockattr_(get|set)clock\s*\(",
                  lambda m: f"pthread_rwlockattr_{m.group(1)}clock() was replaced in QNX OS 8.0 by "
                            f"pthread_rwlock_clockrdlock()/clockwrlock().")


@rule(id="QD121", name="legacy-io-privilege", severity="warning", category="migration",
      message="ThreadCtl({0}) is a legacy privilege command; QNX OS 8.0 prefers _NTO_TCTL_IO_LEVEL.",
      fix="ThreadCtl(_NTO_TCTL_IO_LEVEL, (void *)_NTO_IO_LEVEL_1) requests only I/O-port/interrupt "
          "privileges and is not inherited by child threads (the legacy form silently is). "
          "_NTO_TCTL_IO_PRIV maps to _NTO_IO_LEVEL_2 (kernel-level privileges) - avoid it.",
      docs=[lib_url("ThreadCtl")],
      autofix=[(r"\bThreadCtl(_r)?\s*\(\s*_NTO_TCTL_IO\s*,\s*(0|NULL|nullptr)\s*\)",
                r"ThreadCtl\1(_NTO_TCTL_IO_LEVEL, (void *)(_NTO_IO_LEVEL_1 | _NTO_TCTL_IO_LEVEL_INHERIT))")])
def _qd121(src):
    return simple(src, r"\bThreadCtl(?:Ext)?(?:_r)?\s*\([^;]*?\b(_NTO_TCTL_IO_PRIV|_NTO_TCTL_IO)\b(?!_)",
                  lambda m: f"ThreadCtl({m.group(1)}) is a legacy privilege command; QNX OS 8.0 prefers "
                            f"_NTO_TCTL_IO_LEVEL.")


@rule(id="QD122", name="sync-not-process-shared", severity="warning", category="migration", effort="M",
      message="This file maps shared memory, but synchronization objects are initialized without "
              "PTHREAD_PROCESS_SHARED. In QNX OS 8.0 mutexes/condvars/semaphores/barriers/rwlocks are no "
              "longer shared between processes by default.",
      fix="Initialize objects that live in shared memory with an attribute set to PTHREAD_PROCESS_SHARED "
          "(pthread_mutexattr_setpshared / pthread_condattr_setpshared) or sem_init(sem, 1, value).",
      docs=[MIG_KERNEL, lib_url("pthread_mutexattr_setpshared")])
def _qd122(src):
    if not src.has(r"\bshm_open\s*\(|\bMAP_SHARED\b|\bshm_create_handle\s*\("):
        return
    if src.has(r"\bPTHREAD_PROCESS_SHARED\b"):
        return
    for m in calls(src, "pthread_mutex_init|pthread_cond_init|pthread_barrier_init|pthread_rwlock_init"):
        args, _ = src.call_args(m.end() - 1)
        if len(args) >= 2 and args[1] in ("NULL", "0", "nullptr"):
            yield Hit(m.start())
    for m in calls(src, "sem_init"):
        args, _ = src.call_args(m.end() - 1)
        if len(args) >= 2 and args[1] == "0":
            yield Hit(m.start(), "sem_init(..., pshared=0, ...) in a file that maps shared memory: the "
                                 "semaphore is process-private in QNX OS 8.0.")


@rule(id="QD123", name="inotify-moved", severity="note", category="migration",
      message="inotify_*() moved from libc to libfsnotify in QNX OS 8.0.",
      fix="Link with -lfsnotify (LIBS += fsnotify in a QNX recursive makefile).",
      docs=[MIG_CAPPS])
def _qd123(src):
    first = next(calls(src, r"inotify_\w+"), None)
    if first:
        yield Hit(first.start())


@rule(id="QD124", name="unsupported-cxx-std", severity="error", category="migration", applies_to="build",
      effort="M",
      message="C++11/C++14 are no longer supported by QNX SDP 8.0 (libc++ supports C++17 and C++20).",
      fix="Build with -std=c++17 (or c++20 / gnu++17) and fix code removed in C++17 "
          "(std::auto_ptr, std::random_shuffle, std::bind1st, dynamic exception specifications).",
      docs=[MIG_CAPPS], autofix=[(r"-std=(c|gnu)\+\+(11|14|0x|1y)\b", r"-std=\1++17")])
def _qd124(src):
    yield from simple(src, r"-std=(c|gnu)\+\+(11|14|0x|1y)\b")
    yield from simple(src, r"CMAKE_CXX_STANDARD\s+(11|14)\b")


@rule(id="QD125", name="libmq", severity="error", category="migration", applies_to="build",
      message="libmq is not supported in QNX OS 8.0: message queues are implemented by the kernel.",
      fix="Remove -lmq / LIBS+=mq; mq_open()/mq_send()/mq_receive() are in libc.",
      docs=[MIG_KERNEL], autofix=[(r"[ \t]*-lmq\b", "")])
def _qd125(src):
    yield from simple(src, r"-lmq\b")
    yield from simple(src, r"\bLIBS\s*\+?=.*\bmq\b")


@rule(id="QD126", name="32bit-target", severity="error", category="migration", applies_to="build",
      effort="M",
      message="QNX SDP 8.0 targets 64-bit architectures only (x86_64, aarch64le); '{0}' is a 32-bit variant.",
      fix="Use qcc -Vgcc_ntox86_64 or -Vgcc_ntoaarch64le (CPU variants x86_64 / aarch64le).",
      docs=[MIG_TOOLCHAIN, DISCONTINUED])
def _qd126(src):
    return simple(src, r"gcc_nto(?:x86|armv7le|armle_v7)(?!_64)(?:_cxx)?\b|\bnto(?:x86|armv7)-\w+",
                  lambda m: f"QNX SDP 8.0 targets 64-bit architectures only (x86_64, aarch64le); "
                            f"'{m.group(0)}' is a 32-bit variant.")


@rule(id="QD127", name="unregistered-event", severity="warning", category="migration", effort="M",
      message="A sigevent is initialized and messages are sent to a server, but MsgRegisterEvent() is "
              "never called. QNX OS 8.0 refuses to deliver unregistered events between processes, so "
              "server-side MsgDeliverEvent() fails.",
      fix="After SIGEV_*_INIT(&ev, ...) call MsgRegisterEvent(&ev, server_coid) and send the registered "
          "event to the server; call MsgUnregisterEvent(&ev) when done.",
      docs=[MIG_KERNEL, lib_url("MsgRegisterEvent")])
def _qd127(src):
    if src.has(r"\bMsgRegisterEvent(_r)?\s*\(") or not src.has(r"\bMsgSendv?(nc)?(_r)?\s*\("):
        return
    for m in src.find(r"\bSIGEV_(PULSE|SIGNAL|SIGNAL_CODE|SIGNAL_THREAD|SEM|THREAD)_INIT\s*\("):
        yield Hit(m.start())


@rule(id="QD128", name="procnto-removed-options", severity="error", category="migration", applies_to="build",
      message="procnto option {0} is no longer supported in QNX OS 8.0.",
      fix="-U (unregistered events) is gone; register events instead. -n (lazy stacks) is ignored. "
          "Superlocking is the default; drop -m superlock options.",
      docs=[MIG_KERNEL])
def _qd128(src):
    for m in src.find(r"procnto[\w-]*[^\n]*"):
        for o in re.finditer(r"\s(-U|-n)\b", m.group(0)):
            yield Hit(m.start() + o.start() + 1, f"procnto option {o.group(1)} is no longer supported in "
                                                 f"QNX OS 8.0.")


# ---------------------------------------------------------------------------------------
# QD2xx  message passing
# ---------------------------------------------------------------------------------------

_RECV = r"MsgReceive|MsgReceivev|MsgReceive_r|MsgReceivev_r"
_REPLY = (r"\b(MsgReply|MsgReplyv|MsgError|MsgReply_r|MsgReplyv_r|MsgError_r|MsgSkip|MsgSkip2|"
          r"resmgr_msgreply|resmgr_msgreplyv|resmgr_error|MsgDeliverEvent)\s*\(")


@rule(id="QD201", name="receive-without-reply", severity="error", category="ipc", effort="M",
      message="MsgReceive() without any MsgReply()/MsgError() in this file: every client that sends a "
              "message stays REPLY-blocked forever (shows as REPLY in pidin).",
      fix="Reply to every received message on every path: MsgReply(rcvid, status, buf, len) on success "
          "and MsgError(rcvid, errno) on failure (also for unknown message types).",
      docs=[lib_url("MsgReceive"), lib_url("MsgReply"), lib_url("MsgError")])
def _qd201(src):
    if src.has(_REPLY):
        return
    for m in calls(src, _RECV):
        yield Hit(m.start())


@rule(id="QD202", name="pulse-not-handled", severity="warning", category="ipc",
      message="The result of {0}() is never compared with 0: rcvid 0 means a pulse was received. "
              "Treating a pulse as a message misreads the buffer and MsgReply(0, ...) fails.",
      fix="if (rcvid == 0) { /* pulse: switch (msg.pulse.code) ... */ continue; }",
      docs=[lib_url("MsgReceive"), lib_url("MsgReceivePulse")])
def _qd202(src):
    for m in src.find(rf"\b(\w+)\s*=\s*({_RECV})\s*\("):
        var = m.group(1)
        fn = src.function_at(m.start())
        start, end = (fn.body_start, fn.body_end) if fn else (0, len(src.masked))
        if not src.has(rf"\b{var}\s*==\s*0\b|\b0\s*==\s*{var}\b|!\s*{var}\b|\bif\s*\(\s*{var}\s*\)|"
                       rf"\b{var}\s*>\s*0\b|case\s+0\s*:|switch\s*\(\s*{var}\s*\)", start, end):
            yield Hit(m.start(2), f"The result of {m.group(2)}() is never compared with 0: rcvid 0 "
                                  f"means a pulse was received; treating it as a message "
                                                 f"misreads the buffer and MsgReply(0, ...) fails.")


@rule(id="QD203", name="receive-error-unchecked", severity="warning", category="ipc",
      message="The result of {0}() is never checked for -1; on error the loop spins or replies to an "
              "invalid rcvid.",
      fix="if (rcvid == -1) { perror(\"MsgReceive\"); continue; /* or break */ }",
      docs=[lib_url("MsgReceive")])
def _qd203(src):
    for m in src.find(rf"\b(\w+)\s*=\s*({_RECV})\s*\("):
        var = m.group(1)
        fn = src.function_at(m.start())
        start, end = (fn.body_start, fn.body_end) if fn else (0, len(src.masked))
        if m.group(2).endswith("_r"):
            pattern = rf"\b{var}\s*<\s*0|\b{var}\s*<=\s*-?\d|0\s*>\s*{var}\b|\b{var}\s*==\s*-\s*\w"
        else:
            pattern = rf"\b{var}\s*==\s*-\s*1\b|-\s*1\s*==\s*{var}\b|\b{var}\s*<\s*0\b|\b{var}\s*<=\s*-?\d|\b{var}\s*>=\s*0\b"
        if not src.has(pattern, start, end):
            yield Hit(m.start(2), f"The result of {m.group(2)}() is never checked for errors; on failure "
                                  f"the loop replies to an invalid rcvid or spins.")


@rule(id="QD204", name="connect-without-side-channel", severity="warning", category="ipc",
      message="ConnectAttach() without _NTO_SIDE_CHANNEL: the connection ID is taken from the file "
              "descriptor space and can collide with fds opened by the C library (e.g. dup2, select).",
      fix="Pass _NTO_SIDE_CHANNEL as the index argument: ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0).",
      docs=[lib_url("ConnectAttach")])
def _qd204(src):
    for m in calls(src, "ConnectAttach|ConnectAttach_r"):
        args, _ = src.call_args(m.end() - 1)
        if len(args) >= 4 and "_NTO_SIDE_CHANNEL" not in args[3]:
            yield Hit(m.start())


@rule(id="QD205", name="system-messages-unhandled", severity="warning", category="ipc",
      message="This server receives on a name_attach() channel but never checks for system messages "
              "(type <= _IO_MAX, e.g. _IO_CONNECT sent by name_open()). They get interpreted as your own "
              "message types.",
      fix="if (msg.hdr.type == _IO_CONNECT) { MsgReply(rcvid, EOK, NULL, 0); continue; }  "
          "if (msg.hdr.type <= _IO_MAX) { MsgError(rcvid, ENOSYS); continue; }  "
          "and number your own types from _IO_MAX + 1.",
      docs=[lib_url("name_attach")])
def _qd205(src):
    if not src.has(r"\bname_attach\s*\(") or src.has(r"\b_IO_MAX\b|\b_IO_CONNECT\b"):
        return
    for m in calls(src, _RECV):
        yield Hit(m.start())


@rule(id="QD206", name="disconnect-pulse-unhandled", severity="warning", category="ipc",
      message="name_attach() creates the channel with _NTO_CHF_DISCONNECT, but _PULSE_CODE_DISCONNECT is "
              "never handled: server connection IDs (scoids) of dead clients leak.",
      fix="case _PULSE_CODE_DISCONNECT: ConnectDetach(msg.pulse.scoid); break;",
      docs=[lib_url("name_attach")])
def _qd206(src):
    if not src.has(rf"\bname_attach\s*\(") or not src.has(rf"\b({_RECV})\s*\(") or \
            src.has(r"\b_PULSE_CODE_DISCONNECT\b"):
        return
    m = next(calls(src, "name_attach"))
    yield Hit(m.start())


@rule(id="QD207", name="name-open-leak", severity="note", category="ipc",
      message="name_open() without name_close() in this file: the connection stays open until exit.",
      fix="Call name_close(coid) when the client is done with the server.",
      docs=[lib_url("name_open")])
def _qd207(src):
    if src.has(r"\bname_close\s*\("):
        return
    for m in calls(src, "name_open"):
        yield Hit(m.start())


@rule(id="QD208", name="reply-in-pulse-branch", severity="error", category="ipc",
      message="MsgReply()/MsgError() called with rcvid 0 (a pulse cannot be replied to).",
      fix="Pulses carry no sender to reply to; just handle them and continue.",
      docs=[lib_url("MsgReply")])
def _qd208(src):
    return simple(src, r"\b(MsgReply|MsgError|MsgReplyv)(_r)?\s*\(\s*0\s*,")


@rule(id="QD209", name="send-from-server-loop", severity="note", category="ipc",
      message="This receive loop also calls MsgSend(): a server that sends to another server while its "
              "own clients are REPLY-blocked can form a send/reply cycle (deadlock). QNX rule: never have two threads send to each "
              "other; arrange senders in a strict hierarchy.",
      fix="Document the send hierarchy; for upward notifications use pulses (MsgDeliverEvent) instead of "
          "MsgSend. `qnx-doctor pidin` detects such cycles on a running target.",
      docs=[f"{DOCS}/com.qnx.doc.neutrino.sys_arch/topic/ipc_Robust.html"])
def _qd209(src):
    for m in calls(src, _RECV):
        loop = src.enclosing_loop(m.start())
        if loop:
            s = next(src.find(r"\bMsgSendv?(nc)?(_r)?\s*\(", loop[0], loop[1]), None)
            if s:
                yield Hit(s.start())


# ---------------------------------------------------------------------------------------
# QD3xx  interrupts & hardware access
# ---------------------------------------------------------------------------------------

@rule(id="QD301", name="interrupt-never-unmasked", severity="error", category="interrupts", effort="S",
      message="The kernel masks the interrupt before waking the IST/event, but this code never unmasks "
              "it: after the first interrupt the device goes silent.",
      fix="Use InterruptWait(_NTO_INTR_WAIT_FLAGS_UNMASK, NULL) (IST) or call InterruptUnmask(intr, id) "
          "after servicing the device.",
      docs=[lib_url("InterruptAttachThread"), lib_url("InterruptWait"), lib_url("InterruptUnmask")])
def _qd301(src):
    if src.has(r"\bInterruptUnmask\s*\(|\b_NTO_INTR_WAIT_FLAGS_UNMASK\b"):
        return
    for m in calls(src, "InterruptAttachThread|InterruptAttachThread_r|InterruptAttachEvent|"
                        "InterruptAttachEvent_r|InterruptAttachEventPriority"):
        args, _ = src.call_args(m.end() - 1)
        if any("_NTO_INTR_FLAGS_NO_UNMASK" in a for a in args):
            continue
        yield Hit(m.start())


_IST_FORBIDDEN = (r"printf|fprintf|puts|perror|malloc|calloc|realloc|free|new|sleep|usleep|delay|"
                  r"nanosleep|MsgSend|MsgSendv|open|fopen|read|write|fwrite|syslog|pthread_mutex_lock|"
                  r"std::cout")


@rule(id="QD302", name="heavy-work-in-ist", severity="warning", category="interrupts",
      message="{0}() inside the interrupt-service loop: it can block or take unbounded time, which "
              "delays the next interrupt (and every lower-priority thread on that core).",
      fix="Keep the IST minimal: read/clear device status, queue data, and hand off to a worker thread "
          "with MsgSendPulse()/MsgDeliverEvent() or a lock-free queue. Use slog2f() for logging.",
      docs=[f"{DOCS}/com.qnx.doc.neutrino.prog/topic/inthandler_Thread_or_Event.html"])
def _qd302(src):
    for w in calls(src, "InterruptWait|InterruptWait_r"):
        loop = src.enclosing_loop(w.start())
        if not loop:
            continue
        for m in src.find(rf"(?<![\w.>])({_IST_FORBIDDEN})\s*\(", loop[0], loop[1]):
            yield Hit(m.start(), f"{m.group(1)}() inside the interrupt-service loop: it can block or take "
                                 f"unbounded time, delaying the next interrupt.")


@rule(id="QD303", name="io-without-privilege", severity="warning", category="interrupts",
      message="Port I/O ({0}) without requesting I/O privileges in this file: the thread faults "
              "(SIGSEGV) unless it called ThreadCtl(_NTO_TCTL_IO_LEVEL, ...).",
      fix="Call ThreadCtl(_NTO_TCTL_IO_LEVEL, (void *)_NTO_IO_LEVEL_1) in the thread that does port I/O "
          "(not inherited by default!), and map ports with mmap_device_io().",
      docs=[lib_url("ThreadCtl"), lib_url("in8"), lib_url("mmap_device_io")])
def _qd303(src):
    if src.has(r"\b_NTO_TCTL_IO(_LEVEL|_PRIV)?\b"):
        return
    m = next(src.find(r"\b(in8|in16|in32|out8|out16|out32|in8s|in16s|in32s|out8s|out16s|out32s)\s*\("), None)
    if m:
        yield Hit(m.start(), f"Port I/O ({m.group(1)}()) without requesting I/O privileges in this file: "
                             f"the thread faults unless it called ThreadCtl(_NTO_TCTL_IO_LEVEL, ...).")


@rule(id="QD304", name="device-memory-cached", severity="warning", category="interrupts",
      message="mmap_device_memory() without PROT_NOCACHE: device registers may be cached, so writes are "
              "delayed and reads return stale values.",
      fix="Add PROT_NOCACHE to the protection flags for register windows.",
      docs=[lib_url("mmap_device_memory")])
def _qd304(src):
    for m in calls(src, "mmap_device_memory"):
        args, _ = src.call_args(m.end() - 1)
        if len(args) >= 3 and "PROT_NOCACHE" not in args[2]:
            yield Hit(m.start())


@rule(id="QD305", name="interrupt-disable-smp", severity="note", category="interrupts",
      message="InterruptDisable() only affects the current CPU; on multicore systems it does not protect "
              "data shared with an IST running on another core.",
      fix="Use InterruptLock(&spinlock)/InterruptUnlock(&spinlock) with an intrspin_t, or a mutex if "
          "the IST is a normal thread.",
      docs=[lib_url("InterruptDisable"), lib_url("InterruptLock")])
def _qd305(src):
    return simple(src, r"\bInterruptDisable\s*\(")


# ---------------------------------------------------------------------------------------
# QD4xx  resource managers
# ---------------------------------------------------------------------------------------

def _handlers(src: Source, member: str) -> list[str]:
    names = [m.group(1) for m in src.find(rf"\.{member}\s*=\s*&?\s*(\w+)\s*;")]
    return [n for n in names if n not in ("NULL", "0")]


def _fn(src: Source, name: str):
    return next((f for f in src.functions if f.name == name), None)


@rule(id="QD401", name="read-without-verify", severity="warning", category="resmgr",
      message="io_read handler '{0}' does not call iofunc_read_verify(): it skips permission checks and "
              "mishandles _IO_XTYPE_OFFSET / non-default xtypes.",
      fix="Start the handler with: if ((status = iofunc_read_verify(ctp, msg, ocb, NULL)) != EOK) "
          "return status;  and reject (msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE with ENOSYS.",
      docs=[lib_url("iofunc_read_verify")])
def _qd401(src):
    for name in _handlers(src, "read"):
        fn = _fn(src, name)
        if fn and not src.has(r"\biofunc_read_verify\s*\(", fn.body_start, fn.body_end):
            yield Hit(fn.start, f"io_read handler '{name}' does not call iofunc_read_verify().")


@rule(id="QD402", name="write-without-verify", severity="warning", category="resmgr",
      message="io_write handler '{0}' does not call iofunc_write_verify().",
      fix="if ((status = iofunc_write_verify(ctp, msg, ocb, NULL)) != EOK) return status;  then "
          "_IO_SET_WRITE_NBYTES(ctp, nbytes) so the client's write() returns the right count.",
      docs=[lib_url("iofunc_write_verify")])
def _qd402(src):
    for name in _handlers(src, "write"):
        fn = _fn(src, name)
        if fn and not src.has(r"\biofunc_write_verify\s*\(", fn.body_start, fn.body_end):
            yield Hit(fn.start, f"io_write handler '{name}' does not call iofunc_write_verify().")


@rule(id="QD403", name="handler-double-reply", severity="error", category="resmgr",
      message="Handler '{0}' replies itself (MsgReply/resmgr_msgreply) but does not return "
              "_RESMGR_NOREPLY, so the resource-manager library replies a second time.",
      fix="After replying manually, return _RESMGR_NOREPLY. Or don't reply and return "
          "_RESMGR_NPARTS(n) / an errno and let the library reply.",
      docs=[lib_url("resmgr_attach")])
def _qd403(src):
    for member in ("read", "write", "devctl", "open", "stat", "close_ocb", "lseek", "notify", "msg"):
        for name in _handlers(src, member):
            fn = _fn(src, name)
            if not fn:
                continue
            if src.has(r"\b(MsgReply|MsgReplyv|resmgr_msgreply|resmgr_msgreplyv|MsgError)\s*\(",
                       fn.body_start, fn.body_end) and \
                    not src.has(r"\b_RESMGR_NOREPLY\b", fn.body_start, fn.body_end):
                yield Hit(fn.start, f"Handler '{name}' replies itself but does not return _RESMGR_NOREPLY "
                                    f"(double reply).")


@rule(id="QD404", name="resmgr-uninitialized", severity="error", category="resmgr",
      message="resmgr_attach() is called but {0}() is never called in this file: the handler tables or "
              "the attribute structure contain garbage.",
      fix="iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs); "
          "iofunc_attr_init(&attr, S_IFCHR | 0666, NULL, NULL);",
      docs=[lib_url("iofunc_func_init"), lib_url("iofunc_attr_init")])
def _qd404(src):
    m = next(calls(src, "resmgr_attach"), None)
    if not m:
        return
    for needed in ("iofunc_func_init", "iofunc_attr_init"):
        if not src.has(rf"\b{needed}\s*\("):
            yield Hit(m.start(), f"resmgr_attach() is called but {needed}() is never called in this file.")


# ---------------------------------------------------------------------------------------
# QD5xx  real-time scheduling
# ---------------------------------------------------------------------------------------

@rule(id="QD501", name="sched-attr-ignored", severity="warning", category="realtime",
      message="pthread_attr_setschedpolicy()/setschedparam() without "
              "pthread_attr_setinheritsched(PTHREAD_EXPLICIT_SCHED): the new thread silently inherits "
              "the creator's policy and priority.",
      fix="pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED); before pthread_create().",
      docs=[lib_url("pthread_attr_setinheritsched")])
def _qd501(src):
    if src.has(r"\bPTHREAD_EXPLICIT_SCHED\b"):
        return
    m = next(calls(src, "pthread_attr_setschedpolicy|pthread_attr_setschedparam"), None)
    if m:
        yield Hit(m.start())


@rule(id="QD502", name="reserved-priority", severity="warning", category="realtime",
      message="Priority {0} is reserved in QNX OS 8.0 (255 = inter-processor interrupts, 254 = clock IST "
              "by default).",
      fix="Use priorities <= 253 for application threads (typically well below; drivers commonly 21-63).",
      docs=[MIG_KERNEL])
def _qd502(src):
    for m in src.find(r"\bsched_priority\s*=\s*(25[45])\b|\bpthread_setschedprio\s*\([^,]+,\s*(25[45])\s*\)"):
        val = m.group(1) or m.group(2)
        yield Hit(m.start(), f"Priority {val} is reserved in QNX OS 8.0 (255 = inter-processor interrupts, "
                             f"254 = clock IST by default).")


RULES_BY_ID = {r.id: r for r in RULES}
