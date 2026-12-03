"""pidin / slog2 / build-log analyzers on recorded fixtures (no QNX target needed)."""

import os

from qnx_doctor import buildlog, pidin, slog2

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def read(name):
    return open(os.path.join(FIX, name), encoding="utf-8").read()


# ---------------------------------------------------------------- pidin
def test_pidin_parse_counts():
    threads = pidin.parse(read("pidin_deadlock.txt"))
    assert len(threads) == 24
    t = next(t for t in threads if t.pid == 45061 and t.tid == 2)
    assert (t.state, t.blocked, t.prio, t.policy) == ("MUTEX", "45061-01 #1", 12, "r")


def test_pidin_finds_deadlock_stall_chain_mutex_and_zombies():
    rep = pidin.analyze(read("pidin_deadlock.txt"))
    kinds = [f["kind"] for f in rep["findings"]]
    dl = next(f for f in rep["findings"] if f["kind"] == "ipc-deadlock")
    assert sorted(dl["pids"]) == [45060, 45061]
    stalled = [f for f in rep["findings"] if f["kind"] == "stalled-server"]
    assert [f["pids"] for f in stalled] == [[45063]]  # deadlocked pids are not double-reported
    assert stalled[0]["severity"] == "error"  # clients are SEND-blocked
    chains = [f["pids"] for f in rep["findings"] if f["kind"] == "long-chain"]
    assert [45064, 45065, 45066, 45067] in chains
    assert kinds.count("mutex-held-across-ipc") == 2
    assert "unjoined-threads" in kinds
    assert rep["summary"]["errors"] == 2
    assert "p45060 -- REPLY --> p45061" in rep["mermaid"]


def test_pidin_healthy_system_is_clean():
    rep = pidin.analyze(read("pidin_healthy.txt"))
    assert rep["findings"] == []
    assert rep["summary"]["processes"] == 6


def test_pidin_mutex_cycle():
    text = """\
     pid tid name      prio STATE       Blocked
     100   1 app        10r MUTEX       100-02 #1
     100   2 app        10r MUTEX       100-01 #1
     100   3 app        10r RECEIVE     1
"""
    rep = pidin.analyze(text)
    md = [f for f in rep["findings"] if f["kind"] == "mutex-deadlock"]
    assert md and set(md[0]["threads"]) == {"100-1", "100-2"}


def test_pidin_server_missing_from_listing():
    text = "  10   1 client 10r REPLY 999\n"
    rep = pidin.analyze(text)
    assert rep["findings"][0]["kind"] == "dead-server"


# ---------------------------------------------------------------- slog2
def test_slog2_parse_variants():
    e = slog2.parse(read("slog2_severity.txt"))
    assert e[0]["tid"] == 1 and e[0]["code"] == 0 and e[0]["severity"] == 5
    assert e[0]["message"] == "200 pulses in private pulse pool"
    assert e[1]["severity"] == 2
    assert e[2]["time"] == "4511797920.029" and e[2]["severity"] == 2 and e[2]["pid"] == 5001


def test_slog2_default_format_keeps_leading_number_in_message():
    e = slog2.parse("Dec 21 21:12:00.029   server_monitor.4104   events*       0                    "
                    "200 pulses in private pulse pool\n")
    assert e[0]["code"] == 0 and e[0]["severity"] is None
    assert e[0]["message"] == "200 pulses in private pulse pool"
    assert e[0]["buffer"] == "events"


def test_slog2_triage():
    rep = slog2.analyze(read("slog2_crash.txt"))
    by_kind = {i["kind"]: i for i in rep["issues"]}
    crash = by_kind["crash"]
    assert crash["process"] == "sensor_server" and crash["pid"] == 45070
    assert "SEGV_MAPERR" in crash["message"] and "format_value+0x1b" in crash["message"]
    assert by_kind["missing-library"]["message"].startswith("Shared library libscreen_legacy.so.1")
    assert by_kind["interrupt-attach"]["process"] == "uart_drv"
    assert by_kind["mmap-device"]["severity"] == "error"
    assert by_kind["no-space"]["count"] == 3
    assert by_kind["name-open"]["count"] == 2
    assert rep["summary"]["crashes"] == 1
    assert rep["top_repeated"][0]["count"] == 3


# ---------------------------------------------------------------- build log
def test_buildlog_explains_qnx8_errors():
    rep = buildlog.analyze(read("qcc_build.log"))
    by_sym = {i["symbol"]: i for i in rep["issues"]}
    assert "InterruptAttachThread" in by_sym["InterruptAttach"]["explanation"]
    assert "ISR-era" in by_sym["_NTO_INTR_FLAGS_TRK_MSK"]["explanation"]
    assert "snprintf" in by_sym["itoa"]["explanation"]
    assert "delay" in by_sym["napms"]["explanation"]
    assert "unique_ptr" in by_sym["auto_ptr"]["explanation"]
    assert "-lsocket" in by_sym["socket"]["explanation"]
    assert "-lfsnotify" in by_sym["inotify_init"]["explanation"]
    assert "remove -lmq" in by_sym["-lmq"]["explanation"]
    assert rep["summary"]["errors"] >= 8


def test_buildlog_environment_problems():
    rep = buildlog.analyze("bash: qcc: command not found\nfoo.c:1:10: fatal error: sys/neutrino.h: No such file "
                           "or directory\n")
    text = " ".join(i["explanation"] for i in rep["issues"])
    assert "qnxsdp-env" in text and "host compiler" in text


def test_buildlog_clean():
    rep = buildlog.analyze("qcc -Vgcc_ntox86_64 -o app app.c\n")
    assert rep["summary"] == {"errors": 0, "warnings": 0, "explained": 0}
