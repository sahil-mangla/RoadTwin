# RoadTwin

RoadTwin is a predictive road-health and maintenance-intelligence system.
Citizens submit geotagged photos of road damage; a YOLOv8/RDD2022
perception layer detects the damage, and RoadTwin fuses those observations
over time into per-road-segment health profiles — tracking condition,
deterioration rate, and future risk — to produce an explainable, ranked
maintenance queue for road authorities.

## Prerequisites

- Docker (for the PostgreSQL + PostGIS and MinIO services)
- Python 3.12+
- Node 20+

## Quick demo

`make demo` starts the services, seeds a simulated nine-month district (its own `roadtwin_demo` database), and launches the API, web app and detection worker. The walkthrough is in `docs/DEMO.md`.

## Run the full stack locally

1. `docker compose up -d` — brings up both Postgres+PostGIS and MinIO. The
   MinIO console is at http://localhost:9001 (dev credentials: `roadtwin` /
   `roadtwin_dev_secret`, overridable via `MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD`).
2. `pip install -r backend/requirements-dev.txt`
3. Copy `backend/.env.example` to `backend/.env` and set `DEVICE_ID_COOKIE_SECRET`
   — without it, device identities (the cookie citizens are attributed by)
   do not survive a backend restart.
4. `alembic -c backend/alembic.ini upgrade head`
5. In two parallel terminals:
   - `uvicorn backend.main:app --reload --port 8000`
   - `npm --prefix frontend install && npm --prefix frontend run dev`

Then open http://localhost:5173.

## Run the tests

```
pytest backend/tests/ -v
```

## Operational notes (Phase 2: ingestion, identity & rate limiting)

- **Image storage**: MinIO's official Docker image was withdrawn from
  Docker Hub in 2026; `docker-compose.yml` uses the community-maintained
  `coollabsio/minio` image as a drop-in replacement (see the comment on
  that service block). Uploaded images are stored as-is (byte-identical
  unless EXIF orientation requires a rotation) and are only ever reachable
  through a presigned URL that expires after `minio_presigned_url_ttl_seconds`
  (900s / 15 minutes by default) — no permanently public image URL exists.
- **Accepted image formats**: JPEG and PNG. HEIC is not decodable by this
  environment's stock Pillow build and is explicitly rejected with a 422
  naming the unsupported format, rather than silently failing every iPhone
  upload.
- **Rate limiting**: best-effort anti-spam, not a security boundary — it
  can be bypassed by clearing cookies while rotating IP. Two independent
  rolling-window counters (device identity and client IP, default 10/hour
  and 20/hour) plus a spatial cooldown (default 15m / 300s) all live in
  `backend/core/config.py`'s `Settings` and are retunable via environment
  variables with no schema change.
- **`submission_attempt` retention**: rows are pruned by
  `backend.services.ingestion.rate_limit.prune_old_attempts`, which deletes
  rows older than `submission_attempt_retention_days` (7 days by default).
  This is a callable, tested operation — it is **not yet scheduled**; wiring
  it to a periodic job belongs with Phase 3's background-worker
  infrastructure (`arq`/Redis), which this phase deliberately does not
  introduce.

## Project status

All 38 v1 requirements are implemented and covered by the automated suite
(231 tests, run with the compose services up). The requirement-by-requirement
evidence is in `.planning/REQUIREMENTS.md`.

The pipeline, in order: citizen report with photo and GPS (identity cookie,
rate limits, MinIO storage) → background YOLOv8 perception, one `Detection`
per defect with box-derived severity → DBSCAN duplicate merge and stable road
segments → evidence-fused observations with corroboration → health score,
deterioration rate and 30/60/90-day forecast (withheld until enough history)
→ explained priority queue → public map and authority dashboard with a repair
workflow and citizen notifications.

What is **not** validated: the severity bands, evidence weights, health and
priority weights, and behaviour on real citizen phone photos. The UI labels
all scores provisional. The detector's measured accuracy and the open
validation work are in `.planning/ROADMAP.md`.

Walking-skeleton history: Phase 1 proved the seven-entity data contract
end to end; see `.planning/phases/01-schema-core-data-contracts/01-SKELETON.md`.

### Evaluating the detector on other datasets

`backend.scripts.eval_perception` scores the weights plus the pipeline's
post-processing. Besides RDD2022 (`--format rdd`, the default) it reads YOLO
text labels (`--format yolo --yolo-classes D40`), and `--classes D40` scores
only the classes a dataset labels. BharatPotHole (Kaggle
`surbhisaswatimohanty/bharatpothole`, a Roboflow export released as CC BY 4.0
on its Roboflow page and CC-BY-SA-4.0 on Kaggle) is a pothole-only dashcam
set that these weights never saw. Its splits share source videos, so treat
every split as one unseen test set rather than as independent held-out data.

### Rating severity by hand

Severity has no public ground truth, so it is calibrated with human ratings.

1. `python -m backend.scripts.build_rating_set` samples 150 anonymised images (phone, survey, dashcam) into `data/rating`, with the pipeline's own answers in `data/rating/key.json` (keep that from raters).
2. Each rater opens `data/rating/index.html` (or `python -m http.server -d data/rating` for phones), rates with the on-page rubric, and downloads `ratings_<name>.json`.
3. Put the files in `data/rating/ratings/` and run `python -m backend.scripts.analyze_ratings`: inter-rater agreement, pipeline vs consensus per source, and a confusion matrix.

## Perception worker (Phase 3)

Inference runs in a background `arq` worker, never in the upload request.

1. `docker compose up -d redis`
2. `pip install -r backend/requirements-ml.txt` (install a torch build for your machine first).
3. Point `YOLO_WEIGHTS_PATH` in `backend/.env` at RDD2022-trained YOLOv8 weights. The weights in use are `models/oracl4_yolov8s.pt` (untracked; `models/` is gitignored): YOLOv8s, four classes (longitudinal / transverse / alligator crack, pothole), trained on RDD Japan+India with its own logged validation of mAP50 0.55, mAP50-95 0.25. That is not a full RDD2022 benchmark. RoadTwin is scoped to the Indian road network: the evaluation uses only RDD2022's India data (`python -m backend.scripts.fetch_rdd2022`, then `python -m backend.scripts.eval_perception --dataset <path>/India`), and no foreign data is fetched or scored. Every Detection stores `model_version` (`<file>@<sha256[:12]>`), so a weights change is visible in the history. Class names that don't map to a D00/D10/D20/D40 code are logged at worker startup.
4. `arq backend.worker.WorkerSettings` from the repo root.

Without a worker running, submissions still succeed and stay `perception_status=pending`.

## Dashboards (Phase 7)

The frontend (`npm run dev` in `frontend/`, then http://localhost:5173) has four pages:

- `#/report`: citizens submit damage, and see repair updates on their own reports.
- `#/map`: public, read-only road health map (no login).
- `#/authority`: staff dashboard with the overview, health map, ranked priority queue, per-road detail with priority explanation, and repair workflow.
- `#/diagnostic`: the Phase 1 internal diagnostic.

Create a staff account (there is no public sign-up). The password is prompted for, minimum 12 characters:

```
.venv/bin/python -m backend.scripts.create_staff you@city.gov
```

Set `STAFF_SESSION_SECRET` (and `DEVICE_ID_COOKIE_SECRET`) in `backend/.env` so sessions survive restarts. All health and priority scores are provisional, tunable estimates, and the UI labels them as such.
