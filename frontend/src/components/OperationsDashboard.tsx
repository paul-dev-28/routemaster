import { useEffect, useMemo, useState } from 'react'
import {
  findNearbyMajorJunctions,
  findNearestStations,
  MAJOR_STATIONS,
  type StationPoint,
} from '../data/indianStations'
import {
  fetchBatchWeather,
  formatDelay,
  formatUpdatedTime,
  formatVisibility,
  getQuietCoords,
  type LastRoute,
  type OpsSnapshot,
  type RichWeather,
} from '../utils/weatherSource'
import { WeatherIcon, type ActiveLocation } from './LiveWeatherBanner'

interface RegistryScenario {
  scenario: string
  leg2_extra_min: number
}

interface DelayRow {
  train_number: string
  train_name: string
  delay_min: number
  age_min?: number
  eta?: string
  platform?: string
}

interface Props {
  apiBase: string
  activeLocation: ActiveLocation | null
  lastRoute: LastRoute | null
  onSelectLocation?: (loc: ActiveLocation) => void
  onBackToPassenger: () => void
}

interface OpsCacheEntry {
  ts: number
  ops: OpsSnapshot | null
  liveStationTrains: DelayRow[] | null
  nearbyWx: Record<string, RichWeather>
  scenarios: RegistryScenario[]
}

const OPS_CACHE_TTL = 120_000
const opsCache = new Map<string, OpsCacheEntry>()

