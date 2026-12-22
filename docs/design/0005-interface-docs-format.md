# 0005. Interface documentation format

| | |
|---|---|
| Status | **Accepted.** Asked for by the decision owner on 2026-12-17 and built as the README "Interface reference" sections in PR 14 (merged) |
| Related | [index](README.md) |
| Decision owner | Sneha |

**In one sentence:** each unit documents its interface (commands, flags, exit codes, file schemas) in
a markdown section of its own README, not in a generated site or an OpenAPI file.

## Context

The units expose command-line tools and file formats, not HTTP APIs: the classifier reads a diff on
stdin and prints a lane, the ledger reads and writes JSON, JSONL and CSV, the policy is YAML. Readers
are engineers picking the project up and coding agents working in one unit.

## Options

| Option | Fit | Cost |
|---|---|---|
| **Markdown "Interface reference" section per unit README** | renders on GitHub; sits next to the code; agents and people read the same text | kept in sync by hand |
| Generated docs site (Sphinx, MkDocs) | searchable, versioned | a build and a host for a handful of commands |
| OpenAPI / JSON Schema | machine-checkable | there is no HTTP API; schemas would cover files only |

## Decision

Markdown, one section per unit. The repository rule "docs move with code" (root `AGENTS.md`, rule 6)
requires the section to change in the same commit as a command, path or number.

## Consequences

- No drift check exists; a reviewer has to notice a stale flag. A test that compares `--help` output
  to the README would catch it, and is not built.
- If a unit grows an HTTP interface, revisit this record for that unit.
