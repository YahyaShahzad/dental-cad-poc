"""Display units for legacy geometric results: native labels without evidence, scaled mm with evidence."""
import pytest

from app.services import unit_labels

UNCONFIRMED = {"status": "unconfirmed", "millimetres_per_native_unit": None, "source": None}
DECLARED = {"status": "declared", "millimetres_per_native_unit": 0.5, "source": "lab declaration"}
VERIFIED = {"status": "verified", "millimetres_per_native_unit": 2.0, "source": "calibration object"}
CONTACTS = {"status": "low_confidence", "reason": "Joined along 11.2 mm.", "values": {
    "mesial": {"min_gap_mm": 0.0, "area_within_tolerance_mm2": 0.4, "status": "low_confidence",
               "reason": "the teeth are joined in the scan surface along 11.2 mm, so the gap reads 0.00 mm"},
    "distal": {"status": "unavailable", "reason": "No neighbour tooth segmented (37)."}}}


@pytest.mark.parametrize("units,expected", [
    (UNCONFIRMED, "along 11.2 native scan units, so the gap reads 0 native scan units"),
    (DECLARED, "along 5.6 mm, so the gap reads 0 mm"),
    (VERIFIED, "along 22.4 mm, so the gap reads 0 mm"),
])
def test_reason_lengths_follow_recorded_evidence(units, expected):
    shown = unit_labels.display(CONTACTS, units)
    assert expected in shown["values"]["mesial"]["reason"]
    assert shown["display_units"] == units
    assert shown["values"]["mesial"]["min_gap_mm"] == 0.0  # numeric source values unchanged
    assert CONTACTS["values"]["mesial"]["reason"].endswith("0.00 mm")  # stored artifact not mutated


def test_areas_scale_by_square_and_unrelated_text_is_kept():
    assert unit_labels.relabel("area 0.4 mm² and 3 mm^2", DECLARED) == "area 0.1 mm² and 0.75 mm²"
    assert unit_labels.relabel("area 0.4 mm²", UNCONFIRMED) == "area 0.4 native scan units²"
    assert unit_labels.relabel("coverage 26%, need 70%", VERIFIED) == "coverage 26%, need 70%"
    assert unit_labels.relabel(None, VERIFIED) is None


def test_declared_without_scale_and_unknown_status_stay_native(monkeypatch):
    assert unit_labels.scale({"status": "declared", "millimetres_per_native_unit": None}) is None
    assert unit_labels.scale({"status": "unconfirmed", "millimetres_per_native_unit": 2}) is None
    monkeypatch.setattr(unit_labels.dimensions_service, "current", lambda case, jobs: object())
    monkeypatch.setattr(unit_labels.dimensions_service, "result_for", lambda job: {"values": {"units": {"status": "guess"}}})
    assert unit_labels.evidence(None, []) == UNCONFIRMED
    monkeypatch.setattr(unit_labels.dimensions_service, "result_for", lambda job: {"values": {"units": DECLARED}})
    assert unit_labels.evidence(None, []) == DECLARED
