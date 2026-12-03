"""Lightweight C/C++ source model used by the rule engine.

QNX Doctor deliberately avoids a full C parser so it runs anywhere Python runs (no
libclang, no QNX SDP). Instead it builds a *masked* copy of the source in which comments
and string/char literals are blanked out (same length, newlines preserved), so regexes
never match inside comments or strings and every offset still maps to the original
line/column. On top of that it finds function bodies and loop bodies by brace matching.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

C_EXTS = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".C"}
BUILD_NAMES = {"makefile", "gnumakefile", "common.mk", "cmakelists.txt"}
BUILD_EXTS = {".mk", ".cmake", ".build", ".pro", ".mak"}

_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "do", "else", "case"}


@dataclass
class Function:
    name: str
    start: int  # offset of the name
    body_start: int  # offset of '{'
    body_end: int  # offset of matching '}'

    def contains(self, off: int) -> bool:
        return self.body_start <= off <= self.body_end


@dataclass
class Source:
    path: str
    text: str
    masked: str = ""
    strings: list[tuple[int, str]] = field(default_factory=list)  # (offset, literal text)
    functions: list[Function] = field(default_factory=list)
    _line_starts: list[int] = field(default_factory=list)

    kind: str = "c"  # "c" or "build"

    @classmethod
    def from_text(cls, text: str, path: str = "<input>", kind: str = "c") -> "Source":
        src = cls(path=path, text=text, kind=kind)
        if kind == "build":
            # Makefiles / buildfiles / CMake: only '#' comments are blanked.
            src.masked = re.sub(r"#[^\n]*", lambda m: " " * len(m.group(0)), text)
        else:
            src.masked, src.strings = mask(text)
            src.functions = find_functions(src.masked)
        src._line_starts = [0] + [m.end() for m in re.finditer(r"\n", text)]
        return src

    # -- positions ---------------------------------------------------------------
    def line_col(self, off: int) -> tuple[int, int]:
        i = bisect.bisect_right(self._line_starts, off) - 1
        return i + 1, off - self._line_starts[i] + 1

    def line_text(self, line: int) -> str:
        lines = self.text.splitlines()
        return lines[line - 1] if 0 < line <= len(lines) else ""

    # -- queries -----------------------------------------------------------------
    def find(self, pattern: str | re.Pattern, start: int = 0, end: int | None = None):
        rx = re.compile(pattern) if isinstance(pattern, str) else pattern
        return rx.finditer(self.masked, start, len(self.masked) if end is None else end)

    def has(self, pattern: str, start: int = 0, end: int | None = None) -> bool:
        return next(self.find(pattern, start, end), None) is not None

    def function_at(self, off: int) -> Function | None:
        for f in self.functions:
            if f.contains(off):
                return f
        return None

    def body(self, fn: Function) -> str:
        return self.masked[fn.body_start:fn.body_end + 1]

    def call_args(self, open_paren: int) -> tuple[list[str], int]:
        """Split the argument list starting at '(' (offset) into top-level args."""
        depth, args, cur = 0, [], []
        i = open_paren
        while i < len(self.masked):
            ch = self.masked[i]
            if ch in "([{":
                depth += 1
                if depth > 1:
                    cur.append(ch)
            elif ch in ")]}":
                depth -= 1
                if depth == 0:
                    args.append("".join(cur).strip())
                    return [a for a in args if a or len(args) > 1], i
                cur.append(ch)
            elif ch == "," and depth == 1:
                args.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
            i += 1
        return args, i

    def enclosing_loop(self, off: int) -> tuple[int, int] | None:
        """Return (body_start, body_end) of the innermost for/while/do loop around off."""
        best = None
        for m in re.finditer(r"\b(for|while|do)\b", self.masked[:off]):
            kw_end = m.end()
            j = kw_end
            if m.group(1) != "do":
                j = _skip_ws(self.masked, j)
                if j >= len(self.masked) or self.masked[j] != "(":
                    continue
                j = match_close(self.masked, j)
                if j < 0:
                    continue
                j += 1
            j = _skip_ws(self.masked, j)
            if j < len(self.masked) and self.masked[j] == "{":
                end = match_close(self.masked, j)
                if j <= off <= end and (best is None or j > best[0]):
                    best = (j, end)
        return best


def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t\r\n":
        i += 1
    return i


def match_close(s: str, i: int) -> int:
    pairs = {"(": ")", "{": "}", "[": "]"}
    open_ch = s[i]
    close_ch = pairs[open_ch]
    depth = 0
    for j in range(i, len(s)):
        if s[j] == open_ch:
            depth += 1
        elif s[j] == close_ch:
            depth -= 1
            if depth == 0:
                return j
    return -1


def mask(text: str) -> tuple[str, list[tuple[int, str]]]:
    """Blank out comments and string/char literals, keeping offsets and newlines."""
    out = list(text)
    strings: list[tuple[int, str]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif c in "\"'":
            # skip C++ digit separators like 1'000'000
            if c == "'" and i > 0 and text[i - 1].isalnum() and i + 1 < n and text[i + 1].isalnum() \
                    and text.find("'", i + 1) - i > 2:
                i += 1
                continue
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j, n - 1)
            if c == '"':
                strings.append((i, text[i + 1:j]))
            for k in range(i + 1, j):
                out[k] = " "
            i = j + 1
        elif c == "#" and (i == 0 or text[i - 1] == "\n" or text[:i].rstrip(" \t").endswith("\n")):
            # keep preprocessor lines (they matter: #include, #define) as-is
            i += 1
        else:
            i += 1
    return "".join(out), strings


_FUNC_RX = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_TRANSPARENT_RX = re.compile(r"(\bnamespace(\s+[\w:]+)?|\bextern\s*\"\s*\")\s*$")


def find_functions(masked: str) -> list[Function]:
    """Find top-level function definitions: name(...) [qualifiers] { ... } at depth 0."""
    funcs: list[Function] = []
    depth = 0
    stack: list[bool] = []  # True = transparent block (namespace / extern "C")
    i, n = 0, len(masked)
    while i < n:
        ch = masked[i]
        if ch == "{":
            transparent = bool(_TRANSPARENT_RX.search(masked[max(0, i - 120):i]))
            stack.append(transparent)
            if not transparent:
                depth += 1
        elif ch == "}":
            if stack and not stack.pop():
                depth = max(0, depth - 1)
        elif depth == 0 and (ch.isalpha() or ch == "_"):
            m = _FUNC_RX.match(masked, i)
            if m and (i == 0 or not (masked[i - 1].isalnum() or masked[i - 1] == "_")):
                name = m.group(1)
                paren = m.end() - 1
                close = match_close(masked, paren)
                if close > 0 and name not in _KEYWORDS:
                    j = close + 1
                    # allow qualifiers: const, noexcept, override, attributes
                    k = _skip_ws(masked, j)
                    while True:
                        q = re.match(r"(const|noexcept|override|final|__attribute__\s*\(\(.*?\)\))\s*", masked[k:])
                        if not q:
                            break
                        k += q.end()
                    k = _skip_ws(masked, k)
                    if k < n and masked[k] == "{":
                        end = match_close(masked, k)
                        if end > 0:
                            funcs.append(Function(name, i, k, end))
                            i = end + 1
                            continue
                    i = close + 1
                    continue
            # skip rest of identifier
            while i < n and (masked[i].isalnum() or masked[i] == "_"):
                i += 1
            continue
        i += 1
    return funcs


def is_c_file(path: str) -> bool:
    import os
    return os.path.splitext(path)[1] in C_EXTS


def is_build_file(path: str) -> bool:
    import os
    base = os.path.basename(path).lower()
    return base in BUILD_NAMES or os.path.splitext(base)[1] in BUILD_EXTS
