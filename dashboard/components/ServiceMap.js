"use client";

import { useMemo } from "react";
import { Handle, Position, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { EDGES, POSITIONS, SERVICES } from "@/lib/services";

// One box on the map. React Flow gives it the "data" we prepared below.
// The handles are the little connection points where the arrows attach; they are hidden.
function ServiceNode({ data }) {
  return (
    <div className={`svc-node ${data.level}`}>
      <Handle type="target" position={Position.Top} className="hidden-handle" />
      <div className="svc-name">{data.label}</div>
      <div className="svc-state">{data.stateText}</div>
      {data.fault && <div className="svc-fault">{data.fault}</div>}
      {data.actual && <div className="svc-actual">✔ real cause</div>}
      <Handle type="source" position={Position.Bottom} className="hidden-handle" />
    </div>
  );
}

// Defined once, outside the component, so React Flow does not rebuild it on every render.
const nodeTypes = { service: ServiceNode };

// For each service: how many times was it named, was it the final answer, is it the real cause.
function summarize(state) {
  const info = {};
  SERVICES.forEach((name) => {
    info[name] = { votes: 0, mentions: 0, fault: null, final: false, actual: false };
  });
  state.suspects.forEach((update) => {
    const item = info[update.service];
    if (!item) return;
    item.mentions += 1;
    if (update.rank === 1) item.votes += 1;
    if (update.fault_type) item.fault = update.fault_type;
  });
  if (state.answer && info[state.answer.service]) info[state.answer.service].final = true;
  if (state.done && info[state.done.key.service]) info[state.done.key.service].actual = true;
  return info;
}

function describe(item) {
  if (item.final) return { level: "final", stateText: "Answer: root cause" };
  if (item.votes > 0) return { level: "suspect", stateText: `Top suspect ×${item.votes}` };
  if (item.mentions > 0) return { level: "mention", stateText: "Mentioned" };
  return { level: "none", stateText: "No suspicion" };
}

export default function ServiceMap({ state }) {
  const edges = state.run ? state.run.edges : EDGES;

  const nodes = useMemo(() => {
    const info = summarize(state);
    return SERVICES.map((name) => ({
      id: name,
      type: "service",
      position: POSITIONS[name],
      data: { label: name, fault: info[name].fault, actual: info[name].actual, ...describe(info[name]) },
    }));
  }, [state]);

  const flowEdges = useMemo(
    () => edges.map(([from, to]) => ({ id: `${from}-${to}`, source: from, target: to, animated: state.status === "running" })),
    [edges, state.status],
  );

  return (
    <section className="panel map-panel">
      <h2>Service map</h2>
      <div className="map">
        <ReactFlow
          nodes={nodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.15 }}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          panOnDrag={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
        />
      </div>
      <p className="muted small">Arrows show who calls whom. Boxes change as the agent names suspects.</p>
    </section>
  );
}