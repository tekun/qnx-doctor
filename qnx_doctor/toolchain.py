"""Detect the QNX SDP 8.0 toolchain on the host and run builds (requires QNX SDP 8.0).

`qnxsdp-env.sh` / `qnxsdp-env.bat` set QNX_HOST and QNX_TARGET and put qcc on PATH.
"""

from __future__ import annotations

import os
import shutil
import subprocess

VARIANTS = {"x86_64": "gcc_ntox86_64", "aarch64le": "gcc_ntoaarch64le"}


def status(env: dict | None = None, which=shutil.which) -> dict:
    env = dict(os.environ if env is None else env)
    qcc = which("qcc")
    info = {"QNX_HOST": env.get("QNX_HOST"), "QNX_TARGET": env.get("QNX_TARGET"), "qcc": qcc,
            "make": which("make"), "ready": bool(qcc and env.get("QNX_HOST") and env.get("QNX_TARGET"))}
    if not info["ready"]:
        info["hint"] = ("QNX SDP 8.0 not found. Install it via QNX Everywhere (free for non-commercial use), "
                        "then `source ~/qnx800/qnxsdp-env.sh` (Windows: qnxsdp-env.bat).")
    return info


def build(path: str, arch: str = "x86_64", target: str | None = None, runner=subprocess.run,
          env: dict | None = None, which=shutil.which) -> dict:
    st = status(env, which)
    if not st["ready"]:
        return {"ok": False, "command": "", "log": st["hint"], "toolchain": st}
    if arch not in VARIANTS:
        raise ValueError(f"arch must be one of {', '.join(VARIANTS)}")
    if os.path.isdir(path):
        argv = [st["make"] or "make", "-C", path, f"ARCH={arch}"] + ([target] if target else [])
    elif path.endswith((".c", ".cpp", ".cc")):
        out = os.path.splitext(path)[0]
        drv = "q++" if not path.endswith(".c") else "qcc"
        variant = VARIANTS[arch] + ("_cxx" if drv == "q++" else "")
        argv = [drv, f"-V{variant}", "-O2", "-g", "-Wall", "-o", out, path]
    else:
        raise ValueError("path must be a directory with a Makefile or a .c/.cpp file")
    res = runner(argv, capture_output=True, text=True, timeout=600)
    return {"ok": res.returncode == 0, "command": " ".join(argv), "log": (res.stdout or "") + (res.stderr or ""),
            "toolchain": st}
