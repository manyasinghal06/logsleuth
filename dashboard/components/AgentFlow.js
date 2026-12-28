"use client";

import { createContext, useContext, useMemo, useRef } from "react";
import { Background, Handle, Position, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { STAGE_EDGES, STAGE_INFO, STAGE_POSITIONS, stageOf } from "@/lib/services";
import AutoFit from "./AutoFit";

// What every box shows right now (waiting / working / done, selected). The boxes read it from here, so the box objects
// themselves never change (see the note in ServiceMap.js).
const FlowContext = createContext({});

function StageNode({ id }) {
  const data = useContext(FlowContext)[id] || { icon: "", title: id, role: "", status: "waiting", stateText: "" };
  return (
    <div className={`stage-node ${data.status} ${data.selected ? "selected" : ""}`}>
      <Handle type="target" position={Position.Left} className="hidden-handle" />
      <div className="stage-top">
        <span className="stage-icon">{data.icon}</span>
        <span className="stage-title">{data.title}</span>
      </div>
      <div className="stage-role">{data.role}</div>
      <div className="stage-state">{data.stateText}</div>
      <Handle type="source" position={Position.Right} className="hidden-handle" />
    </div>
  );
}

const nodeTypes = { stage: StageNode };

const formatTokens = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);

// What to show on one box, worked out from the cards that belong to that stage.
function describeStage(stage, cards) {
  const mine = cards.filter((card) => stageOf(card.step) === stage);
  if (mine.length === 0) return { status: "waiting", stateText: "Waiting" };

  const working = mine.some((card) => card.status === "running");
  const tools = mine.reduce((sum, card) => sum + card.tools.length, 0);
  const tokens = mine.reduce((sum, card) => sum + card.tokens, 0);
  if (working) return { status: "running", stateText: "Working…" };

  if (stage === "verify") {
    const verdicts = mine.filter((card) => card.summary).map((card) => card.summary.passed);
    const objections = verdicts.filter((passed) => passed === false).length;
    if (verdicts[verdicts.length - 1] === false) return { status: "objected", stateText: "Objected to the answer" };
    if (objections > 0) return { status: "done", stateText: "Passed after the lead reconsidered" };
    return { status: "done", stateText: "Passed" };
  }

  const parts = [];
  if (tools > 0) parts.push(`${tools} tool${tools === 1 ? "" : "s"}`);
  if (tokens > 0) parts.push(`${formatTokens(tokens)} tokens`);
  return { status: "done", stateText: parts.join(" · ") || "Done" };
}

export default function AgentFlow({ stages, cards, selected, onSelect }) {
  const box = useRef(null); // the panel the diagram lives in (AutoFit watches its size)
  const stagesKey = stages.join(",");
  const nodes = useMemo(
    () => stagesKey.split(",").map((stage) => ({ id: stage, type: "stage", position: STAGE_POSITIONS[stage], data: {} })),
    [stagesKey],
  );
  const info = useMemo(
    () => Object.fromEntries(stages.map((stage) => [stage, {
      ...STAGE_INFO[stage], ...describeStage(stage, cards), selected: selected === stage,
    }])),
    [stages, cards, selected],
  );

  const edges = useMemo(() => {
    const status = Object.fromEntries(stages.map((stage) => [stage, describeStage(stage, cards).status]));
    return STAGE_EDGES
      .filter(([from, to]) => stages.includes(from) && stages.includes(to))
      .map(([from, to]) => ({ id: `${from}-${to}`, source: from, target: to, animated: status[to] === "running" }));
  }, [stages, cards]);

  return (
    <section className="panel flow-panel">
      <div className="flow-head">
        <h2>The agent team</h2>
        <span className="muted small">Click an agent to filter the log below</span>
      </div>
      <div className="flow" ref={box}>
        <FlowContext.Provider value={info}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodeClick={(event, node) => onSelect(node.id)}
          fitView
          fitViewOptions={{ padding: 0.08 }}
          nodesDraggable={false}
          nodesConnectable={false}
          panOnDrag={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
        >
          <Background color="#24324f" gap={20} size={1.5} />
          <AutoFit containerRef={box} padding={0.08} />
        </ReactFlow>
        </FlowContext.Provider>
      </div>
    </section>
  );
}
