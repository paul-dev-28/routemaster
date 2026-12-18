import { useEffect, useState, type FormEvent } from "react";

const API = import.meta.env.VITE_AWS_WATCHES_API || "https://d1eb540pcd.execute-api.ap-south-1.amazonaws.com";

export type WatchDraft = {
  leg1_train: string;
  leg2_train: string;
  junction: string;
  distance_km: number;
  buffer_min: number;
  next_option: string;
  nonce: number;
};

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

const EMPTY = {
  leg1_train: "",
  leg2_train: "",
  junction: "",
  distance_km: "",
  buffer_min: "",
  phone: "",
  next_option: "",
};

const BADGE: Record<string, string> = {
  SAFE: "bg-emerald-50 dark:bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-500/30",
  AT_RISK: "bg-amber-50 dark:bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-500/30",
  MISSED: "bg-red-50 dark:bg-red-500/15 text-red-700 dark:text-red-300 border border-red-200 dark:border-red-500/30",
};

const INPUT_CLS = "w-full h-9 px-3 text-sm bg-slate-50 dark:bg-[#0d1117] border border-[#cfe0f5] dark:border-[#30363d] text-[#0f172a] dark:text-[#e6edf3] placeholder:text-[#6e7781] rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-[#2563eb]";
const LABEL_CLS = "block text-xs font-medium text-[#526580] dark:text-[#8b949e] mb-1";

