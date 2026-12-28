const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-12-20T12:40:04.656Z" -> "20 Dec"
export function formatDay(iso) {
  return `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
}

// -> "12:40" (UTC)
export const formatClock = (iso) => iso.slice(11, 16);

// The kinds of incident, with an icon each. "kind" comes from the backend (backend/labels.py).
export const KINDS = {
  slow: { icon: "⏱️", label: "Slow" },
  failing: { icon: "⚠️", label: "Failing" },
  degrading: { icon: "📈", label: "Degrading" },
  timeouts: { icon: "⌛", label: "Timeouts" },
  other: { icon: "❔", label: "Other" },
};
