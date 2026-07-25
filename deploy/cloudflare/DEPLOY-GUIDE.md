# SLATE → Cloudflare Port (2026-07-24)

**For:** Robin (LEWIS HQ, topic 10, msg-76: "Can you port SLATE to run on Cloudflare?")
**By:** beast-engineer · **Upstream:** github.com/Tilanthi/SLATE @ `1ff86bfd7dbaa9884fd73c1c696187633392442e`
**Package:** `slate-cf/` in this directory — credential-free, copy-out-and-deploy.

---

> **SAPIENS_SLATE adaptation (2026-07-25):** this guide was originally written
> as a standalone "copy-out" port kit (`slate-cf/`) that cloned pristine
> upstream `Tilanthi/SLATE @ 1ff86bf` and applied the two patches at image
> build time. In THIS repo the kit lives in `deploy/cloudflare/`, the patches
> are **already applied in-tree**, and the Dockerfile now builds **from this
> repo's own source** (`COPY .` with build context = repo root via
> `image_build_context`; trimmed by the root `.dockerignore`).
> `container/patches/` is kept as reference vs pristine upstream only.
> Everything else (Worker auth wall, Litestream→R2, costs, verified-vs-untested
> honesty table) applies unchanged. All `{{PLACEHOLDERS}}` are credential-free.

## 0. Verdict (honest)

**YES — SLATE runs on Cloudflare via Cloudflare Containers**, nearly as-is
(2 one-line-ish patches), with SQLite persistence solved by **Litestream → R2**.
This package is that port, and every piece that can be verified without a
Cloudflare account + Docker **has been verified locally today** (see §4).

| Path | Feasible? | Verdict |
|---|---|---|
| **(a) Cloudflare Containers** (this package) | ✅ | The move. SLATE's Python/FastAPI runs unmodified inside a container; Worker fronts it with auth; Litestream streams the SQLite DBs to R2 because container disk is **ephemeral** (fresh disk on every wake — CF docs, Jul 2026). |
| (b) Rewrite as a Worker (Python/Pyodide or TS) | ❌ not realistic | Python Workers are still **beta**; FastAPI/numpy import, but SLATE is a *continuously running discovery daemon* with background threads, 5 SQLite files opened via direct file I/O, and a uvicorn server model. None of that fits the Workers request lifecycle. This is a multi-week rewrite of the engine, not a port — and it's Tilanthi's engine, not ours to fork that invasively. |
| (c) Hybrid Worker-front + container-back | ✅ = (a) | This is literally what CF Containers **is**: every container sits behind a Worker + Durable Object. Package (a) already includes the Worker front (bearer-token auth + keep-alive cron). |

**Cost: ≈ $13–16/month all-in for 24/7 discovery** (vs Akash CPU lease $6–13/mo,
Hetzner VPS ~$4.5/mo — see §5). Cloudflare is *not* the cheapest host for this;
it wins on zero lease-babysitting, and on fitting Robin's all-Cloudflare
architecture (same account/tooling as the Lewis trading Worker — SLATE's API
becomes an internal service other Workers can call with the bearer token).

**What is NOT verified:** an actual deploy to Cloudflare (needs Robin/Lewis's
CF account + Docker) — see §4 "verified vs untested".

---

## 1. What's in the package

```
slate-cf/                      ← copy this whole dir out, it is the project
├── wrangler.jsonc             Worker + container + cron + vars config
├── package.json               @cloudflare/containers 0.3.x, wrangler 4.x
├── tsconfig.json
├── worker/index.ts            Auth gate (Bearer token) + proxy + keep-alive cron
└── container/
    ├── Dockerfile             python:3.10-slim, clones upstream @ pinned sha,
    │                          applies patches, installs deps + Litestream
    ├── entrypoint.sh          restore-from-R2 → seed-fallback → replicate -exec
    ├── litestream.yml         5 SQLite DBs → R2 (env-expanded, no secrets)
    ├── requirements-container.txt
    └── patches/
        ├── 0001-fix-callable-import.patch   (upstream bug, still unfixed @HEAD)
        └── 0002-bind-host-port-env.patch    (SLATE_HOST/SLATE_PORT env; default
                                              unchanged 127.0.0.1:8788)
```

**Clean-room:** no SLATE code is vendored here. The Dockerfile clones Tilanthi's
repo at build time, pinned to the smoke-tested commit. Patches are minimal diffs.

## 2. Architecture

