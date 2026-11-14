# Roadmap: RoadTwin

## Overview

RoadTwin is built as a strictly staged pipeline, in the order the architecture spec locks in: lock the seven-entity data model first, then bring citizen reports in safely (identity + rate limiting), then run perception asynchronously so every individual detection survives, then turn raw points into stable road segments, then fuse evidence and accumulate longitudinal observation history, then derive health/deterioration/forecast from that history, and finally rank segments into an explainable priority queue surfaced through a public map and an authenticated authority dashboard. Each phase produces something a person can observe working end-to-end before the next phase builds on it — nothing here is a horizontal layer that can't be independently verified.

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Schema & Core Data Contracts** - Lock the seven-entity data model (append-only history, status lifecycles, GPS accuracy) before any intelligence code is written (completed 2026-09-22)
- [x] **Phase 2: Ingestion, Citizen Identity & Rate Limiting** - Citizens can safely submit geotagged photo reports, attributed and spam-protected (built 2026-10-07)
- [x] **Phase 3: Async Perception Pipeline** - Every submitted image is run through YOLOv8/RDD2022 in the background, with every detection persisted individually (built 2026-10-08)
- [x] **Phase 4: Spatial Clustering & Segment Identity** - Near-duplicate reports merge via DBSCAN into road segments with stable, reconciled identity (built 2026-10-09)
- [x] **Phase 5: Evidence Fusion & Longitudinal Observations** - Every observation gets a multi-signal evidence score, and segments accumulate real history over time (built 2026-10-09)
- [x] **Phase 6: Health Scoring, Deterioration & Forecast Baseline** - Segments get an explainable health score, deterioration rate, and transparent 30/60/90-day forecast, gated by data sufficiency (built 2026-10-09)
- [x] **Phase 7: Priority Scoring, Explainability & Dashboards** - Segments are ranked into an explained priority queue, surfaced via a public map and an authenticated authority dashboard with repair workflow (built 2026-10-09)

## Phase Details

### Phase 1: Schema & Core Data Contracts

**Goal**: The data model exists as a locked, coherent foundation — all seven core entities persisted with append-only time-series semantics and status lifecycles, ready for every downstream phase to build on.
**Mode:** mvp
**Depends on**: Nothing (first phase)
**Requirements**: SCHM-01, SCHM-02, SCHM-03, SCHM-04
**Success Criteria** (what must be TRUE):

  1. All seven entities (Report, Detection, RoadSegment, RoadObservation, RoadHealth, Prediction, MaintenanceRecommendation) exist as distinct, related persisted models.
  2. RoadObservation, RoadHealth, and Prediction records are append-only — each computation creates a new record rather than overwriting a prior one.
  3. Report and Detection records carry a status field that starts at "unverified" and can transition through defined lifecycle states (e.g. unverified → corroborated → evidence-confirmed).
  4. A Report's location is stored with a GPS accuracy/error-radius value alongside latitude/longitude, not a bare coordinate pair.

**Plans**: 5/5 plans executed
Plans:

- [x] 01-01-PLAN.md — Stack boots: Postgres 16 + PostGIS 3.4 up, Report ORM/contract/repository defined, end-to-end skeleton test written RED
- [x] 01-02-PLAN.md — Alembic wired and revision 0001 applied to the live database; FastAPI skeleton API takes the e2e test green
- [x] 01-03-PLAN.md — React 19 + Vite frontend page creates and lists reports in a browser; README documents the full-stack run
- [x] 01-04-PLAN.md — The six remaining entities, their relationships, the append-only repository split, and revision 0002
- [x] 01-05-PLAN.md — Seven-entity chain seed, live schema-status panel and status-lifecycle transitions made observable

### Phase 2: Ingestion, Citizen Identity & Rate Limiting

**Goal**: Citizens can submit road-damage reports that are safely and durably captured, attributable to a lightweight identity, and protected from spam and evidence-score gaming.
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: INGT-01, INGT-02, INGT-03, INGT-04
**Success Criteria** (what must be TRUE):

  1. A citizen can submit a report with an image, GPS location (auto-captured or manually pinned), timestamp, and optional description, and receive confirmation it was recorded.
  2. Each submission is attributed to a lightweight identity (device/session ID or email) without requiring full account creation.
  3. Repeated rapid submissions from the same identity/IP are throttled or rejected once a configured rate limit is exceeded.
  4. Uploaded images are retrievable from object storage via a reference stored on the Report record.

