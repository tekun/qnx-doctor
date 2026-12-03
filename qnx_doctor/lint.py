"""Rule engine, autofix and report formatters (text, JSON, SARIF 2.1.0, Markdown)."""

from __future__ import annotations

import difflib
import json
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass

from . import __version__
from .rules import RULES, RULES_BY_ID, Rule
from .source import Source, is_build_file, is_c_file

SEV_ORDER = {"error": 0, "warning": 1, "note": 2}
SKIP_DIRS = {".git", "build", "node_modules", "__pycache__", ".venv", "venv", "out"}
_SUPPRESS_RX = re.compile(r"qnx-doctor:\s*ignore(?:\[([\w,\s]+)\])?")


@dataclass
class Finding:
    rule: str
    name: str
    severity: str
    category: str
    path: str
    line: int
    col: int
    message: str
    fix: str
    docs: list[str]
    snippet: str
    fixable: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _suppressed(src: Source, line: int, rule_id: str) -> bool:
    for ln in (line, line - 1):
        text = src.line_text(ln)
        if ln != line and not text.lstrip().startswith(("//", "/*", "#")):
            continue  # a previous-line suppression must be a comment-only line
        m = _SUPPRESS_RX.search(text)
        if m and (not m.group(1) or rule_id in [x.strip() for x in m.group(1).split(",")]):
            return True
    return False


def lint_source(src: Source, select: set[str] | None = None, ignore: set[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, int]] = set()
    for r in RULES:
        if r.applies_to != src.kind:
            continue
        if select and not any(r.id.startswith(s) or r.category == s for s in select):
            continue
        if ignore and any(r.id.startswith(s) or r.category == s for s in ignore):
            continue
        for hit in r.check(src) or ():
            line, col = src.line_col(hit.offset)
            if (r.id, line) in seen or _suppressed(src, line, r.id):
                continue
            seen.add((r.id, line))
            findings.append(Finding(
                rule=r.id, name=r.name, severity=r.severity, category=r.category, path=src.path,
                line=line, col=col, message=hit.message or r.message, fix=r.fix, docs=r.docs,
                snippet=src.line_text(line).strip(), fixable=bool(r.autofix)))
    findings.sort(key=lambda f: (f.path, f.line, f.col, f.rule))
    return findings


def lint_text(text: str, path: str = "<input>.c", **kw) -> list[Finding]:
    kind = "build" if is_build_file(path) else "c"
    return lint_source(Source.from_text(text, path, kind), **kw)


def iter_files(paths: list[str]):
    for p in paths:
        if os.path.isfile(p):
            yield p
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for f in sorted(files):
                fp = os.path.join(root, f)
                if is_c_file(fp) or is_build_file(fp):
                    yield fp


def lint_paths(paths: list[str], **kw) -> tuple[list[Finding], int]:
    findings: list[Finding] = []
    n = 0
    for fp in iter_files(paths):
        try:
            text = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        n += 1
        findings.extend(lint_text(text, fp.replace("\\", "/"), **kw))
    return findings, n


# ---------------------------------------------------------------------------------------
# autofix
# ---------------------------------------------------------------------------------------

def fix_text(text: str, path: str = "<input>.c") -> tuple[str, list[str]]:
    """Apply all mechanical autofixes. Returns (new_text, list of applied rule ids).

    Fixes are applied only on lines where the rule actually fired (so comments/strings are
    never rewritten) and the engine re-lints after each rule.
    """
    applied: list[str] = []
    kind = "build" if is_build_file(path) else "c"
    for r in RULES:
        if not r.autofix or r.applies_to != kind:
            continue
        src = Source.from_text(text, path, kind)
        hits = [f for f in lint_source(src, select={r.id})]
        if not hits:
            continue
        lines = text.splitlines(keepends=True)
        changed = False
        for f in hits:
            i = f.line - 1
            orig = lines[i]
            new = orig
            for rx, rep in r.autofix:
                new = re.sub(rx, rep, new)
            if new != orig:
                lines[i] = new
                changed = True
        if changed:
            text = "".join(lines)
            applied.append(r.id)
    return text, applied


def unified_diff(old: str, new: str, path: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"a/{path}", f"b/{path}"))


# ---------------------------------------------------------------------------------------
# formatters
# ---------------------------------------------------------------------------------------

def summary(findings: list[Finding]) -> dict:
    by_sev = Counter(f.severity for f in findings)
    by_cat = Counter(f.category for f in findings)
    by_rule = Counter(f.rule for f in findings)
    return {"total": len(findings), "errors": by_sev.get("error", 0), "warnings": by_sev.get("warning", 0),
            "notes": by_sev.get("note", 0), "by_category": dict(by_cat),
            "by_rule": dict(by_rule.most_common()), "autofixable": sum(f.fixable for f in findings)}


