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
    context: list[str] = field(default_factory=list)  # unchanged lines git showed around the hunks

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


_HUNK = re.compile(r"^(@{2,}) ")
_HEADER_PREFIXES = ("+++", "---", "diff --git", "diff --cc", "diff --combined", "index ", "@@")


def _hunk_lines(text: str) -> tuple[list[str], list[str], list[str]]:
    """(added, removed, context) lines.

    With hunk headers (`@@` or `@@@` for a merge's combined diff), only lines inside hunks
    count, so a removed line that starts with `--` or an added one that starts with `++` is
    kept. Without any hunk header (one file's diff as the eval dataset stores it), every
    `+`/`-` line counts. Context includes the function name git prints after a hunk header,
    which for an Apex trigger is usually its `trigger X on Object` line.
    """
    lines = text.splitlines()
    added: list[str] = []
    removed: list[str] = []
    context: list[str] = []
    if not any(_HUNK.match(line) for line in lines):
        for line in lines:
            if line.startswith(_HEADER_PREFIXES):
                continue
            if line.startswith("+"):
                added.append(line[1:])
            elif line.startswith("-"):
                removed.append(line[1:])
            elif line.startswith(" "):
                context.append(line[1:])
        return added, removed, context
    width = 0  # marker columns: 1 for a plain diff, one per parent for a combined diff
    for line in lines:
        m = _HUNK.match(line)
        if m:
            width = len(m.group(1)) - 1
            tail = line.split(m.group(1), 2)[-1].strip()
            if tail:
                context.append(tail)
            continue
        if not width or line.startswith("\\"):  # before the first hunk, or "\ No newline"
            continue
        marks, body = line[:width], line[width:]
        if "+" in marks:
            added.append(body)
        elif "-" in marks:
            removed.append(body)
        else:
            context.append(body)
    return added, removed, context


def file_change(path: str, change: str, diff_text: str) -> FileChange:
    """One file, as the eval dataset stores it: path + change + its own diff."""
    added, removed, context = _hunk_lines(diff_text or "")
    return FileChange(path=path, change=change, added=added, removed=removed, context=context)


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


def _raw(value: str) -> str | None:
    """A `--- x` / `+++ x` / `rename to x` value, unquoted, prefix kept; None for /dev/null."""
    value = _unquote(value.rstrip("\n").rstrip("\t"))  # git appends a TAB when the name has a space
    return None if value == "/dev/null" else value


# Prefix pairs git can print, most common first: default, --mnemonic-prefix (c=commit, i=index,
# w=work tree, o=object), --no-index (1/ 2/), and each reversed by -R. No prefix (--no-prefix)
# is tried last, so `a/x b/x` always means the default prefixes.
PREFIX_PAIRS = [("a/", "b/"), ("i/", "w/"), ("c/", "w/"), ("c/", "i/"), ("o/", "w/"), ("1/", "2/")]
PREFIX_PAIRS += [(d, s) for s, d in PREFIX_PAIRS] + [("", "")]


def _header_splits(header: str) -> list[tuple[str, str]]:
    """Every way to read the `diff --git` header as two (unquoted) paths."""
    q = r'"(?:[^"\\]|\\.)*"'
    for pattern in (rf"({q})\s+({q})", rf"({q})\s+(.+)", rf"(.+?)\s+({q})"):
        m = re.fullmatch(pattern, header)
        if m:
            return [(_unquote(m.group(1)), _unquote(m.group(2)))]
    return [(header[:i], header[i + 1:]) for i, c in enumerate(header) if c == " "]


def _resolve(header: str, old_raw: str | None, new_raw: str | None,
             seen_sides: bool) -> tuple[str | None, str | None] | None:
    """Strip git's path prefixes, using the header to learn which prefixes this diff uses.

    Returns (old, new) repo paths (None for /dev/null), or None when no prefix pair explains
    the header and the ---/+++ lines consistently. The caller then fails closed.
    """
    splits = _header_splits(header)
    for src, dst in PREFIX_PAIRS:
        found = set()
        for x, y in splits:
            if not (x.startswith(src) and y.startswith(dst)):
                continue
            ox, ny = x[len(src):], y[len(dst):]
            if not ox or not ny:
                continue
            if seen_sides:
                if old_raw is not None and old_raw != x:
                    continue
                if new_raw is not None and new_raw != y:
                    continue
                if (old_raw is None or new_raw is None) and ox != ny:
                    continue  # an added or deleted file names the same path on both sides
                found.add((ox if old_raw is not None else None, ny if new_raw is not None else None))
            elif ox == ny:  # mode-only or binary change: only the header names it
                found.add((ox, ny))
        if len(found) == 1:
            return found.pop()
        if len(found) > 1:
            return None  # this prefix pair fits more than one way: don't guess
    return None