**Plans**: 6/6 plans executed (landed together in c82da00)
Plans:
**Wave 1**

- [x] 02-01-PLAN.md — MinIO object storage up, four audited dependencies pinned, Settings extended with every ingestion knob, test skip-guard registered

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02-02-PLAN.md — Slice A: a citizen's photo + coordinates become a durable Report whose image is retrievable via a short-lived presigned URL

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02-03-PLAN.md — Slice B: revision 0003 applied, and every submission attributed to a signed HttpOnly device identity
- [x] 02-05-PLAN.md — Slice D: the citizen browser page — Leaflet confirm-or-drag pin, multipart upload, recorded-confirmation

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02-04-PLAN.md — Slice C: dual-key rolling-window limiter plus a metre-accurate GPS cooldown, rejecting with 429 and Retry-After

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 02-06-PLAN.md — Slice E: EXIF GPS as a confirmable candidate pin, verified format allow-list, tested attempt-table retention

### Phase 3: Async Perception Pipeline

**Goal**: Every submitted image is automatically analyzed for road damage in the background, with every individual detection preserved for downstream intelligence — never a synchronous, request-blocking inference step.
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: PERC-01, PERC-02, PERC-03
**Success Criteria** (what must be TRUE):

  1. After a report is submitted, YOLOv8/RDD2022 inference runs via a background job queue without blocking or delaying the submission response.
  2. Each distinct damage detection in an image is persisted as its own Detection record (type, confidence, bounding box, bbox-area ratio, severity) — an image with multiple defects yields multiple Detection rows.
  3. Each Detection's severity is derived from its bounding-box features (area, damage type), not copied directly from raw model confidence.

**Plans**: built directly from the proposal, without GSD plan files

### Phase 4: Spatial Clustering & Segment Identity

**Goal**: Nearby reports of the same physical damage are recognized as one thing, and the road segments they belong to have stable, durable identity across repeated clustering runs.
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: SPAT-01, SPAT-02, SPAT-03
**Success Criteria** (what must be TRUE):

  1. Two citizen reports submitted for the same physical damage location are merged/linked as near-duplicates via GPS spatial clustering (DBSCAN) rather than counted as unrelated observations.
  2. Point-level observations are aggregated into persistent RoadSegment records representing stretches of road, not just raw points.
  3. Re-running the clustering/segmentation job on updated data reconciles onto existing RoadSegment IDs rather than minting new segment identities for the same physical road.

**Plans**: built directly from the proposal, without GSD plan files

### Phase 5: Evidence Fusion & Longitudinal Observations

**Goal**: Every observation carries a defensible evidence score fusing multiple independent signals, and each road segment accumulates a genuine longitudinal history of observations rather than a single snapshot.
**Mode:** mvp
**Depends on**: Phase 4
**Requirements**: EVID-01, EVID-02, EVID-03, EVID-04, HLTH-01
**Success Criteria** (what must be TRUE):

  1. Every observation has an evidence score computed from ML confidence, observation count, spatial agreement, temporal consistency, and community validation — never from ML confidence alone.
  2. Evidence-score fusion weights are stored as configuration values, and each score's computation logs the per-component contribution.
  3. A citizen can upvote/corroborate an existing report, and the system prevents a single identity from contributing more than one corroboration to a given report.
  4. Each RoadSegment accumulates multiple RoadObservation records over time, viewable as a history rather than a single current state.

**Plans**: built directly from the proposal, without GSD plan files

### Phase 6: Health Scoring, Deterioration & Forecast Baseline

**Goal**: Each road segment has a current, explainable health score, a computed deterioration trend, and a transparent forecast of where its health is headed — with numeric outputs withheld when there isn't enough data to trust them.
**Mode:** mvp
**Depends on**: Phase 5
**Requirements**: HLTH-02, HLTH-03, HLTH-04, FCST-01, FCST-02, FCST-03
**Success Criteria** (what must be TRUE):

  1. Each RoadSegment has a Road Health Score (0-100) computed from severity burden, damage density, temporal deterioration, and evidence burden, displayed with its interpretation band (Excellent/Good/Poor/Critical/Severely degraded).
  2. Each RoadSegment's deterioration rate is computed from its health-score history as (HealthScore_t2 − HealthScore_t1) / elapsed_time.
  3. A segment with too few observations or too short a history shows "insufficient data" for both deterioration rate and forecast instead of a computed number, using the same minimum-data gate for each.
  4. A segment with sufficient history shows a 30/60/90-day health-score forecast produced by a transparent, non-deep-learning trend method.
  5. Forecast values are compared against later-observed actuals, and this accuracy record is retained and viewable for evaluating forecast quality over time.

