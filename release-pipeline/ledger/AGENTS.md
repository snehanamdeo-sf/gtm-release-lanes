# Agent notes: ledger

Repo-wide rules: [root AGENTS.md](../../AGENTS.md).

Read [README.md](README.md) for the question it answers, data shapes and limits.

- **Test:** `cd release-pipeline/ledger && python -m pytest -q` (31 tests, includes the offline demo); smoke: `python -m release_ledger report 418`
- **CI:** `.github/workflows/ledger-tests.yml`
- Standard library only for the core. gRPC/Avro stay behind the `[live]` extra.
- `mock_data/` tells a fixed story that tests assert on. Changing it means changing the tests and the README story.
- `live_data/` is gitignored real org data. Never commit it, never read it into fixtures.
- The fix plan writes nothing. Keep it read-only; a data fix goes through the pipeline like any change.
- `cdc.py` is pure functions. Keep I/O in `subscribe.py` and `snapshot.py`.
- **Interface reference:** [README.md#interface-reference](README.md#interface-reference). Change a flag, exit code, output shape or schema and you update it in the same commit.
