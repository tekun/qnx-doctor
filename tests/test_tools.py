"""Scaffolds, MCP server, CLI, API index, toolchain/target wrappers (all without QNX SDP)."""

import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from qnx_doctor import apidb, cli, lint, mcp_server, scaffold, target, toolchain
from qnx_doctor.source import mask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEGACY = os.path.join(ROOT, "examples", "legacy71")


# ------------------------------------------------------------------ scaffolds
@pytest.mark.parametrize("kind", ["ipc", "resmgr", "ist"])
def test_scaffold_lints_clean(kind):
    files = scaffold.render(kind, "demo")
    for fn, body in files.items():
        if fn.endswith((".c", ".h")) or fn == "Makefile":
            assert lint.lint_text(body, fn) == [], fn
    assert "gcc_ntox86_64" in files["Makefile"] and "gcc_ntoaarch64le" in files["Makefile"]
    assert "mkqnximage" in files["README.md"]


STUB = ("typedef int rcvid_t, name_attach_t, uint16_t, int32_t, uint64_t, size_t, off_t, resmgr_context_t, "
        "io_read_t, io_write_t, RESMGR_OCB_T, resmgr_connect_funcs_t, resmgr_io_funcs_t, iofunc_attr_t, "
        "dispatch_t, dispatch_context_t, resmgr_attr_t, pthread_t, pthread_attr_t, timer_t, uintptr_t;\n")


@pytest.mark.parametrize("kind", ["ipc", "resmgr", "ist"])
def test_scaffold_is_valid_c(kind):
    """Syntax check with pycparser (QNX headers stubbed); real build = qcc, see PROGRESS notes."""
    c_parser = pytest.importorskip("pycparser.c_parser")
    files = scaffold.render(kind, "demo")
    for fn, body in files.items():
        if not fn.endswith(".c"):
            continue
        src = body.replace('#include "common.h"', files.get("common.h", ""))
        src = "\n".join("" if l.lstrip().startswith("#") else l for l in mask(src)[0].splitlines())
        c_parser.CParser().parse(STUB + src, fn)


def test_scaffold_write_and_refuse_overwrite(tmp_path):
    out = tmp_path / "s"
    written = scaffold.write("ipc", "sensor", str(out))
    assert {os.path.basename(p) for p in written} == {"common.h", "server.c", "client.c", "Makefile", "README.md"}
    with pytest.raises(FileExistsError):
        scaffold.write("ipc", "sensor", str(out))
    with pytest.raises(ValueError):
        scaffold.render("ipc", "Bad-Name")


# ------------------------------------------------------------------ legacy example
def test_legacy_example_report():
    findings, n = lint.lint_paths([LEGACY])
    rules = {f.rule for f in findings}
    assert n == 5
    assert {"QD101", "QD118", "QD105", "QD104", "QD127", "QD122", "QD124", "QD125", "QD126", "QD403"} <= rules
    md = lint.format_markdown(findings, n)
    assert md.startswith("# QNX 8.0 migration report") and "engineer-hours" in md
    sarif = json.loads(lint.format_sarif(findings))
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) == len(findings)
    assert all(r["helpUri"].startswith("https://www.qnx.com/") for r in sarif["runs"][0]["tool"]["driver"]["rules"])


# ------------------------------------------------------------------ MCP
def rpc(method, params=None, mid=1):
    return mcp_server.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})


def call(tool, **args):
    r = rpc("tools/call", {"name": tool, "arguments": args})["result"]
    return r


def test_mcp_initialize_and_lists():
    init = rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
    assert init["serverInfo"]["name"] == "qnx-doctor"
    assert init["capabilities"]["prompts"] == {"listChanged": False}
    tools = {t["name"] for t in rpc("tools/list")["result"]["tools"]}
    assert {"qnx_lint_code", "qnx_fix_code", "qnx_analyze_pidin", "qnx_analyze_slog2", "qnx_scaffold",
            "qnx_explain_build_log", "qnx_api_lookup", "qnx_build", "qnx_migration_report"} <= tools
    prompts = rpc("prompts/list")["result"]["prompts"]
    assert {p["name"] for p in prompts} == {"port-to-qnx8", "triage-target"}
    msg = rpc("prompts/get", {"name": "port-to-qnx8", "arguments": {"path": "src"}})["result"]
    assert "qnx_migration_report on src" in msg["messages"][0]["content"]["text"]
    assert mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert rpc("nope")["error"]["code"] == -32601
    assert rpc("tools/call", {"name": "nope"})["error"]["code"] == -32602


