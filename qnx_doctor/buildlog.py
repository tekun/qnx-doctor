"""Explain qcc / q++ / ld / make output for QNX SDP 8.0 builds.

qcc drives GCC 12 under the hood, so diagnostics follow the GCC format
(`file:line:col: error: message`). We parse them, then add QNX-specific explanations:
APIs discontinued in 8.0, libraries that live outside libc on QNX, 32-bit targets, C++
standard changes, and environment problems (qnxsdp-env not sourced).
"""

from __future__ import annotations

import re
from collections import Counter

from . import apidb

DIAG_RX = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*"
                     r"(?P<kind>fatal error|error|warning|note):\s*(?P<msg>.*)$")
UNDEF_RX = re.compile(r"undefined reference to [`'\"](?P<sym>[\w:~<>, *&]+?)(?:\(.*\))?['\"]")
NOLIB_RX = re.compile(r"cannot find -l(?P<lib>[\w+.-]+)")
IDENT_RXES = [
    re.compile(r"implicit declaration of function ['‘`\"](?P<id>\w+)"),
    re.compile(r"['‘`\"](?P<id>\w+)['’`\"] was not declared in this scope"),
    re.compile(r"['‘`\"](?P<id>\w+)['’`\"] undeclared"),
    re.compile(r"use of undeclared identifier ['‘`\"](?P<id>\w+)"),
    re.compile(r"unknown type name ['‘`\"](?P<id>\w+)"),
    re.compile(r"['‘`\"](?:std::)?(?P<id>\w+)['’`\"] is not a member of ['‘`\"]std['’`\"]"),
]

CXX17_REMOVED = {
    "auto_ptr": "std::auto_ptr was removed in C++17: use std::unique_ptr.",
    "random_shuffle": "std::random_shuffle was removed in C++17: use std::shuffle with a URBG.",
    "bind1st": "std::bind1st was removed in C++17: use a lambda or std::bind.",
    "bind2nd": "std::bind2nd was removed in C++17: use a lambda or std::bind.",
    "unary_function": "std::unary_function was removed in C++17: drop the base class.",
    "binary_function": "std::binary_function was removed in C++17: drop the base class.",
    "ptr_fun": "std::ptr_fun was removed in C++17: use a lambda.",
    "mem_fun": "std::mem_fun was removed in C++17: use std::mem_fn or a lambda.",
}

ENV_PATTERNS = [
    (re.compile(r"QNX_(HOST|TARGET)\b.*(not set|undefined|not defined)|"
                r"(qcc|q\+\+|ntox86_64-gcc|ntoaarch64-gcc)(\.exe)?: (command )?not found|"
                r"'(qcc|q\+\+)' is not recognized"),
     "QNX SDP environment not set up.",
     "Source the SDP environment first: `source ~/qnx800/qnxsdp-env.sh` (Linux/macOS) or run "
     "`qnxsdp-env.bat` (Windows). It sets QNX_HOST, QNX_TARGET and PATH for qcc."),
    (re.compile(r"[Uu]nknown (target|variant)|no such (target|variant)|Unable to find (cc|compiler) for "
                r"(target|-V)", re.I),
     "qcc does not know this target variant.",
     "QNX SDP 8.0 ships 64-bit targets only: use -Vgcc_ntox86_64 or -Vgcc_ntoaarch64le "
     "(list installed variants with `qcc -V`)."),
    (re.compile(r"sys/neutrino\.h: No such file|sys/dispatch\.h: No such file|hw/inout\.h: No such file"),
     "QNX headers not found: this is being compiled with the host compiler, not qcc.",
     "Build with qcc/q++ (CC=qcc -Vgcc_ntox86_64) after sourcing qnxsdp-env."),
    (re.compile(r"-std=(c|gnu)\+\+(11|14)|ISO C\+\+17 does not allow dynamic exception specifications"),
     "Pre-C++17 code / flags.",
     "QNX SDP 8.0 supports C++17 and C++20 only (libc++): build with -std=c++17 and replace "
     "throw(...) specifications with noexcept."),
    (re.compile(r"wrong ELF class|incompatible .*when searching for|file in wrong format|"
                r"Relocations in generic ELF"),
     "Linking objects/libraries built for another architecture or QNX version.",
     "Rebuild every object and library for QNX 8.0 with the same -V variant; 7.x binaries cannot be reused."),
]


def _explain_identifier(ident: str) -> tuple[str, str] | None:
    st = apidb.status_of(ident)
    if st and st["status"] in ("removed", "deprecated", "changed"):
        repl = f" Use {st['replacement']}." if st["replacement"] else ""
        return (f"{ident}() is {st['status']} in QNX SDP 8.0.{repl}", st["docs"])
    if ident in CXX17_REMOVED:
        return (CXX17_REMOVED[ident], "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html")
    if ident in ("rcvid_t",):
        return ("rcvid_t is new in QNX 8.0 (64-bit receive IDs). For 7.x compatibility add `#ifndef "
                "__RCVID_T_SIZE typedef int rcvid_t; #endif`.", apidb.MIG_KERNEL)
    if ident.startswith("_NTO_INTR_FLAGS_") and ident not in (
            "_NTO_INTR_FLAGS_END", "_NTO_INTR_FLAGS_NO_UNMASK", "_NTO_INTR_FLAGS_EXCLUSIVE",
            "_NTO_INTR_FLAGS_CPU_LOCAL"):
        return (f"{ident} belonged to the ISR-era InterruptAttach() API removed in QNX 8.0. "
                f"InterruptAttachThread() accepts _NTO_INTR_FLAGS_END, _NTO_INTR_FLAGS_NO_UNMASK, "
                f"_NTO_INTR_FLAGS_EXCLUSIVE and _NTO_INTR_FLAGS_CPU_LOCAL.", apidb.lib_url("InterruptAttachThread"))
    if re.match(r"_NTO_|SIGEV_|_PULSE_CODE_|_IO_", ident):
        return (f"{ident} is a QNX definition: include <sys/neutrino.h> (or <sys/iomsg.h> for _IO_*); if it is "
                f"included, the symbol may have been discontinued in 8.0 (see the Discontinuation Notice).",
                apidb.DISCONTINUED)
    return None