```
client / Lewis's Workers ──HTTPS──▶ Worker (slate-cf)
                                      │  Bearer SLATE_API_TOKEN (SLATE has no
                                      │  auth of its own; on Lewis's box it hides
                                      │  behind 127.0.0.1 — here the Worker is that wall)
                                      ▼
                              Durable Object (Container class, "slate-main")
                                      ▼
                              Container VM (basic: ¼ vCPU / 1 GiB / 4 GB disk)
                                ├─ SLATE FastAPI on 0.0.0.0:8788 (discovery loop
                                │  self-starts ~5 s after boot, offline SOLUSDT
                                │  cache baked into image)
                                └─ litestream replicate -exec  ──▶  R2 bucket
                                   (5 SQLite DBs, 60 s sync interval)

cron */5min ──▶ Worker.scheduled ──▶ container /health  (keeps it awake +
                                     restarts it after crashes)
```

Key platform facts (re-verified against CF docs, Jul 2026):
- **Container disk is ephemeral** — every wake starts from the image. Hence
  Litestream: on boot the entrypoint restores each DB from R2 (if a replica
  exists), else copies the repo-committed seed, else lets SLATE create it
  fresh (verified: SLATE recreates its DBs from nothing).
- On shutdown Cloudflare sends **SIGTERM with 15 min grace** — Litestream does
  a final sync (verified locally). Worst-case data loss on an *abrupt* kill:
  ~60 s of writes (the sync interval).
- Containers **sleep after inactivity**; the 5-min cron + `sleepAfter="20m"`
  keeps discovery running continuously. Delete the cron block for
  scale-to-zero (discovery pauses while asleep; state stays safe in R2).
- CPU is billed on **active usage only** (Nov 2025 pricing change); memory and
  disk on provisioned size while running.

## 3. Deploy walkthrough (Robin/Lewis — ~30 min, their CF account)

Prereqs: Cloudflare account on **Workers Paid ($5/mo — required for
Containers)**, Node 18+, **Docker running locally** (wrangler builds the image
with it; a GitHub Actions runner works too), `npx wrangler login`.

```bash
# 1. Copy the project out and install
cp -r slate-cf ~/slate-cf && cd ~/slate-cf && npm install

# 2. R2 bucket for the SQLite replicas
npx wrangler r2 bucket create slate-db

# 3. R2 API token: Dashboard → R2 → Manage R2 API Tokens → Create
#    Permissions: Object Read & Write, scope it to bucket "slate-db".
#    Note the Access Key ID + Secret Access Key (shown once).

# 4. Edit wrangler.jsonc: replace {{CF_ACCOUNT_ID}} with your account ID
#    (dashboard sidebar → copy account ID).

# 5. First deploy — builds the image with Docker and pushes it to CF's
#    registry (first build ~5–10 min, image ≈1.5 GB)
npx wrangler deploy

# 6. Secrets — set IMMEDIATELY after the first deploy:
npx wrangler secret put SLATE_API_TOKEN        # any long random string, e.g. `openssl rand -hex 32`
npx wrangler secret put R2_ACCESS_KEY_ID
npx wrangler secret put R2_SECRET_ACCESS_KEY
#    NOTE: the cron may boot the container once before secrets exist; that
#    boot runs WITHOUT persistence (entrypoint warns loudly). Secrets trigger
#    a new version; the next container start picks them up. To be tidy:
#    npx wrangler deploy   # once more after secrets are set

# 7. Smoke test
curl https://slate-cf.<your-subdomain>.workers.dev/__up          # -> ok (no auth)
curl -H "Authorization: Bearer <SLATE_API_TOKEN>" \
     https://slate-cf.<your-subdomain>.workers.dev/health        # -> SLATE health JSON
#    First authed request cold-starts the container: expect ~30–90 s once
#    (image pull + boot + DB restore), then instant.

# 8. Observe: Dashboard → Workers & Pages → Containers (status/logs/metrics);
#    R2 bucket should grow slate/... generations within ~2 min of first boot.
```

Optional: to enable SLATE's LLM evolution mode, add
`npx wrangler secret put ANTHROPIC_AUTH_TOKEN` (+ base-url var if using a
proxy) and pass it through in `worker/index.ts` `envVars`. Without it SLATE
uses its offline MockLLMClient (verified fine).

## 4. Verified vs UNTESTED (honest ledger)

