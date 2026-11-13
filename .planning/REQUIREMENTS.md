# Requirements: RoadTwin

**Defined:** 2026-09-22
**Core Value:** YOLO detects what is visible; RoadTwin determines what the road's condition means, how it is changing, what may happen next, and what should be fixed first — the road segment, not the individual report, is the primary intelligence entity.

## v1 Requirements

Requirements for initial release. Each maps to roadmap phases.

### Schema (SCHM)

- [x] **SCHM-01**: System persists Report, Detection, RoadSegment, RoadObservation, RoadHealth, Prediction, and MaintenanceRecommendation as distinct, related entities
- [x] **SCHM-02**: RoadObservation, RoadHealth, and Prediction are append-only time-series records (never mutated in place), so deterioration/forecast can be computed from history
- [x] **SCHM-03**: Report and Detection carry a status lifecycle (e.g. unverified → corroborated → evidence-confirmed) rather than being treated as confirmed fact on arrival
- [x] **SCHM-04**: Report captures GPS accuracy/error-radius metadata alongside latitude/longitude, not just a bare coordinate pair

### Ingestion (INGT)

- [x] **INGT-01**: Citizen can submit a report with image + GPS (auto-captured or manual pin) + timestamp + optional description
- [x] **INGT-02**: Citizen submissions are attributed to a lightweight identity (device/session ID or email — full account system not required)
- [x] **INGT-03**: Submission endpoint enforces rate limiting per identity/IP to prevent spam and evidence-score gaming
- [x] **INGT-04**: Uploaded images are stored in object storage addressable by the Report record

### Perception (PERC)

- [x] **PERC-01**: Every YOLOv8/RDD2022 detection in a submitted image is persisted individually (damage type, confidence, bounding box, bbox-area ratio, severity) — not collapsed into a single report-level result
- [x] **PERC-02**: Observation-level severity is computed from bounding-box features (area, damage type)
- [x] **PERC-03**: Inference runs asynchronously via a background job queue, never inline in the submission request

### Spatial Clustering & Segments (SPAT)

- [x] **SPAT-01**: Near-duplicate citizen reports are merged via GPS spatial clustering (DBSCAN starting point)
- [x] **SPAT-02**: Point observations are aggregated into persistent RoadSegment entities
- [x] **SPAT-03**: RoadSegment identity is stable across repeated clustering runs — new clustering output reconciles onto existing segment IDs rather than re-minting identity each run

### Evidence Fusion (EVID)

- [x] **EVID-01**: Every observation has an evidence score combining ML confidence, observation count, spatial agreement, temporal consistency, and community validation
- [x] **EVID-02**: Evidence score treats YOLO confidence as one input among several, never as real-world certainty on its own
- [x] **EVID-03**: Evidence-score fusion weights are configuration values with logged per-component contributions, not hard-coded constants
- [x] **EVID-04**: Citizens can upvote/corroborate an existing report, and each unique identity can contribute at most once per report to the community-validation signal

### Road Health & Deterioration (HLTH)

- [x] **HLTH-01**: Every RoadSegment has a longitudinal RoadObservation history (multiple observations over time, not a single snapshot)
- [x] **HLTH-02**: Road Health Score (0-100) is computed per segment from severity burden, damage density, temporal deterioration, and evidence burden, with published interpretation bands (Excellent/Good/Poor/Critical/Severely degraded)
- [x] **HLTH-03**: Deterioration rate is computed from health-score history: (HealthScore_t2 − HealthScore_t1) / elapsed_time
- [x] **HLTH-04**: Deterioration rate is withheld (shown as "insufficient data") until a segment has a minimum number of observations spanning a minimum timespan, rather than computed from a single two-point delta

### Predictive Forecasting (FCST)

- [x] **FCST-01**: A transparent, non-deep-learning trend-based method forecasts each segment's health score at 30/60/90-day horizons
- [x] **FCST-02**: Forecasts are withheld until the segment's observation history meets the same minimum-data gate as deterioration rate
- [x] **FCST-03**: Forecast accuracy is tracked against later-observed actuals, so forecasting quality can be evaluated over time

