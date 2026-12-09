"""2.3.0: whitewash on the greenhouse glass follows the weather and is remembered per greenhouse."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.garden_manager.engine import wall
from custom_components.garden_manager.engine.analysis import analyze
from custom_components.garden_manager.engine.maintenance import maintenance_specs, whitewash_state
from custom_components.garden_manager.engine.models import (
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    TaskType,
    WeatherSnapshot,
)
from custom_components.garden_manager.engine.region import season_anchors
from custom_components.garden_manager.engine.weather import DailyOutlook, GreenhouseAdvice

TZ = ZoneInfo("Europe/Brussels")


def _specs(garden, db, today, inside_max=None, highs=None):
    now = datetime(today.year, today.month, today.day, 9, tzinfo=TZ)
    ctx = analyze(garden, db, WeatherSnapshot(), {}, now=now, tz=TZ, lang="nl").task_context(garden, db)
    ctx.greenhouse = {"gh_a": GreenhouseAdvice(forecast_max_c=inside_max)} if inside_max is not None else {}
    ctx.outlook = [DailyOutlook(today + timedelta(days=i), 8.0, h, 0.0, 2.0) for i, h in enumerate(highs or [])]
    return {s.key: s for s in maintenance_specs(ctx) if ":gh_a:" in s.key and "shading" in s.key}


def _done(key, day):
    return Task(
        id=key,
        key=key,
        type=TaskType.SHADE,
        title="x",
        due=day,
        status=TaskStatus.DONE,
        completed_at=datetime(day.year, day.month, day.day, 18, tzinfo=TZ),
        source=TaskSource.GENERATED,
    )


def _calendar(garden, rule_week, anchor):
    anchors = season_anchors(garden.settings.region, 2026)
    return anchors.anchor(anchor) + timedelta(weeks=rule_week)


def test_whitewash_goes_on_early_when_the_greenhouse_gets_warm(garden, db):
    planned = _calendar(garden, 5, "last_frost")
    today = planned - timedelta(days=20)
    calm = _specs(garden, db, today, inside_max=21)
    assert calm["m:gh_shading_on:gh_a:2026"].due == planned
    warm = _specs(garden, db, today, inside_max=26)["m:gh_shading_on:gh_a:2026"]
    assert warm.due == today and warm.priority is TaskPriority.NORMAL
    assert "Het wordt warm in Greenhouse Zone A: tot 26 °C" in warm.description
    hot = _specs(garden, db, today, inside_max=29)["m:gh_shading_on:gh_a:2026"]
    assert hot.due == today and hot.priority is TaskPriority.HIGH


def test_no_whitewash_in_early_spring_whatever_the_sun_does(garden, db):
    anchors = season_anchors(garden.settings.region, 2026)
    today = anchors.last_frost - timedelta(weeks=5)
    spec = _specs(garden, db, today, inside_max=30).get("m:gh_shading_on:gh_a:2026")
    assert spec is None or spec.due > today


def test_washing_off_comes_with_falling_light_and_cooler_days(garden, db):
    garden.tasks = [_done("m:gh_shading_on:gh_a:2026", date(2026, 5, 20))]
    planned = _calendar(garden, -6, "first_frost")
    today = date(2026, 8, 12)  # midsummer + 6 weeks has passed, before the calendar date
    assert today < planned
    warm = _specs(garden, db, today, inside_max=27, highs=[24, 25, 23])
    assert warm["m:gh_shading_off:gh_a:2026"].due == planned
    cool = _specs(garden, db, today, inside_max=21, highs=[18, 17, 19, 16])["m:gh_shading_off:gh_a:2026"]
    assert cool.due == today
    assert "Het licht neemt af" in cool.description


def test_washing_off_waits_while_it_is_still_hot(garden, db):
    garden.tasks = [_done("m:gh_shading_on:gh_a:2026", date(2026, 5, 20))]
    planned = _calendar(garden, -6, "first_frost")
    spec = _specs(garden, db, planned, inside_max=29, highs=[27, 26])["m:gh_shading_off:gh_a:2026"]
    assert spec.due == planned + timedelta(days=1)
    assert "Nog warm" in spec.description


def test_no_washing_off_without_whitewash_and_the_state_is_remembered(garden, db):
    assert whitewash_state(garden, "gh_a").on is None
    garden.tasks = [
        _done("m:gh_shading_on:gh_a:2026", date(2026, 5, 20)),
        _done("m:gh_shading_off:gh_a:2026", date(2026, 9, 1)),
    ]
    state = whitewash_state(garden, "gh_a")
    assert state.on is False and state.since == date(2026, 9, 1)
    assert wall.greenhouses(garden) == [
        {"zone_id": "gh_a", "name": "Greenhouse Zone A", "whitewash": False, "since": "2026-09-01"}
    ]
    # next spring: off, so no "wash off" until it went on again
    garden.tasks = [_done("m:gh_shading_off:gh_a:2025", date(2025, 9, 1))]
    specs = _specs(garden, db, date(2026, 8, 20), inside_max=20, highs=[17])
    assert "m:gh_shading_off:gh_a:2026" not in specs
    garden.tasks.append(_done("m:gh_shading_on:gh_a:2026", date(2026, 5, 2)))
    assert whitewash_state(garden, "gh_a").on is True
    assert "m:gh_shading_on:gh_a:2026" not in _specs(garden, db, date(2026, 5, 10), inside_max=30)
    assert wall.greenhouses(garden)[0]["whitewash"] is True
