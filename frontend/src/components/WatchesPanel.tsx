import { useEffect, useState } from "react";

const API = import.meta.env.VITE_AWS_WATCHES_API || "https://d1eb540pcd.execute-api.ap-south-1.amazonaws.com";

type Watch = {
  watch_id: string;
  leg1_train: string;
  leg2_train: string;
  junction: string;
  distance_km: number;
  buffer_min: number;
  last_state: "SAFE" | "AT_RISK" | "MISSED";
  last_delay_min: number;
  last_leg2_delay_min: number;
  last_fog_status?: string;
  poll_interval_min: number;
  next_option: string;
};

const badge: Record<string, string> = {
  SAFE: "bg-emerald-100 text-emerald-800",
  AT_RISK: "bg-amber-100 text-amber-800",
  MISSED: "bg-red-100 text-red-800",
};

export default function WatchesPanel() {
  const [watches, setWatches] = useState<Watch[]>([]);
  const [form, setForm] = useState({
    leg1_train: "",
    leg2_train: "",
    junction: "",
    distance_km: "220",
    buffer_min: "30",
    phone: "",
    next_option: "",
  });
  const [loading, setLoading] = useState(false);

  const load = async () => {
    const r = await fetch(`${API}/watches`);
    const d = await r.json();
    setWatches(d.watches || []);
  };

  useEffect(() => {
    load();
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    await fetch(`${API}/watches`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...form,
        distance_km: Number(form.distance_km),
        buffer_min: Number(form.buffer_min),
      }),
    });
    setForm({ leg1_train: "", leg2_train: "", junction: "", distance_km: "220", buffer_min: "30", phone: "", next_option: "" });
    await load();
    setLoading(false);
  };

  const remove = async (id: string) => {
    await fetch(`${API}/watches/${id}`, { method: "DELETE" });
    await load();
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-900">Routemaster Live Alerts</h2>
        <button onClick={load} className="rounded-md border px-3 py-1 text-xs text-slate-700 hover:bg-slate-50">Refresh</button>
      </div>
      <form onSubmit={submit} className="mb-5 grid grid-cols-2 gap-2 md:grid-cols-4">
        <input required placeholder="Leg 1 train (e.g. 12311)" value={form.leg1_train} onChange={(e) => setForm({ ...form, leg1_train: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <input required placeholder="Leg 2 train (e.g. 22387)" value={form.leg2_train} onChange={(e) => setForm({ ...form, leg2_train: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <input required placeholder="Junction (e.g. DHN)" value={form.junction} onChange={(e) => setForm({ ...form, junction: e.target.value })} className="rounded border px-3 py-2 text-sm uppercase" />
        <input type="number" placeholder="Distance km" value={form.distance_km} onChange={(e) => setForm({ ...form, distance_km: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <input type="number" placeholder="Buffer min" value={form.buffer_min} onChange={(e) => setForm({ ...form, buffer_min: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <input placeholder="Phone (+91... optional)" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <input placeholder="Next train option" value={form.next_option} onChange={(e) => setForm({ ...form, next_option: e.target.value })} className="rounded border px-3 py-2 text-sm" />
        <button disabled={loading} type="submit" className="rounded bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700">
          {loading ? "Saving..." : "Start Watch"}
        </button>
      </form>
      <div className="space-y-2">
        {watches.map((w) => (
          <div key={w.watch_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-sm">
            <div>
              <span className="font-medium">{w.leg1_train} → {w.leg2_train}</span> at <span className="font-semibold">{w.junction}</span>
              <span className="ml-2 text-xs text-slate-500">+{w.last_delay_min}m / +{w.last_leg2_delay_min}m · {w.last_fog_status || "UNKNOWN"} · poll {w.poll_interval_min}m</span>
            </div>
            <div className="flex items-center gap-2">
              <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${badge[w.last_state] || "bg-slate-200"}`}>{w.last_state}</span>
              <button onClick={() => remove(w.watch_id)} className="text-xs text-red-600 hover:underline">Delete</button>
            </div>
          </div>
        ))}
        {watches.length === 0 && <p className="text-xs text-slate-500">No active watches yet.</p>}
      </div>
    </div>
  );
}
