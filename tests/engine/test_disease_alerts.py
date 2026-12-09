"""Disease risk: one banner for the whole garden with a line per zone, not one banner per zone (2.3.0)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from custom_components.garden_manager.engine.analysis import _disease_alerts
from custom_components.garden_manager.engine.models import GardenBed, GardenData, Zone

TODAY = date(2026, 12, 9)


def _setup(levels: dict[str, str], *, empty: tuple[str, ...] = ()):
    data = GardenData()
    data.zones = [
        Zone(id=zid, name=name)
        for zid, name in (("z1", "Zijtuin"), ("z2", "Houten bakken"), ("z3", "Buiten 4"), ("z4", "Serre"))
    ]
    data.beds = [GardenBed(id=f"b{z.id}", name=f"Bed {z.name}", zone_id=z.id) for z in data.zones]
    zones = {
        z.id: SimpleNamespace(
            disease=SimpleNamespace(
                level=levels.get(z.id, "low"),
                reasons=["wet_hours"] if z.id != "z4" else ["humid_greenhouse_air"],
                wet_hours=12,
                humidity_now=93,
            )
        )
        for z in data.zones
    }
    beds = {b.id: SimpleNamespace(active_plantings=[] if b.zone_id in empty else ["p"]) for b in data.beds}
    return data, zones, beds


def test_one_banner_with_a_line_per_zone():
    data, zones, beds = _setup({"z1": "high", "z2": "high", "z3": "high", "z4": "moderate"})
    alerts = _disease_alerts(data, zones, beds, TODAY, "nl")
    assert len(alerts) == 1
    (alert,) = alerts
    assert alert.key == "disease:2026-12-09"
    assert alert.message_key == "alert.disease_list"
    assert alert.severity == "critical" and alert.zone_id is None
    assert alert.params["level"] == "high" and alert.params["count"] == 4
    # high first, then moderate; by name within a level
    assert alert.params["lines"] == [
        "Buiten 4 - hoog: 12 uur bladnat verwacht",
        "Houten bakken - hoog: 12 uur bladnat verwacht",
        "Zijtuin - hoog: 12 uur bladnat verwacht",
        "Serre - matig: luchtvochtigheid 93 % in de serre",
    ]


def test_one_zone_keeps_the_short_banner():
    data, zones, beds = _setup({"z4": "moderate"})
    (alert,) = _disease_alerts(data, zones, beds, TODAY, "en")
    assert alert.message_key == "alert.disease"
    assert alert.params["zone"] == "Serre" and alert.zone_id == "z4" and alert.severity == "warning"
    assert len(alert.params["lines"]) == 1


def test_zones_without_crops_or_low_risk_give_nothing():
    data, zones, beds = _setup({"z1": "high", "z2": "low"}, empty=("z1",))
    assert _disease_alerts(data, zones, beds, TODAY) == []