def test_mcp_lint_and_fix_roundtrip():
    code = "void f(void){ int rcvid; napms(3); id = InterruptAttach(4, isr, 0, 0, 0); }"
    r = call("qnx_lint_code", code=code)
    assert not r["isError"]
    rules = {f["rule"] for f in r["structuredContent"]["findings"]}
    assert {"QD118", "QD104", "QD101"} <= rules
    fx = call("qnx_fix_code", code=code)["structuredContent"]
    assert "rcvid_t rcvid" in fx["fixed_code"] and "delay(3)" in fx["fixed_code"]
    assert [f["rule"] for f in fx["remaining"]["findings"]] == ["QD101"]  # needs a real redesign


def test_mcp_errors_are_tool_errors():
    r = call("qnx_lint_path", path="/definitely/not/here")
    assert r["isError"] and "not found" in r["content"][0]["text"]
    r = call("qnx_analyze_pidin")
    assert r["isError"]
    r = call("qnx_lint_code", code="x", bogus=1)
    assert r["isError"] and "unknown argument" in r["content"][0]["text"]
    r = call("qnx_lint_code")
    assert r["isError"] and "missing" in r["content"][0]["text"]


def test_mcp_scaffold_and_analyzers():
    files = call("qnx_scaffold", kind="resmgr", name="leds")["structuredContent"]["files"]
    assert "leds_read" in files["resmgr.c"]
    pid = call("qnx_analyze_pidin", text=open(os.path.join(ROOT, "tests/fixtures/pidin_deadlock.txt")).read())
    assert pid["structuredContent"]["summary"]["errors"] == 2
    api = call("qnx_api_lookup", query="InterruptAttach")["structuredContent"]["results"][0]
    assert api["status"] == "removed" and "InterruptAttachThread" in api["replacement"]


def test_mcp_stdio_transport():
    reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "qnx_explain_rule", "arguments": {"rule_id": "qd118"}}}]
    p = subprocess.run([sys.executable, "-m", "qnx_doctor", "mcp"], input="\n".join(map(json.dumps, reqs)) + "\n",
                       capture_output=True, text=True, cwd=ROOT, timeout=60)
    lines = [json.loads(l) for l in p.stdout.splitlines() if l.strip()]
    assert [l["id"] for l in lines] == [1, 2]
    assert lines[0]["result"]["protocolVersion"] == "2024-11-05"
    assert lines[1]["result"]["structuredContent"]["name"] == "rcvid-int"


# ------------------------------------------------------------------ API index
def test_api_lookup():
    assert apidb.lookup("MsgReceive")[0]["name"] == "MsgReceive"
    assert apidb.lookup("msgreceive()")[0]["docs"].endswith("/m/msgreceive.html")
    assert apidb.lookup("napms")[0]["replacement"] == "delay()"
    assert any(r["name"] == "InterruptWait" for r in apidb.lookup("interrupt", limit=20))
    assert apidb.lookup("") == []


# ------------------------------------------------------------------ toolchain / target (mocked)
def test_toolchain_not_installed():
    st = toolchain.status(env={}, which=lambda _: None)
    assert not st["ready"] and "QNX Everywhere" in st["hint"]
    res = toolchain.build(".", env={}, which=lambda _: None)
    assert not res["ok"] and res["command"] == ""


def test_toolchain_build_invocation(tmp_path):
    seen = {}

    def runner(argv, **kw):
        seen["argv"] = argv
        return SimpleNamespace(returncode=1, stdout="", stderr="a.c:3:5: error: implicit declaration of "
                                                                  "function 'itoa'\n")
    env = {"QNX_HOST": "/h", "QNX_TARGET": "/t"}
    which = lambda n: f"/usr/bin/{n}"  # noqa: E731
    res = toolchain.build(str(tmp_path / "a.c"), arch="aarch64le", runner=runner, env=env, which=which)
    assert seen["argv"][:2] == ["qcc", "-Vgcc_ntoaarch64le"]
    assert not res["ok"] and "itoa" in res["log"]
    toolchain.build(str(tmp_path), runner=runner, env=env, which=which)
    assert seen["argv"][-1] == "ARCH=x86_64"


