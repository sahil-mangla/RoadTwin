"""Seeds a SIMULATED city district so every screen has something real to show.

    python -m backend.scripts.seed_demo

A fresh install has no history, and RoadTwin withholds trends and forecasts
until a road has 4+ health measurements over 14+ days. This replays nine
months, week by week, for 64 road locations on a fictional street grid.

Only the *input* is simulated: citizen reports with their detections. Every
stage after that is the real code, run at each week's own clock: duplicate
merge and road segments (`run_segmentation`), evidence fusion
(`record_observations`), health, deterioration, forecasts and forecast
grading (`assess_segments`), the priority queue (`prioritize_segments`) and
the repair workflow. So the worker's 15-minute job re-derives exactly the
same structure, and the demo does not shift under you.

Road behaviours: stable good, stable poor, slow decline, rapid decline,
repaired (full repair workflow), repair in progress, and new roads with too
little history (forecast withheld).

Reports are tagged `source = demo_seed`; reruns remove only that data and
leave real reports alone. A demo staff login is created (printed at the end).
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import math
import random
from collections import Counter
from dataclasses import dataclass, field

import sqlalchemy as sa

from backend.db.repository import DetectionRepository, ReportRepository
from backend.db.session import async_session_factory
from backend.models.authority import CitizenNotification, RepairEvent, STAFF_ROLE, StaffUser
from backend.models.corroboration import ReportCorroboration
from backend.models.detection import Detection
from backend.models.forecast_evaluation import ForecastEvaluation
from backend.models.maintenance_recommendation import MaintenanceRecommendation
from backend.models.prediction import Prediction
from backend.models.report import Report
from backend.models.road_health import RoadHealth
from backend.models.road_observation import RoadObservation
from backend.models.road_segment import RoadSegment
from backend.services.authority.auth import hash_password
from backend.services.authority.repair import transition_repair_status
from backend.services.intelligence.assessment import assess_segments
from backend.services.intelligence.observations import record_observations
from backend.services.maintenance.prioritize import prioritize_segments
from backend.services.perception.severity import DAMAGE_TYPE_MULTIPLIER, SEVERITY_BANDS, derive_severity
from backend.services.spatial.segmentation import run_segmentation

SOURCE = "demo_seed"
SEGMENT_PREFIX = "DEMO-"
DEMO_EMAIL = "demo@roadtwin.local"
DEMO_PASSWORD = "roadtwin-demo-2026"
HISTORY_DAYS = 270
STEP_DAYS = 7
MODEL_VERSION = "demo-seed"

# A fictional district; the coordinates only place it on the map (Bengaluru-like).
ORIGIN = (12.9650, 77.5900)
M_PER_DEG_LAT = 111_320.0
CELL_M = 400.0            # one road location per cell; damage sits near the cell's start
CELLS_PER_ROAD = 8
# Damage in a cell chains within 50 m (so it becomes one segment) but stays
# > 15 m apart (so distinct damages are not merged as duplicates); cells are
# > 50 m apart (so neighbouring locations stay separate segments).
STEP_RANGE_M = (20.0, 25.0)
MAX_DAMAGES = 9
# name, road type, east-west?, offset in metres across the road, traffic 0..1
ROADS = [
    ("Station Road", "arterial", True, 0, 0.90),
    ("Market Street", "collector", True, 800, 0.65),
    ("Canal Road", "local", True, 1600, 0.35),
    ("Industrial Link Road", "arterial", True, 2400, 0.80),
    ("Lakeside Avenue", "arterial", False, 0, 0.85),
    ("Temple Road", "local", False, 800, 0.30),
    ("Hospital Road", "collector", False, 1600, 0.60),
    ("University Marg", "collector", False, 2400, 0.55),
]
ARCHETYPES = (
    ["good"] * 18 + ["stable_poor"] * 6 + ["slow"] * 14 + ["rapid"] * 10
    + ["repaired"] * 6 + ["in_repair"] * 3 + ["new"] * 7
)
DAMAGE_TYPES = ["D40", "D00", "D10", "D20"]
TYPE_WEIGHTS = [0.4, 0.25, 0.15, 0.2]
SEVERITIES = ["low", "moderate", "high", "critical"]
IMG_W, IMG_H = 1000, 750


@dataclass
class Event:
    """One damage: a first report plus later reports of the same spot."""

    when: dt.datetime
    damage_type: str
    severity: str
    reporters: int
    votes: int
    gaps_days: list[float] = field(default_factory=list)
    east_m: float = 0.0
    north_m: float = 0.0


@dataclass
class Plan:
    archetype: str
    road: int
    cell: int
    events: list[Event]
    repair_steps: list[tuple[dt.datetime, str, str]]  # (when, to_status, note)


def _area_ratio_for(severity: str, damage_type: str, rng: random.Random) -> float:
    """A box-area ratio that derive_severity maps back to `severity`."""
    mult = DAMAGE_TYPE_MULTIPLIER[damage_type]
    edges = [0.0] + [upper for upper, _ in SEVERITY_BANDS] + [0.45]
    i = SEVERITIES.index(severity)
    lo, hi = edges[i] / mult, edges[i + 1] / mult
    for _ in range(20):
        ratio = rng.uniform(lo * 1.02 + 1e-5, hi * 0.98)
        if derive_severity(damage_type, ratio) == severity:
            return ratio
    return (lo + hi) / 2


def _escalate(severity: str, steps: int) -> str:
    return SEVERITIES[min(len(SEVERITIES) - 1, SEVERITIES.index(severity) + steps)]


def make_plan(archetype: str, road: int, cell: int, start: dt.datetime, now: dt.datetime, rng: random.Random) -> Plan:
    def at(day: float) -> dt.datetime:
        return start + dt.timedelta(days=day, hours=rng.uniform(7, 19))

    def event(day, sev, reporters=None, votes=None):
        reporters = reporters if reporters is not None else rng.choice([1, 1, 2, 2, 3])
        votes = votes if votes is not None else rng.choice([0, 0, 1, 2])
        return Event(at(day), rng.choices(DAMAGE_TYPES, TYPE_WEIGHTS)[0], sev, reporters, votes,
                     [rng.uniform(0.5, 6) for _ in range(reporters - 1)])

    events: list[Event] = []
    repair: list[tuple[dt.datetime, str, str]] = []
    if archetype == "good":
        events = [event(rng.uniform(5, 200), "low", 1, 0) for _ in range(rng.choice([1, 1, 2]))]
    elif archetype == "stable_poor":
        events = [event(rng.uniform(0, 25), rng.choice(["moderate", "moderate", "high"]), rng.choice([2, 3]), 2)
                  for _ in range(rng.choice([3, 4]))]
    elif archetype == "slow":
        day, n = rng.uniform(10, 40), 0
        while day < HISTORY_DAYS - 5:
            events.append(event(day, _escalate("low", n // 4)))
            day += rng.uniform(30, 55)
            n += 1
    elif archetype == "rapid":
        day, n = rng.uniform(120, 205), 0
        while day < HISTORY_DAYS - 2:
            events.append(event(day, _escalate("low", n // 3), rng.choice([2, 3, 4]), rng.choice([1, 2, 3])))
            day += rng.uniform(9, 17)
            n += 1
    elif archetype in ("repaired", "in_repair"):
        day = rng.uniform(40, 80) if archetype == "repaired" else rng.uniform(120, 160)
        stop = 150 if archetype == "repaired" else 250
        n = 0
        while day < stop:
            events.append(event(day, _escalate("low", n // 3), rng.choice([2, 3, 4]), rng.choice([1, 2, 3])))
            day += rng.uniform(12, 20)
            n += 1
        if archetype == "repaired":
            repair = [
                (at(stop + 3), "received", "Complaint logged; inspection scheduled."),
                (at(stop + 9), "in_progress", "Crew on site, patching in progress."),
                (at(stop + 16), "resolved", "Patched and resurfaced."),
            ]
            events += [event(rng.uniform(stop + 60, stop + 100), "low", 1, 0)]
        else:
            repair = [
                (at(stop + 4), "received", "Added to this month's repair list."),
                (at(stop + 11), "in_progress", "Crew mobilised."),
            ]
    elif archetype == "new":
        events = [event(HISTORY_DAYS - rng.uniform(1, 9), rng.choice(["moderate", "high"]), rng.choice([1, 2]), 0)]
        if rng.random() < 0.5:
            events.append(event(HISTORY_DAYS - rng.uniform(1, 5), "moderate", 1, 0))
    events = sorted((e for e in events if e.when <= now), key=lambda e: e.when)[-MAX_DAMAGES:]

    # Place the damage in time order along the road, inside this cell.
    east_west, offset = ROADS[road][2], ROADS[road][3]
    along = cell * CELL_M + 100.0 + rng.uniform(0, 12)
    for e in events:
        lateral = offset + rng.uniform(-3, 3)
        e.east_m, e.north_m = (along, lateral) if east_west else (lateral, along)
        along += rng.uniform(*STEP_RANGE_M)
    return Plan(archetype, road, cell, events, [r for r in repair if r[0] <= now])


def to_latlon(east_m: float, north_m: float) -> tuple[float, float]:
    lat = ORIGIN[0] + north_m / M_PER_DEG_LAT
    return lat, ORIGIN[1] + east_m / (M_PER_DEG_LAT * math.cos(math.radians(ORIGIN[0])))


async def reset(session) -> None:
    """Removes demo data. Real reports that landed on demo segments are detached, not deleted."""
    demo_reports = sa.select(Report.id).where(Report.source == SOURCE)
    seg_ids = list((await session.scalars(
        sa.select(RoadSegment.id).where(
            sa.or_(
                RoadSegment.segment_identifier.like(f"{SEGMENT_PREFIX}%"),
                RoadSegment.id.in_(sa.select(Report.segment_id).where(Report.source == SOURCE, Report.segment_id.is_not(None))),
            )
        )
    )).all())
    await session.execute(
        sa.update(Report).where(Report.source != SOURCE, Report.duplicate_of_id.in_(demo_reports)).values(duplicate_of_id=None))
    await session.execute(
        sa.update(Report).where(Report.source != SOURCE, Report.segment_id.in_(seg_ids)).values(segment_id=None))
    for stmt in (
        sa.delete(ForecastEvaluation).where(ForecastEvaluation.road_segment_id.in_(seg_ids)),
        sa.delete(Prediction).where(Prediction.road_segment_id.in_(seg_ids)),
        sa.delete(RoadHealth).where(RoadHealth.road_segment_id.in_(seg_ids)),
        sa.delete(MaintenanceRecommendation).where(MaintenanceRecommendation.road_segment_id.in_(seg_ids)),
        sa.delete(RoadObservation).where(RoadObservation.road_segment_id.in_(seg_ids)),
        sa.delete(ReportCorroboration).where(ReportCorroboration.report_id.in_(demo_reports)),
        sa.delete(CitizenNotification).where(CitizenNotification.report_id.in_(demo_reports)),
        sa.delete(RepairEvent).where(RepairEvent.road_segment_id.in_(seg_ids)),
        sa.delete(Detection).where(Detection.report_id.in_(demo_reports)),
        sa.delete(Report).where(Report.source == SOURCE),
        sa.delete(RoadSegment).where(RoadSegment.id.in_(seg_ids)),
    ):
        await session.execute(stmt)


async def ensure_staff(session) -> StaffUser:
    user = await session.scalar(sa.select(StaffUser).where(StaffUser.email == DEMO_EMAIL))
    if user is None:
        user = StaffUser(email=DEMO_EMAIL, password_hash=hash_password(DEMO_PASSWORD), role=STAFF_ROLE, is_active=True)
        session.add(user)
    else:
        user.password_hash = hash_password(DEMO_PASSWORD)
        user.is_active = True
    await session.flush()
    return user


async def seed(seed_value: int, now: dt.datetime) -> None:
    rng = random.Random(seed_value)
    start = now - dt.timedelta(days=HISTORY_DAYS)
    async with async_session_factory() as session:
        await reset(session)
        staff = await ensure_staff(session)

        archetypes = ARCHETYPES[:]
        rng.shuffle(archetypes)
        plans = [
            make_plan(archetypes[r * CELLS_PER_ROAD + c], r, c, start, now, rng)
            for r in range(len(ROADS)) for c in range(CELLS_PER_ROAD)
        ]

        # Report-level steps: a damage's first report, later reports of the same spot, repairs.
        steps: list[tuple[dt.datetime, int, str, object]] = []
        for p_index, plan in enumerate(plans):
            for e_index, event in enumerate(plan.events):
                steps.append((event.when, p_index, "report", (event, e_index, 0)))
                for n in range(1, event.reporters):
                    when = event.when + dt.timedelta(days=sum(event.gaps_days[:n]), hours=rng.uniform(0, 8))
                    if when <= now:
                        steps.append((when, p_index, "report", (event, e_index, n)))
            for when, to_status, note in plan.repair_steps:
                steps.append((when, p_index, "repair", (to_status, note)))
        steps.sort(key=lambda s: (s[0], s[2]))

        reports_repo, det_repo = ReportRepository(session), DetectionRepository(session)
        first_report: dict[int, Report] = {}   # plan index -> its earliest report
        named: set[int] = set()
        voted: set[tuple[int, int]] = set()

        async def add_report(p_index: int, event: Event, e_index: int, n: int, when: dt.datetime) -> None:
            jitter = 0.0 if n == 0 else 2.0
            lat, lon = to_latlon(event.east_m + rng.uniform(-jitter, jitter), event.north_m + rng.uniform(-jitter, jitter))
            report = await reports_repo.create(
                latitude=lat, longitude=lon, timestamp=when, created_at=when, source=SOURCE,
                perception_status="done", submitter_identity_key=f"demo-{p_index:02d}-{e_index}-{n}",
            )
            first_report.setdefault(p_index, report)
            # Other views of one damage come from other distances: severity varies.
            shift = 0 if n == 0 else rng.choice([-1, 0, 0, 1])
            severity = SEVERITIES[max(0, min(3, SEVERITIES.index(event.severity) + shift))]
            area = _area_ratio_for(severity, event.damage_type, rng) * IMG_W * IMG_H
            aspect = rng.uniform(0.7, 1.8)
            w, h = min(IMG_W * 0.95, math.sqrt(area * aspect)), min(IMG_H * 0.95, math.sqrt(area / aspect))
            x1, y1 = rng.uniform(0, IMG_W - w), rng.uniform(0, IMG_H - h)
            await det_repo.create(
                report_id=report.id, damage_type=event.damage_type,
                confidence=round(min(0.95, max(0.3, rng.gauss(0.68, 0.14))), 3),
                bbox_x1=x1, bbox_y1=y1, bbox_x2=x1 + w, bbox_y2=y1 + h,
                bbox_area_ratio=w * h / (IMG_W * IMG_H),
                severity=severity, model_version=MODEL_VERSION,
            )
            if (p_index, e_index) not in voted:
                voted.add((p_index, e_index))
                for v in range(event.votes):
                    session.add(ReportCorroboration(
                        report_id=report.id, identity_key=f"demo-voter-{p_index}-{e_index}-{v}", ip_address="10.0.0.1"))

        async def name_new_segments() -> None:
            """Give each location its road name and context once segmentation has placed it."""
            for p_index, report in first_report.items():
                if p_index in named:
                    continue
                await session.refresh(report)
                if report.segment_id is None:
                    continue
                segment = await session.get(RoadSegment, report.segment_id)
                plan = plans[p_index]
                name, road_type, _, _, traffic = ROADS[plan.road]
                segment.segment_identifier = f"{SEGMENT_PREFIX}{plan.road + 1}{plan.cell + 1:02d}"
                segment.road_name = f"{name}, block {plan.cell + 1}"
                segment.road_type = road_type
                segment.traffic_exposure = min(1.0, max(0.05, traffic + rng.uniform(-0.12, 0.12)))
                segment.near_vulnerable_location = rng.random() < 0.18
                named.add(p_index)
            await session.flush()

        step_times, t = [], start + dt.timedelta(days=STEP_DAYS)
        while t < now:
            step_times.append(t)
            t += dt.timedelta(days=STEP_DAYS)
        step_times.append(now)

        cursor = 0
        for step_time in step_times:
            # New reports first, then the pipeline (as the worker would run it).
            repairs = []
            while cursor < len(steps) and steps[cursor][0] <= step_time:
                when, p_index, kind, payload = steps[cursor]
                if kind == "report":
                    await add_report(p_index, *payload, when)
                else:
                    repairs.append((when, p_index, payload))
                cursor += 1
            await session.flush()
            await run_segmentation(session)
            await record_observations(session)
            await name_new_segments()
            for when, p_index, (to_status, note) in repairs:
                report = first_report.get(p_index)
                if report is not None and report.segment_id is not None:
                    await transition_repair_status(
                        session, await session.get(RoadSegment, report.segment_id), to_status, staff, note, now=when)
            await session.flush()
            await assess_segments(session, now=step_time)
            await prioritize_segments(session, now=step_time)
            await session.commit()

        # --- summary ----------------------------------------------------------
        segments = (await session.scalars(
            sa.select(RoadSegment).where(RoadSegment.segment_identifier.like(f"{SEGMENT_PREFIX}%")))).all()
        ids = [s.id for s in segments]
        with_forecast = set((await session.scalars(
            sa.select(Prediction.road_segment_id).where(Prediction.road_segment_id.in_(ids)).distinct())).all())
        latest: dict = {}
        for rec in (await session.scalars(sa.select(MaintenanceRecommendation).where(
                MaintenanceRecommendation.road_segment_id.in_(ids)).order_by(MaintenanceRecommendation.generated_at))).all():
            latest[rec.road_segment_id] = rec
        reports_n = await session.scalar(sa.select(sa.func.count()).select_from(Report).where(Report.source == SOURCE))
        print(f"seeded {len(segments)} segments, {reports_n} reports over {HISTORY_DAYS} days")
        print("road behaviours:", dict(Counter(p.archetype for p in plans)))
        print("forecasts:", dict(Counter("forecast" if s.id in with_forecast else "withheld" for s in segments)),
              "| queue urgency:", dict(Counter(r.urgency for r in latest.values())))
        print(f"\nstaff login: {DEMO_EMAIL} / {DEMO_PASSWORD}   (demo account; simulated data)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--reset", action="store_true", help="accepted for compatibility; a reset is always done")
    args = ap.parse_args()
    asyncio.run(seed(args.seed, dt.datetime.now(dt.timezone.utc)))


if __name__ == "__main__":
    main()