### Maintenance Priority (PRIO)

- [x] **PRIO-01**: Maintenance priority score ranks road segments using severity, deterioration rate, damage density, evidence confidence, traffic exposure, road importance, vulnerable-location proximity, and repair recency
- [x] **PRIO-02**: Every priority score has a human-readable explanation of why the segment ranked where it did
- [x] **PRIO-03**: Priority/health scores are visibly labeled as provisional/tunable in the UI, never presented as scientifically validated

### Public Map (PMAP)

- [x] **PMAP-01**: Public map shows road health, damage clusters, reports, and trends
- [x] **PMAP-02**: Public map is served by a read-only API surface, separate from the authority dashboard's read/write API

### Authority Dashboard (AUTH)

- [x] **AUTH-01**: Authority staff can authenticate and are assigned an "authority staff" role distinct from anonymous public access
- [x] **AUTH-02**: Dashboard-modifying actions (status changes, repair workflow) require an authenticated authority-staff role
- [x] **AUTH-03**: Authority dashboard shows network overview (overall health, critical roads, rapidly deteriorating roads, predicted failures)
- [x] **AUTH-04**: Authority dashboard shows a road health map and a ranked priority queue
- [x] **AUTH-05**: Authority dashboard shows per-road detail: health history, damage composition, evidence, and forecast
- [x] **AUTH-06**: Authority dashboard shows the explanation for each road's priority score (explainability view)

### Admin / Repair Workflow (RPWF)

- [x] **RPWF-01**: Authority staff can transition a report/segment through repair-status states (e.g. received → in progress → resolved)
- [x] **RPWF-02**: Reporting citizen receives a minimal in-app notification when their report's status changes

## v2 Requirements

Deferred to future release. Tracked but not in current roadmap.

### Trust & Moderation

- **MODR-01**: Staff can flag an individual report for moderation review (fake photo, offensive content) beyond automated evidence scoring

### Dashboard Enhancements

- **DASH-01**: Authority staff can export dashboard data (CSV) for council/grant reporting
- **DASH-02**: Authority staff can adjust priority-score weights in a "what-if" view and see the ranking shift live

### Notifications

- **NOTF-01**: Email/SMS notification channel for status changes, in addition to in-app

## Out of Scope

Explicitly excluded. Documented to prevent scope creep.

| Feature | Reason |
|---------|--------|
| Deep-learning forecasting model | No longitudinal dataset yet to train/validate against; build the transparent trend baseline first |
| Mandatory traffic / weather / road-classification / repair-history inputs | Enhancement-only; must never block the core pipeline from functioning |
| Replacing or retraining YOLO for novelty | YOLO/RDD2022 stays the fixed perception baseline; novelty is the intelligence layer above it |
| Road-network-geometry-aware segmentation | Requires road geometry data not yet available; GPS/DBSCAN clustering is the v1 approach |
| Budget-constrained maintenance optimization ("given $X, which repairs maximize network health") | Requires cost-per-repair data RoadTwin doesn't model yet; needs the core ranked queue validated first |
| Gamification (badges, leaderboards, points for reporting) | Incentivizes report volume over quality; directly conflicts with evidence-score integrity |
| True real-time/streaming dashboard (sub-minute refresh, websockets) | Road condition changes on a days/weeks cadence; periodic refresh is functionally equivalent and far simpler |
| Full citizen account system with profile/history | Not required for evidence-score integrity or rate limiting; lightweight identity is sufficient for v1 |
| Presenting RHS/priority weights as scientifically validated | Weights are placeholders pending experimental tuning; overclaiming risks credibility with technical government buyers |

## Traceability

Which phases cover which requirements. Updated during roadmap creation.

