// The four services of the shop, who calls whom, and where each box sits on the map.
// (The backend sends the same list in run_started; this copy lets the map show up before any run starts.)
export const SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"];

export const EDGES = [
  ["api-gateway", "order-service"],
  ["order-service", "payment-service"],
  ["order-service", "inventory-service"],
];

export const POSITIONS = {
  "api-gateway": { x: 160, y: 0 },
  "order-service": { x: 160, y: 120 },
  "payment-service": { x: 0, y: 250 },
  "inventory-service": { x: 320, y: 250 },
};