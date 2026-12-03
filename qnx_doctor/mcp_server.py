"""QNX Doctor as an MCP server (stdio), for Claude Code, Claude Desktop, Cursor, VS Code...

The default transport is a dependency-free implementation of MCP over stdio
(newline-delimited JSON-RPC 2.0: initialize, ping, tools/list, tools/call, prompts/list,
prompts/get). `--sdk` serves the same tools through the official `mcp` SDK if installed.

    claude mcp add qnx-doctor -- python -m qnx_doctor mcp
"""

from __future__ import annotations

import json
import os
import sys
import traceback

from . import __version__, apidb, buildlog, lint, pidin, scaffold, slog2, target, toolchain

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "qnx-doctor", "title": "QNX Doctor", "version": __version__}
INSTRUCTIONS = (
    "Tools for developing software for QNX OS 8.0 (QNX SDP 8.0). Use qnx_lint_code / qnx_lint_path after "
    "writing or porting QNX C/C++ code and fix every error before building; qnx_fix_code applies mechanical "
    "8.0 migrations. Use qnx_scaffold to start message-passing servers, resource managers or interrupt "
    "threads from 8.0-correct templates. Use qnx_explain_build_log on qcc output, qnx_analyze_pidin and "
    "qnx_analyze_slog2 on target output (or pass ssh_target to collect it live). qnx_api_lookup tells "
    "whether an API exists in 8.0 and links the official docs. Cite the docs URLs you are given."
)

RO = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
RO_NET = dict(RO, openWorldHint=True)
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}

MAX_FINDINGS = 200


class ToolError(Exception):
    pass


def _findings_payload(findings, files=None):
    return {"summary": lint.summary(findings), "files_scanned": files,
            "findings": [f.to_dict() for f in findings[:MAX_FINDINGS]],
            "truncated": len(findings) > MAX_FINDINGS}


def t_lint_code(code: str, filename: str = "snippet.c", select: str = "") -> dict:
    sel = {s.strip() for s in select.split(",") if s.strip()} or None
    return _findings_payload(lint.lint_text(code, filename, select=sel))


def t_lint_path(path: str, select: str = "") -> dict:
    if not os.path.exists(path):
        raise ToolError(f"path not found: {path}")
    sel = {s.strip() for s in select.split(",") if s.strip()} or None
    findings, n = lint.lint_paths([path], select=sel)
    return _findings_payload(findings, n)


def t_fix_code(code: str, filename: str = "snippet.c") -> dict:
    new, applied = lint.fix_text(code, filename)
    remaining = lint.lint_text(new, filename)
    return {"fixed_code": new, "applied_rules": applied, "diff": lint.unified_diff(code, new, filename),
            "remaining": _findings_payload(remaining)}


def t_migration_report(path: str) -> dict:
    if not os.path.exists(path):
        raise ToolError(f"path not found: {path}")
    findings, n = lint.lint_paths([path])
    return {"markdown": lint.format_markdown(findings, n), "summary": lint.summary(findings)}


def t_explain_rule(rule_id: str) -> dict:
    try:
        return lint.explain_rule(rule_id)
    except KeyError:
        raise ToolError(f"unknown rule {rule_id}; rules: {', '.join(r['id'] for r in lint.list_rules())}")


def t_explain_build_log(log: str) -> dict:
    return buildlog.analyze(log)


def _text_or_target(text: str, ssh_target: str, command: str) -> str:
    if ssh_target:
        return target.run_on_target(ssh_target, command)
    if not text.strip():
        raise ToolError(f"pass the `{command}` output as text, or an ssh_target to collect it live")
    return text


def t_analyze_pidin(text: str = "", ssh_target: str = "") -> dict:
    return pidin.analyze(_text_or_target(text, ssh_target, "pidin"))


def t_analyze_slog2(text: str = "", ssh_target: str = "") -> dict:
    return slog2.analyze(_text_or_target(text, ssh_target, "slog2info"))


def t_scaffold(kind: str, name: str, output_dir: str = "", arch: str = "x86_64") -> dict:
    try:
        if output_dir:
            return {"written": scaffold.write(kind, name, output_dir, arch)}
        return {"files": scaffold.render(kind, name, arch)}
    except (ValueError, FileExistsError) as e:
        raise ToolError(str(e))


def t_api_lookup(query: str, fetch_live: bool = False) -> dict:
    res = apidb.lookup(query)
    if fetch_live and res:
        res[0]["live_doc"] = apidb.fetch_doc(res[0]["name"])
    return {"results": res, "note": "" if res else "Not in the curated index; try fetch_live with an exact "
                                                    "function name or search the QNX 8.0 C Library Reference."}


def t_toolchain_status() -> dict:
    return toolchain.status()


def t_build(path: str, arch: str = "x86_64") -> dict:
    res = toolchain.build(path, arch=arch)
    res["explained"] = buildlog.analyze(res["log"])
    res["log"] = res["log"][-6000:]
    return res


def _s(desc, **extra):
    return {"type": "string", "description": desc, **extra}