def _explain_symbol(sym: str) -> tuple[str, str] | None:
    sym = sym.split("(")[0].split("::")[-1]
    e = _explain_identifier(sym)
    if e:
        return e
    for rx, lib, hint in apidb.LINK_HINTS:
        if re.match(rx, sym):
            return (hint, "")
    return None


def analyze(log: str) -> dict:
    diags, issues = [], []
    seen = set()
    for raw in log.splitlines():
        line = raw.rstrip()
        m = DIAG_RX.match(line)
        if m:
            d = {"file": m.group("file").strip(), "line": int(m.group("line")),
                 "col": int(m.group("col") or 0), "kind": m.group("kind"), "message": m.group("msg")}
            diags.append(d)
            for rx in IDENT_RXES:
                im = rx.search(d["message"])
                if im:
                    ex = _explain_identifier(im.group("id"))
                    if ex:
                        key = ("ident", im.group("id"))
                        if key not in seen:
                            seen.add(key)
                            issues.append({"kind": "qnx8-api", "symbol": im.group("id"),
                                           "where": f"{d['file']}:{d['line']}", "explanation": ex[0],
                                           "docs": ex[1]})
                    break
        um = UNDEF_RX.search(line)
        if um:
            sym = um.group("sym")
            ex = _explain_symbol(sym)
            key = ("undef", sym)
            if key not in seen:
                seen.add(key)
                issues.append({"kind": "link", "symbol": sym, "where": "",
                               "explanation": ex[0] if ex else f"Linker cannot find {sym}: add the library that "
                                                               f"defines it (LIBS += ...) or the object file.",
                               "docs": ex[1] if ex else ""})
                if not any(d.get("symbol") == sym for d in diags):
                    diags.append({"file": "", "line": 0, "col": 0, "kind": "error",
                                  "message": f"undefined reference to {sym}", "symbol": sym})
        nm = NOLIB_RX.search(line)
        if nm:
            lib = nm.group("lib")
            expl = {"mq": "libmq does not exist in QNX 8.0 (message queues are in the kernel/libc): remove -lmq.",
                    "dl": "dlopen() is in libc on QNX: remove -ldl.",
                    "pthread": "pthreads are in libc on QNX: remove -lpthread.",
                    "rt": "librt is not needed on QNX (timers are in libc): remove -lrt."}.get(
                lib, f"lib{lib} is not in the SDP for this target: install the package with the QNX Software "
                     f"Center or build it for QNX 8.0, and check -L paths.")
            if ("nolib", lib) not in seen:
                seen.add(("nolib", lib))
                issues.append({"kind": "link", "symbol": f"-l{lib}", "where": "", "explanation": expl, "docs": ""})
                diags.append({"file": "", "line": 0, "col": 0, "kind": "error", "message": f"cannot find -l{lib}"})
        for rx, title, fix in ENV_PATTERNS:
            if rx.search(line) and ("env", title) not in seen:
                seen.add(("env", title))
                issues.append({"kind": "environment", "symbol": "", "where": "", "explanation": f"{title} {fix}",
                               "docs": ""})
    kinds = Counter(d["kind"] for d in diags)
    errors = kinds.get("error", 0) + kinds.get("fatal error", 0)
    if errors == 0 and re.search(r"\*\*\* \[.*\] Error \d+|make(\[\d+\])?: \*\*\*", log):
        errors = 1
    return {"summary": {"errors": errors, "warnings": kinds.get("warning", 0), "explained": len(issues)},
            "issues": issues, "diagnostics": diags[:200]}


def format_text(rep: dict) -> str:
    s = rep["summary"]
    out = [f"build log: {s['errors']} error(s), {s['warnings']} warning(s); {s['explained']} QNX-specific "
           f"explanation(s)."]
    for i in rep["issues"]:
        where = f" ({i['where']})" if i["where"] else ""
        out.append(f"\n[{i['kind']}] {i['symbol']}{where}\n  {i['explanation']}" +
                   (f"\n  docs: {i['docs']}" if i["docs"] else ""))
    other = [d for d in rep["diagnostics"] if d["kind"] in ("error", "fatal error")][:10]
    if other:
        out.append("\nFirst compiler errors:")
        for d in other:
            loc = f"{d['file']}:{d['line']}: " if d["file"] else ""
            out.append(f"  {loc}{d['message']}")
    return "\n".join(out)
