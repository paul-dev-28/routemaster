# Routemaster

**Proactive Multi-Leg Railway Connection Monitoring & Fog-Risk Alerting System**

Routemaster monitors two-leg railway journeys in real time, combining live train running status, hyper-local fog visibility data, station-specific interchange buffers, and GPS data-staleness tracking to warn passengers *before* they miss a connecting train—along with actionable next-service alternatives.

---

## Table of Contents

 1. [Problem Statement & "The Hard Part"](#problem-statement--the-hard-part)
 2. [System Architecture](#system-architecture)
 3. [Tech Stack](#tech-stack)
 4. [Role of AWS (Serverless Event-Driven Stack)](#role-of-aws-serverless-event-driven-stack)
 5. [Backend & Risk Evaluation Engine](#backend--risk-evaluation-engine)
 6. [External APIs & Data Sources](#external-apis--data-sources)
 7. [API Quota Protection & Cost Control](#api-quota-protection--cost-control)
 8. [Deployment Architecture (Vercel, Render & AWS)](#deployment-architecture-vercel-render--aws)
 9. [Screenshots & Media Guide](#screenshots--media-guide)
10. [Local Development & Deployment](#local-development--deployment)
11. [Privacy, Data Handling & Security Statement](#privacy-data-handling--security-statement)
12. [Disclaimer](#disclaimer)

---

## Problem Statement & "The Hard Part"

When taking a two-leg train journey during Indian winter fog season, knowing whether Leg 1 is late is not enough. You need to know whether you will actually make Leg 2 at the interchange junction, and what service you can board if the connection fails.

Routemaster directly solves the two hardest engineering constraints of railway connection alerting:

### 1. Patchy, Stalled, or Missing Train Updates

Live railway GPS feeds frequently lag, repeat stale delay values, or drop out entirely in dense fog. A naive cron job either stays silent until it is too late or spams duplicate alerts every few minutes.

* **Stateful Alert Deduplication (`DEDUP_SKIPPED`):** Every active watch persists `last_state`, `last_delay_min`, `last_leg2_delay_min`, and `last_alert_epoch` in DynamoDB. AWS Lambda only dispatches SNS alerts on `STATE_ESCALATION` (e.g., `SAFE` → `AT_RISK` → `MISSED`) or a `DELAY_JUMP_15M` (with a 900-second cooldown). Repeated unchanged ticks return `DEDUP_SKIPPED`.
* **GPS Data-Staleness Tracking:** Lambda tracks `last_live_epoch`—the timestamp of the last confirmed live update (fixing Python's falsy `0`-delay edge case via explicit `is not None` checks). As live data ages, confidence degrades and the required transfer buffer automatically widens:
  * **$\le 15$ min old:** `HIGH` confidence (`+0 min` buffer)
  * **$16\text{--}30$ min old:** `MEDIUM` confidence (`+5 min` buffer)
  * **$> 30$ min old or missing:** `LOW` confidence (`+15 min` buffer, forces 5-minute polling)
* **Distance-Adaptive Polling (5–25 min):** EventBridge wakes the evaluator every 5 minutes, but Lambda only queries external APIs when a watch's `next_check_epoch` is due. Trains far away in clear weather stretch to **25-minute** intervals; `AT_RISK`, `MISSED`, or `LOW`-confidence watches tighten to **5-minute** intervals.
* **Independent Weather Signal:** RailRadar delay data is cross-checked against real-time Open-Meteo visibility metrics (`visibility_m`) to apply proactive fog penalties before delays compound.

### 2. Varying Platform-Change Times Across Junctions

Transferring between platforms at a major terminal like Howrah (`HWH`) or New Delhi (`NDLS`) takes significantly longer than a cross-platform hop at a smaller station.

* **Station-Specific Interchange Floor (`STATION_INTERCHANGE_MIN`):** The evaluator enforces realistic minimum transfer buffers for major junctions (`HWH`: 25m, `NDLS`: 25m, `CSMT`: 25m, `SDAH`: 22m, `DLI`: 22m, `MAS`: 22m, `CNB`: 20m, `PNBE`: 20m, `LKO`: 20m, `SBC`: 20m, `BSB`: 18m, `DDU`: 18m, `KGP`: 18m, `AGC`: 18m, `DHN`: 16m, `ASN`: 15m, `BRR`: 12m; default: `15m`).

* **User + Floor Composition:** The effective base buffer is calculated as:

  $$
  \text{base\_buffer\_min} = \max(\text{user\_buffer\_min},\ \text{station\_min})
  $$

* **Zero-Hardcode Watch Form:** Users can auto-fill real route parameters via **Watch this connection** or enter custom values manually without hidden dummy defaults.

---

## System Architecture

```text
+-------------------------------------------------------------------------+
|                        CLIENT LAYER (Vercel)                            |
|  React + TypeScript + Vite SPA                                          |
|  - Route Planner & Live Connection Check                                |
|  - Weather & Delays Dashboard (idle-by-default; 0 auto-fetch calls)     |
|  - Active Watches Panel (create / inspect / delete background watches)  |
+-------------------+---------------------------------+-------------------+
                    |                                 |
                    | HTTPS REST                      | HTTPS REST
                    v                                 v
+-----------------------------------+   +---------------------------------+
|   APPLICATION API (Render)        |   |   AWS API GATEWAY (HTTP API)    |
|   FastAPI / Node Route Service    |   |   POST   /watches               |
|   - /station-delays (cached)      |   |   GET    /watches               |
|   - /ops-corridor                 |   |   DELETE /watches/{watch_id}    |
|   - /model-registry               |   +----------------+----------------+
+---------+-------------------------+                    |
          |                                              v
          |                               +-------------------------------+
          |                               | AWS DynamoDB                  |
          |                               | Table: routemaster_watches    |
          |                               | - State machine & poll timers |
          |                               | - last_live_epoch & confidence|
          |                               | - 12h expires_epoch / status  |
          |                               +---------------+---------------+
          |                                               ^
          |                                               | Read / Update
          |       +---------------------------------------+---------------+
          |       |  AWS EventBridge Scheduler (routemaster-tick)         |
          |       |  Triggers every 5 minutes (rate(5 minutes))           |
          |       +-----------------------+-------------------------------+
          |                               |
          |                               v
          |       +-------------------------------------------------------+
          |       |  AWS Lambda (RouteEvaluatorFunction)                  |
          |       |  aws_routemaster/src/route_evaluator.py               |
          |       |  1. Skip non-ACTIVE & EXPIRED watches                 |
          |       |  2. Fetch Open-Meteo visibility + RailRadar delays    |
          |       |  3. Compute station floor + staleness buffer          |
          |       |  4. Classify SAFE / AT_RISK / MISSED                  |
          |       |  5. Deduplicate & publish alerts via SNS              |
          |       |  6. Auto-complete watch on MISSED                     |
          |       +-----------+--------------------+----------------------+
          |                   |                    |
          v                   v                    v
+-------------------+  +--------------+  +--------------------------------+
|  RailRadar API    |  | Open-Meteo   |  |  AWS SNS (routemaster-alerts)  |
|  Live train delay |  | Visibility & |  |  - Email alert notifications   |
|  (quota-protected)|  | temp metrics |  |  - Optional SMS (+E.164 phone) |
+-------------------+  +--------------+  +--------------------------------+
```

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS | Responsive SPA hosted on **Vercel** with route planning, live delay lookup, and watch management |
| **Application Backend** | Render Web Service | Serves `/station-delays`, `/ops-corridor`, `/model-registry`, and live route lookup endpoints |
| **Serverless Monitoring** | AWS EventBridge Scheduler, Lambda (Python 3), DynamoDB, SNS | Background multi-user connection monitoring, state deduplication, and alerting |
| **Infrastructure as Code** | AWS SAM (`template.yaml`) | Reproducible deployment of the `routemaster-aws` stack in `ap-south-1` (Mumbai) |
| **External Data** | RailRadar API, Open-Meteo API | Live train running status, delays, platform info, and hyper-local fog visibility |

---

## ☁️ Role of AWS (Serverless Event-Driven Stack)

All background monitoring runs entirely on AWS in `ap-south-1` (Mumbai), decoupled from the browser so watches continue evaluating even after the user closes the tab.

| AWS Service | Resource | Responsibility |
| --- | --- | --- |
| **Amazon EventBridge Scheduler** | `routemaster-tick` | Fires on a 5-minute schedule to invoke the evaluator Lambda without keeping any EC2/container running |
| **AWS Lambda** | `RouteEvaluatorFunction` | Executes `route_evaluator.py`: checks due watches, calls RailRadar & Open-Meteo, computes effective slack and staleness confidence, enforces deduplication, and triggers alerts |
| **Amazon DynamoDB** | `routemaster_watches` | Stores active/completed/expired watches (`watch_id`, `leg1_train`, `leg2_train`, `junction`, `buffer_min`, `effective_buffer_min`, `next_option`, `last_state`, `last_delay_min`, `last_leg2_delay_min`, `last_fog_status`, `last_live_epoch`, `confidence`, `poll_interval_min`, `next_check_epoch`, `expires_epoch`, `status`) |
| **Amazon SNS** | `routemaster-alerts` | Delivers structured email alerts (and optional SMS when an E.164 phone number is provided) containing risk state, both legs' delays, effective slack, buffer breakdown, GPS confidence, weather, and next service option |
| **Amazon API Gateway** | HTTP API (`POST/GET/DELETE /watches`) | Exposes lightweight watch management endpoints directly to the React frontend |

---

## ⚙️ Backend & Risk Evaluation Engine

The core risk calculation lives in `aws_routemaster/src/route_evaluator.py`:

### Effective Buffer Calculation

$$
\text{effective\_buffer\_min} = \max(\text{user\_buffer\_min},\ \text{station\_min}) + \text{stale\_extra\_min}
$$

### Fog Penalty Tiers (Open-Meteo `visibility_m`)

| Visibility | `fog_status` | Penalty |
| --- | --- | --- |
| `< 200 m` | `DENSE_FOG` | `15 min` |
| `200 m – 499 m` | `MODERATE_FOG` | `8 min` |
| `≥ 500 m` | `CLEAR` | `0 min` |
| Unavailable | `UNKNOWN` | `0 min` |

### Effective Slack & Risk Classification

$$
\text{slack} = \text{effective\_buffer\_min} - \text{leg1\_delay} + \text{leg2\_delay} - \text{fog\_penalty}
$$

* **`SAFE`:** $\text{slack} > 15\text{ min}$
* **`AT_RISK`:** $0 \le \text{slack} \le 15\text{ min}$
* **`MISSED`:** $\text{slack} < 0\text{ min}$ (sends final alert and sets `status = "COMPLETED"` to stop further polling)

### Lifecycle & Auto-Expiration

* Every watch is assigned a **12-hour `expires_epoch`** (`now + 43200s`). Once expired, Lambda marks `status = "EXPIRED"` and stops polling.
* Reaching `MISSED` automatically transitions `status` to `"COMPLETED"` so finished trips never burn API quota.

### Deterministic Simulation Support (Zero Quota Burn)

Lambda accepts optional event flags for testing and demos without hitting RailRadar:

```json
{
  "force": true,
  "simulated_leg1_delay_min": 25,
  "simulated_leg2_delay_min": 0,
  "simulated_visibility_m": 150,
  "simulated_stale_min": 45
}
```

---

## 🌐 External APIs & Data Sources

| API | Endpoint Pattern | Auth | Data Used |
| --- | --- | --- | --- |
| **RailRadar API** | `GET https://api.railradar.in/v1/stations/{station_code}/live?hours=4` | `x-api-key` header (`RAILRADAR_API_KEY`) | Live arrival/departure delay (`delay_min`), train number, platform info |
| **Open-Meteo API** | `GET https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=visibility,temperature_2m` | None (keyless) | Local visibility in meters (`visibility_m`) and temperature (`temperature_2m`) |

---

## API Quota Protection & Cost Control

Because live railway APIs are rate-limited and credit-metered, Routemaster enforces strict quota guards across both frontend and backend:

1. **Idle-by-Default Weather & Delays:** `OperationsDashboard.tsx` does **not** auto-fetch `/station-delays` on component mount. It only fires when the user explicitly taps **Refresh** (`tick > 0`) or arrives from an active searched route (`searchedHub`).
2. **Client-Side Caching (`opsCache`):** Repeat visits to the same hub serve cached results instantaneously with zero additional API calls.
3. **Adaptive Polling:** Watches in clear weather with zero delay drop to 25-minute polling intervals.
4. **Auto-Termination:** Watches expire after 12 hours or immediately upon reaching `MISSED`.
5. **Simulated Lambda Invocations:** End-to-end state-machine and SNS verification can be executed with simulated payloads using **0** RailRadar credits.

---

## Deployment Architecture (Vercel, Render & AWS)

* **Frontend → Vercel:** Automated Git deployments from `main`. Builds the React/TypeScript Vite bundle and serves it globally over HTTPS.
* **Application Backend → Render:** Hosts the route/corridor/registry API service consumed by the frontend (`apiBase`).
* **Serverless Monitoring → AWS (`ap-south-1`):** Deployed via `aws_routemaster` (`sam build && sam deploy`). Manages EventBridge Scheduler, Lambda, DynamoDB, API Gateway, and SNS independently of Render or Vercel uptime.

---

## Screenshots & Media Guide

Store all three screenshots inside `docs/screenshots/` at the root of the repository using the exact filenames below so GitHub renders them automatically:

| File Path | What to Capture |
| --- | --- |
| `docs/screenshots/Dashboard.png` | **Front Page / Route Planner:** Clean landing view of Routemaster showing the main route planner interface where users enter their journey, check live connections, and navigate between panels. |
| `docs/screenshots/Weather and delays.png` | **Weather & Delays Dashboard:** Hub selector, **Refresh** button, and live delayed trains table with ETA/platform info (populated only after an explicit refresh or route check to protect API quota). |
| `docs/screenshots/Manual watch and alerts.png` | **Routemaster Live Alerts Panel:** The manual watch creation form (clean empty placeholders for distance and buffer, optional E.164 phone field, and next-train option) and/or active watch monitoring status cards. |

### Preview

#### Dashboard (Front Page)

![Routemaster Dashboard](docs/screenshots/Dashboard.png)

#### Weather & Delays

![Weather and Delays](docs/screenshots/Weather%20and%20delays.png)

#### Manual Watch & Alerts

![Manual Watch and Alerts](docs/screenshots/Manual%20watch%20and%20alerts.png)

---

## Local Development & Deployment

### Frontend (Vercel / Local)

```bash
cd frontend
npm install
npm run dev       # Local development server
npm run build     # Production type-check and build
```

### AWS Serverless Stack (`ap-south-1`)

```bash
cd aws_routemaster
sam build
sam deploy
```

### Zero-Credit Verification Test (Lambda)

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

## 🔒 Privacy, Data Handling & Security Statement

* **Minimal Data Collection:** Routemaster only stores journey watch metadata necessary to evaluate connection risk (`leg1_train`, `leg2_train`, `junction`, `distance_km`, `buffer_min`, `next_option`). No account creation, passwords, payment data, or government IDs are required.
* **Optional Contact Info:** Providing a phone number for SMS alerts is strictly optional. Phone numbers are only passed to AWS SNS during alert dispatch and are never sold, shared with third parties, or used for marketing.
* **Location Privacy:** Browser location lookups (**My location**) are used solely on-demand to resolve nearby railway hubs and fetch local Open-Meteo weather metrics; precise user coordinates are not persistently logged or profiled.
* **Automatic Data Lifecycle:** Active watches automatically expire after **12 hours** (`EXPIRED`) or finish upon a `MISSED` connection (`COMPLETED`), stopping all background polling. Users can immediately remove any watch at any time via **DELETE `/watches/{watch_id}`**.
* **Secrets Management:** Third-party API keys (`RAILRADAR_API_KEY`) and AWS resource identifiers are injected strictly via Lambda environment variables and deployment platforms—never hardcoded or committed to source control.

---

## Disclaimer

Independent travel assistant; not affiliated with Indian Railways or IRCTC. Road times, fares, and policy summaries are estimates—confirm final refunds, TDR deadlines, and platform changes with official railway channels.