TOOLS = {
    "qnx_lint_code": {"fn": t_lint_code, "annotations": RO,
                      "description": "Check C/C++ source (or a Makefile/buildfile when filename says so) for QNX 8.0 "
                                     "migration problems and QNX-specific bugs (message passing, interrupts, "
                                     "resource managers, RT scheduling). Returns findings with fixes and doc links.",
                      "inputSchema": {"type": "object", "properties": {
                          "code": _s("source text"),
                          "filename": _s("file name; decides C vs build-file rules", default="snippet.c"),
                          "select": _s("optional comma list of rule ids/prefixes/categories")},
                          "required": ["code"]}},
    "qnx_lint_path": {"fn": t_lint_path, "annotations": RO,
                      "description": "Lint a file or directory tree (C/C++ sources, Makefiles, buildfiles) for QNX 8.0.",
                      "inputSchema": {"type": "object", "properties": {
                          "path": _s("file or directory"), "select": _s("optional rule filter")},
                          "required": ["path"]}},
    "qnx_fix_code": {"fn": t_fix_code, "annotations": RO,
                     "description": "Apply mechanical QNX 8.0 migrations (rcvid_t, napms->delay, _RESMGR_ERRNO, "
                                    "_NTO_TCTL_IO_LEVEL, -std=c++17, -lmq...) to source text; returns fixed code, "
                                    "diff and the findings that still need a human/AI fix.",
                     "inputSchema": {"type": "object", "properties": {
                         "code": _s("source text"), "filename": _s("file name", default="snippet.c")},
                         "required": ["code"]}},
    "qnx_migration_report": {"fn": t_migration_report, "annotations": RO,
                             "description": "Markdown QNX 7.x -> 8.0 migration report for a code base, with effort "
                                            "estimate and per-rule fixes.",
                             "inputSchema": {"type": "object", "properties": {"path": _s("directory")},
                                             "required": ["path"]}},
    "qnx_explain_rule": {"fn": t_explain_rule, "annotations": RO,
                         "description": "Explain a qnx-doctor rule (QD101...).",
                         "inputSchema": {"type": "object", "properties": {"rule_id": _s("e.g. QD118")},
                                         "required": ["rule_id"]}},
    "qnx_explain_build_log": {"fn": t_explain_build_log, "annotations": RO,
                              "description": "Explain qcc/q++/ld/make errors with QNX 8.0 specific causes (removed "
                                             "APIs, libsocket/libm/libfsnotify, 32-bit targets, C++17, env setup).",
                              "inputSchema": {"type": "object", "properties": {"log": _s("build output")},
                                              "required": ["log"]}},
    "qnx_analyze_pidin": {"fn": t_analyze_pidin, "annotations": RO_NET,
                          "description": "Find message-passing deadlocks, stalled servers, blocking chains and mutex "
                                         "problems in `pidin` output; returns findings and a Mermaid graph.",
                          "inputSchema": {"type": "object", "properties": {
                              "text": _s("pidin output"),
                              "ssh_target": _s("optional user@host of a QNX target to collect pidin live")}}},
    "qnx_analyze_slog2": {"fn": t_analyze_slog2, "annotations": RO_NET,
                          "description": "Triage `slog2info` output: crashes (signal/code decoded), missing libraries, "
                                         "missing abilities, removed APIs, repeated errors.",
                          "inputSchema": {"type": "object", "properties": {
                              "text": _s("slog2info output"),
                              "ssh_target": _s("optional user@host to collect slog2info live")}}},
    "qnx_scaffold": {"fn": t_scaffold, "annotations": WRITE,
                     "description": "Generate a QNX 8.0-correct project: 'ipc' (name_attach server+client with "
                                    "registered events), 'resmgr' (/dev/<name> resource manager) or 'ist' "
                                    "(interrupt service thread driver). Returns files, or writes them to output_dir.",
                     "inputSchema": {"type": "object", "properties": {
                         "kind": _s("template", enum=["ipc", "resmgr", "ist"]),
                         "name": _s("lowercase C identifier"),
                         "output_dir": _s("optional directory to write into (must not contain the files)"),
                         "arch": _s("target", enum=["x86_64", "aarch64le"], default="x86_64")},
                         "required": ["kind", "name"]}},
    "qnx_api_lookup": {"fn": t_api_lookup, "annotations": RO_NET,
                       "description": "Look up a QNX API: header, library, 8.0 status (ok/removed/deprecated) with "
                                      "replacement, and the official QNX 8.0 doc URL. fetch_live downloads the page.",
                       "inputSchema": {"type": "object", "properties": {
                           "query": _s("function name or words"),
                           "fetch_live": {"type": "boolean", "default": False}}, "required": ["query"]}},
    "qnx_toolchain_status": {"fn": t_toolchain_status, "annotations": RO,
                             "description": "Report whether QNX SDP 8.0 (qcc, QNX_HOST, QNX_TARGET) is available.",
                             "inputSchema": {"type": "object", "properties": {}}},
    "qnx_build": {"fn": t_build, "annotations": WRITE,
                  "description": "Build a directory (make) or a single .c/.cpp file with qcc for QNX 8.0 and "
                                 "explain the errors. Requires QNX SDP 8.0 on the host.",
                  "inputSchema": {"type": "object", "properties": {
                      "path": _s("directory with Makefile, or source file"),
                      "arch": _s("target", enum=["x86_64", "aarch64le"], default="x86_64")},
                      "required": ["path"]}},
}

