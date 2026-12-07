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


def parse_git_diff(text: str) -> list[FileChange]:
    """Split a multi-file `git diff` into FileChanges."""
    chunks = re.split(r"(?m)^diff --git ", text)
    files: list[FileChange] = []
    for chunk in chunks:
        if not chunk.strip():
            continue
        header = chunk.splitlines()[0]
        m = re.match(r"a/(\S+) b/(\S+)", header)
        if not m:
            continue
        path = m.group(2)
        if re.search(r"(?m)^new file mode", chunk):
            change = "added"
        elif re.search(r"(?m)^deleted file mode", chunk):
            change, path = "deleted", m.group(1)
        else:
            change = "modified"
        files.append(file_change(path, change, chunk))
    return files
