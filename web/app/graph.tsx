"use client";

import { Background, BackgroundVariant, Controls, Handle, Position, ReactFlow, useReactFlow } from "@xyflow/react";
import type { Edge, Node, NodeProps } from "@xyflow/react";
import { useEffect, useMemo, useRef, type RefObject } from "react";
import { type Concept, labels } from "./api";

type StudyNode = Node<{ concept: Concept }, "study">;

function ConceptCard({ data, selected }: NodeProps<StudyNode>) {
  const { concept } = data;
  return (
    <div className={`concept-card ${selected ? "selected" : ""}`} data-status={concept.mastery_status}>
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <div className="concept-meta"><span className="dot" />{labels[concept.mastery_status]}</div>
      <strong>{concept.title}</strong>
      <span className="concept-depth">{concept.target_depth.replaceAll("_", " ")}</span>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  );
}
const nodeTypes = { study: ConceptCard };

function diagram(concepts: Concept[], selected: string | null) {
  const depths = new Map<string, number>();
  const rows = new Map<number, Concept[]>();
  for (const concept of concepts) {
    const depth = Math.max(0, ...concept.prerequisites.map((id) => (depths.get(id) ?? 0) + 1));
    depths.set(concept.id, depth);
    rows.set(depth, [...(rows.get(depth) ?? []), concept]);
  }
  const nodes: StudyNode[] = [...rows].flatMap(([depth, row]) =>
    row.map((concept, index) => ({
      id: concept.id, type: "study", data: { concept }, selected: selected === concept.id,
      ariaLabel: `${concept.title}, ${labels[concept.mastery_status]}`,
      position: { x: (index - (row.length - 1) / 2) * 248, y: depth * 145 },
    })),
  );
  const edges: Edge[] = concepts.flatMap((concept) => concept.prerequisites.map((id) => ({
    id: `${id}:${concept.id}`, source: id, target: concept.id, type: "smoothstep",
    style: { stroke: "#a6b3a7", strokeWidth: 1.6 },
  })));
  return { nodes, edges };
}

function FitOnResize({ container }: { container: RefObject<HTMLDivElement | null> }) {
  const { fitView } = useReactFlow();
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    let previous = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth !== previous) {
        previous = element.clientWidth;
        void fitView({ padding: 0.16, maxZoom: 1 });
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [container, fitView]);
  return null;
}

export default function LearningGraph({ concepts, selected, onSelect }: {
  concepts: Concept[]; selected: string | null; onSelect: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const { nodes, edges } = useMemo(() => diagram(concepts, selected), [concepts, selected]);
  return (
    <div ref={container} className="graph-canvas" aria-label="Prerequisite graph" onKeyDown={(event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const target = event.target;
      const nodeId = target instanceof HTMLElement ? target.closest(".react-flow__node")?.getAttribute("data-id") : null;
      if (nodeId) { event.preventDefault(); onSelect(nodeId); }
    }}>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
        onNodeClick={(_, node) => onSelect(node.id)}
        fitView fitViewOptions={{ padding: 0.16, maxZoom: 1 }} minZoom={0.15}
        nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}>
        <Background variant={BackgroundVariant.Dots} gap={21} size={1} color="#ccd3c7" />
        <Controls showInteractive={false} />
        <FitOnResize container={container} />
      </ReactFlow>
    </div>
  );
}
