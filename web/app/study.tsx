"use client";

import { type FormEvent, useState } from "react";
import { api, type Concept, type Grade, type Hint, labels, type Lesson, type Session, type StudySpec } from "./api";

const feedback: Record<string, string> = {
  failed_rubric_invariants: "The answer missed part of the rubric. Try a new probe.",
  assisted_attempt_blocks_promotion: "This attempt was assisted, so it cannot advance mastery.",
  promoted_to_provisional_awaiting_spacing_gap: "Provisional pass recorded. A fresh unassisted transfer or spot-the-flaw probe can confirm mastery after 72 hours.",
  promoted_to_mastered_after_delayed_unassisted_transfer: "Mastery confirmed. Future reviews will keep it fresh.",
  mastery_reinforced: "Review recorded. Mastery reinforced.",
  prerequisite_repaired: "Prerequisite repaired. Return to the original concept to continue.",
};

function describeGrade(grade: Grade) {
  if (grade.reason.startsWith("spacing_lock_active")) {
    return "Pass recorded. The 72-hour spacing window is still active.";
  }
  if (grade.reason.startsWith("prereq_dropdown")) {
    return "The grader identified a prerequisite gap. Repair it before continuing here.";
  }
  return feedback[grade.reason] ?? "Verification recorded.";
}

export default function StudyDrawer({ concept, onClose, onChange, onSelect }: {
  concept: Concept; onClose: () => void; onChange: () => void; onSelect: (id: string) => void;
}) {
  const [session, setSession] = useState<Session | null>(null);
  const [spec, setSpec] = useState<StudySpec | null>(null);
  const [prediction, setPrediction] = useState("");
  const [prompt, setPrompt] = useState("");
  const [response, setResponse] = useState("");
  const [primitive, setPrimitive] = useState("feynman_probe");
  const [revealed, setRevealed] = useState(false);
  const [hint, setHint] = useState<Hint | null>(null);
  const [grade, setGrade] = useState<Grade | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const route = `/nodes/${encodeURIComponent(concept.id)}`;

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (error) { setError(error instanceof Error ? error.message : "The request failed."); }
    finally { setBusy(false); }
  }

  async function loadSession() {
    const next = await api<Session>(`${route}/session`, {});
    setSession(next);
    if (next.lesson) setSpec(await api<StudySpec>(`${route}/spec`));
    else setSpec(null);
  }

  function predict(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const lesson = await api<Lesson>(`${route}/prediction`, { user_response: prediction });
      setSession((current) => current && { ...current, stage: "teach_atomic", lesson });
      onChange();
      setSpec(await api<StudySpec>(`${route}/spec`));
    });
  }

  function verify(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const result = await api<Grade>(`${route}/verification`, {
        primitive_type: primitive, probe_prompt: prompt.trim(), user_response: response.trim(),
        answer_revealed: revealed,
      });
      setGrade(result);
      setHint(null);
      setPrompt("");
      setResponse("");
      setRevealed(false);
      onChange();
      await loadSession();
    });
  }

  const verifying = session && ["teach_atomic", "verify_probe", "remediate", "provisional_wait", "mastered_review"].includes(session.stage);
  return (
    <aside className="drawer" aria-label={`Study ${concept.title}`}>
      <div className="drawer-top">
        <span className="status-pill" data-status={concept.mastery_status}><span className="dot" />{labels[concept.mastery_status]}</span>
        <button className="icon-button" aria-label="Close concept" onClick={onClose}>×</button>
      </div>
      <h2>{concept.title}</h2>
      {error && <p className="message error" role="alert">{error}</p>}
      {!session && (
        <div className="study-section">
          <p className="muted">{concept.mastery_status === "locked" ?
            "Complete the prerequisite concepts to begin this session." :
            "Start or pick up your study session for this concept."}</p>
          {concept.mastery_status !== "locked" && (
            <button className="primary" disabled={busy} onClick={() => void run(async () => {
              await loadSession();
              onChange();
            })}>Start or resume</button>
          )}
        </div>
      )}
      {session?.prediction_prompt && (
        <form className="study-section stack" onSubmit={predict}>
          <label htmlFor="prediction">{session.prediction_prompt}</label>
          <textarea id="prediction" required minLength={20} maxLength={16000} rows={4}
            value={prediction} onChange={(event) => setPrediction(event.target.value)} />
          <button className="primary" disabled={busy || prediction.trim().length < 20}>Submit prediction</button>
        </form>
      )}
      {session?.lesson && (
        <section className="study-section lesson">
          <h3>Mental model</h3><p>{session.lesson.core_mental_model}</p>
          <h3>Invariants</h3><ul>{session.lesson.invariants.map((text) => <li key={text}>{text}</li>)}</ul>
          <h3>Worked example</h3><p>{session.lesson.worked_example}</p>
          <h3>Boundary condition</h3><p>{session.lesson.boundary_condition}</p>
          {spec && <>
            <h3>Common oversimplifications</h3><ul>{spec.tutorial_lies.map((text) => <li key={text}>{text}</li>)}</ul>
            <h3>Sources</h3><ul>{spec.source_citations.map((item, index) => (
              <li key={index}><strong>{item.source_title}</strong> · {item.location}<br />{item.claim_supported}</li>
            ))}</ul>
          </>}
        </section>
      )}
      {grade && (
        <div className="message" role="status">
          <p>{describeGrade(grade)}</p>
          {grade.resumed_node_id && <button className="secondary" onClick={() => onSelect(grade.resumed_node_id!)}>Return to prior concept</button>}
        </div>
      )}
      {session?.repair_node_id && (
        <div className="study-section stack">
          <p>Verification is paused while you repair a prerequisite.</p>
          <button className="primary" onClick={() => onSelect(session.repair_node_id!)}>Open prerequisite</button>
        </div>
      )}
      {verifying && (
        <form className="study-section stack" onSubmit={verify}>
          <h3>Verify your understanding</h3>
          <label htmlFor="primitive">Probe type</label>
          <select id="primitive" value={primitive} onChange={(event) => setPrimitive(event.target.value)}>
            <option value="feynman_probe">Feynman explanation</option>
            <option value="spot_the_flaw">Spot the flaw</option>
            <option value="transfer_challenge">Transfer challenge</option>
            <option value="diagnostic_triage">Diagnostic triage</option>
          </select>
          <label htmlFor="probe">Probe prompt</label>
          <textarea id="probe" required rows={2} maxLength={8000} value={prompt}
            onChange={(event) => setPrompt(event.target.value)} placeholder="Paste a fresh question from your tutor." />
          <label htmlFor="answer">Your response</label>
          <textarea id="answer" required rows={4} maxLength={16000} value={response}
            onChange={(event) => setResponse(event.target.value)} />
          <label className="checkbox"><input type="checkbox" checked={revealed}
            onChange={(event) => setRevealed(event.target.checked)} /> I saw the answer</label>
          {hint && <p className="message" role="status"><strong>Hint {hint.level}{hint.assisted ? " · Assisted" : ""}</strong><br />{hint.guidance}</p>}
          <div className="actions">
            <button type="button" className="secondary" disabled={busy || hint?.level === 3}
              onClick={() => void run(async () => {
                setHint(await api<Hint>(`${route}/hint`, {}));
                await loadSession();
              })}>Get hint</button>
            <button className="primary" disabled={busy || !prompt.trim() || !response.trim()}>Submit for grading</button>
          </div>
        </form>
      )}
      {busy && <p className="muted" role="status">Working…</p>}
    </aside>
  );
}
