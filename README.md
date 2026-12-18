# Routemaster [![CI](https://github.com/paul-dev-28/routemaster/actions/workflows/ci.yml/badge.svg)](https://github.com/paul-dev-28/routemaster/actions/workflows/ci.yml)


**Proactive Multi - Leg Railway Connection Monitoring & Fog-Risk Alerting Platform**

[GitHub Repository](https://github.com/paul-dev-28/routemaster)

Routemaster monitors two-leg train journeys in real time—combining live running status, hyper-local fog visibility, station-specific interchange floors, and GPS data-staleness tracking to warn passengers *before* a connection breaks, complete with next-service alternatives.

---

## Why Routemaster?

Standard live-status apps tell you *where one train is right now*. They don't tell you whether you'll actually catch your next train across a fog-bound junction.

| Problem | Typical Train Tracker | Routemaster |
| --- | --- | --- |
| **Connection viability** | Single-train delay only | Two-leg slack model factoring both legs' delays |
| **Fog & stale GPS** | Static reported delay | Cross-checks Open-Meteo visibility and widens buffers as GPS ages |
| **Platform transfers** | Fixed generic buffer | Station-specific interchange floors across major junctions |
| **Alerting & fallback** | Manual screen refreshes | Background AWS alerts with deduplication and next-train options |

---

## How It Solves the Hard Part

* **Stateful Alert Deduplication:** Tracks prior risk state and delay snapshots in DynamoDB so AWS Lambda only sends alerts on state escalations (`SAFE` → `AT_RISK` → `MISSED`) or meaningful delay jumps (15+ min, 15-min cooldown)—skipping repeated unchanged ticks.
* **GPS Staleness-Aware Buffers:** Measures the age of the last confirmed live update (handling 0-delay on-time updates cleanly) and widens the required transfer buffer as confidence drops: **High** (≤ 15 min, +0 min), **Medium** (16–30 min, +5 min), **Low** (> 30 min or missing, +15 min + forced 5-min polling).
* **Station-Specific Interchange Floors:** Applies minimum transfer times based on real terminal size—25 min at hubs like HWH, NDLS, and CSMT; 22 min at SDAH, etc.
* **Fog-Risk Penalties:** Combines live delays with Open-Meteo visibility readings, applying proactive buffer penalties for moderate fog (200–499 m, +8 min) and dense fog (< 200 m, +15 min).
* **Adaptive Polling & Auto-Lifecycle:** Clear, on-time watches relax to 25-minute polls; `AT_RISK`, `MISSED`, or `LOW`-confidence watches tighten to 5 minutes. Every watch auto-expires after 12 hours or completes immediately upon hitting `MISSED`.

### Sample Alert Notification

```text
Routemaster [MISSED] 12311 -> 22387 @ DHN
Leg 1: +25m | Leg 2: +0m | Weather: DENSE_FOG (150m visibility)
Effective Buffer: 31m (16m DHN floor + 15m stale-GPS margin)
Effective Slack: -9m | Confidence: LOW (last live update 45m ago)
Next Option: 12321 at 22:15
```

### Beyond Alerting

* **Travel Help Assistant:** Built-in RAG assistant for quick Indian Railways refund, TDR deadline, and missed-connection policy guidance.
* **ML Fog-Delay Scenarios:** Corridor risk snapshots backed by the `fogchain_xgb_india_v1` fog-delay model.

---

## Architecture

```text
+---------------------------------------------------------------------+
|                      CLIENT LAYER (Vercel)                          |
|  React + TypeScript + Vite SPA                                      |
|  Route Planner | Weather & Delays (idle-first) | Live Alerts Panel  |
+---------------+------------------------------------+----------------+
                |                                    |
                v                                    v
+-------------------------------+   +---------------------------------+
|    APP BACKEND (Render)       |   |    AWS API GATEWAY (HTTP API)   |
|  Python Route & Policy API    |   |  Create / List / Delete Watches |
|  Cached boards, fog model,    |   +----------------+----------------+
|  & Travel Help RAG assistant  |                    |
+---------------+---------------+                    v
                |                   +---------------------------------+
                |                   |          AWS DynamoDB           |
                |                   |  Watch state, poll timers,      |
                |                   |  freshness & 12h auto-expiry    |
                |                   +----------------+----------------+
                |                                    ^
                |       +----------------------------+----------------+
                |       |  EventBridge Scheduler (every 5 min)        |
                |       +----------------------------+----------------+
                |                                    |
                |                                    v
                |       +---------------------------------------------+
                |       |     AWS Lambda (RouteEvaluatorFunction)     |
                |       |  Checks due watches, scores fog & stale     |
                |       |  risk, deduplicates alerts & auto-expires   |
                |       +-------------+---------------------+---------+
                |                     |                     |
                v                     v                     v
+-------------------------+   +----------------+   +------------------+
|      RailRadar API      |   |   Open-Meteo   |   |     AWS SNS      |
|  Live train status &    |   |   Visibility   |   |  Email & opt.    |
|  station delay feeds    |   |  & temp feeds  |   |  SMS alerts      |
+-------------------------+   +----------------+   +------------------+
```

---

## 🛠️ Tech Stack

| Layer | Technology | Role |
| --- | --- | --- |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS | Deployed on **Vercel**; route planner, idle-first delay dashboard, and live watch panel |
| **Application API** | Python | Deployed on **Render**; route evaluation, TTL-cached station boards, fog scenarios, and policy assistant |
| **Serverless Monitoring** | AWS Lambda (Python 3), EventBridge, DynamoDB, SNS, API Gateway | Deployed via **AWS SAM** in `ap-south-1` (Mumbai) for background alerting after the tab is closed |
| **External Data** | RailRadar API, Open-Meteo API | Live train running status, platform data, and keyless local fog visibility metrics |

---

## ☁️ Role of AWS

| Service | Resource | Responsibility |
| --- | --- | --- |
| **EventBridge Scheduler** | `routemaster-tick` | Triggers evaluation every 5 minutes without running idle servers |
| **Lambda** | `RouteEvaluatorFunction` | Evaluates due watches, combines fog + staleness + station buffers, deduplicates alerts |
| **DynamoDB** | `routemaster_watches` | Persists watch lifecycle, prior state, GPS freshness, adaptive timers, and 12h expiry |
| **SNS** | `routemaster-alerts` | Delivers structured email notifications and optional SMS alerts |
| **API Gateway** | HTTP API | Lightweight endpoint for creating, listing, and deleting watches from the frontend |

---

## Screenshots

### Dashboard (Route Planner)
Main landing screen to enter a two-leg journey, inspect live connection risk, and start background monitoring in one click.

![Routemaster Dashboard](docs/screenshots/Dashboard.png)

### Weather & Delays
Hub selector, on-demand refresh, compact scrollable delayed-trains board, and local visibility metrics—idle on load to conserve API quota.

![Weather and Delays](docs/screenshots/Weather%20and%20delays.png)

### Manual Watch & Alerts
Clean manual watch form (no hardcoded dummy values) paired with active watch status cards showing state, fog condition, buffer, and poll cadence.

![Manual Watch and Alerts](docs/screenshots/Manual%20watch%20and%20alerts.png)

---

## How to Use

1. **Check a two-leg connection:** On the Route Planner, try a corridor hub pair such as `12311` → `22387` via **Dhanbad (`DHN`)**, or inspect Eastern Railway hubs like **Asansol (`ASN`)** and **Bardhaman (`BWN`)**.
2. **Open Weather & Delays:** It intentionally loads **idle** (0 live station calls) to protect API quota—tap **Refresh**, click **My location**, or select **Route hub** after a route search to pull live board data.
3. **Create & delete a watch:** Click **Watch this connection** (or open **+ Manual watch**). Every watch auto-expires after 12 hours or completes on `MISSED`, and can be deleted immediately from the panel.

---

## Local Setup & Deployment

### Frontend (Vercel / Local)

```bash
cd frontend
npm install
npm run dev       # Local dev server
npm run build     # Type-check and production build
```

### AWS Serverless Stack (`ap-south-1`)

```bash
cd aws_routemaster
sam build
sam deploy
```

### Zero-Credit Evaluator Verification (Simulated Payload)

Tests fog risk, staleness widening, and deduplication without spending RailRadar quota. Run twice to confirm the second call skips duplicate alerting:

```bash
FUNC=$(aws cloudformation describe-stack-resources \
  --stack-name routemaster-aws \
  --region ap-south-1 \
  --query "StackResources[?LogicalResourceId=='RouteEvaluatorFunction'].PhysicalResourceId" \
  --output text)

aws lambda invoke \
  --function-name "$FUNC" \
  --region ap-south-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"force":true,"simulated_leg1_delay_min":10,"simulated_leg2_delay_min":0,"simulated_visibility_m":150,"simulated_stale_min":45}' \
  /tmp/rm_out.json && cat /tmp/rm_out.json && echo
```

---

## Limitations & Roadmap

**Current Limitations**
* Live train lookups rely on metered third-party API quotas.
* Stations outside the configured major-junction map fall back to a default 15-minute interchange floor.
* Outbound SMS delivery depends on AWS SNS sandbox/account carrier permissions.

**Next Steps**
* One-tap watch creation from PNR parsing.
* WhatsApp Business alert delivery alongside email and SMS.
* Multi-leg routing across 3+ train hops with dynamic station-level platform geometry.

---

## 🔒 Privacy & Security

* **Minimal Data:** Stores only journey metadata needed to evaluate connection risk—no accounts, passwords, payments, or government IDs.
* **Optional Contact & On-Demand Location:** Phone numbers are optional and used only for SNS dispatch; **My location** is resolved on-demand to find nearby hubs and is never persistently profiled.
* **Automatic Cleanup:** Watches expire after 12 hours or upon `MISSED` status and can be deleted instantly by the user.
* **No Committed Secrets:** API keys (`RAILRADAR_API_KEY`) and cloud identifiers live strictly in deployment environment variables.

---

## Disclaimer

Independent travel assistant; not affiliated with Indian Railways or IRCTC. Road times, fares, and policy summaries are estimates—confirm refunds, TDR deadlines, and platform changes via official railway channels. Made for Educational purposes.

