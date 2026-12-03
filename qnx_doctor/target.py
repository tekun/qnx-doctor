"""Collect diagnostics from a running QNX 8.0 target (QEMU VM or board) over ssh.

Only a fixed allow-list of read-only commands can be run, so the MCP server can let an AI
agent inspect a target without giving it a shell.
"""

from __future__ import annotations

import re
import shutil
import subprocess

ALLOWED = {
    "pidin": "pidin",
    "pidin_mem": "pidin mem",
    "pidin_info": "pidin info",
    "slog2info": "slog2info",
    "uname": "uname -a",
    "showmem": "showmem -s",
}
_HOST_RX = re.compile(r"^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9.:_-]+$")


def run_on_target(host: str, command: str, port: int = 22, timeout: float = 20.0,
                  runner=subprocess.run) -> str:
    cmd = ALLOWED.get(command, command)
    if cmd not in ALLOWED.values():
        raise ValueError(f"command not allowed: {command!r} (allowed: {', '.join(ALLOWED)})")
    if not _HOST_RX.match(host):
        raise ValueError(f"invalid ssh target: {host!r}")
    ssh = shutil.which("ssh") or "ssh"
    argv = [ssh, "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new",
            "-p", str(int(port)), host, cmd]
    res = runner(argv, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0 and not res.stdout:
        raise RuntimeError(f"ssh {host} {cmd!r} failed ({res.returncode}): {res.stderr.strip()[:400]}")
    return res.stdout
