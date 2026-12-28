// Where the backend (7A, 7B) is running. To use another address, create dashboard/.env.local with
// NEXT_PUBLIC_API_URL=http://your-address and restart `npm run dev`.
export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8100";

async function getJson(path) {
  const response = await fetch(`${API_URL}${path}`);
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  return response.json();
}

// [{id, number, title, blurb, kind, start, end}] and, with spoilers, also {cause: {service, fault_type}}
// A free server falls asleep when nobody uses it and needs up to a minute to wake up. So loading is simply tried again
// every few seconds for a while, instead of showing an error straight away.
export function keepTrying(load, tries = 30, waitMs = 4000) {
  return load().catch((error) => {
    if (tries <= 1) return Promise.reject(error);
    return new Promise((resolve) => setTimeout(resolve, waitMs)).then(() => keepTrying(load, tries - 1, waitMs));
  });
}

export const fetchScenarios = (spoilers = false) => getJson(`/api/scenarios?spoilers=${spoilers}`);
export const fetchReplays = () => getJson("/api/replays"); // {s06: ["single", "verified"], ...}
export const fetchHealth = () => getJson("/api/health");

// The address of the live event stream for one investigation.
export function streamUrl(scenarioId, version, speed) {
  return `${API_URL}/api/investigate/${scenarioId}/stream?mode=replay&version=${version}&speed=${speed}`;
}

// ---- Break the shop (live) ----
// [{id, title, story, service, fault_type}]: the failures the user can choose from
export const fetchFailures = () => getJson("/api/live/failures");
// {shop: {service: {up, fault}}, ready, problem, busy, recovering, budget: {used, limit, runs_left}}
export const fetchLiveStatus = () => getJson("/api/live/status");

// Clears every fault in the shop (and restarts a service that leaked memory).
export async function restoreShop() {
  const response = await fetch(`${API_URL}/api/live/restore`, { method: "POST" });
  if (!response.ok) throw new Error(`restore answered ${response.status}`);
  return response.json();
}

// The address of the live stream. Opening it BREAKS the shop for real.
export function liveStreamUrl(failureId, version) {
  return `${API_URL}/api/live/stream?failure=${encodeURIComponent(failureId)}&version=${version}`;
}