def test_target_allow_list_and_ssh_argv():
    seen = {}

    def runner(argv, **kw):
        seen["argv"] = argv
        return SimpleNamespace(returncode=0, stdout="pidin output", stderr="")
    assert target.run_on_target("root@10.0.2.15", "pidin", runner=runner) == "pidin output"
    assert seen["argv"][-2:] == ["root@10.0.2.15", "pidin"] and "BatchMode=yes" in seen["argv"]
    with pytest.raises(ValueError):
        target.run_on_target("root@10.0.2.15", "rm -rf /", runner=runner)
    with pytest.raises(ValueError):
        target.run_on_target("root@host;reboot", "pidin", runner=runner)


# ------------------------------------------------------------------ CLI
def run_cli(*args, stdin=None, capsys=None):
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    try:
        code = cli.main(list(args))
    finally:
        sys.stdin = sys.__stdin__
    return code


def test_cli_lint_exit_codes(capsys, tmp_path):
    assert run_cli("lint", LEGACY) == 1
    out = capsys.readouterr().out
    assert "QD101" in out and "finding(s)" in out
    clean = tmp_path / "ok.c"
    clean.write_text("int main(void){ return 0; }\n")
    assert run_cli("lint", str(clean)) == 0
    capsys.readouterr()
    assert run_cli("lint", LEGACY, "--fail-on", "never", "-f", "json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["errors"] >= 8


def test_cli_fix_write(tmp_path, capsys):
    f = tmp_path / "a.c"
    f.write_text("void g(void){ int rcvid; napms(1); }\n")
    assert run_cli("fix", str(f)) == 0
    assert "+void g(void){ rcvid_t rcvid; delay(1); }" in capsys.readouterr().out
    assert "napms" in f.read_text()  # dry-run by default
    run_cli("fix", str(f), "--write")
    assert f.read_text() == "void g(void){ rcvid_t rcvid; delay(1); }\n"


def test_cli_new_pidin_slog_buildlog_api_rules(tmp_path, capsys):
    assert run_cli("new", "ist", "uart", "-o", str(tmp_path / "uart")) == 0
    assert (tmp_path / "uart" / "driver.c").exists()
    assert run_cli("pidin", os.path.join(ROOT, "tests/fixtures/pidin_deadlock.txt")) == 1
    assert run_cli("pidin", "-", "-f", "mermaid", stdin=open(os.path.join(ROOT, "tests/fixtures/pidin_healthy.txt")).read()) == 0
    assert run_cli("slog2", os.path.join(ROOT, "tests/fixtures/slog2_crash.txt")) == 1
    assert run_cli("buildlog", os.path.join(ROOT, "tests/fixtures/qcc_build.log")) == 1
    assert run_cli("api", "ThreadCtl") == 0
    assert run_cli("rules") == 0
    assert run_cli("rules", "QD201") == 0
    out = capsys.readouterr().out
    assert "graph LR" in out and "QD201" in out


def test_ported_example_is_clean_and_valid_c():
    findings, n = lint.lint_paths([os.path.join(ROOT, "examples", "ported80")])
    assert n == 5 and findings == []
    c_parser = pytest.importorskip("pycparser.c_parser")
    stub = STUB.replace("uintptr_t;", "uintptr_t, uint8_t, pthread_mutexattr_t, pthread_mutex_t;")
    for fn in ("sensor_server.c", "sensor_client.c", "irq_driver.c", "devnull_resmgr.c"):
        body = open(os.path.join(ROOT, "examples", "ported80", fn), encoding="utf-8").read()
        src = "\n".join("" if l.lstrip().startswith("#") else l for l in mask(body)[0].splitlines())
        c_parser.CParser().parse(stub + src, fn)