| Requirement | Phase | Status | Evidence (under backend/tests/ unless noted) |
|-------------|-------|--------|----------|
| SCHM-01 | Phase 1 | Complete | test_models_roundtrip.py |
| SCHM-02 | Phase 1 | Complete | test_append_only.py |
| SCHM-03 | Phase 1 | Complete | test_status_lifecycle.py |
| SCHM-04 | Phase 1 | Complete | test_report_geometry.py, test_report_contract.py |
| INGT-01 | Phase 2 | Complete | test_reports_ingestion.py; ReportSubmitPage.tsx |
| INGT-02 | Phase 2 | Complete | test_ingestion_identity.py |
| INGT-03 | Phase 2 | Complete | test_rate_limit.py |
| INGT-04 | Phase 2 | Complete | test_upload.py (image stored and retrievable) |
| PERC-01 | Phase 3 | Complete | test_perception_pipeline.py (one row per defect) |
| PERC-02 | Phase 3 | Complete | test_perception_severity.py |
| PERC-03 | Phase 3 | Complete | test_reports_ingestion.py (enqueued, not run inline); worker.py |
| SPAT-01 | Phase 4 | Complete | test_spatial_pure.py, test_segmentation.py |
| SPAT-02 | Phase 4 | Complete | test_segmentation.py |
| SPAT-03 | Phase 4 | Complete | test_segmentation.py (rerun reuses IDs), test_spatial_pure.py |
| EVID-01 | Phase 5 | Complete | test_evidence.py, test_observations.py |
| EVID-02 | Phase 5 | Complete | test_evidence.py (lone perfect-confidence report capped) |
| EVID-03 | Phase 5 | Complete | test_evidence.py (config weights, logged contributions) |
| EVID-04 | Phase 5 | Complete | test_observations.py (one corroboration per identity) |
| HLTH-01 | Phase 5 | Complete | test_observations.py (history accumulates, history API) |
| HLTH-02 | Phase 6 | Complete | test_health_math.py (score, bands) |
| HLTH-03 | Phase 6 | Complete | test_health_math.py (rate matches spec formula) |
| HLTH-04 | Phase 6 | Complete | test_health_math.py, test_assessment.py (gate) |
| FCST-01 | Phase 6 | Complete | test_health_math.py (linear/damped Holt, 30/60/90) |
| FCST-02 | Phase 6 | Complete | test_assessment.py (forecast withheld until gate passes) |
| FCST-03 | Phase 6 | Complete | test_assessment.py (graded against actuals), test_forecast_backtest.py |
| PRIO-01 | Phase 7 | Complete | test_priority_math.py, test_authority.py |
| PRIO-02 | Phase 7 | Complete | test_priority_math.py, test_authority.py (explanations) |
| PRIO-03 | Phase 7 | Complete | UI only: ProvisionalNote in components/intel.tsx (no automated test) |
| PMAP-01 | Phase 7 | Complete | UI only: PublicMapPage.tsx (no automated test) |
| PMAP-02 | Phase 7 | Complete | test_authority.py (public map open, read-only, no identities) |
| AUTH-01 | Phase 7 | Complete | test_authority.py (login/logout, forged cookie rejected) |
| AUTH-02 | Phase 7 | Complete | test_authority.py (anonymous rejected) |
| AUTH-03 | Phase 7 | Complete | test_authority.py (overview counts) |
| AUTH-04 | Phase 7 | Complete | test_authority.py (ranked queue); AuthorityPage.tsx |
| AUTH-05 | Phase 7 | Complete | test_authority.py (segment detail) |
| AUTH-06 | Phase 7 | Complete | test_authority.py (queue explanations) |
| RPWF-01 | Phase 7 | Complete | test_authority.py (repair transitions) |
| RPWF-02 | Phase 7 | Complete | test_authority.py (notifies; citizen sees only own) |

**Coverage:**

- v1 requirements: 38 total
- Mapped to phases: 38 (confirmed by roadmapper)
- Unmapped: 0

---
*Requirements defined: 2026-09-22*
*Last updated: 2026-11-13: all 38 v1 requirements walked against the code and tests. "Complete" means implemented and covered by the automated suite (231 passing); scores and weights remain provisional and unvalidated against real-world data.*