export default function WatchesPanel({ draft }: { draft?: WatchDraft | null }) {
  const [watches, setWatches] = useState<Watch[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [showForm, setShowForm] = useState(false);
  const [prefilled, setPrefilled] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = async () => {
    try {
      const r = await fetch(`${API}/watches`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      setWatches(d.watches || []);
      setError("");
    } catch {
      setError("Could not load alerts right now.");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (!draft) return;
    setForm({
      leg1_train: draft.leg1_train,
      leg2_train: draft.leg2_train,
      junction: draft.junction,
      distance_km: String(draft.distance_km),
      buffer_min: String(draft.buffer_min),
      phone: "",
      next_option: draft.next_option,
    });
    setPrefilled(true);
    setShowForm(true);
    setError("");
    setNotice("");
  }, [draft?.nonce]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const r = await fetch(`${API}/watches`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          junction: form.junction.trim().toUpperCase(),
          distance_km: Number(form.distance_km),
          buffer_min: Number(form.buffer_min),
        }),
      });
      const d = await r.json();
      if (!r.ok) {
        setError(d.error || "Could not create watch.");
      } else {
        setForm(EMPTY);
        setPrefilled(false);
        setShowForm(false);
        setNotice("Alert saved — we'll keep checking this connection in the background.");
        await load();
      }
    } catch {
      setError("Network error while saving watch.");
    } finally {
      setLoading(false);
    }
  };

  const remove = async (id: string) => {
    try {
      const r = await fetch(`${API}/watches/${id}`, { method: "DELETE" });
      if (!r.ok) throw new Error();
      await load();
    } catch {
      setError("Could not delete watch.");
    }
  };

  return (
    <section id="watches-panel" className="bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl p-5 rm-card space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[#0f172a] dark:text-[#e6edf3]">Routemaster Live Alerts</h2>
          <p className="text-xs text-[#526580] dark:text-[#8b949e] mt-0.5">
            Background monitoring — keeps checking delays and fog even after you close this tab.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => { setShowForm(s => !s); setPrefilled(false); }}
            className="h-8 px-3 rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-[#f4f8fe] dark:bg-[#21262d] text-xs font-medium text-[#1d4ed8] dark:text-[#60a5fa] hover:bg-[#dbeafe] dark:hover:bg-[#30363d] cursor-pointer"
          >
            {showForm ? "Hide form" : "+ Manual watch"}
          </button>
          <button
            type="button"
            onClick={() => void load()}
            className="h-8 px-3 rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-white dark:bg-[#21262d] text-xs font-medium text-[#334155] dark:text-[#c9d1d9] hover:bg-slate-50 dark:hover:bg-[#30363d] cursor-pointer"
          >
            Refresh
          </button>
        </div>
      </div>

      {prefilled && showForm && (
        <div className="text-xs text-[#1d4ed8] dark:text-[#60a5fa] bg-[#dbeafe]/50 dark:bg-[#1f6feb]/15 border border-[#bfdbfe] dark:border-[#388bfd]/30 rounded-xl px-3 py-2">
          Pre-filled from your route check — add an optional phone number or adjust values, then click Start Watch.
        </div>
      )}

      {showForm && (
        <form onSubmit={submit} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-1">
          <div>
            <label htmlFor="rm-leg1" className={LABEL_CLS}>Leg 1 train</label>
            <input id="rm-leg1" required placeholder="e.g. 12311" value={form.leg1_train} onChange={e => setForm({ ...form, leg1_train: e.target.value })} className={INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="rm-leg2" className={LABEL_CLS}>Leg 2 train</label>
            <input id="rm-leg2" required placeholder="e.g. 22387" value={form.leg2_train} onChange={e => setForm({ ...form, leg2_train: e.target.value })} className={INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="rm-junc" className={LABEL_CLS}>Junction code</label>
            <input id="rm-junc" required placeholder="e.g. DHN" value={form.junction} onChange={e => setForm({ ...form, junction: e.target.value })} className={`${INPUT_CLS} uppercase`} />
          </div>
          <div>
            <label htmlFor="rm-dist" className={LABEL_CLS}>Distance (km)</label>
            <input id="rm-dist" type="number" min={1} required placeholder="e.g. 220" value={form.distance_km} onChange={e => setForm({ ...form, distance_km: e.target.value })} className={INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="rm-buf" className={LABEL_CLS}>Buffer (min)</label>
            <input id="rm-buf" type="number" min={0} required placeholder="e.g. 30" value={form.buffer_min} onChange={e => setForm({ ...form, buffer_min: e.target.value })} className={INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="rm-phone" className={LABEL_CLS}>Phone (optional)</label>
            <input id="rm-phone" placeholder="+9198XXXXXXXX" value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value })} className={INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="rm-next" className={LABEL_CLS}>Next train option</label>
            <input id="rm-next" placeholder="e.g. 12321 at 22:15" value={form.next_option} onChange={e => setForm({ ...form, next_option: e.target.value })} className={INPUT_CLS} />
          </div>
          <div className="flex items-end">
            <button disabled={loading} type="submit" className="w-full h-9 rounded-xl bg-[#2563eb] hover:bg-[#1d4ed8] disabled:opacity-50 px-3 text-sm font-medium text-white cursor-pointer">
              {loading ? "Saving..." : "Start Watch"}
            </button>
          </div>
        </form>
      )}

      {notice && (
        <div className="text-xs text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-500/15 border border-emerald-200 dark:border-emerald-500/30 rounded-xl px-3 py-2">{notice}</div>
      )}
      {error && (
        <div className="text-xs text-[#cf222e] dark:text-[#f85149] bg-[#ffebe9]/70 dark:bg-[#f85149]/15 border border-[#ffcecb] dark:border-[#f85149]/40 rounded-xl px-3 py-2">{error}</div>
      )}

      <div className="space-y-2">
        {watches.map(w => (
          <div key={w.watch_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-[#f4f8fe] dark:bg-[#0d1117] px-3.5 py-2.5 text-sm">
            <div>
              <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">{w.leg1_train} → {w.leg2_train}</span>
              <span className="text-[#526580] dark:text-[#8b949e]"> at </span>
              <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">{w.junction}</span>
              <span className="ml-2 text-xs text-[#526580] dark:text-[#8b949e]">
                +{w.last_delay_min}m / +{w.last_leg2_delay_min}m · {w.last_fog_status || "UNKNOWN"} · {w.distance_km}km · buf {w.buffer_min}m · poll {w.poll_interval_min}m
              </span>
            </div>
            <div className="flex items-center gap-2.5">
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${BADGE[w.last_state] || "bg-slate-200 dark:bg-slate-700 text-slate-800 dark:text-slate-200"}`}>{w.last_state}</span>
              <button onClick={() => void remove(w.watch_id)} className="text-xs font-medium text-red-600 dark:text-red-400 hover:underline cursor-pointer">Delete</button>
            </div>
          </div>
        ))}
        {watches.length === 0 && (
          <p className="text-xs text-[#526580] dark:text-[#8b949e]">
            No active watches yet. Run <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">Check live route</span> above and click <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">Watch this connection</span>, or click <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">+ Manual watch</span>.
          </p>
        )}
      </div>
    </section>
  );
}
