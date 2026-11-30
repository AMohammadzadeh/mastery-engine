export type Status = "locked" | "available" | "in_progress" | "provisional" | "mastered" | "decaying";
export type Goal = { id: string; title: string; target_outcome: string; domain: string };
export type Concept = { id: string; title: string; target_depth: string; mastery_status: Status; prerequisites: string[] };
export type Citation = { source_title: string; location: string; claim_supported: string };
export type Coverage = {
  id: string; topic_title: string; bucket: "in_scope" | "intentionally_deferred" | "untested_edge_case";
  rationale: string; node_id: string | null; recommended_raw_reading: string | null; source_citations: Citation[];
};
export type Review = { node_id: string; title: string; due_at: string | null; adjacent: boolean; active_misconceptions: string[] };
export type Lesson = { core_mental_model: string; invariants: string[]; worked_example: string; boundary_condition: string };
export type StudySpec = { tutorial_lies: string[]; source_citations: Citation[] };
export type Session = {
  stage: "diagnose" | "predict_attempt" | "teach_atomic" | "verify_probe" | "remediate" | "prereq_dropdown" | "provisional_wait" | "mastered_review";
  prediction_prompt: string | null; repair_node_id: string | null; lesson: Lesson | null;
};
export type Hint = { level: number; guidance: string; assisted: boolean };
export type Grade = { mastery_status: Status; reason: string; assisted: boolean; resumed_node_id: string | null };

export const labels: Record<Status, string> = {
  locked: "Locked", available: "Available", in_progress: "In progress", provisional: "Provisional",
  mastered: "Mastered", decaying: "Decaying",
};

export async function api<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/mastery${path}`, {
    signal,
    ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail :
      Array.isArray(detail) ? detail.map((item) => item.msg).join("; ") :
      "Could not reach the learning engine. Check that the REST server is running.");
  }
  return response.json() as Promise<T>;
}
