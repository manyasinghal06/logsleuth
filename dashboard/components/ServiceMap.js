"use client";

import { createContext, useContext, useMemo, useRef } from "react";
import { Background, Handle, Position, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { EDGES, POSITIONS, SERVICES } from "@/lib/services";
import AutoFit from "./AutoFit";

// The live information for every service (suspicion, fault, "you broke this"). The boxes read it from here.
// Why not put it inside the box objects? React Flow forgets the measured size of a box object that is replaced, and
// we would replace all of them on every event. So the box objects below never change; only this context does.
const MapContext = createContext({});

// One box on the map. The handles are the little connection points where the arrows attach; they are hidden.
function ServiceNode({ id }) {
  const data = useContext(MapContext)[id] || { label: id, level: "none", stateText: "" };
  return (
    <div className={`svc-node ${data.level}`}>
      <Handle type="target" position={Position.Top} className="hidden-handle" />
      {data.broken && <div className="svc-broken">💥 you broke this</div>}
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
const NODES = SERVICES.map((name) => ({ id: name, type: "service", position: POSITIONS[name], data: {} })); // never replaced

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

// `broken` is the service the user broke in a live run. Only the user's screen knows it, the agent never does.
export default function ServiceMap({ state, broken }) {
  const box = useRef(null); // the panel the diagram lives in (AutoFit watches its size)
  const edges = state.run ? state.run.edges : EDGES;

  const info = useMemo(() => {
    const found = summarize(state);
    return Object.fromEntries(SERVICES.map((name) => [name, {
      label: name, broken: broken === name, fault: found[name].fault, actual: found[name].actual, ...describe(found[name]),
    }]));
  }, [state, broken]);

  const flowEdges = useMemo(
    () => edges.map(([from, to]) => ({ id: `${from}-${to}`, source: from, target: to, animated: state.status === "running" })),
    [edges, state.status],
  );

  return (
    <section className="panel map-panel">
      <div className="flow-head"><h2>Service map</h2><span className="muted small">who calls whom, and who is suspected</span></div>
      <div className="map" ref={box}>
        <MapContext.Provider value={info}>
        <ReactFlow
          nodes={NODES}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.14 }}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          panOnDrag={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
        >
          <Background color="#24324f" gap={20} size={1.5} />
          <AutoFit containerRef={box} padding={0.14} />
        </ReactFlow>
        </MapContext.Provider>
      </div>
    </section>
  );
}
