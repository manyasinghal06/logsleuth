// Where the backend (7A, 7B) is running. To use another address, create dashboard/.env.local with
// NEXT_PUBLIC_API_URL=http://your-address and restart `npm run dev`.
export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8100";

async function getJson(path) {
  const response = await fetch(`${API_URL}${path}`);
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  return response.json();
}

export const fetchScenarios = () => getJson("/api/scenarios"); // [{id, start, end}]
export const fetchReplays = () => getJson("/api/replays"); // {s06: ["single", "verified"], ...}

// The address of the live event stream for one investigation.
export function streamUrl(scenarioId, version, speed) {
  return `${API_URL}/api/investigate/${scenarioId}/stream?mode=replay&version=${version}&speed=${speed}`;
}