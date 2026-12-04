# Salesify: a revenue MCP server that agents can't break

An MCP server over a CRM where **every agent write is classified, approved, idempotent, ledgered and reversible.** FastAPI holds the human side: approval queue, audit ledger, rollback.

Most MCP servers hand an agent a `update_record` tool and hope. This one puts a write broker between the agent and the data, because the hard part of AI agents in revenue systems is the write path, not the chat.

```
40 tests · 32-case policy eval · 9 broker scenarios · eval gate in CI
```

## The loop

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent (MCP client)
    participant B as Write broker
    participant P as Policy
    participant CRM as CRM tables
    participant L as Ledger (append-only)
    participant H as Human (FastAPI)

    A->>B: propose_update(changes, idempotency_key, reason)
    B->>B: same key seen? return the stored result
    B->>P: classify the diff
    P-->>B: auto / approval / blocked, with reasons
    alt auto
        B->>CRM: write, version + 1
        B->>L: before and after per field
    else approval
        B-->>H: queued with diff_hash
        H->>B: approve(diff_hash)
        B->>B: record moved since? mark stale
        B->>CRM: write
        B->>L: before and after per field
    else blocked
        B-->>A: blocked, nothing written
    end
    H->>B: rollback(change_id)
    B->>B: any field drifted since? refuse
    B->>CRM: restore before-values
    B->>L: rollback rows
```

## The three lanes

| Lane | What happens | Examples |
|---|---|---|
| **auto** | applies now, logged | next step text; close date moved inside the quarter; amount change ≤10% and ≤$25k; stage forward one step; account industry |
| **approval** | waits for a human to approve the exact diff | close date crosses a quarter or lands in the past; bigger amount change; skipping or reversing stages; forecast category; owner; account name or domain; create with a name match |
| **blocked** | agents can't do it at all | Closed Won / Closed Lost; any edit to a closed deal; ARR; create with a domain that already exists |

A change takes the lane of its riskiest field. An agent can ask for review (`require_approval=true`) to raise a lane. Nothing lowers one.

## Six guarantees, each with a test and an eval scenario

1. **Retries don't double-write.** Same `(agent, idempotency_key, payload)` returns the stored result. Same key, different payload is refused.
2. **Approvers approve exactly what they saw.** The approve call must echo `diff_hash`.
3. **No approving stale diffs.** If the record changed while the approval sat in a queue, the change goes `stale` and nothing is written.
4. **Whoever proposed a change can't approve it.** The MCP surface has no approve tool at all, and the API refuses proposer = approver.
5. **Every write is evidence.** The ledger keeps before and after per field and is append-only (SQLite triggers reject UPDATE and DELETE).
6. **Rollback won't clobber.** It restores before-values only if nobody changed those fields since. Otherwise it names the drifted fields and refuses.

## Run it

```bash
uv venv && uv pip install -e ".[dev]"

.venv/bin/python -m pytest -q              # 40 tests, includes the eval gate
.venv/bin/python -m salesify.evals         # scorecard
.venv/bin/python scripts/demo.py           # the loop, step by step

SALESIFY_DB=salesify.db .venv/bin/uvicorn salesify.api:create_app --factory
#   http://127.0.0.1:8000/docs   human API (Swagger)
#   http://127.0.0.1:8000/mcp    MCP endpoint for agents
```

Connect an agent:

```bash
# Claude Code, over HTTP
claude mcp add --transport http salesify http://127.0.0.1:8000/mcp

# Or any stdio client (e.g. Claude Desktop), sharing the same DB file
SALESIFY_DB=salesify.db python -m salesify.stdio
```

Then try "slip the Acme factory analytics deal to mid-January" and watch it land in `GET /approvals`.

## Code map

| File | Job |
|---|---|
| `src/salesify/policy.py` | writable fields, validators, lane rules |
| `src/salesify/broker.py` | propose, approve, reject, rollback, ledger |
| `src/salesify/mcp_server.py` | agent tools: reads and proposals only |
| `src/salesify/api.py` | FastAPI human API, mounts MCP at `/mcp` |
| `src/salesify/evals.py` + `evals/` | golden set, scenarios, scorecard |
| `src/salesify/seed_data.json` | 8 accounts, 16 opportunities |

## Stack choices

| Choice | Why | Cost |
|---|---|---|
| Official `mcp` SDK (2.3, `MCPServer`) | spec-current, in-process test client, streamable HTTP | API moved between 1.x and 2.x; pin it |
| FastAPI for the human side | approvals need a real API with docs; MCP mounts into it | two surfaces to secure instead of one |
| SQLite | zero setup; transactions and triggers are enough to prove the guarantees | one writer; Postgres for real concurrency |
| Deterministic policy, no LLM classifier | auditable and testable; an LLM may only raise a lane | rules miss things a model might catch (the evals exist to find those) |
| Mock CRM, not Salesforce | runs anywhere, and the broker is the point | no real Salesforce API limits or field history yet |

## How it works: what I learned building it

- **Idempotency needs the payload too, not only the key.** A key alone lets a buggy agent reuse it for a different change and silently get the old result. Hashing the payload turns that into a loud `idempotency_conflict`.
- **"Approved" goes stale.** Approvals sit in queues. Binding the approval to the record version the diff was computed on is the same optimistic-concurrency trick as Salesforce's `SystemModstamp`.
- **Rollback is a data problem, not a deploy problem.** Redeploying old logic never restores old values. A before/after ledger does, and only when nobody has touched the field since.
- **The tool list is the security boundary.** Prompt instructions like "never approve your own change" can be talked around. A tool that doesn't exist can't be called.
- **Evals earn their keep on the first run.** The first scorecard failed: an open deal back-dated to last month went through as `auto` because it stayed inside the quarter. Commit `3410c39` shows the failing gate, `95e8f0a` the fix.
- **Pin the clock.** Rules that compare dates to "today" make tests rot. The broker takes a clock, and tests and evals pin it.
- **Misses aren't equal.** The eval counts under-classification (let through, needed a human) and gates it at zero. Over-classification is friction, tracked but not gated.

## Honest limits (phase 1)

- The golden set was labelled by the same person who wrote the rules, so 100% is partly circular. Real labels should come from RevOps.
- `approver` is a request field, not an authenticated identity yet.
- Single process, SQLite, one lock. Fine for proving behaviour, not for load.
- No real LLM in the loop yet: evals test the broker, not an agent's judgement.

## Next phases

1. **Agent evals:** run Claude against task prompts ("clean up stale next steps", "slip deals the customer delayed") and score tool use: did it reuse keys on retry, give reasons, stop on `blocked`?
2. **Auth:** OAuth on `/mcp` so agent identity comes from a token; SSO on the approval API.
3. **Salesforce adapter:** same broker over a scratch org; `SystemModstamp` for versions, Platform Events for the ledger.
4. **Slack approval card:** Approve, Ask a question, See the impact, bound to `diff_hash`.