export function OperationsDashboard({
  apiBase,
  activeLocation,
  lastRoute,
  onSelectLocation,
  onBackToPassenger,
}: Props) {
  const [ops, setOps] = useState<OpsSnapshot | null>(null)
  const [liveStationTrains, setLiveStationTrains] = useState<DelayRow[] | null>(null)
  const [nearbyWx, setNearbyWx] = useState<Record<string, RichWeather>>({})
  const [scenarios, setScenarios] = useState<RegistryScenario[]>([])
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const [query, setQuery] = useState('')
  const [showOlder, setShowOlder] = useState(false)
  const [gpsBusy, setGpsBusy] = useState(false)

  const center = useMemo(() => {
    if (activeLocation) return activeLocation
    return { lat: 23.6913, lng: 86.9510, label: 'Asansol', code: 'ASN', source: 'gps' as const }
  }, [activeLocation])

  const majorNearby = useMemo(
    () => findNearbyMajorJunctions(center.lat, center.lng, 5),
    [center.lat, center.lng]
  )

  const activeCode = center.code || majorNearby[0]?.code || 'ASN'

  const searchedHub = useMemo(() => {
    const code = lastRoute?.junctionCode || lastRoute?.destCode
    if (!code) return null
    return MAJOR_STATIONS.find(s => s.code === code) || null
  }, [lastRoute?.junctionCode, lastRoute?.destCode])

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return MAJOR_STATIONS.filter(
      s =>
        s.name.toLowerCase().includes(q) ||
        s.city.toLowerCase().includes(q) ||
        s.code.toLowerCase().includes(q)
    ).slice(0, 6)
  }, [query])

  useEffect(() => {
    let active = true
    const key = `${apiBase}|${activeCode}|${center.lat.toFixed(2)},${center.lng.toFixed(2)}`
    const cached = tick === 0 ? opsCache.get(key) : undefined
    if (cached && Date.now() - cached.ts < OPS_CACHE_TTL) {
      setNearbyWx(cached.nearbyWx)
      setOps(cached.ops)
      setLiveStationTrains(cached.liveStationTrains)
      setScenarios(cached.scenarios)
      setLoading(false)
      return
    }

    const shouldFetchLive = tick > 0 || Boolean(searchedHub)
    if (!shouldFetchLive) {
      setLiveStationTrains(null)
      setLoading(false)
      return
    }

    setLoading(true)
    Promise.all([
      fetchBatchWeather(majorNearby.map(s => ({ id: s.code, lat: s.lat, lng: s.lng }))),
      fetch(`${apiBase}/station-delays?station=${encodeURIComponent(activeCode)}&lat=${center.lat}&lng=${center.lng}&hours=4`)
        .then(r => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch(`${apiBase}/ops-corridor`).then(r => (r.ok ? r.json() : null)).catch(() => null),
      fetch(`${apiBase}/model-registry`).then(r => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([wxMap, stData, opsData, regData]) => {
      if (!active) return
      const scList: RegistryScenario[] = Array.isArray(regData?.scenarios) ? regData.scenarios : []
      const liveRows: DelayRow[] | null = Array.isArray(stData?.trains)
        ? stData.trains.filter((t: DelayRow) => (t.delay_min || 0) > 0)
        : null
      setNearbyWx(wxMap)
      setLiveStationTrains(liveRows)
      if (opsData) setOps(opsData)
      if (scList.length) setScenarios(scList)
      opsCache.set(key, {
        ts: Date.now(),
        ops: opsData || null,
        liveStationTrains: liveRows,
        nearbyWx: wxMap,
        scenarios: scList,
      })
      setLoading(false)
    })
    return () => {
      active = false
    }
  }, [apiBase, activeCode, center.lat, center.lng, tick])

  const pickStation = (st: StationPoint, source: 'manual' | 'search' = 'manual') => {
    setQuery('')
    onSelectLocation?.({ lat: st.lat, lng: st.lng, label: st.city, code: st.code, source })
  }

  const useMyLocation = async () => {
    setGpsBusy(true)
    const coords = await getQuietCoords()
    setGpsBusy(false)
    if (!coords) return
    const nearest = findNearestStations(coords.lat, coords.lng, 1)[0]
    onSelectLocation?.({
      lat: coords.lat,
      lng: coords.lng,
      label: nearest ? nearest.city : 'Local area',
      code: nearest?.code,
      source: 'gps',
    })
  }

  const myRouteNums = useMemo(
    () =>
      new Set(
        [lastRoute?.leg1, lastRoute?.leg2]
          .filter((x): x is string => Boolean(x))
          .map(x => x.trim().replace(/\D/g, ''))
          .filter(Boolean)
      ),
    [lastRoute?.leg1, lastRoute?.leg2]
  )

  const usingLiveStation = liveStationTrains !== null

  const allDelayed: DelayRow[] = useMemo(() => {
    const raw: DelayRow[] = usingLiveStation
      ? liveStationTrains
      : (ops?.stale_feeds || []).filter(t => t.delay_min > 0)
    return [...raw].sort((a, b) => {
      const aMine = myRouteNums.has(a.train_number) ? 0 : 1
      const bMine = myRouteNums.has(b.train_number) ? 0 : 1
      if (aMine !== bMine) return aMine - bMine
      return b.delay_min - a.delay_min
    })
  }, [usingLiveStation, liveStationTrains, ops, myRouteNums])

  const staleHiddenCount = useMemo(() => {
    if (usingLiveStation || showOlder) return 0
    return allDelayed.filter(t => !myRouteNums.has(t.train_number) && (t.age_min ?? 0) > 360).length
  }, [usingLiveStation, showOlder, allDelayed, myRouteNums])

  const visibleDelayed = useMemo(() => {
    if (usingLiveStation || showOlder) return allDelayed
    return allDelayed.filter(t => myRouteNums.has(t.train_number) || (t.age_min ?? 0) <= 360)
  }, [usingLiveStation, showOlder, allDelayed, myRouteNums])

  const onMyRoute = visibleDelayed.filter(t => myRouteNums.has(t.train_number))
  const otherDelayed = visibleDelayed.filter(t => !myRouteNums.has(t.train_number))

  const modFogShift = Math.round(
    scenarios.find(s => s.scenario.toLowerCase().includes('moderate fog'))?.leg2_extra_min ?? 13
  )
  const denseFogShift = Math.round(
    scenarios.find(s => s.scenario.toLowerCase().includes('dense fog (live)'))?.leg2_extra_min ?? 23
  )

  const bufferRows = [
    { label: 'Clear sky', dot: 'bg-[#1a7f37] dark:bg-[#3fb950]', vis: '1 km+', gap: '15–20 min', note: 'Normal speed. Standard footbridge time is enough.' },
    { label: 'Mist / humid night', dot: 'bg-[#9a6700] dark:bg-[#d29922]', vis: '500 m – 1 km', gap: '25–30 min', note: 'Minor slowdowns late at night. Check live status an hour before arrival.' },
    { label: 'Moderate fog', dot: 'bg-orange-500', vis: '200 – 500 m', gap: '35–45 min', note: `Caution limits apply. Connecting trains often shift ~${modFogShift} min late too.` },
    { label: 'Dense fog', dot: 'bg-[#cf222e] dark:bg-[#f85149]', vis: 'Under 200 m', gap: '45–60+ min', note: `Sharp speed caps. Connecting trains often slip ~${denseFogShift} min. Consider a road exit if tighter.` },
  ]

  const renderDelayTable = (rows: DelayRow[], title: string, subtitle: string, showToggle = false) => (
    <section className="rm-card bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl overflow-hidden [contain:layout_style]">
      <div className="px-4 py-2.5 border-b border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#161b22] flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-[#0f172a] dark:text-[#e6edf3]">{title}</h3>
          <p className="text-xs text-[#526580] dark:text-[#8b949e] mt-0.5">{subtitle}</p>
        </div>
        <div className="flex items-center gap-2">
          {showToggle && (staleHiddenCount > 0 || showOlder) && (
            <button
              type="button"
              onClick={() => setShowOlder(v => !v)}
              className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-[#cfe0f5] dark:border-[#30363d] bg-white dark:bg-[#21262d] text-[#2563eb] dark:text-[#60a5fa] hover:bg-[#dbeafe]/60 cursor-pointer"
            >
              {showOlder ? 'Hide >6h old' : `Show ${staleHiddenCount} older`}
            </button>
          )}
          <span className="text-xs font-medium px-2.5 py-0.5 rounded-full border border-[#bfdbfe] dark:border-[#30363d] bg-[#dbeafe]/70 dark:bg-[#0d1117] text-[#1d4ed8] dark:text-[#60a5fa] tabular-nums">
            {rows.length} {rows.length === 1 ? 'train' : 'trains'}
          </span>
        </div>
      </div>
      {rows.length === 0 ? (
        <div className="px-5 py-5 text-sm text-[#526580] dark:text-[#8b949e]">
          {usingLiveStation
            ? `No delayed trains reported near ${center.label} (${activeCode}) right now.`
            : `No recent corridor delay checks in the last 6 hours. Live station board for ${activeCode} is not connected yet.`}
        </div>
      ) : (
        <div className={`overflow-x-auto thin-scroll ${rows.length > 3 ? 'max-h-[152px] overflow-y-auto' : ''}`}>
          <table className="w-full text-left border-collapse text-[13px]">
            <thead className="sticky top-0 z-10 bg-[#f4f8fe] dark:bg-[#0d1117]">
              <tr className="border-b border-[#dbeafe] dark:border-[#21262d] text-[11px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e]">
                <th className="px-4 py-2 font-medium">Train</th>
                <th className="px-3 py-2 font-medium whitespace-nowrap">Delay</th>
                <th className="px-4 py-2 font-medium whitespace-nowrap text-right">
                  {usingLiveStation ? 'ETA / Platform' : 'Last checked'}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#e8f1fc] dark:divide-[#21262d] tabular-nums">
              {rows.map(t => (
                <tr key={t.train_number} className="hover:bg-[#f0f7ff] dark:hover:bg-[#21262d]/45 transition-colors">
                  <td className="px-4 py-2 font-medium text-[#0f172a] dark:text-[#e6edf3]">
                    {t.train_number} <span className="font-normal text-[#526580] dark:text-[#8b949e]">· {t.train_name}</span>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span
                      className={`font-semibold ${
                        t.delay_min >= 120
                          ? 'text-[#cf222e] dark:text-[#f85149]'
                          : t.delay_min >= 45
                          ? 'text-[#9a6700] dark:text-[#d29922]'
                          : 'text-[#0f172a] dark:text-[#e6edf3]'
                      }`}
                    >
                      {formatDelay(t.delay_min)} late
                    </span>
                  </td>
                  <td className="px-4 py-2 text-xs text-[#526580] dark:text-[#8b949e] whitespace-nowrap text-right">
                    {usingLiveStation
                      ? [t.eta, t.platform ? `PF ${t.platform}` : null].filter(Boolean).join(' · ') || 'Live'
                      : t.age_min != null
                      ? `${formatDelay(t.age_min)} ago`
                      : 'Recent'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )

  return (
    <div className="space-y-5 rm-fade-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#0f172a] dark:text-[#e6edf3] tracking-tight">Weather &amp; Delays</h2>
          <p className="text-xs sm:text-sm text-[#526580] dark:text-[#8b949e]">
            Showing hub <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">{center.label} ({activeCode})</span>
            {ops?.generated_at_ist ? ` · Updated ${formatUpdatedTime(ops.generated_at_ist)}` : ''}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTick(t => t + 1)}
            className="h-9 px-3.5 text-xs font-medium rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-white dark:bg-[#21262d] text-[#1e3a8a] dark:text-[#c9d1d9] hover:bg-[#dbeafe]/60 dark:hover:bg-[#30363d] cursor-pointer"
          >
            {loading ? 'Refreshing…' : 'Refresh'}
          </button>
          <button
            type="button"
            onClick={onBackToPassenger}
            className="h-9 px-3.5 text-xs font-medium rounded-xl bg-[#2563eb] hover:bg-[#1d4ed8] text-white cursor-pointer"
          >
            Route Planner
          </button>
        </div>
      </div>

      <div className="rm-card bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl p-3.5 flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[200px]">
          <input
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search station or city (e.g. Asansol, ASN, Dhanbad)…"
            className="w-full h-9 px-3.5 text-xs bg-[#f4f8fe] dark:bg-[#0d1117] border border-[#cfe0f5] dark:border-[#30363d] rounded-xl text-[#0f172a] dark:text-[#e6edf3] placeholder:text-[#64748b] focus:outline-none focus:border-[#2563eb]"
          />
          {matches.length > 0 && (
            <div className="absolute left-0 right-0 top-10 z-20 rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-white dark:bg-[#161b22] shadow-lg overflow-hidden">
              {matches.map(st => (
                <button
                  key={st.code}
                  type="button"
                  onClick={() => pickStation(st)}
                  className="w-full px-3.5 py-2 text-left text-xs hover:bg-[#f0f7ff] dark:hover:bg-[#21262d] flex items-center justify-between gap-2 cursor-pointer"
                >
                  <span className="font-medium text-[#0f172a] dark:text-[#e6edf3]">
                    {st.name} <span className="text-[#526580] dark:text-[#8b949e] font-normal">· {st.city}</span>
                  </span>
                  <span className="text-[11px] font-semibold text-[#2563eb] dark:text-[#60a5fa]">{st.code}</span>
                </button>
              ))}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={useMyLocation}
          className={`h-9 px-3 text-xs font-medium rounded-xl border cursor-pointer ${
            center.source === 'gps'
              ? 'border-[#2563eb]/50 bg-[#dbeafe]/75 dark:bg-[#2563eb]/20 text-[#1d4ed8] dark:text-[#60a5fa]'
              : 'border-[#cfe0f5] dark:border-[#30363d] bg-[#f4f8fe] dark:bg-[#21262d] text-[#334155] dark:text-[#c9d1d9] hover:bg-[#dbeafe]/60'
          }`}
        >
          {gpsBusy ? 'Locating…' : 'My location'}
        </button>
        {searchedHub && searchedHub.code !== activeCode && (
          <button
            type="button"
            onClick={() => pickStation(searchedHub, 'search')}
            className="h-9 px-3 text-xs font-medium rounded-xl border border-[#cfe0f5] dark:border-[#30363d] bg-[#f4f8fe] dark:bg-[#21262d] text-[#1e3a8a] dark:text-[#c9d1d9] hover:bg-[#dbeafe]/60 cursor-pointer"
          >
            Route hub: {searchedHub.city} ({searchedHub.code})
          </button>
        )}
      </div>

      {onMyRoute.length > 0 &&
        renderDelayTable(onMyRoute, 'Delayed on your route', 'Trains matching your last checked journey')}

      {renderDelayTable(
        otherDelayed,
        usingLiveStation
          ? `Delayed trains near ${center.label} (${activeCode})`
          : 'Recent corridor checks (not station-filtered)',
        usingLiveStation
          ? 'Live arrivals & departures running late at this station'
          : `Showing recent cached checks while a live board for ${activeCode} is not connected`,
        !usingLiveStation
      )}

      <section className="rm-card bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl overflow-hidden [contain:layout_style]">
        <div className="px-5 py-3.5 border-b border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#161b22]">
          <h3 className="text-sm font-semibold text-[#0f172a] dark:text-[#e6edf3]">
            Nearby major junctions &amp; cities ({center.label})
          </h3>
          <p className="text-xs text-[#526580] dark:text-[#8b949e] mt-0.5">
            Live visibility and fog risk at the 5 closest major hubs around {activeCode}
          </p>
        </div>
        <div className="overflow-x-auto thin-scroll">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-[#dbeafe] dark:border-[#21262d] text-[11px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e] bg-[#f4f8fe]/60 dark:bg-[#0d1117]/40">
                <th className="px-5 py-2.5 font-medium">Junction / City</th>
                <th className="px-4 py-2.5 font-medium whitespace-nowrap">Distance</th>
                <th className="px-4 py-2.5 font-medium whitespace-nowrap">Condition</th>
                <th className="px-4 py-2.5 font-medium whitespace-nowrap">Visibility</th>
                <th className="px-5 py-2.5 font-medium whitespace-nowrap text-right">Temp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#e8f1fc] dark:divide-[#21262d] tabular-nums">
              {majorNearby.map(st => {
                const w = nearbyWx[st.code]
                return (
                  <tr
                    key={st.code}
                    onClick={() => pickStation(st)}
                    className="hover:bg-[#f0f7ff] dark:hover:bg-[#21262d]/45 transition-colors cursor-pointer"
                  >
                    <td className="px-5 py-3 font-medium text-[#0f172a] dark:text-[#e6edf3]">
                      {st.name} <span className="font-normal text-[#526580] dark:text-[#8b949e]">{st.code}</span>
                      {st.city && !st.name.toLowerCase().includes(st.city.toLowerCase()) && (
                        <span className="block text-[11px] font-normal text-[#526580] dark:text-[#8b949e]">{st.city}</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[#526580] dark:text-[#8b949e] whitespace-nowrap">
                      {st.distKm <= 5 ? 'Current hub' : `${st.distKm} km`}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-[#334155] dark:text-[#c9d1d9]">
                      <span className="inline-flex items-center gap-1.5">
                        <WeatherIcon code={w?.wmoCode ?? null} isDay={w?.isDay ?? true} className="w-4 h-4 text-[#2563eb] dark:text-[#60a5fa]" />
                        {w?.label || '—'}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-[#334155] dark:text-[#c9d1d9] whitespace-nowrap">{formatVisibility(w?.visibilityM)}</td>
                    <td className="px-5 py-3 font-medium text-[#0f172a] dark:text-[#e6edf3] whitespace-nowrap text-right">
                      {w?.tempC != null ? `${w.tempC}°C` : '—'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rm-card bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl overflow-hidden [contain:layout_style]">
        <div className="px-5 py-3.5 border-b border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#161b22]">
          <h3 className="text-sm font-semibold text-[#0f172a] dark:text-[#e6edf3]">Recommended connection buffers</h3>
          <p className="text-xs text-[#526580] dark:text-[#8b949e] mt-0.5">Gap to keep between trains depending on visibility</p>
        </div>
        <div className="overflow-x-auto thin-scroll">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-[#dbeafe] dark:border-[#21262d] text-[11px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e] bg-[#f4f8fe]/60 dark:bg-[#0d1117]/40">
                <th className="px-5 py-2.5 font-medium">Condition</th>
                <th className="px-4 py-2.5 font-medium whitespace-nowrap">Visibility</th>
                <th className="px-4 py-2.5 font-medium whitespace-nowrap">Buffer</th>
                <th className="px-5 py-2.5 font-medium">What to expect</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#e8f1fc] dark:divide-[#21262d]">
              {bufferRows.map(item => (
                <tr key={item.label} className="hover:bg-[#f0f7ff] dark:hover:bg-[#21262d]/45 transition-colors">
                  <td className="px-5 py-3 whitespace-nowrap">
                    <span className="inline-flex items-center gap-2 font-medium text-[#0f172a] dark:text-[#e6edf3]">
                      <span className={`w-2 h-2 rounded-full ${item.dot}`} />
                      {item.label}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-[#526580] dark:text-[#8b949e] whitespace-nowrap tabular-nums">{item.vis}</td>
                  <td className="px-4 py-3 font-medium text-[#0f172a] dark:text-[#e6edf3] whitespace-nowrap tabular-nums">{item.gap}</td>
                  <td className="px-5 py-3 text-[#526580] dark:text-[#8b949e] text-xs sm:text-sm">{item.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
