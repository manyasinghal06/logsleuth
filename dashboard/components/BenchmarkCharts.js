"use client";

import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ErrorBar, Legend, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { API_URL } from "@/lib/api";
import { SYSTEM_COLORS } from "@/lib/colors";

const percent = (value) => `${Math.round(value)}%`;

// The first chart: one bar per system, with the 95% range drawn as a thin whisker on top of each bar.
function OverallChart({ overall }) {
  // ErrorBar wants "how far below" and "how far above" the bar the range reaches
  const data = overall.map((row) => ({ ...row, range: [row.both - row.low, row.high - row.both] }));
  return (
    <ResponsiveContainer width="100%" height={320}>
      <BarChart data={data} margin={{ top: 16, right: 16, left: 0, bottom: 8 }}>
        <CartesianGrid vertical={false} stroke="#e5e7eb" />
        <XAxis dataKey="name" tick={{ fontSize: 12 }} />
        <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 12 }} />
        <Tooltip formatter={(value) => `${value}%`} labelFormatter={(label) => label} />
        <Bar dataKey="both" name="Service and fault type both right" maxBarSize={72} radius={[4, 4, 0, 0]} isAnimationActive={false}>
          {data.map((row) => <Cell key={row.id} fill={SYSTEM_COLORS[row.id]} />)}
          <ErrorBar dataKey="range" width={8} stroke="#333333" strokeWidth={1.5} isAnimationActive={false} />
          <LabelList dataKey="both" position="insideBottom" formatter={percent} fill="#ffffff" fontSize={13} fontWeight={700} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

// The second chart: the same systems, split by fault type (or severity level).
function GroupedChart({ groups, systems }) {
  const data = groups.map((group) => ({ name: `${group.name} (n=${group.n})`, ...group.values }));
  return (
    <ResponsiveContainer width="100%" height={340}>
      <BarChart data={data} margin={{ top: 16, right: 16, left: 0, bottom: 8 }}>
        <CartesianGrid vertical={false} stroke="#e5e7eb" />
        <XAxis dataKey="name" tick={{ fontSize: 12 }} />
        <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 12 }} />
        <Tooltip formatter={(value) => `${value}%`} />
        <Legend verticalAlign="bottom" wrapperStyle={{ paddingTop: 8 }} itemSorter={null}
          formatter={(value) => <span style={{ color: "#333333" }}>{value}</span>} />
        {systems.map((system) => (
          <Bar key={system.id} dataKey={system.id} name={system.name} fill={SYSTEM_COLORS[system.id]} maxBarSize={28} radius={[3, 3, 0, 0]} isAnimationActive={false}>
            <LabelList dataKey={system.id} position="top" formatter={(v) => Math.round(v)} fontSize={10} fill="#444444" />
          </Bar>
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

// The same numbers as a table: for reading exact values, and for anyone who cannot use the chart.
function Tiles({ overall }) {
  const baseline = overall.find((row) => row.id === "baseline");
  const agents = overall.filter((row) => row.id !== "baseline");
  if (!baseline || agents.length === 0) return null;
  const best = agents.reduce((a, b) => (b.both > a.both ? b : a));
  const gain = Math.round(best.both - baseline.both);
  return (
    <div className="tiles">
      <div className="tile" style={{ borderTopColor: SYSTEM_COLORS.baseline }}>
        <div className="label">Rule-based baseline</div>
        <div className="value">{Math.round(baseline.both)}%</div>
        <div className="sub">fixed thresholds, no AI</div>
      </div>
      <div className="tile" style={{ borderTopColor: SYSTEM_COLORS[best.id] }}>
        <div className="label">Best agent: {best.name}</div>
        <div className="value">{Math.round(best.both)}%</div>
        <div className="sub">service and fault type both right</div>
      </div>
      <div className="tile" style={{ borderTopColor: "#2563eb" }}>
        <div className="label">Gain over baseline</div>
        <div className="value">{gain >= 0 ? "+" : ""}{gain} pts</div>
        <div className="sub">percentage points</div>
      </div>
      <div className="tile" style={{ borderTopColor: "#64748b" }}>
        <div className="label">Cost of one investigation</div>
        <div className="value">{best.calls}</div>
        <div className="sub">model calls, about {Math.round(best.seconds)} seconds</div>
      </div>
    </div>
  );
}

function Table({ overall }) {
  return (
    <table className="bench-table">
      <thead>
        <tr><th>System</th><th>Both right</th><th>95% range</th><th>Fault type</th><th>Service</th><th>Model calls / run</th><th>Seconds / run</th></tr>
      </thead>
      <tbody>
        {overall.map((row) => (
          <tr key={row.id}>
            <td><span className="swatch" style={{ background: SYSTEM_COLORS[row.id] }} />{row.name}</td>
            <td>{row.both}%</td>
            <td>{Math.round(row.low)}–{Math.round(row.high)}%</td>
            <td>{row.fault_type}%</td>
            <td>{row.service}%</td>
            <td>{row.calls}</td>
            <td>{row.seconds}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function BenchmarkCharts() {
  const [data, setData] = useState(null);
  const [problem, setProblem] = useState(null);
  const [groupBy, setGroupBy] = useState("by_fault");

  useEffect(() => {
    fetch(`${API_URL}/api/benchmark`)
      .then((response) => {
        if (!response.ok) throw new Error(`answered ${response.status}`);
        return response.json();
      })
      .then(setData)
      .catch(() => setProblem(`Could not load the benchmark from ${API_URL}. Is the backend running?`));
  }, []);

  if (problem) return <section className="panel error-box">{problem}</section>;
  if (!data) return <section className="panel empty">Loading the benchmark…</section>;
  if (!data.ready) return <section className="panel empty">{data.message}</section>;

  const groups = data[groupBy];
  return (
    <div className="bench">
      <Tiles overall={data.overall} />
      <section className="panel">
        <h2>How often is the answer right?</h2>
        <p className="muted small">
          {data.n} incidents, each investigated once per system. An answer counts only if it names the right service AND the right fault type.
          The thin whisker is the 95% range: with this few incidents the true accuracy could be anywhere inside it, so differences smaller
          than the range are not proof.
        </p>
        <OverallChart overall={data.overall} />
        {data.checker.runs > 0 && (
          <p className="note">
            The checker looked at {data.checker.runs} answers. It objected to {data.checker.objected} and the answer changed in {data.checker.changed_answer}.
          </p>
        )}
      </section>

      <section className="panel">
        <div className="bench-head">
          <h2>Where does each system fail?</h2>
          <label className="inline-select">
            Group by
            <select value={groupBy} onChange={(e) => setGroupBy(e.target.value)}>
              <option value="by_fault">fault type</option>
              {data.by_level.length > 0 && <option value="by_level">severity level (1 = weakest)</option>}
            </select>
          </label>
        </div>
        <GroupedChart groups={groups} systems={data.systems} />
      </section>

      <section className="panel">
        <h2>The numbers</h2>
        <Table overall={data.overall} />
      </section>
    </div>
  );
}
