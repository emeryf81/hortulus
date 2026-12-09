"""Disease alerts: one per risk level ("high in A, B and C"), not one per zone (2.3.0)."""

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
        z.id: SimpleNamespace(disease=SimpleNamespace(level=levels.get(z.id, "low"), reasons=[f"humid {z.id}"]))
        for z in data.zones
    }
    beds = {b.id: SimpleNamespace(active_plantings=[] if b.zone_id in empty else ["p"]) for b in data.beds}
    return data, zones, beds


def test_one_alert_per_level_with_all_zones():
    data, zones, beds = _setup({"z1": "high", "z2": "high", "z3": "high", "z4": "moderate"})
    alerts = _disease_alerts(data, zones, beds, TODAY)
    assert [a.params["level"] for a in alerts] == ["high", "moderate"]
    high, moderate = alerts
    assert high.params["zone"] == "Buiten 4, Houten bakken, Zijtuin"
    assert high.severity == "critical" and high.zone_id is None
    assert high.key == "disease:high:2026-12-09"
    assert high.params["reasons"] == ["humid z3", "humid z2", "humid z1"]  # in zone order
    assert moderate.params["zone"] == "Serre" and moderate.zone_id == "z4" and moderate.severity == "warning"


def test_zones_without_crops_or_low_risk_give_nothing():
    data, zones, beds = _setup({"z1": "high", "z2": "low"}, empty=("z1",))
    assert _disease_alerts(data, zones, beds, TODAY) == []
