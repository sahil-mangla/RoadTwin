---
gsd_state_version: 1.0
milestone: v1.0
milestone_name: milestone
current_phase: 07
current_phase_name: Priority Scoring, Explainability & Dashboards
status: ml-validation
stopped_at: Phases 1-7 built; ML validation and hardening in progress
last_updated: "2026-11-02T00:00:00.000Z"
last_activity: 2026-11-02
last_activity_desc: India-only detector evaluation, forecast backtest and recalibration
progress:
  total_phases: 7
  completed_phases: 7
  total_plans: 11
  completed_plans: 11
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-09-22)

**Core value:** YOLO detects what is visible; RoadTwin determines what the road's condition means, how it is changing, what may happen next, and what should be fixed first — the road segment, not the individual report, is the primary intelligence entity.
**Current focus:** ML validation and hardening (post-Phase 7), Indian road network only

## Current Position

Phases 1-7: built and covered by automated tests (231 pass with compose services up).
Phases 2-7 were built outside the GSD plan workflow, so they have no SUMMARY or VERIFICATION files.
Now: ML validation and hardening. See the ML Status section below and ROADMAP.md.

## Performance Metrics

**Velocity:**

- Total plans completed: 5
- Average duration: - min
- Total execution time: 0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 01 | 5 | - | - |

**Recent Trend:**

- Last 5 plans: none yet
- Trend: -

*Updated after each plan completion*
**Per-Plan Metrics:**

| Plan | Duration | Tasks | Files |
|------|----------|-------|-------|
| Phase 01 P01 | 20min | 3 tasks | 21 files |
| Phase 01 P02 | 25min | 2 tasks | 16 files |
| Phase 01 P03 | 12min | 2 tasks | 14 files |
| Phase 01 P04 | 30min | 3 tasks | 14 files |
| Phase 01 P05 | 40min | 2 tasks | 7 files |

## ML Status (2026-11-02)

**Scope:** Indian road network only; RDD2022 India data is the only dataset fetched or scored (`/Volumes/HardDrive/RoadTwin/rdd2022/India`).

**Detector:** `models/oracl4_yolov8s.pt` (YOLOv8s; classes D00, D10, D20, D40). On all 7,706 labelled India images, conf 0.25, overlap merging on: mAP50 0.57, precision 0.69, recall 0.64, F1 0.66. In-domain and likely optimistic (no held-out India labels exist publicly). Production threshold 0.25 confirmed at the F1 peak.

**Forecast:** simulated-history backtest only. Beats the no-change baseline at every horizon; 90% intervals cover 90-94% after recalibration; known optimism on accelerating decline, so mid-range failure probability understates risk.

**Not validated:** severity bands, evidence weights, health and priority weights, behaviour on real citizen phone photos.

**Next:** collect and label Indian citizen photos (held-out test + severity calibration), then fine-tune. Details in ROADMAP.md.

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Roadmap: 7-phase structure adopted from research/SUMMARY.md, matching PROJECT.md's locked Implementation Order (schema → ingestion → perception → clustering → evidence fusion → health/forecast → priority/dashboards).
- Roadmap: HLTH-01 (longitudinal RoadObservation history) reassigned from Phase 6 to Phase 5 — it is a deliverable of evidence fusion (where RoadObservation records are created), not of health-score computation (which consumes that history).
- [Phase ?]: 01-01: Used Python 3.13 venv (not host default 3.14) for asyncpg/psycopg wheel compatibility
- [Phase ?]: 01-01: Report.detections relationship deferred to Plan 04 — SQLAlchemy resolves relationship() string refs at mapper-configuration time, not import time, so a TYPE_CHECKING guard alone is insufficient before Detection exists
- [Phase ?]: 01-02: sqlalchemy.dialects.postgresql.ENUM (not generic sa.Enum) required for create_type=False to actually suppress a second CREATE TYPE in migrations
- [Phase ?]: 01-02: report_status_enum needs values_callable so Postgres stores D-06's lowercase enum values, not uppercase Python enum member names
- [Phase ?]: 01-03: Added noValidate to the report form so HTML min/max attributes stay a convenience hint only -- server-side ReportCreate validation is the sole authority, exposing the 422 error in the UI as the threat model requires
- [Phase ?]: 01-03: Resolved unpinned frontend devDependency versions via npm view at execution time (typescript 7.0.2, @vitejs/plugin-react 6.1.1, @types/react(-dom) 19.3.0) rather than guessing
- [Phase ?]: 01-04: None of the six new entities use TimestampedMixin -- only Report has created_at distinct from timestamp; the other six's own timestamp-shaped fields (observed_at/measured_at/generated_at) are the spec's actual columns
- [Phase ?]: 01-04: Detection.status binds to the literal report_status_enum object (not a new sa.Enum instance) so Postgres carries exactly one report_status type across both migrations
- [Phase ?]: 01-05: get_session's commit-on-clean-exit already gives the chain seed one transaction; no explicit session.commit() added
- [Phase ?]: 01-05: DB-level enum enforcement proven by bypassing the ORM's Enum type with a raw parameterized UPDATE carrying a literal invalid value, not just relying on Python-side validation

### Pending Todos

- Keep the generated `.planning/research/.cache` files out of commits (consider gitignoring them).
- Update REQUIREMENTS.md traceability, which still lists phases 2-7 as Pending.
- Run `docker compose down` when finished with the DB-backed tests.

### Blockers/Concerns

- Resolved: segment-ID reconciliation (Phase 4), the minimum-data gate (Phase 6) and the explanation UI (Phase 7) are implemented; their tuning remains provisional.
- Open: no held-out Indian test set and no human-rated severity data, so detector accuracy and severity are unvalidated for real citizen photos.
- Open: forecast optimism on accelerating decline.


## Deferred Items

Items acknowledged and carried forward from previous milestone close:

| Category | Item | Status | Deferred At |
|----------|------|--------|-------------|
| *(none)* | | | |

## Session Continuity

Last session: 2026-11-02
Stopped at: Full India detector evaluation done; docs updated
Resume file: .planning/ROADMAP.md (ML Validation & Hardening backlog)
