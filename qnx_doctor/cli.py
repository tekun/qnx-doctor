"""qnx-doctor command line.

  qnx-doctor lint PATH...        QNX 8.0 migration + IPC/IST/resmgr checks (text/json/sarif/md)
  qnx-doctor fix PATH... [--write] apply mechanical fixes (default: print a diff)
  qnx-doctor report PATH... -o migration.md
  qnx-doctor pidin [FILE|-] | --ssh user@host     deadlock / blocking-chain analysis
  qnx-doctor slog2 [FILE|-] | --ssh user@host     log triage (crashes, missing libs, abilities)
  qnx-doctor buildlog [FILE|-]  | build PATH      explain qcc/ld errors (build needs QNX SDP)
  qnx-doctor new {ipc,resmgr,ist} NAME [-o DIR]   QNX 8.0-correct project skeletons
  qnx-doctor api QUERY                            QNX 8.0 API index (status, header, docs)
  qnx-doctor rules [ID]                           list / explain rules
  qnx-doctor mcp                                  run as an MCP server (stdio) for Claude/Cursor
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__


def _read(path: str | None) -> str:
    if not path or path == "-":
        return sys.stdin.read()
    return open(path, encoding="utf-8", errors="replace").read()


def _emit(text: str, out: str | None) -> None:
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text + ("\n" if not text.endswith("\n") else ""))
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text + ("\n" if not text.endswith("\n") else ""))


def _csv(v: str | None) -> set[str] | None:
    return {x.strip().upper() if x.strip().upper().startswith("QD") else x.strip()
            for x in v.split(",") if x.strip()} if v else None


def cmd_lint(a) -> int:
    from . import lint
    findings, n = lint.lint_paths(a.paths, select=_csv(a.select), ignore=_csv(a.ignore))
    fmt = a.format
    if fmt == "json":
        _emit(lint.format_json(findings), a.output)
    elif fmt == "sarif":
        _emit(lint.format_sarif(findings), a.output)
    elif fmt == "md":
        _emit(lint.format_markdown(findings, n), a.output)
    else:
        _emit(lint.format_text(findings, color=sys.stdout.isatty() and not a.output), a.output)
    if n == 0:
        print("qnx-doctor: no C/C++ or build files found", file=sys.stderr)
    fail = {"error": ("error",), "warning": ("error", "warning"), "never": ()}[a.fail_on]
    return 1 if any(f.severity in fail for f in findings) else 0


def cmd_report(a) -> int:
    a.format, a.fail_on = "md", "never"
    return cmd_lint(a)


def cmd_fix(a) -> int:
    from . import lint
    total = 0
    for fp in lint.iter_files(a.paths):
        old = open(fp, encoding="utf-8", errors="replace").read()
        new, applied = lint.fix_text(old, fp.replace("\\", "/"))
        if not applied:
            continue
        total += 1
        if a.write:
            with open(fp, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            print(f"fixed {fp}: {', '.join(applied)}", file=sys.stderr)
        else:
            sys.stdout.write(lint.unified_diff(old, new, fp.replace("\\", "/")))
    if total == 0:
        print("qnx-doctor: nothing to auto-fix", file=sys.stderr)
    elif not a.write:
        print(f"\n# {total} file(s) can be fixed; re-run with --write to apply", file=sys.stderr)
    return 0


def _collect(a, command: str) -> str:
    if getattr(a, "ssh", None):
        from .target import run_on_target
        return run_on_target(a.ssh, command, port=a.port)
    return _read(a.file)


def cmd_pidin(a) -> int:
    from . import pidin
    rep = pidin.analyze(_collect(a, "pidin"))
    if a.format == "json":
        _emit(json.dumps(rep, indent=2), a.output)
    elif a.format == "mermaid":
        _emit(rep["mermaid"], a.output)
    else:
        _emit(pidin.format_text(rep), a.output)
    return 1 if any(f["severity"] == "error" for f in rep["findings"]) else 0


def cmd_slog2(a) -> int:
    from . import slog2
    rep = slog2.analyze(_collect(a, "slog2info"))
    _emit(json.dumps(rep, indent=2) if a.format == "json" else slog2.format_text(rep), a.output)
    return 1 if rep["summary"].get("crashes") else 0


def cmd_buildlog(a) -> int:
    from . import buildlog
    rep = buildlog.analyze(_read(a.file))
    _emit(json.dumps(rep, indent=2) if a.format == "json" else buildlog.format_text(rep), a.output)
    return 1 if rep["summary"]["errors"] else 0


def cmd_build(a) -> int:
    from . import buildlog, toolchain
    res = toolchain.build(a.path, arch=a.arch, target=a.target)
    print(res["log"] if a.verbose else "", end="")
    rep = buildlog.analyze(res["log"])
    print(buildlog.format_text(rep))
    print(f"\nbuild {'OK' if res['ok'] else 'FAILED'} ({res['command']})")
    return 0 if res["ok"] else 1


def cmd_new(a) -> int:
    from . import scaffold
    out = a.output or a.name
    files = scaffold.write(a.kind, a.name, out, arch=a.arch)
    for f in files:
        print(f"created {f}")
    print(f"\nnext: cd {out} && source $QNX_SDP/qnxsdp-env.sh && make   (see README.md in {out})")
    return 0


def cmd_api(a) -> int:
    from . import apidb
    res = apidb.lookup(a.query, limit=a.limit)
    if a.fetch and res:
        res[0]["live_doc"] = apidb.fetch_doc(res[0]["name"])
    if a.format == "json":
        print(json.dumps(res, indent=2))
    else:
        for r in res:
            print(f"{r['name']}  [{r['status']}]  {r['header']}  ({r['library']})")
            print(f"    {r['summary']}")
            if r.get("replacement"):
                print(f"    -> replacement: {r['replacement']}")
            print(f"    {r['docs']}")
            if r.get("live_doc"):
                print("\n" + r["live_doc"]["text"][:3000])
        if not res:
            print("no match")
    return 0


def cmd_rules(a) -> int:
    from . import lint
    if a.id:
        print(json.dumps(lint.explain_rule(a.id), indent=2))
    else:
        for r in lint.list_rules():
            print(f"{r['id']}  {r['severity']:<7} {r['category']:<10} {r['name']}"
                  f"{'  [autofix]' if r['autofix'] else ''}{'  (build files)' if r['applies_to'] == 'build' else ''}")
    return 0


def cmd_mcp(a) -> int:
    from .mcp_server import main as mcp_main
    mcp_main(["--sdk"] if a.sdk else [])
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="qnx-doctor", description="QNX SDP 8.0 migration linter, IPC checker "
                                "and runtime triage. Host tool: runs on Windows/macOS/Linux.")
    p.add_argument("--version", action="version", version=f"qnx-doctor {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def lint_args(sp):
        sp.add_argument("paths", nargs="+")
        sp.add_argument("--select", help="comma list of rule ids/prefixes/categories (e.g. QD1,ipc)")
        sp.add_argument("--ignore", help="comma list of rule ids/prefixes/categories to skip")
        sp.add_argument("-o", "--output")

    sp = sub.add_parser("lint", help="check sources and build files")
    lint_args(sp)
    sp.add_argument("-f", "--format", choices=["text", "json", "sarif", "md"], default="text")
    sp.add_argument("--fail-on", choices=["error", "warning", "never"], default="error")
    sp.set_defaults(fn=cmd_lint)

    sp = sub.add_parser("report", help="Markdown QNX 8.0 migration report")
    lint_args(sp)
    sp.set_defaults(fn=cmd_report)

    sp = sub.add_parser("fix", help="apply mechanical QNX 8.0 fixes")
    sp.add_argument("paths", nargs="+")
    sp.add_argument("--write", action="store_true", help="rewrite files in place (default: show diff)")
    sp.set_defaults(fn=cmd_fix)

    for name, helptext, fmts in (("pidin", "analyze pidin output", ["text", "json", "mermaid"]),
                                 ("slog2", "analyze slog2info output", ["text", "json"])):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("file", nargs="?", default="-")
        sp.add_argument("--ssh", help="collect live from a QNX target, e.g. root@192.168.122.10")
        sp.add_argument("--port", type=int, default=22)
        sp.add_argument("-f", "--format", choices=fmts, default="text")
        sp.add_argument("-o", "--output")
        sp.set_defaults(fn=cmd_pidin if name == "pidin" else cmd_slog2)

    sp = sub.add_parser("buildlog", help="explain a qcc/make build log")
    sp.add_argument("file", nargs="?", default="-")
    sp.add_argument("-f", "--format", choices=["text", "json"], default="text")
    sp.add_argument("-o", "--output")
    sp.set_defaults(fn=cmd_buildlog)

    sp = sub.add_parser("build", help="build with the QNX toolchain and explain errors (needs QNX SDP 8.0)")
    sp.add_argument("path")
    sp.add_argument("--arch", default="x86_64", choices=["x86_64", "aarch64le"])
    sp.add_argument("--target", help="make target")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(fn=cmd_build)

    sp = sub.add_parser("new", help="create a QNX 8.0 project skeleton")
    sp.add_argument("kind", choices=["ipc", "resmgr", "ist"])
    sp.add_argument("name")
    sp.add_argument("-o", "--output")
    sp.add_argument("--arch", default="x86_64", choices=["x86_64", "aarch64le"])
    sp.set_defaults(fn=cmd_new)

    sp = sub.add_parser("api", help="look up a QNX 8.0 API")
    sp.add_argument("query")
    sp.add_argument("--limit", type=int, default=5)
    sp.add_argument("--fetch", action="store_true", help="also fetch the live page from qnx.com")
    sp.add_argument("-f", "--format", choices=["text", "json"], default="text")
    sp.set_defaults(fn=cmd_api)

    sp = sub.add_parser("rules", help="list rules or explain one")
    sp.add_argument("id", nargs="?")
    sp.set_defaults(fn=cmd_rules)

    sp = sub.add_parser("mcp", help="run the MCP server on stdio")
    sp.add_argument("--sdk", action="store_true", help="use the official `mcp` SDK if installed")
    sp.set_defaults(fn=cmd_mcp)

    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except BrokenPipeError:
        return 0
    except (OSError, RuntimeError, KeyError, ValueError) as e:
        print(f"qnx-doctor: error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
