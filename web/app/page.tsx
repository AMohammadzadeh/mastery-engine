"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Concept, type Coverage, type Goal, labels, type Review } from "./api";
import LearningGraph from "./graph";
import StudyDrawer from "./study";

const tabs = ["Learning map", "Coverage", "Reviews", "MCP setup"] as const;
type Tab = typeof tabs[number];
type WorkspaceData = { id: string; graph: Concept[]; coverage: Coverage[]; reviews: Review[] };

const groups = [
  { key: "in_scope", name: "In scope" },
  { key: "intentionally_deferred", name: "Deferred" },
  { key: "untested_edge_case", name: "Untested edge cases" },
] as const;

function message(error: unknown) {
  return error instanceof Error ? error.message : "The request failed.";
}

function NewGoal({ onCreate, onClose }: { onCreate: (goal: Goal) => void; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const sources = String(data.get("sources")).split("\n").map((item) => item.trim()).filter(Boolean);
    setBusy(true);
    setError("");
    try {
      onCreate(await api<Goal>("/goals", {
        title: String(data.get("title")).trim(), domain: String(data.get("domain")).trim(),
        target_outcome: String(data.get("outcome")).trim(), source_uris_or_paths: sources,
      }));
    } catch (error) { setError(message(error)); }
    finally { setBusy(false); }
  }
  return (
    <section className="new-goal panel" aria-labelledby="new-title">
      <div className="section-head"><h2 id="new-title">New learning goal</h2>
        <button className="icon-button" onClick={onClose} disabled={busy} aria-label="Close new goal form">×</button></div>
      <form className="stack" onSubmit={(event) => void submit(event)}>
        <label htmlFor="goal-title">Title</label>
        <input id="goal-title" name="title" required minLength={3} maxLength={200} placeholder="Understand PostgreSQL isolation" />
        <label htmlFor="goal-domain">Domain</label>
        <input id="goal-domain" name="domain" required minLength={2} maxLength={100} placeholder="Software engineering" />
        <label htmlFor="goal-outcome">Target outcome</label>
        <textarea id="goal-outcome" name="outcome" minLength={5} maxLength={2000} required rows={3} />
        <label htmlFor="goal-sources">Grounding sources <span className="muted">(optional)</span></label>
        <textarea id="goal-sources" name="sources" rows={3} placeholder="One HTTPS URL or configured local file per line" />
        {error && <p className="message error" role="alert">{error}</p>}
        <div className="actions"><button className="primary" disabled={busy}>{busy ? "Compiling and auditing…" : "Create goal"}</button></div>
      </form>
    </section>
  );
}

function Setup() {
  return (
    <section className="panel setup">
      <h2>Connect your tutor</h2>
      <ol>
        <li><strong>Check provider access.</strong> From the repository root, run the check for your signed-in provider.</li>
      </ol>
      <pre>.venv/bin/python -m mastery_engine.server --provider claude --check-provider</pre>
      <ol start={2}>
        <li><strong>Connect an MCP client.</strong> For a local stdio client, configure the virtual environment’s Python executable and the arguments below. Choose an absolute path to the same database used by the dashboard.</li>
      </ol>
      <pre>-m mastery_engine.server --provider claude --db /absolute/path/mastery.db</pre>
      <p>Use <code>--provider gemini</code> for a compatible Gemini CLI account. For a local Streamable HTTP client, add <code>--transport http --port 8000</code> and use <code>http://127.0.0.1:8000/mcp</code>. Hosted ChatGPT, Claude, and Gemini clients need a reachable authenticated MCP endpoint.</p>
      <ol start={3}><li><strong>Find your goal.</strong> Ask your client to run <code>list_goals</code>, then choose one and open its learning graph.</li></ol>
    </section>
  );
}