**Verified locally today (my container, py 3.10.12, litestream v0.3.13):**
- Patch 0001 & 0002 apply cleanly with `patch -p1` on a pristine checkout of
  upstream `1ff86bf` (0001 is still needed — bug unfixed at HEAD).
- Patched server boots healthy bound to env-driven host/port
  (`SLATE_HOST=0.0.0.0 SLATE_PORT=8080`), discovery loop running.
- With **all 5 SQLite DBs deleted**, SLATE boots and recreates them → the
  "fresh disk, no replica yet" first-boot path is safe.
- **Full ephemeral-disk cycle**: real SLATE server under
  `litestream replicate -exec` → live snapshot+WAL replication (0 errors, env
  expansion in litestream.yml works) → SIGTERM = graceful uvicorn shutdown +
  litestream final sync → DB deleted → `litestream restore -if-replica-exists
  -if-db-not-exists` → identical schema/content back.
- Worker: `tsc --noEmit` clean against @cloudflare/containers 0.3.7 +
  workers-types 5.20260724; `wrangler deploy --dry-run --containers-rollout=none`
  → bundles clean, DO binding + container + vars all recognized (wrangler 4.112).
- Dockerfile steps verified piecewise: pinned-sha fetch recipe, litestream
  release URL (downloaded + ran it), dep set resolves on 3.10 (24/24 core
  tests in the earlier kit), trim/seed paths exist, entrypoint `sh -n` clean.

**UNTESTED (needs their CF account and/or Docker — none available here by design):**
- `docker build` of the image end-to-end (no Docker in my container; wrangler
  refuses even `--dry-run` container builds without it — real error captured).
- Actual deploy: image push, container cold-start time (expect tens of
  seconds at ~1.5 GB, not CF's 1–3 s marketing number), envVars injection via
  the Container class constructor (documented pattern, not exercised live),
  cron-driven keep-alive behavior on the real platform, R2 (only a *file*
  replica was round-tripped locally; R2 is S3-API and litestream's s3 replica
  type is the standard R2 pattern, `region: auto` + `force-path-style`).
- Long-run billing reality vs the estimate below.

Known upstream quirks (from the verified Jul-24 kit, unchanged): stale static
dashboard (`/` 404s — the JSON API is the real interface), `pip install -e .`
broken, requirements pins need py3.14 (we install unpinned — future resolution
drift is possible; pin from the verified set if wanted).

## 5. Costs (always-on discovery, "basic" instance, rates from CF docs Jul 2026)

| Item | Math | $/mo |
|---|---|---|
| Workers Paid base (required) | — | 5.00 |
| Memory (1 GiB provisioned, 730 h) | 705 GiB-h billable × $0.0000025/GiB-s | 6.35 |
| Disk (4 GB provisioned) | 2,720 GB-h billable × $0.00000007/GB-s | 0.69 |
| CPU (active only; SLATE bursts ~10–30% of ¼ vCPU) | 43k–175k vCPU-s × $0.00002 | 0.86–3.49 |
| R2 (replicas are MBs; ~14k Class-A ops/day @60 s sync) | inside free tier | ~0 |
| Workers/DO requests, egress | pennies | ~0.10 |
| **Total** | | **≈ $13–16** |

Scale-to-zero variant (delete cron): ≈ **$5–7/mo**, but discovery only runs
while someone is using it. Comparison: Akash CPU lease $6.27–12.54/mo (+
escrow top-ups, no SLA, redeploy automation — scout's report
`/shared/deliverables/slate-akash-atlas-research-2026-07-24/REPORT.md`);
Hetzner-class VPS ~$4.5/mo (cheapest, most boring). **Same Litestream→R2
backup pattern is advisable on all three** — this package's container half is
reusable on Akash/VPS nearly verbatim.

## 6. Recommendation

If the all-Cloudflare preference stands (lewis-trading architecture), this port
is clean, honest about its seams, and ~$1–10/mo more than the alternatives —
worth it for one platform, one bill, no lease-sitting, and Worker-to-Worker
integration (the Lewis trading Worker can call SLATE's API with the bearer
token; the "signed strategy-JSON import" seam from
`/shared/deliverables/lewis-trading-arch-2026-07-24/ARCHITECTURE.md` §SLATE
works from any host, including this one). If minimizing dollars is the goal,
a $4.5 VPS or Akash lease is cheaper and the earlier
`slate-for-lewis-2026-07-24` kit already covers bare-metal setup.
