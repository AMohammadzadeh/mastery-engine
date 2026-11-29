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

Sign in to Claude Code or Gemini CLI using its subscription sign-in flow before
starting the server. Select the corresponding provider explicitly. The API
adapter is a separate opt-in and reads `MASTERY_API_ENDPOINT`,
`MASTERY_API_MODEL`, and `MASTERY_API_KEY`.

```bash
.venv/bin/python -m mastery_engine.server --provider claude --db mastery.db
```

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
extraction uses `pdftotext`. Public HTTPS sources can be passed directly.
If you omit sources, the compiler asks the provider to identify canonical HTTPS
sources and reads them before compiling.

Use `inspect_coverage_ledger` to find a node ID after creating a goal.
Start a node, submit a prediction, then submit a learner response to a verification
probe. The server sends grading to a separate provider call. Use the due-review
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
