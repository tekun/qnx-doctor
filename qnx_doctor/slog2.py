"""Triage `slog2info` output from a QNX 8.0 target.

Parses the default format and the -t / -s / -S / -f variants:

  Dec 21 21:12:00.029   server_monitor.4104   events*   [tid]  code  [sev|SLOG2_X]  message

then groups by process, counts severities, collapses repeated messages and matches a
knowledge base of QNX-specific failure signatures (crashes with fault details, missing
shared libraries, missing abilities, SIGDOOM, removed 8.0 APIs, ...).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

LINE_RX = re.compile(
    r"^(?P<time>[A-Z][a-z]{2}\s+\d{1,2}\s+\d\d:\d\d:\d\d\.\d+|\d+\.\d+)\s+"
    r"(?P<bufset>\S+?)\.(?P<pid>\d+)\s+(?P<buf>\S+?)(?P<oldest>\*)?\s+(?P<rest>.*)$")
SEV_NAMES = ["SLOG2_SHUTDOWN", "SLOG2_CRITICAL", "SLOG2_ERROR", "SLOG2_WARNING", "SLOG2_NOTICE",
             "SLOG2_INFO", "SLOG2_DEBUG1", "SLOG2_DEBUG2"]

SIGNALS = {
    "SIGSEGV": {1: "SEGV_MAPERR: address not mapped (NULL / wild pointer, use-after-free, stack overflow)",
                2: "SEGV_ACCERR: invalid permissions for mapped object (write to read-only / exec of data); "
                   "on QNX also port I/O without ThreadCtl(_NTO_TCTL_IO_LEVEL)"},
    "SIGBUS": {1: "BUS_ADRALN: misaligned access (common on aarch64 with packed structs / casts)",
               2: "BUS_ADRERR: nonexistent physical address (bad mmap_device_memory() range)",
               3: "BUS_OBJERR: object-specific hardware error"},
    "SIGILL": {1: "ILL_ILLOPC: illegal opcode (binary built for the wrong CPU variant / not rebuilt "
                  "for 8.0?)", 5: "ILL_PRVOPC: privileged opcode (needs _NTO_IO_LEVEL_x privilege)"},
    "SIGFPE": {1: "FPE_INTDIV: integer divide by zero", 3: "FPE_FLTDIV: floating-point divide by zero"},
    "SIGABRT": {},
}

KB = [
    (r"terminated (SIG[A-Z]+) code=(-?\d+) fltno=(\d+) ip=([0-9a-fx]+)(?:\(([^)]*)\))?", "crash",
     "error", "Process crashed with {g1}.",
     "Get the core: run `dumper` on the target (cores go to /var/dumps), then on the host "
     "`ntox86_64-gdb <binary> <binary>.core` (or ntoaarch64-gdb). Map the ip to a line with "
     "`ntox86_64-addr2line -e <binary> <offset>`."),
    (r"SIGDOOM", "sigdoom", "error", "SIGDOOM: the kernel terminated a process that could not get "
     "resources to keep running (QNX 8.0: e.g. stack growth or a page fault with no free memory).",
     "Check RLIMIT_STACK / thread stack sizes and free memory (pidin mem, showmem); SIGDOOM cannot be caught."),
    (r"(?:ldd:FATAL: )?[Cc]ould not load library (\S+)|Unable to load library (\S+)|"
     r"error while loading shared libraries: (\S+)", "missing-library", "error",
     "Shared library {g1} not found on the target.",
     "Add the .so to the image (buildfile / mkqnximage --extra-dirs) or copy it to the target and set "
     "LD_LIBRARY_PATH. All libraries must be rebuilt for QNX 8.0 (7.x binaries do not run)."),
    (r"\b(EPERM|Operation not permitted)\b", "permission", "warning",
     "Operation not permitted (EPERM).",
     "QNX uses abilities: the process may lack e.g. PROCMGR_AID_INTERRUPT, PROCMGR_AID_MEM_PHYS, "
     "PROCMGR_AID_IO or PROCMGR_AID_PRIORITY. Run as root, keep them with procmgr_ability(), or grant them "
     "with a secpol policy."),
    (r"\b(ENOSYS|Function not implemented)\b", "enosys", "warning",
     "Function not implemented (ENOSYS).",
     "Either the server does not handle that message type, or the code calls an API discontinued in "
     "QNX OS 8.0 (run `qnx-doctor lint` on the sources)."),
    (r"\bInterruptAttach\w*.*(fail|error|EPERM|ENOSYS)", "interrupt-attach", "error",
     "Attaching to an interrupt failed.",
     "In 8.0 use InterruptAttachThread()/InterruptAttachEvent() (ISRs were removed); the process needs "
     "PROCMGR_AID_INTERRUPT; check the IRQ number in the BSP startup code."),
    (r"mmap_device_(memory|io).*(fail|error)|MAP_FAILED", "mmap-device", "error",
     "Mapping device memory/IO failed.",
     "Needs PROCMGR_AID_MEM_PHYS (memory) or I/O privileges; verify the physical address against the "
     "board's memory map. /dev/mem is gone in 8.0."),
    (r"name_open.*(fail|error|ENOENT)|/dev/name/(local|global)/\S+.*(ENOENT|No such file)", "name-open",
     "warning", "name_open() could not find the server.",
     "The server has not called name_attach() yet (start-order race) or uses another name/scope. Retry "
     "with backoff or wait with `waitfor /dev/name/local/<name>` in the startup script."),
    (r"\b(ETIMEDOUT|timed out)\b", "timeout", "warning", "Timeout.",
     "Look for a stalled server with `qnx-doctor pidin --ssh <target>`."),
    (r"\b(ENOMEM|[Oo]ut of memory|Cannot allocate memory)\b", "out-of-memory", "error", "Out of memory.",
     "Check `showmem -s` / `pidin mem`; memory is superlocked by default in 8.0 (no lazy allocation)."),
    (r"\b(ENOSPC|No space left)\b", "no-space", "warning", "No space left on device.",
     "slogger2 buffers or the filesystem are full; /dev/shmem is RAM."),
    (r"\b(ECONNREFUSED|EHOSTUNREACH|ENETUNREACH)\b|io-sock.*(error|fail)", "network", "warning",
     "Network error.", "Check io-sock is running and the interface is up (ifconfig); QNX 8.0 uses "
     "io-sock (io-pkt is gone): rebuild network drivers/apps against io-sock."),
]
_GENERIC = ("permission", "enosys", "timeout", "out-of-memory", "no-space")
# specific signatures first, generic errno matches last
KB = [(re.compile(rx), kind, sev, msg, fix)
      for rx, kind, sev, msg, fix in sorted(KB, key=lambda k: k[1] in _GENERIC)]


def parse(text: str) -> list[dict]:
    entries = []
    for raw in text.splitlines():
        m = LINE_RX.match(raw.rstrip())
        if not m:
            if entries and raw.startswith((" ", "\t")) and raw.strip():
                entries[-1]["message"] += " " + raw.strip()  # wrapped continuation
            continue
        toks = m.group("rest").split(None, 3)
        tid = code = sev = None
        nums: list[str] = []
        i = 0
        while i < len(toks) and i < 3:
            t = toks[i]
            if t in SEV_NAMES:
                sev = SEV_NAMES.index(t)
                i += 1
                break
            if re.fullmatch(r"-?\d+", t):
                nums.append(t)
                i += 1
                continue
            break
        rest_tokens = m.group("rest").split(None, i)
        message = rest_tokens[i] if len(rest_tokens) > i else ""
        # interpret the numeric columns: [tid] code [sev]
        if sev is not None:
            if len(nums) >= 2:
                tid, code = int(nums[-2]), int(nums[-1])
            elif nums:
                code = int(nums[0])
        elif len(nums) >= 3:
            tid, code, sev = int(nums[0]), int(nums[1]), int(nums[2])
        elif len(nums) == 2 and 0 <= int(nums[1]) <= 7 and not message[:1].isdigit():
            code, sev = int(nums[0]), int(nums[1])
        elif nums:
            code = int(nums[0])
            if len(nums) == 2:
                message = f"{nums[1]} {message}".strip()
        entries.append({"time": m.group("time"), "process": m.group("bufset"), "pid": int(m.group("pid")),
                        "buffer": m.group("buf"), "tid": tid, "code": code, "severity": sev,
                        "message": message.strip()})
    return entries


def _norm(msg: str) -> str:
    return re.sub(r"0x[0-9a-fA-F]+|\b\d+\b", "#", msg)


def analyze(text: str) -> dict:
    entries = parse(text)
    per_proc: dict[str, dict] = defaultdict(lambda: {"entries": 0, "by_severity": Counter(), "pids": set()})
    for e in entries:
        p = per_proc[e["process"]]
        p["entries"] += 1
        p["pids"].add(e["pid"])
        if e["severity"] is not None:
            p["by_severity"][SEV_NAMES[e["severity"]]] += 1

    issues: dict[tuple, dict] = {}
    for e in entries:
        for rx, kind, sev, msg, fix in KB:
            m = rx.search(e["message"])
            if not m:
                continue
            g1 = next((g for g in m.groups() if g), "")
            proc, pid = e["process"], e["pid"]
            detail = msg.replace("{g1}", g1)
            if kind == "crash":
                sig, code = m.group(1), int(m.group(2))
                meaning = SIGNALS.get(sig, {}).get(code)
                where = f" at {m.group(5)}" if m.group(5) else f" ip={m.group(4)}"
                victim = re.search(r"Process (\d+) \(([^)]+)\)", e["message"])
                who = f"{victim.group(2)} (pid {victim.group(1)})" if victim else e["process"]
                if victim:
                    proc, pid = victim.group(2), int(victim.group(1))
                detail = f"{who} crashed with {sig} code={code}{where}" + (f" - {meaning}" if meaning else "") + "."
            key = (kind, proc, _norm(detail))
            if key in issues:
                issues[key]["count"] += 1
                issues[key]["last_seen"] = e["time"]
            else:
                issues[key] = {"kind": kind, "severity": sev, "process": proc, "pid": pid,
                               "message": detail, "fix": fix, "first_seen": e["time"], "last_seen": e["time"],
                               "example": e["message"][:300], "count": 1}
            break

    repeats = Counter((e["process"], _norm(e["message"])) for e in entries)
    top = [{"process": p, "pattern": m, "count": c} for (p, m), c in repeats.most_common(5) if c > 1]
    order = {"error": 0, "warning": 1, "note": 2}
    found = sorted(issues.values(), key=lambda i: (order[i["severity"]], -i["count"]))
    errors_by_sev = sum(1 for e in entries if e["severity"] is not None and e["severity"] <= 2)
    return {
        "summary": {"entries": len(entries), "processes": len(per_proc),
                    "error_or_worse": errors_by_sev,
                    "crashes": sum(i["count"] for i in found if i["kind"] == "crash"),
                    "issues": len(found)},
        "processes": {k: {"entries": v["entries"], "pids": sorted(v["pids"]),
                          "by_severity": dict(v["by_severity"])} for k, v in sorted(per_proc.items())},
        "issues": found, "top_repeated": top,
    }


def format_text(rep: dict) -> str:
    s = rep["summary"]
    out = [f"slog2: {s['entries']} entries from {s['processes']} buffer sets; {s['crashes']} crash(es), "
           f"{s['error_or_worse']} entries at SLOG2_ERROR or worse, {s['issues']} known issue signature(s)."]
    for i in rep["issues"]:
        cnt = f" (x{i['count']}, {i['first_seen']} .. {i['last_seen']})" if i["count"] > 1 else f" ({i['first_seen']})"
        out.append(f"\n[{i['severity'].upper()}] {i['kind']} in {i['process']}.{i['pid']}{cnt}\n  {i['message']}"
                   f"\n  log: {i['example']}\n  fix: {i['fix']}")
    if rep["top_repeated"]:
        out.append("\nMost repeated messages:")
        for t in rep["top_repeated"]:
            out.append(f"  {t['count']:>5}x {t['process']}: {t['pattern'][:120]}")
    return "\n".join(out)