**Plans**: built directly from the proposal, without GSD plan files

### Phase 7: Priority Scoring, Explainability & Dashboards

**Goal**: Road segments are ranked into an explainable maintenance priority queue, and both the public and authority audiences can see the intelligence pipeline's output through purpose-built, access-controlled views.
**Mode:** mvp
**Depends on**: Phase 6
**Requirements**: PRIO-01, PRIO-02, PRIO-03, PMAP-01, PMAP-02, AUTH-01, AUTH-02, AUTH-03, AUTH-04, AUTH-05, AUTH-06, RPWF-01, RPWF-02
**Success Criteria** (what must be TRUE):

  1. Every RoadSegment has a maintenance priority score computed from severity, deterioration rate, damage density, evidence confidence, traffic exposure, road importance, vulnerable-location proximity, and repair recency, each paired with a human-readable explanation of why it ranked where it did.
  2. Priority and health scores are visibly labeled in the UI as provisional/tunable, never presented as scientifically validated.
  3. A member of the public can view a read-only map showing road health, damage clusters, reports, and trends without logging in, served by an API surface separate from the authority dashboard's read/write API.
  4. Authority staff can log in with an authority-staff role, only that authenticated role can perform dashboard-modifying actions, and authenticated staff can view network overview, road health map, ranked priority queue, per-road detail (history/composition/evidence/forecast), and per-road priority explanation.
  5. Authority staff can transition a report/segment through repair-status states (received → in progress → resolved), and the reporting citizen receives an in-app notification when that status changes.

**Plans**: built directly from the proposal, without GSD plan files
**UI hint**: yes

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Schema & Core Data Contracts | 5/5 | Complete | 2026-09-22 |
| 2. Ingestion, Citizen Identity & Rate Limiting | 6/6 | Built, tested | 2026-10-07 |
| 3. Async Perception Pipeline | n/a | Built, tested | 2026-10-08 |
| 4. Spatial Clustering & Segment Identity | n/a | Built, tested | 2026-10-09 |
| 5. Evidence Fusion & Longitudinal Observations | n/a | Built, tested | 2026-10-09 |
| 6. Health Scoring, Deterioration & Forecast Baseline | n/a | Built, tested | 2026-10-09 |
| 7. Priority Scoring, Explainability & Dashboards | n/a | Built, tested | 2026-10-09 |

"Built, tested" means implemented and covered by the automated suite (231 tests pass with the compose services up). No formal VERIFICATION.md was produced for phases 2-7 (GSD workflow dropped), and none of the scores are validated against real-world data.

## ML Validation & Hardening (post-Phase 7, 2026-11-02 onward)

**Scope decision:** RoadTwin is limited to the Indian road network. Only RDD2022's India data is fetched or scored; foreign data was removed.

### Done
- Weights chosen: `models/oracl4_yolov8s.pt` (YOLOv8s, 4 classes). Every Detection records `model_version` (migration 0009).
- Real-weights smoke test; evaluation harness (`eval_perception.py`, `evaluation.py`) and India-only fetcher (`fetch_rdd2022.py`).
- Forecast backtest on simulated histories (`backtest_forecast.py`); forecast error spread recalibrated and the Holt switch moved to 4 points.

### Measured (India, all 7,706 labelled train images, conf 0.25, merging on)
| Measure | Value |
|---|---|
| mAP50 | 0.57 (D00 0.55, D10 0.37, D20 0.75, D40 0.60) |
| Precision / recall / F1 | 0.69 / 0.64 / 0.66 |
| Forecast MAE (30/60/90 d, simulated) | 3.9 / 6.5 / 9.1 health points (no-change baseline 4.8 / 8.3 / 11.6) |
| Forecast 90% interval coverage (simulated) | 94% / 92% / 90% |

These are in-domain and likely optimistic: the weights were trained on filtered Japan and India data and the public release has no held-out India labels. Transverse cracks have only 68 boxes. The forecast numbers come from simulated roads, not real ones.

