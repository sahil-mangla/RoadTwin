# RoadTwin demo script (about 8 minutes)

Start: `make demo` (Docker running). Wait for "RoadTwin demo is up" (about 1 minute).
Authority login: `demo@roadtwin.local` / `roadtwin-demo-2026`.

All road history on screen is **simulated** (64 road locations, nine months, a fictional district).
Only the input is simulated, meaning citizen reports and their detections. Every score, trend,
forecast and ranking is produced by the real code. Say this out loud at the start.

## The one-sentence pitch

YOLO tells you what is visible in one photo. RoadTwin tells you what a road's condition means, how it is
changing, what may happen next, and what to fix first. The road segment, not the report, is the unit.

## 1. Citizen reports damage (1 min) — `#/report`

- Pick a photo of a pothole or crack, drop a pin (or use the photo's GPS), submit.
- Point out: the answer comes back immediately ("processing"). Detection runs in a background worker.
- After about 2 seconds the detections appear (damage type, confidence, severity).
- Mention: rate limits, cookie identity (no account needed), images stored in object storage and only reachable through short-lived links.

## 2. Public map (1 min) — `#/map`

- Roads coloured by health band (Excellent to Severely degraded). Click one: score, trend, outlook.
- Everything is labelled provisional. Say why: the weights are not yet calibrated against ground truth.

## 3. Authority dashboard (3 min) — `#/authority`

1. **Overview**: average health, critical roads, rapidly deteriorating, predicted failures.
2. **Priority queue**: ranked. Open the top road.
3. **Road detail**: health history over nine months, damage composition, the evidence behind it,
   the 30/60/90-day outlook, and the plain-language **priority explanation** (which factors added how many points).
4. Show a road whose forecast is **withheld** ("not enough history yet") and say that is deliberate: the system does not guess.
5. Compare the top of the queue (all "rapidly deteriorating", health 11 to 22) with a stable poor road such as
   DEMO-807 (health 25, stable, rank 17). Both are in bad shape, but the queue puts the roads that are getting
   worse fast first. Open both and show the priority explanation: the trend and forecast factors are what differ.

## 4. Repair loop (1 min)

- On a road, set the repair status: Received, In progress, Resolved.
- Resolved damage stops counting toward the road's health, and the road drops down the queue.
- Switch to the citizen page: the reporter sees "Update on the road damage you reported" (notification).

## 5. Honest limits (1 min)

- The detector's measured accuracy and what is not validated: see `.planning/ROADMAP.md` (fine-tune results, severity review).
- Severity depends on camera distance, so RoadTwin pools severity across duplicate reports of the same damage and takes the clearest view.
- Weights are being calibrated with a human rating study (`README.md`, "Rating severity by hand").

## If something goes wrong

- Page empty: run `make demo` again. It rebuilds the simulated history (about 20 s) and leaves real reports alone.
- Upload stays "pending": the worker is off because no detector weights are configured.
- Port 5432 is used by another project: the launcher moves RoadTwin's database to 5433 automatically.
- Logs: `/tmp/roadtwin-{api,web,worker}.log`.
- The demo has its own database (`roadtwin_demo`), so running `pytest` does not wipe it.
