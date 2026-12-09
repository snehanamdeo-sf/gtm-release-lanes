"""Turn a unified diff (git diff output, or one file's hunks) into FileChange records."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_TAG = re.compile(r"<\s*([A-Za-z_][\w.-]*)[\s>/]")


@dataclass
class FileChange:
    path: str
    change: str  # added | modified | deleted
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    renamed_from: str | None = None  # old path, for a rename or copy
    unparsed: str | None = None  # why the path could not be read; classified at the strictest lane

    @property
    def changed_lines(self) -> list[str]:
        return self.added + self.removed

    def changed_elements(self) -> set[str]:
        """XML element names on changed lines (first tag per line).

        Metadata XML usually keeps one element per line, so for a field change
        this gives e.g. {"inlineHelpText"} or {"type", "length"}.
        """
        out: set[str] = set()
        for line in self.changed_lines:
            m = _TAG.search(line.strip() + " ")
            if m:
                out.add(m.group(1))
        return out


def _hunk_lines(text: str) -> tuple[list[str], list[str]]:
    added, removed = [], []
    for line in text.splitlines():
        if line.startswith(("+++", "---", "diff --git", "index ", "@@")):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def file_change(path: str, change: str, diff_text: str) -> FileChange:
    """One file, as the eval dataset stores it: path + change + its own diff."""
    added, removed = _hunk_lines(diff_text or "")
    return FileChange(path=path, change=change, added=added, removed=removed)


_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
            '"': '"', "\\": "\\"}


def _unquote(path: str) -> str:
    """Undo git's C-style quoting ("a/Caf\\303\\251.cls"), used for non-ASCII and control chars."""
    if not (len(path) >= 2 and path[0] == path[-1] == '"'):
        return path
    body, out, i = path[1:-1], bytearray(), 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "01234567" and re.match(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            out += _ESCAPES.get(nxt, nxt).encode()
            i += 2
            continue
        out += c.encode()
        i += 1
    return out.decode("utf-8", errors="replace")


def _side(raw: str, prefix: str) -> str | None:
    """Path from a `--- a/x` / `+++ b/x` / `rename to x` value; None for /dev/null."""
    raw = raw.rstrip("\n").rstrip("\t")  # git appends a TAB when the name has a space
    raw = _unquote(raw)
    if raw == "/dev/null":
        return None
    return raw[len(prefix):] if prefix and raw.startswith(prefix) else raw


def _header_paths(header: str) -> tuple[str, str] | None:
    """`a/P b/P` from the `diff --git` line. Only unambiguous when both sides are the same path."""
    m = re.fullmatch(r'("(?:[^"\\]|\\.)*")\s+("(?:[^"\\]|\\.)*")', header)
    if m:
        a, b = _unquote(m.group(1)), _unquote(m.group(2))
        if a.startswith("a/") and b.startswith("b/"):
            return a[2:], b[2:]
        return None
    n = len(header)
    if n % 2 == 1 and header.startswith("a/"):
        half = (n - 5) // 2
        a, b = header[2:2 + half], header[2 + half:]
        if b == f" b/{a}":
            return a, a
    return None


def _unparsed(chunk: str, why: str) -> FileChange:
    added, removed = _hunk_lines(chunk)
    head = chunk.splitlines()[0][:200] if chunk.strip() else ""
    return FileChange(path=f"<unparsed: {head}>", change="modified", added=added, removed=removed,
                      unparsed=why)


def parse_git_diff(text: str) -> list[FileChange]:
    """Split a multi-file `git diff` into FileChanges.

    Fails closed: a chunk whose path can't be read becomes an `unparsed` FileChange
    (classified at the strictest lane), never a skipped file.
    """
    chunks = re.split(r"(?m)^diff --git ", text)
    preamble, chunks = chunks[0], chunks[1:]
    files: list[FileChange] = []
    if not chunks and preamble.strip():
        return [_unparsed(preamble, "input has no `diff --git` sections")]
    for chunk in chunks:
        lines = chunk.splitlines()
        header = lines[0] if lines else ""
        old = new = None
        seen_old = seen_new = False
        for line in lines[1:]:
            if line.startswith("@@"):
                break
            if line.startswith("--- "):
                old, seen_old = _side(line[4:], "a/"), True
            elif line.startswith("+++ "):
                new, seen_new = _side(line[4:], "b/"), True
            elif line.startswith(("rename from ", "copy from ")):
                old, seen_old = _side(line.split(" ", 2)[2], ""), True
            elif line.startswith(("rename to ", "copy to ")):
                new, seen_new = _side(line.split(" ", 2)[2], ""), True
        if not (seen_old or seen_new):  # mode-only or binary change: only the header names it
            hp = _header_paths(header)
            if hp:
                old, new = hp
        elif seen_old != seen_new:  # one side named, the other missing: don't guess
            old = new = None
        if old is None and new is None:
            files.append(_unparsed(chunk, "could not read a path from this diff section"))
            continue
        path: str
        if new is not None and (old is None or re.search(r"(?m)^new file mode", chunk)):
            change, path = "added", new
        elif old is not None and (new is None or re.search(r"(?m)^deleted file mode", chunk)):
            change, path = "deleted", old
        else:
            change, path = "modified", new or old or ""
        fc = file_change(path, change, chunk)
        if old and new and old != new:
            fc.renamed_from = old
        files.append(fc)
    return files