export default function Home() {
  const [goals, setGoals] = useState<Goal[]>([]);
  const [goalId, setGoalId] = useState("");
  const [data, setData] = useState<WorkspaceData | null>(null);
  const [tab, setTab] = useState<Tab>("Learning map");
  const [nodeId, setNodeId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [promoting, setPromoting] = useState<string | null>(null);

  useEffect(() => {
    const abort = new AbortController();
    api<Goal[]>("/goals", undefined, abort.signal).then((items) => {
      setGoals(items);
      setGoalId((current) => current || items[0]?.id || "");
    }).catch((error) => { if (!abort.signal.aborted) setError(message(error)); })
      .finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [revision]);

  useEffect(() => {
    if (!goalId) return;
    const abort = new AbortController();
    const id = encodeURIComponent(goalId);
    void Promise.all([
      api<Concept[]>(`/goals/${id}/graph`, undefined, abort.signal),
      api<Coverage[]>(`/goals/${id}/coverage`, undefined, abort.signal),
      api<Review[]>(`/reviews?goal_id=${id}`, undefined, abort.signal),
    ]).then(([graph, coverage, reviews]) => setData({ id: goalId, graph, coverage, reviews }))
      .catch((error) => { if (!abort.signal.aborted) setError(message(error)); });
    return () => abort.abort();
  }, [goalId, revision]);

  const goal = goals.find((item) => item.id === goalId);
  const view = data?.id === goalId ? data : null;
  const concept = view?.graph.find((item) => item.id === nodeId);
  const refresh = () => {
    setError("");
    setRevision((value) => value + 1);
  };
  function openNode(id: string) {
    setNodeId(id);
    setTab("Learning map");
  }

  async function promote(item: Coverage) {
    setError("");
    setPromoting(item.id);
    try {
      await api<Coverage[]>(`/goals/${encodeURIComponent(goalId)}/coverage/${encodeURIComponent(item.id)}/promote`, {});
      refresh();
    } catch (error) { setError(message(error)); }
    finally { setPromoting(null); }
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark" aria-hidden="true">✳︎</span>Mastery Engine</div>
        <nav aria-label="Workspace" className="nav">
          {tabs.map((name) => <button key={name} aria-current={tab === name ? "page" : undefined}
            onClick={() => { setTab(name); setCreating(false); }}>{name}</button>)}
        </nav>
        <button className="primary add" onClick={() => setCreating((value) => !value)}>+ New goal</button>
      </header>
      <main>
        <div className="page-head">
          <div><h1>{tab}</h1>{goal && <p>{goal.target_outcome}</p>}</div>
          {goals.length > 0 && <div className="goal-picker">
            <label htmlFor="goal">Learning goal</label>
            <select id="goal" value={goalId} onChange={(event) => { setGoalId(event.target.value); setNodeId(null); setError(""); }}>
              {goals.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
            <button className="text-button refresh" onClick={refresh}>Refresh progress</button>
          </div>}
        </div>
        {error && <div className="message error" role="alert">{error} <button className="text-button" onClick={refresh}>Retry</button></div>}
        {creating && <NewGoal onClose={() => setCreating(false)} onCreate={(newGoal) => {
          setGoals((items) => [...items, newGoal]); setGoalId(newGoal.id); setNodeId(null);
          setTab("Learning map"); setCreating(false); refresh();
        }} />}
        {tab === "MCP setup" && <Setup />}
        {tab !== "MCP setup" && !goal && !creating && !error && (
          <section className="empty panel">
            <span className="empty-mark" aria-hidden="true">✳︎</span>
            <h2>{loading ? "Loading your workspace…" : "What do you want to master?"}</h2>
            {!loading && <><p>Create a goal to map its prerequisites and track what you learn.</p>
              <button className="primary" onClick={() => setCreating(true)}>Create a learning goal</button></>}
          </section>
        )}
        {tab !== "MCP setup" && goal && !view && !error && <p role="status" className="message">Loading goal…</p>}
        {view && tab === "Learning map" && (
          <div className={`workspace ${concept ? "with-drawer" : ""}`}>
            <section className="panel graph-panel">
              <div className="section-head graph-head"><div><h2>{goal?.title}</h2><p>{view.graph.length} concepts</p></div>
                <ul className="legend" aria-label="Mastery statuses">
                  {Object.entries(labels).map(([key, label]) => <li key={key} data-status={key}><span className="dot" />{label}</li>)}
                </ul>
              </div>
              {view.graph.length > 0 ? <LearningGraph key={goalId} concepts={view.graph} selected={nodeId} onSelect={openNode} /> :
                <div className="empty">This goal has no concepts yet.</div>}
            </section>
            {concept && <StudyDrawer key={concept.id} concept={concept} onClose={() => setNodeId(null)} onChange={refresh} onSelect={openNode} />}
          </div>
        )}
        {view && tab === "Coverage" && (
          <div className="coverage-grid">{groups.map((group) => (
            <section className="panel coverage-group" key={group.key}>
              <h2>{group.name}</h2>
              {view.coverage.filter((item) => item.bucket === group.key).map((item) => (
                <article key={item.id}><h3>{item.topic_title}</h3>
                  <p>{item.rationale}</p>
                  {item.recommended_raw_reading && <p className="muted">Reading · {item.recommended_raw_reading}</p>}
                  {item.source_citations.length > 0 && <p className="muted">Sources · {Array.from(new Set(item.source_citations.map((item) => item.source_title))).join(", ")}</p>}
                  {item.node_id && <button className="text-button" onClick={() => openNode(item.node_id!)}>Open concept →</button>}
                  {item.bucket === "intentionally_deferred" && <button className="secondary" disabled={promoting !== null} onClick={() => void promote(item)}>
                    {promoting === item.id ? "Auditing…" : "Bring into scope"}</button>}
                </article>
              ))}
              {!view.coverage.some((item) => item.bucket === group.key) && <p className="muted">No entries.</p>}
            </section>
          ))}</div>
        )}
        {view && tab === "Reviews" && (
          <section className="panel reviews">
            <h2>Review queue</h2>
            {!view.reviews.length && <p className="muted">You’re caught up. Concepts will appear here when they’re due.</p>}
            {view.reviews.map((item) => <article key={item.node_id} className="review-row">
              <div><h3>{item.title}</h3><p className="muted">{item.adjacent ? "Related practice" : item.due_at ?
                `Scheduled ${new Date(item.due_at).toLocaleDateString()}` : "Ready for review"}</p>
                {item.active_misconceptions.length > 0 && <ul>{item.active_misconceptions.map((text) => <li key={text}>{text}</li>)}</ul>}
              </div><button className="secondary" onClick={() => openNode(item.node_id)}>Open review</button>
            </article>)}
          </section>
        )}
      </main>
    </div>
  );
}