PROMPTS = {
    "port-to-qnx8": {
        "description": "Port a QNX 7.x source tree to QNX OS 8.0 with a lint -> fix -> build loop.",
        "arguments": [{"name": "path", "description": "directory to port", "required": True}],
        "text": ("Port the code in {path} to QNX OS 8.0.\n"
                 "1. Call qnx_migration_report on {path} and summarize the plan.\n"
                 "2. For each file with findings, call qnx_fix_code for the mechanical fixes, then fix the "
                 "remaining findings by hand following each finding's `fix` and docs (e.g. ISR -> "
                 "InterruptAttachThread IST, MsgRegisterEvent for events, PTHREAD_PROCESS_SHARED).\n"
                 "3. Re-run qnx_lint_path until there are no errors.\n"
                 "4. If qnx_toolchain_status is ready, call qnx_build and iterate on qnx_explain_build_log output.\n"
                 "5. Report what changed per file and anything that needs testing on target."),
    },
    "triage-target": {
        "description": "Diagnose a misbehaving QNX 8.0 system from pidin + slog2info.",
        "arguments": [{"name": "ssh_target", "description": "user@host of the QNX target", "required": True}],
        "text": ("Diagnose the QNX target {ssh_target}: call qnx_analyze_pidin and qnx_analyze_slog2 with "
                 "ssh_target={ssh_target}. Correlate blocked processes with log errors, explain the most likely "
                 "root cause, and propose concrete code or configuration fixes. Include the Mermaid graph."),
    },
}


def _log(msg: str) -> None:
    print(f"[qnx-doctor] {msg}", file=sys.stderr, flush=True)


def _tool_list() -> list[dict]:
    return [{"name": n, "title": n.replace("_", " "), "description": s["description"],
             "inputSchema": s["inputSchema"], "annotations": s["annotations"]} for n, s in TOOLS.items()]


def _call_tool(params: dict) -> dict:
    name = params.get("name")
    args = params.get("arguments") or {}
    spec = TOOLS.get(name)
    if spec is None:
        raise KeyError(name)
    unknown = set(args) - set(spec["inputSchema"]["properties"])
    try:
        if unknown:
            raise ToolError(f"unknown argument(s): {sorted(unknown)}")
        missing = [r for r in spec["inputSchema"].get("required", []) if r not in args]
        if missing:
            raise ToolError(f"missing argument(s): {missing}")
        result = spec["fn"](**args)
    except Exception as e:  # reported to the model, not as a protocol error
        _log(f"tool {name} failed: {e}")
        return {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            "structuredContent": result, "isError": False}


def _get_prompt(params: dict) -> dict:
    p = PROMPTS.get(params.get("name"))
    if p is None:
        raise KeyError(params.get("name"))
    args = params.get("arguments") or {}
    text = p["text"]
    for a in p["arguments"]:
        text = text.replace("{" + a["name"] + "}", str(args.get(a["name"], f"<{a['name']}>")))
    return {"description": p["description"], "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}


def handle(msg: dict) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None
    params = msg.get("params") or {}
    try:
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if asked in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0],
                      "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                      "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _tool_list()}
        elif method == "tools/call":
            try:
                result = _call_tool(params)
            except KeyError:
                return {"jsonrpc": "2.0", "id": mid,
                        "error": {"code": -32602, "message": f"Unknown tool: {params.get('name')}"}}
        elif method == "prompts/list":
            result = {"prompts": [{"name": n, "description": p["description"], "arguments": p["arguments"]}
                                  for n, p in PROMPTS.items()]}
        elif method == "prompts/get":
            try:
                result = _get_prompt(params)
            except KeyError:
                return {"jsonrpc": "2.0", "id": mid,
                        "error": {"code": -32602, "message": f"Unknown prompt: {params.get('name')}"}}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    except Exception as e:
        _log(traceback.format_exc())
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve_stdio() -> None:
    _log(f"stdio server v{__version__} ready ({len(TOOLS)} tools)")
    stdin = sys.stdin.buffer if hasattr(sys.stdin, "buffer") else sys.stdin
    for raw in stdin:
        line = (raw.decode("utf-8") if isinstance(raw, bytes) else raw).strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if isinstance(msg, list):
                resp = [r for r in (handle(m) for m in msg) if r is not None] or None
            else:
                resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def serve_sdk() -> None:
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore
    except ImportError:
        _log("official SDK not installed: pip install mcp  (falling back to the stdlib transport)")
        return serve_stdio()
    app = FastMCP("qnx-doctor", instructions=INSTRUCTIONS)
    for name, spec in TOOLS.items():
        app.add_tool(spec["fn"], name=name, description=spec["description"])
    app.run()


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    serve_sdk() if "--sdk" in argv else serve_stdio()


if __name__ == "__main__":
    main()
