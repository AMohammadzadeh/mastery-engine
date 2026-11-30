# Mastery Engine

A domain-agnostic, local-first AI learning engine designed to produce **verifiable, durable mastery** rather than passive chat summaries.

Instead of letting an LLM improvise explanations inside a stateless chat thread, Mastery Engine separates **curriculum compilation**, **depth auditing**, **learner memory (FSRS-6 + misconception tracking)**, and **deterministic pedagogical enforcement** into structured application code.

## Core Principles

1. **Hard-Coded Learning Science:** Productive failure (Attempt-Before-Explain), tracked Hint Ladders, elaborative interrogation, interleaved FSRS-6 reviews, and a two-stage `Provisional -> Mastered` lock requiring delayed unassisted transfer (3–7 days later).
2. **Auditable Depth (No Tutorial Median):** Canonical syllabus anchoring (from user PDFs/docs/codebases or multi-source triangulation), an explicit **Coverage Ledger** (`In Scope`, `Intentionally Deferred + Why`, `Untested Edge Cases`), and an adversarial **Depth Auditor** that hunts "tutorial lies" before a lesson unlocks.
3. **Zero-API-Key Subscription Support:** Built local-first so users can connect existing consumer AI subscriptions via **local OAuth / CLI delegation** (e.g., Claude Code CLI, Gemini CLI, ChatGPT localhost OAuth) or connect their ChatGPT/Claude/Gemini apps directly to the built-in **MCP Server**.
4. **Decoupled Rubric Grading:** The conversational tutor never grades mastery. A separate, non-conversational Rubric Grader evaluates responses against strict Concept Spec invariants and logs observed misconceptions.

## Repository Layout

```text
mastery-engine/
├── README.md
├── AGENTS.md                        # Guardrails and coding standards for AI agents
├── ARCHITECTURE.md                  # System architecture, learning science, and auth design
├── pyproject.toml                   # Python 3.12+ dependencies (FastAPI, Pydantic v2, FSRS-6, FastMCP)
├── db/
│   └── schema.sql                   # Relational SQLite schema (DAG, Specs, Coverage Ledger, FSRS-6, FSM state)
├── contracts/
│   ├── schemas.py                   # Pydantic v2 contracts (ConceptSpec, CoverageLedger, DepthAudit, GraderOutput)
│   ├── fsm.py                       # Deterministic Tutoring State Machine with hard pedagogical gates
│   └── mcp_tools.json               # MCP server tool definitions for ChatGPT / Claude / Gemini clients
├── evals/
│   └── adversarial_eval_rubric.md   # Anti-gaming and depth-verification test scenarios
└── docs/
    └── GITHUB_ISSUE_MVP_SPEC.md     # Complete GitHub Issue spec to kick off AI agent implementation
```

## Quickstart: Push to GitHub & Create the Build Issue

```bash
# 1. Unzip and initialize git
cd mastery-engine
git init
git add .
git commit -m "Initial scaffold: architecture, schema, FSM contracts, and MVP spec"

# 2. Create private GitHub repository and push (requires GitHub CLI `gh`)
gh repo create mastery-engine --private --source=. --push

# 3. Create the master MVP build issue from the spec file
gh issue create \
  --title "MVP Build Spec: Domain-Agnostic AI Mastery Engine (v0.1)" \
  --body-file docs/GITHUB_ISSUE_MVP_SPEC.md
```

## Local Verification of Starter Contracts

```bash
python3 -c "import sqlite3; conn = sqlite3.connect(':memory:'); conn.executescript(open('db/schema.sql').read()); print('SQLite schema valid')"
python3 contracts/fsm.py
```

## Run the headless engine

