"""2.3.0: tasks that kept coming back, stale tasks that never left, one disease round per day."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.garden_manager.engine.analysis import analyze
from custom_components.garden_manager.engine.models import (
    Planting,
    PlantingStatus,
    Recurrence,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    TaskType,
    WeatherSnapshot,
)
from custom_components.garden_manager.engine.tasks import (
    STALE_TASK_DAYS,
    TaskSpec,
    complete_task,
    generate_specs,
    live_specs,
    merge_tasks,
)
from custom_components.garden_manager.engine.weather import DiseaseAssessment

TZ = ZoneInfo("Europe/Brussels")
SERIES = "b:bed_1:pest_check:2026"


def _at(day: date, hour: int = 10) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=TZ)


def _routine(until: date) -> TaskSpec:
    return TaskSpec(
        key=SERIES,
        type=TaskType.PEST_CHECK,
        due=date(2026, 9, 1),
        title_key="task.pest_check",
        title_params={"plant": "Knoflook", "bed": "Bed 1"},
        window_start=date(2026, 9, 1),
        window_end=until,
        priority=TaskPriority.LOW,
        bed_id="bed_1",
        recurrence=Recurrence(3, until),
    )


def _done(key: str, due: date, completed: date, tid: str) -> Task:
    return Task(
        id=tid,
        key=key,
        type=TaskType.PEST_CHECK,
        title="Knoflook controleren op plagen",
        due=due,
        status=TaskStatus.DONE,
        completed_at=_at(completed),
        source=TaskSource.GENERATED,
        recurrence=Recurrence(3, date(2026, 11, 8)),
    )


def test_a_routine_ticked_off_again_counts_from_the_latest_completion():
    """The website case: two finished occurrences share a due date.

    The first was ticked off three days early, so its follow-up got the same
    due date.  The merge used to count from the *oldest* of the two and
    created a new open task on that old date after every tick: the task "did
    not go away".
    """
    today = date(2026, 11, 1)
    existing = [
        _done(f"{SERIES}@2026-10-27", date(2026, 10, 27), date(2026, 10, 24), "a"),
        _done(f"{SERIES}@2026-10-27", date(2026, 10, 27), today, "b"),
    ]
    merge = merge_tasks(existing, [_routine(date(2026, 11, 8))], today=today, now=_at(today))
    (created,) = merge.created
    assert created.due == today + timedelta(days=3)


def test_a_routine_past_its_end_does_not_return_after_ticking():
    today = date(2026, 11, 7)
    existing = [_done(f"{SERIES}@2026-11-06", date(2026, 11, 6), today, "a")]
    merge = merge_tasks(existing, [_routine(date(2026, 11, 8))], today=today, now=_at(today))
    assert not merge.created


def test_ticking_off_early_moves_the_next_occurrence_past_the_old_due_date(garden):
    task = Task(
        id="t1",
        key=SERIES,
        type=TaskType.PEST_CHECK,
        title="x",
        due=date(2026, 10, 27),
        recurrence=Recurrence(3, date(2026, 11, 30)),
    )
    garden.tasks = [task]
    today = date(2026, 10, 24)
    result = complete_task(garden, "t1", now=_at(today), today=today)
    assert result.next_task is not None
    assert result.next_task.due == date(2026, 10, 30)  # not 27 October a second time


def test_an_overdue_routine_whose_season_ended_expires_and_stays_away():
    today = date(2026, 12, 9)
    spec = _routine(date(2026, 11, 8))
    open_task = Task(
        id="o",
        key=SERIES,
        type=TaskType.PEST_CHECK,
        title="Knoflook controleren op plagen",
        due=date(2026, 10, 27),
        window_end=date(2026, 11, 8),
        recurrence=Recurrence(3, date(2026, 11, 8)),
        source=TaskSource.GENERATED,
    )
    existing = [_done(f"{SERIES}@2026-10-27", date(2026, 10, 27), date(2026, 10, 24), "a"), open_task]
    merge = merge_tasks(existing, [spec], today=today, now=_at(today))
    assert not merge.created
    (expired,) = merge.auto_closed
    assert expired.status is TaskStatus.SKIPPED and expired.notes[-1].text == "auto: expired"
    again = merge_tasks(merge.tasks, [spec], today=today, now=_at(today))
    assert not again.changed
    assert not [t for t in again.tasks if t.is_open]


def test_last_winters_sowing_never_done_expires(garden, db, make_planting):
    """Home Assistant case: radish sowings of last winter stayed "overdue" all year."""
    garden.plantings = [make_planting("radish", "gh_bed", 2026)]
    jan = _at(date(2026, 1, 10))
    ctx = analyze(garden, db, WeatherSnapshot(), {}, now=jan, tz=TZ).task_context(garden, db)
    garden.tasks = merge_tasks(garden.tasks, generate_specs(ctx), today=jan.date(), now=jan).tasks
    sow = next(t for t in garden.tasks if t.key and t.key.endswith(":sow_direct"))
    assert sow.window_end is not None

    # December: the spring window ended long ago (a crop not sown yet is replanned into a later window,
    # which is why the check runs in the HA situation itself: 9 December)
    later = _at(date(2026, 12, 9))
    assert sow.window_end < later.date() - timedelta(days=STALE_TASK_DAYS)
    ctx = analyze(garden, db, WeatherSnapshot(), {}, now=later, tz=TZ).task_context(garden, db)
    merge = merge_tasks(garden.tasks, generate_specs(ctx), today=later.date(), now=later)
    expired = next(t for t in merge.tasks if t.id == sow.id)
    assert expired.status is TaskStatus.SKIPPED
    assert not [t for t in merge.tasks if t.is_open and t.key == sow.key]


def test_a_task_moved_by_hand_does_not_expire():
    today = date(2026, 12, 9)
    task = Task(
        id="m",
        key="p:x:sow_direct",
        type=TaskType.SOW_DIRECT,
        title="x",
        due=today + timedelta(days=2),
        window_end=date(2026, 3, 1),
        user_modified=True,
        source=TaskSource.GENERATED,
    )
    spec = TaskSpec(
        key="p:x:sow_direct",
        type=TaskType.SOW_DIRECT,
        due=date(2026, 2, 1),
        title_key="task.sow_direct",
        title_params={"plant": "x", "bed": "y"},
        window_end=date(2026, 3, 1),
    )
    merge = merge_tasks([task], [spec], today=today, now=_at(today))
    assert merge.tasks[0].is_open and not merge.auto_closed


# --------------------------------------------------------------------------- #
# Disease: one grouped task per day
# --------------------------------------------------------------------------- #
def _disease_ctx(garden, db, today, levels, lang="nl"):
    now = _at(today, 8)
    ctx = analyze(garden, db, WeatherSnapshot(), {}, now=now, tz=TZ, lang=lang).task_context(garden, db)
    ctx.disease = {
        zone: DiseaseAssessment(level=lvl, wet_hours=14, reasons=["wet_hours"]) for zone, lvl in levels.items()
    }
    return ctx, now


def _diseased_garden(garden):
    garden.plantings = [
        Planting("tom", "tomato", "bed_1", 2026, status=PlantingStatus.TRANSPLANTED, transplanted_on=date(2026, 5, 20)),
        Planting(
            "cuc", "cucumber", "gh_bed", 2026, status=PlantingStatus.TRANSPLANTED, transplanted_on=date(2026, 5, 1)
        ),
        Planting(
            "pot", "potato", "gh_bed", 2026, status=PlantingStatus.TRANSPLANTED, transplanted_on=date(2026, 4, 20)
        ),
    ]


def test_disease_risk_gives_one_grouped_task_with_the_highest_priority(garden, db):
    _diseased_garden(garden)
    today = date(2026, 7, 15)
    ctx, _now = _disease_ctx(garden, db, today, {"outdoor": "moderate", "gh_a": "high"})
    specs = [s for s in live_specs(ctx) if s.key.startswith("w:disease")]
    assert len(specs) == 1
    (spec,) = specs
    assert spec.key == f"w:disease:{today.isoformat()}"
    assert spec.priority is TaskPriority.HIGH  # the greenhouse is "high", the garden "moderate"
    assert spec.zone_id is None  # two zones
    from custom_components.garden_manager.engine.i18n import t

    title = t(spec.title_key, "nl", **spec.title_params)
    assert title == "Controleer op ziektes: meeldauw, phytophthora"
    lines = spec.description.splitlines()
    assert lines[0].startswith("Garden: Tomaat (phytophthora) - risico matig")
    assert lines[1].startswith("Greenhouse Zone A: Aardappel, Komkommer (meeldauw, phytophthora) - risico hoog")
    assert "bladnat" in lines[0]


def test_disease_texts_exist_in_every_language(garden, db):
    _diseased_garden(garden)
    for lang, word in (("en", "Check for diseases"), ("fr", "Contrôler les maladies"), ("de", "Krankheiten")):
        ctx, _ = _disease_ctx(garden, db, date(2026, 7, 15), {"gh_a": "moderate"}, lang)
        (spec,) = [s for s in live_specs(ctx) if s.key.startswith("w:disease")]
        from custom_components.garden_manager.engine.i18n import t

        assert word in t(spec.title_key, lang, **spec.title_params)
        assert "{" not in spec.description
        assert spec.zone_id == "gh_a" and spec.priority is TaskPriority.NORMAL


def test_a_disease_round_ticked_off_today_does_not_come_back_today(garden, db):
    _diseased_garden(garden)
    today = date(2026, 7, 15)
    ctx, now = _disease_ctx(garden, db, today, {"gh_a": "moderate"})
    garden.tasks = merge_tasks(garden.tasks, generate_specs(ctx), today=today, now=now).tasks
    (task,) = [t for t in garden.tasks if t.key and t.key.startswith("w:disease") and t.is_open]
    complete_task(garden, task.id, now=now, today=today)
    # later that day a second zone gets a raised risk: still no new round today
    ctx, now = _disease_ctx(garden, db, today, {"gh_a": "high", "outdoor": "high"})
    merge = merge_tasks(garden.tasks, generate_specs(ctx), today=today, now=now + timedelta(hours=4))
    assert not [t for t in merge.tasks if t.key and t.key.startswith("w:disease") and t.is_open]
    # tomorrow is a new day
    tomorrow = today + timedelta(days=1)
    ctx, now = _disease_ctx(garden, db, tomorrow, {"gh_a": "high"})
    merge = merge_tasks(merge.tasks, generate_specs(ctx), today=tomorrow, now=now)
    assert [t.key for t in merge.created if t.key.startswith("w:disease")] == [f"w:disease:{tomorrow.isoformat()}"]