def format_text(findings: list[Finding], color: bool = False) -> str:
    cols = {"error": "\033[31m", "warning": "\033[33m", "note": "\033[36m"}
    out = []
    for f in findings:
        sev = f"{cols[f.severity]}{f.severity}\033[0m" if color else f.severity
        out.append(f"{f.path}:{f.line}:{f.col}: {sev}: [{f.rule} {f.name}] {f.message}")
        if f.snippet:
            out.append(f"    | {f.snippet}")
        out.append(f"    = fix: {f.fix}")
        out.append(f"    = docs: {f.docs[0]}")
    s = summary(findings)
    out.append(f"\n{s['total']} finding(s): {s['errors']} error(s), {s['warnings']} warning(s), "
               f"{s['notes']} note(s); {s['autofixable']} auto-fixable (qnx-doctor fix).")
    return "\n".join(out)


def format_json(findings: list[Finding]) -> str:
    return json.dumps({"tool": "qnx-doctor", "version": __version__, "summary": summary(findings),
                       "findings": [f.to_dict() for f in findings]}, indent=2)


def format_sarif(findings: list[Finding]) -> str:
    level = {"error": "error", "warning": "warning", "note": "note"}
    used = sorted({f.rule for f in findings})
    rules = []
    for rid in used:
        r: Rule = RULES_BY_ID[rid]
        rules.append({
            "id": r.id, "name": r.name,
            "shortDescription": {"text": r.message.replace("{0}", "...")},
            "fullDescription": {"text": r.fix},
            "helpUri": r.docs[0],
            "help": {"text": r.fix, "markdown": f"**Fix:** {r.fix}\n\n" + "\n".join(f"- <{d}>" for d in r.docs)},
            "defaultConfiguration": {"level": level[r.severity]},
            "properties": {"tags": ["qnx", "qnx-8.0", r.category]},
        })
    results = [{
        "ruleId": f.rule, "ruleIndex": used.index(f.rule), "level": level[f.severity],
        "message": {"text": f.message},
        "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": f.path.lstrip("./")},
            "region": {"startLine": f.line, "startColumn": f.col}}}],
    } for f in findings]
    return json.dumps({
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": "qnx-doctor", "version": __version__,
                                      "informationUri": "https://github.com/tekun/qnx-doctor", "rules": rules}},
                  "results": results}]}, indent=2)


_EFFORT_H = {"S": 0.25, "M": 1.5, "L": 6.0}


def format_markdown(findings: list[Finding], files_scanned: int, title: str = "QNX 8.0 migration report") -> str:
    s = summary(findings)
    hours = sum(_EFFORT_H[RULES_BY_ID[f.rule].effort] for f in findings if not f.fixable)
    out = [f"# {title}", "",
           f"Scanned **{files_scanned}** file(s) with qnx-doctor {__version__}: "
           f"**{s['errors']} error(s)**, {s['warnings']} warning(s), {s['notes']} note(s). "
           f"{s['autofixable']} finding(s) can be fixed automatically with `qnx-doctor fix`.", "",
           f"Rough manual effort for the rest: **~{hours:.1f} engineer-hours** "
           f"(S=15 min, M=1.5 h, L=6 h per finding).", "",
           "| Category | Findings |", "|---|---|"]
    for cat, n in sorted(s["by_category"].items(), key=lambda kv: -kv[1]):
        out.append(f"| {cat} | {n} |")
    out += ["", "## Findings by rule", ""]
    by_rule: dict[str, list[Finding]] = {}
    for f in findings:
        by_rule.setdefault(f.rule, []).append(f)
    for rid in sorted(by_rule, key=lambda r: (SEV_ORDER[RULES_BY_ID[r].severity], r)):
        r = RULES_BY_ID[rid]
        fs = by_rule[rid]
        out.append(f"### {rid} `{r.name}` ({r.severity}, {len(fs)}x)")
        out.append("")
        out.append(f"**Fix:** {r.fix}")
        out.append("")
        out.append("Docs: " + ", ".join(f"<{d}>" for d in r.docs))
        out.append("")
        for f in fs[:25]:
            out.append(f"- `{f.path}:{f.line}` {f.message}")
        if len(fs) > 25:
            out.append(f"- ... and {len(fs) - 25} more")
        out.append("")
    return "\n".join(out)


def explain_rule(rule_id: str) -> dict:
    r = RULES_BY_ID.get(rule_id.upper())
    if not r:
        raise KeyError(rule_id)
    return {"id": r.id, "name": r.name, "severity": r.severity, "category": r.category,
            "message": r.message.replace("{0}", "<symbol>"), "fix": r.fix, "docs": r.docs,
            "autofix": bool(r.autofix), "applies_to": r.applies_to}


def list_rules() -> list[dict]:
    return [{"id": r.id, "name": r.name, "severity": r.severity, "category": r.category,
             "applies_to": r.applies_to, "autofix": bool(r.autofix)} for r in RULES]
