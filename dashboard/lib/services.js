// The four services of the shop, who calls whom, and where each box sits on the map.
// (The backend sends the same list in run_started; this copy lets the map show up before any run starts.)
export const SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"];

export const EDGES = [
  ["api-gateway", "order-service"],
  ["order-service", "payment-service"],
  ["order-service", "inventory-service"],
];

export const POSITIONS = {
  "api-gateway": { x: 155, y: 0 },
  "order-service": { x: 155, y: 98 },
  "payment-service": { x: 0, y: 196 },
  "inventory-service": { x: 310, y: 196 },
};

// ---- The agent team (used by the agent-flow diagram) ----
// Which stages each agent version has, in order. Same lists as backend/events.py.
export const STAGES = {
  single: ["investigator"],
  multi: ["triage", "metrics_agent", "trace_agent", "conclude"],
  verified: ["triage", "metrics_agent", "trace_agent", "conclude", "verify"],
};

export const STAGE_INFO = {
  investigator: { title: "Investigator", icon: "🕵️", role: "one agent, all the tools" },
  triage: { title: "Triage", icon: "🧭", role: "scans every metric and the call graph" },
  metrics_agent: { title: "Metrics analyst", icon: "📊", role: "reads metrics and logs" },
  trace_agent: { title: "Trace analyst", icon: "🔗", role: "follows requests across services" },
  conclude: { title: "Lead engineer", icon: "🧠", role: "weighs the reports, decides" },
  verify: { title: "Checker", icon: "🛡️", role: "tests the answer on the data" },
};

// Who hands work to whom.
export const STAGE_EDGES = [
  ["triage", "metrics_agent"],
  ["triage", "trace_agent"],
  ["metrics_agent", "conclude"],
  ["trace_agent", "conclude"],
  ["conclude", "verify"],
];

export const STAGE_POSITIONS = {
  investigator: { x: 0, y: 88 },
  triage: { x: 0, y: 88 },
  metrics_agent: { x: 200, y: 0 },
  trace_agent: { x: 200, y: 176 },
  conclude: { x: 400, y: 88 },
  verify: { x: 600, y: 88 },
};

// The "reconsider" step (lead engineer thinking again after an objection) belongs to the lead engineer's box.
export const stageOf = (step) => (step === "reconsider" ? "conclude" : step);
