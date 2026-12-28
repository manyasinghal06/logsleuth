"use client";

import { SERVICES } from "@/lib/services";

// The left column of the "Break the shop" tab: is the shop healthy, and what is broken right now.
export default function ShopPanel({ status }) {
  const shop = (status && status.shop) || {};
  const recovering = (status && status.recovering) || [];

  const row = (name) => {
    const info = shop[name];
    if (recovering.includes(name)) return { cls: "recovering", text: "restarting…" };
    if (!info) return { cls: "down", text: "checking…" };
    if (!info.up) return { cls: "down", text: "not reachable" };
    if (info.fault && info.fault !== "none") return { cls: "broken", text: `broken: ${info.fault}` };
    return { cls: "ok", text: "healthy" };
  };

  return (
    <div className="incident-panel shop-panel">
      <div className="incident-head"><h2>The shop</h2><span className="muted small">live</span></div>
      <ul className="shop-list">
        {SERVICES.map((name) => {
          const r = row(name);
          return (
            <li key={name} className={`shop-row ${r.cls}`}>
              <span className="shop-dot" />
              <span className="shop-name">{name}</span>
              <span className="shop-state">{r.text}</span>
            </li>
          );
        })}
      </ul>

      {status && (
        <p className={`traffic ${status.traffic_rps !== null && status.traffic_rps >= 0.5 ? "" : "none"}`}>
          Customer traffic: <b>{status.traffic_rps === null || status.traffic_rps === undefined ? "unknown" : `${status.traffic_rps} requests/s`}</b>
          {status.traffic_rps !== null && status.traffic_rps < 0.5 && " (nobody is using the shop yet: Break now starts the load generator for you)"}
        </p>
      )}

      <h3 className="shop-h">How a live run works</h3>
      <ol className="how">
        <li>You choose a failure. The shop <b>really</b> breaks.</li>
        <li>It stays broken for 2 minutes while customers keep using it.</li>
        <li>The failure is removed. The agents get <b>only the time window</b> and the monitoring tools.</li>
        <li>They find the cause. Only then is the answer key shown, so you can see if they were right.</li>
      </ol>
      {status && status.problem && !status.busy && <p className="hint warn-text">{status.problem}</p>}
    </div>
  );
}