### Out-of-domain check (2026-11-13): BharatPotHole
Unseen pothole-only Indian dashcam set (Kaggle `surbhisaswatimohanty/bharatpothole`, 7,074 frames, 640x640). Pothole class only, conf 0.25, merging on.

| Sample | Images | GT boxes | AP50 | Precision | Recall |
|---|---|---|---|---|---|
| test split | 662 | 1,150 | 0.006 | 0.27 | 0.01 |
| random 1,500 of train | 1,500 | 2,579 | 0.010 | 0.34 | 0.01 |

Checked by drawing boxes on frames: labels are correct (boxes sit on real potholes) and the loader is right. The frames are wide-angle dashcam views where potholes are small, often water-filled and far away; the detector misses them at every size bucket (recall 0.00-0.02 from under 0.1% to over 2% of the frame). So the 0.57 mAP50 above does not transfer: it holds for RDD-style imagery only. Note that the splits share source videos (89 of 93 test video IDs also appear in train), so split by video ID before any fine-tuning on this set.

Decision (user, 2026-11-13): country is not a constraint. Any road-damage data that makes the pothole detector more accurate is acceptable, so the India-only rule applies to the product's focus, not to training data. Fine-tuning moves from "backlog item 3" to a planned step.

### Fine-tune run 1 (2026-11-13): result
Fine-tuned from the old weights on RDD India + BharatPotHole + DataCluster (group-split; `data/finetune`). 6 of 12 epochs ran before early stopping (patience 5 on mAP50-95; `lr0` was ignored by `optimizer=auto`, which used AdamW 0.00125). Scored on held-out groups, conf sweep, merge on; `last.pt` is epoch 6, `best.pt` epoch 1:

| Held-out set | Old AP50 | best.pt | last.pt |
|---|---|---|---|
| BharatPotHole dashcam, potholes (600 GT) | 0.002 | 0.18 | **0.29** |
| DataCluster phone photos, potholes (204 GT) | 0.28 | **0.39** | 0.38 |
| RDD India, potholes (181 GT) | **0.56** | 0.32 | 0.24 |
| RDD India, all four classes mAP50 | **0.60** | 0.30 | 0.37 |

Potholes on unseen roads improved a lot; RDD cracks and RDD potholes regressed. The old weights were trained on RDD India, so 0.60 is optimistic, but the drop is too large to accept. Not swapped in. Next: resume from `last.pt`, fixed optimizer and lr, patience off, more RDD weight.

### Severity and health review (2026-11-14)
* Severity from box area is camera-distance dependent: 94% of ground-truth dashcam potholes read "low" (phone photos spread 58/23/13/6% low/moderate/high/critical). GPS cannot supply scale, but it groups reports of one damage, so a damage now takes the most severe reading among its duplicates (`pool_severities`). Calibration still needs human ratings: `build_rating_set.py`, the rating page, `analyze_ratings.py`.
* Health's temporal term was a 30-day recency window, so unrepaired damage "recovered" 20 points at day 31. It is now persistence (age of unrepaired damage, saturating at 180 days), which never improves with time alone. Side effect: a heavily damaged, unchanged road drifts down by up to ~0.13 points/day.
* Priority weights are robust: all eight moved +-20% gives Spearman >= 0.978 and top-30 overlap >= 0.90. Open: a segment with unknown external data scores higher than the same damage with known low-risk data (51 vs 41).

### Not validated
Severity bands, evidence-fusion weights, health and priority weights, the mid-range failure-probability values (understated for accelerating decline), and the whole pipeline on real citizen phone photos.

### Backlog, in expected order of payoff
1. **Indian citizen-photo set.** Collect and label a few hundred phone photos with severity ratings. This is the first real held-out test and calibrates severity.
2. **Held-out split.** Split by road or capture sequence, so neighbouring frames cannot leak between train and test, then re-measure.
3. **Fine-tune on that data** (accuracy work, not novelty; see Out of Scope). Add reviewed citizen reports through an authority correction loop.
4. **Inference settings, cheap to test with the harness:** per-class confidence thresholds, higher input size for thin cracks, test-time augmentation.
5. **Larger model** (YOLOv8m or l), traded against CPU latency.
6. **Forecast:** use the more pessimistic of Holt and OLS for risk; conformal intervals once real `ForecastEvaluation` data accrues.