From the repository root, use Python 3.12 and install the runtime and development
dependencies into a virtual environment.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml --extra dev
```

Sign in to Claude Code or Gemini CLI using its subscription sign-in flow
before starting the server. Verify that the installed CLI can use that account
non-interactively with `--provider claude --check-provider` or
`--provider gemini --check-provider`. Gemini CLI availability depends on the
account's access. The adapter invokes `gemini` and does not invoke Antigravity
CLI. The separate API adapter is opt-in and reads `MASTERY_API_ENDPOINT`,
`MASTERY_API_MODEL`, and `MASTERY_API_KEY`.

```bash
.venv/bin/python -m mastery_engine.server --provider claude --db mastery.db --allow-compilation
```

`--allow-compilation` records local consent for multi-call goal creation and
coverage promotion for the selected provider in this database. Omit the flag to
reuse the stored decision, or use `--disallow-compilation` to revoke it. Goal
creation audits up to three concepts at once. After a failed audit, repeat the
same goal request with the same sources to reuse completed work. If your MCP
client lets you set a request timeout, allow several minutes for larger graphs.

For MCP clients that launch local stdio servers, configure the Python executable
with its absolute path and pass `-m mastery_engine.server --provider claude --db
/absolute/path/mastery.db`. Start it from the repository root or make the
repository importable via `PYTHONPATH`. Select `gemini` for Gemini CLI grading.

For a local Streamable HTTP client, add `--transport http --port 8000` and
connect to the server's `/mcp` endpoint. The server listens on loopback.
A hosted MCP client requires a reachable, authenticated deployment. The local
server does not include hosted authentication.

Pass `--source-root /absolute/path/to/sources` to enable local source files and
give `create_learning_goal` paths relative to that directory. Use a directory
containing only material you intend to send to the selected provider. PDF
extraction uses `pdftotext`. Select pages in local or HTTPS PDF sources with a
fragment such as `textbook.pdf#pages=220-260`. Each explicit range can cover up
to 60 pages, and at most 18,000 extracted characters per source enter the
compilation prompt. Public HTTPS sources can be passed directly.
If you omit sources, the compiler asks the provider to identify canonical HTTPS
sources and reads them before compiling.

Use `list_goals` to find a saved goal in a fresh chat and `get_goal_graph`
to see node IDs, status, and prerequisites. Use `inspect_coverage_ledger` to see
which topics were included or deferred. Start a node, submit a prediction,
then submit a learner response to a verification
probe. During the teaching stage, starting the node again restores the unlocked
lesson. The server sends grading to a separate provider call. Use the due-review
queue to return to provisional nodes for later transfer probes.

The companion REST API can run against the same SQLite database. Use a separate
port when running it alongside MCP.

```bash
.venv/bin/python -m mastery_engine.server --provider claude --db mastery.db --transport rest --port 8001
```

## Offline checks

```bash
.venv/bin/ruff check .
.venv/bin/mypy contracts mastery_engine tests
.venv/bin/python -m pytest -q
.venv/bin/python -m contracts.fsm
```

The offline MCP tests exercise the protocol with a deterministic provider.
Live adjudication, expert depth scoring, and the retention study use the
[adversarial evaluation rubric](evals/adversarial_eval_rubric.md).

## Run the companion dashboard

The dashboard uses Node.js 20.9 or newer. Its package manifest and lockfile
are in `web/`. From the repository root, install with this command.

```bash
npm --prefix web ci
```

If you are already in `web/`, run `npm ci` there.

Start the REST backend using your signed-in provider. The compilation flag grants
consent so you can create goals and promote deferred topics from the browser.
Set the source root to the directory containing your learning materials.

```bash
.venv/bin/python -m mastery_engine.server --provider claude --db mastery.db --source-root /absolute/path/to/sources --allow-compilation --transport rest --port 8001
```

In a second terminal, start the dashboard and open `http://127.0.0.1:3000`.

```bash
npm --prefix web run dev
```

If the REST backend runs on a different port, set `MASTERY_REST_URL` before
starting or building the dashboard. The browser uses a same-origin Next.js
proxy to reach the local backend.

Create a goal, select an available concept, and submit a prediction to unlock
its lesson. Use a fresh probe supplied by your tutor in the verification form.
To test MCP alongside the dashboard, connect the client to the same absolute
database path using the **MCP setup** tab. Use **Refresh progress** after a
change made in the MCP client.

Build and type-check the frontend with:

```bash
npm --prefix web run build
npm --prefix web run typecheck
```
