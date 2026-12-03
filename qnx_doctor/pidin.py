"""Analyze `pidin` output from a QNX 8.0 target: who is blocked on whom.

QNX IPC is synchronous: a client that MsgSend()s is SEND-blocked until the server
MsgReceive()s, then REPLY-blocked until the server MsgReply()s. pidin's Blocked column
gives the server pid for SEND/REPLY and "pid-tid" of the owner for MUTEX. From that we
build a wait-for graph and report:

  * deadlocks       - cycles in which no thread of any process involved can make progress
  * stalled servers - processes that clients are SEND/REPLY-blocked on, but which have no
                      thread in RECEIVE (nobody is serving the channel)
  * long chains     - client -> server -> server ... dependency chains (latency risk)
  * mutex deadlocks - thread-level cycles through MUTEX owners
  * zombies         - DEAD threads not yet joined / STOPPED processes
and render the graph as Mermaid for docs / PRs.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

ROW_RX = re.compile(r"^\s*(?P<pid>\d+)\s+(?P<tid>\d+)\s+(?P<name>\S.*?)\s+(?P<prio>\d+[a-z])\s+"
                    r"(?P<state>[A-Z][A-Z_]+)\s*(?P<blocked>.*?)\s*$")
CONT_RX = re.compile(r"^\s*(?P<tid>\d+)\s+(?P<name>\S.*?)\s+(?P<prio>\d+[a-z])\s+"
                     r"(?P<state>[A-Z][A-Z_]+)\s*(?P<blocked>.*?)\s*$")
ACTIVE = {"RUNNING", "READY"}
SERVING = {"RECEIVE"}


@dataclass
class Thread:
    pid: int
    tid: int
    name: str
    prio: int
    policy: str
    state: str
    blocked: str

    @property
    def key(self) -> str:
        return f"{self.pid}-{self.tid}"

    @property
    def short(self) -> str:
        return self.name.rsplit("/", 1)[-1]


def parse(text: str) -> list[Thread]:
    threads: list[Thread] = []
    last_pid, last_name = None, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("pid") or "Blocked" in line:
            continue
        m = ROW_RX.match(line)
        if m:
            pid = int(m.group("pid"))
            name = m.group("name")
        else:
            m = CONT_RX.match(line)
            if not m or last_pid is None:
                continue
            pid, name = last_pid, m.group("name") or last_name
        prio = m.group("prio")
        threads.append(Thread(pid, int(m.group("tid")), name.strip(), int(prio[:-1]), prio[-1],
                              m.group("state"), m.group("blocked")))
        last_pid, last_name = pid, name
    return threads


def _target_pid(t: Thread) -> int | None:
    if t.state in ("SEND", "REPLY"):
        m = re.match(r"(\d+)", t.blocked)
        return int(m.group(1)) if m else None
    return None


def _mutex_owner(t: Thread) -> str | None:
    if t.state == "MUTEX":
        m = re.match(r"(\d+)-0*(\d+)", t.blocked)
        if m:
            return f"{int(m.group(1))}-{int(m.group(2))}"
    return None


def _cycles(graph: dict[int, set[int]]) -> list[list[int]]:
    """Elementary cycles (small graphs: simple DFS with canonical dedupe)."""
    found, seen = [], set()

    def dfs(start, node, path, onpath):
        for nxt in graph.get(node, ()):
            if nxt == start:
                cyc = path[:]
                k = min(range(len(cyc)), key=lambda i: cyc[i])
                canon = tuple(cyc[k:] + cyc[:k])
                if canon not in seen:
                    seen.add(canon)
                    found.append(list(canon))
            elif nxt not in onpath and nxt > start:
                onpath.add(nxt)
                path.append(nxt)
                dfs(start, nxt, path, onpath)
                path.pop()
                onpath.discard(nxt)

    for s in sorted(graph):
        dfs(s, s, [s], {s})
    return found


def analyze(text: str) -> dict:
    threads = parse(text)
    procs: dict[int, list[Thread]] = defaultdict(list)
    for t in threads:
        procs[t.pid].append(t)
    pname = {pid: ts[0].short for pid, ts in procs.items()}

    # process-level wait-for graph (SEND/REPLY)
    graph: dict[int, set[int]] = defaultdict(set)
    waiters: dict[int, list[Thread]] = defaultdict(list)
    for t in threads:
        tgt = _target_pid(t)
        if tgt is not None and tgt != t.pid:
            graph[t.pid].add(tgt)
            waiters[tgt].append(t)

    findings: list[dict] = []

    def can_progress(pid: int) -> bool:
        return any(t.state in ACTIVE | SERVING for t in procs.get(pid, []))

    # 1. deadlock cycles
    for cyc in _cycles(graph):
        names = " -> ".join(f"{pname.get(p, '?')}({p})" for p in cyc + [cyc[0]])
        if not any(can_progress(p) for p in cyc):
            findings.append({"severity": "error", "kind": "ipc-deadlock", "pids": cyc,
                             "message": f"Message-passing deadlock: {names}. Every thread of these processes "
                                        f"is SEND/REPLY/otherwise blocked, so none can MsgReceive() the "
                                        f"other's message.",
                             "fix": "Enforce a send hierarchy (never have two threads send to each other); "
                                    "use pulses/MsgDeliverEvent for upward notifications, or give the server "
                                    "a dedicated receive thread / thread pool."})
        else:
            findings.append({"severity": "warning", "kind": "ipc-cycle", "pids": cyc,
                             "message": f"Circular send dependency: {names}. Not deadlocked right now (some "
                                        f"thread can still receive) but it will deadlock under load.",
                             "fix": "Break the cycle: one direction should use pulses instead of MsgSend()."})

    # 2. stalled / saturated servers
    in_deadlock = {p for f in findings if f["kind"] == "ipc-deadlock" for p in f["pids"]}
    for pid, ws in sorted(waiters.items()):
        if pid in in_deadlock:
            continue
        if pid not in procs:
            findings.append({"severity": "warning", "kind": "dead-server", "pids": [pid],
                             "message": f"{len(ws)} thread(s) are blocked on pid {pid}, which is not in the "
                                        f"pidin listing (exited or on another node).",
                             "fix": "Check the server is alive; clients should use timeouts "
                                    "(TimerTimeout) on MsgSend to remote/unstable servers."})
            continue
        if any(t.state in SERVING for t in procs[pid]):
            continue
        send_blocked = [t for t in ws if t.state == "SEND"]
        states = ", ".join(sorted({f"{t.state}" + (f" on {pname.get(_target_pid(t), '?')}({_target_pid(t)})"
                                                       if _target_pid(t) else "") for t in procs[pid]}))
        findings.append({"severity": "error" if send_blocked else "warning", "kind": "stalled-server",
                         "pids": [pid],
                         "message": f"{pname[pid]}({pid}) has {len(ws)} blocked client thread(s) "
                                    f"({len(send_blocked)} SEND-blocked = not even received) but no thread in "
                                    f"RECEIVE. Its threads are: {states}.",
                         "fix": "The server is busy or stuck. Look at what its threads are blocked on "
                                "(chain below); consider a dispatch thread pool (thread_pool_create) or "
                                "moving slow work out of the receive loop."})

    # 3. long dependency chains
    def chain(pid: int, seen: tuple = ()) -> list[int]:
        best = [pid]
        for nxt in graph.get(pid, ()):
            if nxt in seen or nxt == pid:
                continue
            c = [pid] + chain(nxt, seen + (pid,))
            if len(c) > len(best):
                best = c
        return best

    roots = [p for p in graph if not any(p in v for v in graph.values())]
    for r in roots:
        c = chain(r)
        if len(c) >= 3:
            findings.append({"severity": "note", "kind": "long-chain", "pids": c,
                             "message": "Blocking chain of depth " + str(len(c) - 1) + ": " +
                                        " -> ".join(f"{pname.get(p, '?')}({p})" for p in c) +
                                        ". End-to-end latency for the first client includes every hop.",
                             "fix": "Fine if intended; otherwise flatten the hierarchy or cache data closer "
                                    "to the client."})

    # 4. mutex cycles (thread level)
    tgraph: dict[str, set[str]] = defaultdict(set)
    for t in threads:
        owner = _mutex_owner(t)
        if owner:
            tgraph[t.key].add(owner)
    idx = {k: i for i, k in enumerate(sorted(set(tgraph) | {o for v in tgraph.values() for o in v}))}
    rev = {i: k for k, i in idx.items()}
    for cyc in _cycles({idx[k]: {idx[o] for o in v} for k, v in tgraph.items()}):
        keys = [rev[i] for i in cyc]
        findings.append({"severity": "error", "kind": "mutex-deadlock", "threads": keys,
                         "message": "Mutex deadlock between threads " + " -> ".join(keys + [keys[0]]) +
                                    " (each waits for a mutex the next one holds).",
                         "fix": "Acquire mutexes in one global order; never hold a mutex across MsgSend()."})

    # 4b. mutex held across a blocking IPC call (priority-inversion / stall amplifier)
    by_key = {t.key: t for t in threads}
    for t in threads:
        owner = by_key.get(_mutex_owner(t) or "")
        if owner and owner.state in ("SEND", "REPLY"):
            srv = _target_pid(owner)
            findings.append({"severity": "warning", "kind": "mutex-held-across-ipc",
                             "threads": [t.key, owner.key],
                             "message": f"{t.short} thread {t.tid} waits for a mutex held by thread "
                                        f"{owner.key}, which is itself {owner.state}-blocked on "
                                        f"{pname.get(srv, '?')}({srv}). Holding a mutex across "
                                        f"MsgSend() couples this process to the server's latency.",
                             "fix": "Release the mutex before MsgSend()/blocking I/O; copy the data you need "
                                    "under the lock, then send."})

    # 5. zombies / stopped
    dead = [t for t in threads if t.state == "DEAD"]
    for pid in sorted({t.pid for t in dead}):
        n = sum(1 for t in dead if t.pid == pid)
        findings.append({"severity": "note", "kind": "unjoined-threads", "pids": [pid],
                         "message": f"{pname[pid]}({pid}) has {n} DEAD thread(s) that were never joined.",
                         "fix": "pthread_join() them or create them detached (PTHREAD_CREATE_DETACHED)."})
    for pid in sorted({t.pid for t in threads if t.state == "STOPPED"}):
        findings.append({"severity": "note", "kind": "stopped", "pids": [pid],
                         "message": f"{pname[pid]}({pid}) is STOPPED (SIGSTOP or held by a debugger).",
                         "fix": "Continue it (slay -s SIGCONT) or detach the debugger."})

    states = defaultdict(int)
    for t in threads:
        states[t.state] += 1
    order = {"error": 0, "warning": 1, "note": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    return {"summary": {"processes": len(procs), "threads": len(threads), "states": dict(states),
                        "blocked_edges": sum(len(v) for v in graph.values()),
                        "errors": sum(f["severity"] == "error" for f in findings)},
            "findings": findings, "mermaid": mermaid(graph, procs, pname, findings)}


def mermaid(graph, procs, pname, findings) -> str:
    bad = {p for f in findings if f["kind"] in ("ipc-deadlock", "stalled-server") for p in f.get("pids", [])}
    lines = ["graph LR"]
    involved = set(graph) | {p for v in graph.values() for p in v}
    for p in sorted(involved):
        label = f"{pname.get(p, '?')}<br/>pid {p}"
        if p in procs:
            recv = sum(t.state == "RECEIVE" for t in procs[p])
            label += f"<br/>{recv} RECEIVE / {len(procs[p])} thr"
        lines.append(f'  p{p}["{label}"]')
    for src, dsts in sorted(graph.items()):
        for d in sorted(dsts):
            states = sorted({t.state for t in procs.get(src, []) if _target_pid(t) == d})
            lines.append(f"  p{src} -- {'/'.join(states)} --> p{d}")
    for p in sorted(bad & involved):
        lines.append(f"  style p{p} fill:#fdd,stroke:#c00")
    return "\n".join(lines)


def format_text(rep: dict) -> str:
    s = rep["summary"]
    out = [f"pidin: {s['processes']} processes, {s['threads']} threads, {s['blocked_edges']} send/reply "
           f"dependencies. States: " + ", ".join(f"{k}={v}" for k, v in sorted(s["states"].items()))]
    if not rep["findings"]:
        out.append("No deadlocks, stalled servers or blocking chains found.")
    for f in rep["findings"]:
        out.append(f"\n[{f['severity'].upper()}] {f['kind']}: {f['message']}\n  fix: {f['fix']}")
    out.append("\nMermaid graph (paste into a Markdown file / PR):\n```mermaid\n" + rep["mermaid"] + "\n```")
    return "\n".join(out)