def _unparsed(chunk: str, why: str) -> FileChange:
    added, removed, context = _hunk_lines(chunk)
    head = chunk.splitlines()[0][:200] if chunk.strip() else ""
    return FileChange(path=f"<unparsed: {head}>", change="modified", added=added, removed=removed,
                      context=context, unparsed=why)


_SECTION = re.compile(r"(?m)^diff --(git|cc|combined) ")


def _combined_section(chunk: str) -> FileChange:
    """A merge's `diff --cc PATH` / `diff --combined PATH` section. The header holds one path."""
    header = chunk.splitlines()[0] if chunk.strip() else ""
    path = _unquote(header.strip())
    if not path or (path.startswith('"') and not path.endswith('"')):
        return _unparsed("diff --cc " + chunk, "could not read a path from a combined diff section")
    change = ("deleted" if re.search(r"(?m)^deleted file mode", chunk)
              else "added" if re.search(r"(?m)^new file mode", chunk) else "modified")
    return file_change(path, change, chunk)


def _git_section(chunk: str) -> FileChange:
    lines = chunk.splitlines()
    header = lines[0] if lines else ""
    old_raw = new_raw = None  # from ---/+++, prefix still on
    seen_old = seen_new = False
    ren_old = ren_new = None  # from rename/copy lines, which carry no prefix
    for line in lines[1:]:
        if line.startswith("@@"):
            break
        if line.startswith("--- "):
            old_raw, seen_old = _raw(line[4:]), True
        elif line.startswith("+++ "):
            new_raw, seen_new = _raw(line[4:]), True
        elif line.startswith(("rename from ", "copy from ")):
            ren_old = _raw(line.split(" ", 2)[2])
        elif line.startswith(("rename to ", "copy to ")):
            ren_new = _raw(line.split(" ", 2)[2])
    old = new = None
    if ren_old is not None or ren_new is not None:
        if ren_old is None or ren_new is None:  # half a rename: don't guess
            return _unparsed("diff --git " + chunk, "rename or copy names only one side")
        old, new = ren_old, ren_new
    elif seen_old != seen_new:  # one side named, the other missing: don't guess
        return _unparsed("diff --git " + chunk, "only one of ---/+++ is present")
    else:
        resolved = _resolve(header, old_raw, new_raw, seen_old)
        if resolved is None or resolved == (None, None):
            return _unparsed("diff --git " + chunk, "could not read a path from this diff section")
        old, new = resolved
    if new is not None and (old is None or re.search(r"(?m)^new file mode", chunk)):
        change, path = "added", new
    elif old is not None and (new is None or re.search(r"(?m)^deleted file mode", chunk)):
        change, path = "deleted", old
    else:
        change, path = "modified", new or old or ""
    fc = file_change(path, change, chunk)
    if old and new and old != new:
        fc.renamed_from = old
    return fc


def parse_git_diff(text: str) -> list[FileChange]:
    """Split a multi-file `git diff` (including a merge's `diff --cc` sections) into FileChanges.

    Fails closed: a section whose path can't be read becomes an `unparsed` FileChange
    (classified at the strictest lane), never a skipped file.
    """
    parts = _SECTION.split(text)
    preamble, rest = parts[0], parts[1:]
    files: list[FileChange] = []
    if not rest:
        return [_unparsed(preamble, "input has no `diff --git` sections")] if preamble.strip() else []
    if any(_HUNK.match(line) for line in preamble.splitlines()):  # hunks with no section header
        files.append(_unparsed(preamble, "hunks before the first `diff --git` section"))
    for kind, chunk in zip(rest[0::2], rest[1::2]):
        files.append(_git_section(chunk) if kind == "git" else _combined_section(chunk))
    return files
