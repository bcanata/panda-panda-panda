"""Printer profile tests: Bambu Lab A1 (single nozzle, AMS lite) alongside the P2S and H2D."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bambu_3mf_pack  # noqa: E402
import bambu_cad_preview  # noqa: E402
import bambu_printers  # noqa: E402


@pytest.fixture(autouse=True)
def _no_printer_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(bambu_printers.PRINTER_ENV_VAR, raising=False)


def _box_stl(path: Path, dx: float, dy: float, dz: float) -> Path:
    hx, hy = dx / 2.0, dy / 2.0
    v = [
        (-hx, -hy, 0.0), (hx, -hy, 0.0), (hx, hy, 0.0), (-hx, hy, 0.0),
        (-hx, -hy, dz), (hx, -hy, dz), (hx, hy, dz), (-hx, hy, dz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6), (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]
    lines = ["solid box"]
    for tri in tris:
        lines += ["  facet normal 0 0 1", "    outer loop"]
        lines += [f"      vertex {v[i][0]:.4f} {v[i][1]:.4f} {v[i][2]:.4f}" for i in tri]
        lines += ["    endloop", "  endfacet"]
    lines.append("endsolid box")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _manifest(tmp_path: Path, **extra: Any) -> Path:
    stl = _box_stl(tmp_path / "part.stl", 40.0, 30.0, 4.0)
    objects = [{"name": "part1", "parts": [{"name": "part1", "source": stl.name, "extruder": 1}]}]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"plate_name": "a1 plate", "objects": objects, **extra}), encoding="utf-8")
    return path


def _project(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        return json.loads(zf.read("Metadata/project_settings.config"))


def test_a1_registry_lookup() -> None:
    a1 = bambu_printers.get_printer("a1")
    assert bambu_printers.get_printer("N2S") is a1
    assert bambu_printers.get_printer("Bambu Lab A1") is a1
    assert bambu_printers.printer_from_model("Bambu Lab A1 0.4 nozzle") is a1
    assert bambu_printers.printer_from_model("Bambu Lab A1 mini") is None  # different machine
    assert not a1.is_multi_nozzle and a1.max_filaments == 4
    assert bambu_printers.reach(a1) == {"x_min": 0.0, "x_max": 256.0, "y_min": 0.0, "y_max": 256.0, "z_max": 256.0}
    assert bambu_printers.template_path(a1).is_file()
    # P2S presets map onto the A1 preset with the same layer height.
    assert bambu_printers.translate_preset("0.20mm Standard @BBL P2S", a1) == "0.20mm Standard @BBL A1"
    assert bambu_printers.translate_preset("0.24mm Standard @BBL P2S", a1) == "0.24mm Draft @BBL A1"


def test_a1_template_matches_p2s_key_set() -> None:
    a1 = json.loads(bambu_printers.template_path(bambu_printers.get_printer("a1")).read_text(encoding="utf-8"))
    p2s = json.loads(bambu_printers.template_path(bambu_printers.get_printer("p2s")).read_text(encoding="utf-8"))
    overrides = a1.pop(bambu_printers.PRESET_OVERRIDES_KEY)
    a1.pop("filament_dev_value_count", None)
    assert set(a1) == set(p2s)
    assert a1["printer_model"] == "Bambu Lab A1"
    assert a1["printer_settings_id"] == "Bambu Lab A1 0.4 nozzle"
    assert a1["filament_settings_id"] == ["Bambu PLA Basic @BBL A1"] * 4
    assert a1["flush_multiplier"] == "0.80"  # scalar, like every single-nozzle project
    assert set(overrides) == bambu_printers.get_printer("a1").presets - {"0.20mm Standard @BBL A1"}


@pytest.mark.parametrize("mode,preset", [("hueforge", "0.08mm High Quality @BBL A1"), ("functional", "0.24mm Draft @BBL A1")])
def test_a1_pack_and_audit(tmp_path: Path, mode: str, preset: str) -> None:
    out = tmp_path / "a1.3mf"
    res = bambu_3mf_pack.pack_from_manifest(_manifest(tmp_path), out, printer="a1", mode=mode)
    assert res["printer"] == "a1" and res["preset"] == preset
    assert res["filament_map_mode"] is None

    proj = _project(out)
    assert bambu_printers.PRESET_OVERRIDES_KEY not in proj
    assert proj["printer_model"] == "Bambu Lab A1"
    assert proj["print_settings_id"] == proj["inherits"] == preset
    assert proj["flush_multiplier"] == "0.80"

    audit = bambu_3mf_pack.audit_3mf(out)
    assert audit["verdict"] == "PROCEED", audit["errors"]
    assert audit["printer"] == "a1"
    assert (audit["objects"][0]["x_min"], audit["objects"][0]["x_max"]) == (108.0, 148.0)


def test_a1_selected_by_env_and_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    res = bambu_3mf_pack.pack_from_manifest(_manifest(tmp_path, printer="a1"), tmp_path / "m.3mf")
    assert res["printer"] == "a1"
    monkeypatch.setenv(bambu_printers.PRINTER_ENV_VAR, "a1")
    assert bambu_3mf_pack.pack_from_manifest(_manifest(tmp_path), tmp_path / "e.3mf")["printer"] == "a1"
    assert bambu_cad_preview.bambu_printers.resolve_printer().key == "a1"


def _lite_tray(tray_id: int, color: str = "FFFFFFFF", tray_type: str = "PLA", state: int = 3) -> Dict[str, Any]:
    """A hand-assigned non-RFID spool on an A1's AMS lite, shaped like the printer reports it."""
    return {
        "id": str(tray_id), "state": state, "tray_type": tray_type, "tray_color": color, "cols": [color],
        "tray_info_idx": "GFL99" if tray_type else "", "tray_sub_brands": "", "remain": 100, "tray_weight": "0",
        "tag_uid": "0000000000000000", "tray_uuid": "00000000000000000000000000000000",
    }


def _a1_raw_status() -> Dict[str, Any]:
    """A1 + AMS lite (info type 2) with four hand-assigned non-RFID spools, as observed on a live printer.

    The printer reports state=3 for each tray and sets tray_is_bbl_bits even though no tag was read.
    """
    trays = [_lite_tray(i, color) for i, color in enumerate(("914713FF", "FFFFFFFF", "000000FF", "A4AAACFF"))]
    return {
        "state": "FINISH",
        "print_error": 0,
        "printer": {"name": "", "model": "N2S", "host": "printer.local"},
        "job": {},
        "temperatures": {"bed_temper": 25.0, "nozzle_temper": 25.0},
        "ams": {"ams": {"ams": [{"id": "0", "info": "1002", "tray": trays}], "tray_exist_bits": "f", "tray_is_bbl_bits": "f", "tray_read_done_bits": "f"}},
    }


def test_ams_lite_assigned_non_rfid_spools_are_ready_with_unknown_grams() -> None:
    import bambu_preflight

    norm = bambu_preflight.normalize_printer_status(_a1_raw_status())
    assert norm["printer"]["profile"] == "a1"
    assert norm["ams_units"][0]["type"] == "ams_lite"
    for slot in norm["ams_slots"]:
        assert slot["ams_type"] == "ams_lite" and slot["present"] and slot["type"] == "PLA"
        assert slot["needs_manual_assignment"] is False  # assigned in the Device tab, state=3 notwithstanding
        assert slot["rfid_verified"] is False  # tray_is_bbl_bits is set, but no tag was read
        # remain=100 and tray_weight=0 are placeholders, not a measurement.
        assert slot["remain_unknown"] is True and slot["remain_grams"] is None

    runway = bambu_preflight.evaluate_runway({1: 10.0, 2: 6.0}, norm)
    assert runway["verdict"] == "UNKNOWN_RUNWAY" and not runway["blockers"]
    assert [c["status"] for c in runway["checks"]] == ["UNKNOWN_RUNWAY", "UNKNOWN_RUNWAY"]


def test_ams_lite_rfid_spool_keeps_measured_grams() -> None:
    import bambu_preflight

    # Synthetic: an RFID-read spool reports its tag and weight (not yet observed on an A1; A1 firmware
    # 01.06.10.33+ reports remaining filament when AMS remaining-capacity calibration is on).
    raw = _a1_raw_status()
    raw["ams"]["ams"]["ams"][0]["tray"][0].update(
        {"tag_uid": "A1B2C3D4E5F60708", "tray_uuid": "0123456789ABCDEF0123456789ABCDEF", "tray_weight": "1000", "remain": 80}
    )
    norm = bambu_preflight.normalize_printer_status(raw)
    a1 = norm["ams_slots"][0]
    assert (a1["rfid_verified"], a1["remain_unknown"], a1["remain_grams"]) == (True, False, 800.0)
    runway = bambu_preflight.evaluate_runway({1: 10.0}, norm)
    assert runway["verdict"] == "PROCEED" and runway["checks"][0]["status"] == "OK"


def test_ams_lite_unassigned_spool_still_blocks() -> None:
    import bambu_preflight

    # A2 seated but never assigned a material.
    raw = _a1_raw_status()
    raw["ams"]["ams"]["ams"][0]["tray"][1] = _lite_tray(1, color="00000000", tray_type="")
    norm = bambu_preflight.normalize_printer_status(raw)
    assert norm["ams_slots"][1]["needs_manual_assignment"] is True
    assert norm["ams_slots"][0]["needs_manual_assignment"] is False
    runway = bambu_preflight.evaluate_runway({1: 10.0, 2: 6.0}, norm)
    assert runway["verdict"] == "BLOCKED"
    assert [c["status"] for c in runway["checks"]] == ["UNKNOWN_RUNWAY", "BLOCKED"]


def test_metadata_left_on_an_empty_tray_does_not_pass_runway() -> None:
    import bambu_preflight

    # A2 emptied: its exist bit is cleared but the printer still reports the old spool's material.
    raw = _a1_raw_status()
    raw["ams"]["ams"]["tray_exist_bits"] = "d"
    raw["ams"]["ams"]["ams"][0]["tray"][1]["state"] = 0
    norm = bambu_preflight.normalize_printer_status(raw)
    a2 = norm["ams_slots"][1]
    assert (a2["present"], a2["type"], a2["needs_manual_assignment"]) == (False, "PLA", False)
    runway = bambu_preflight.evaluate_runway({2: 6.0}, norm)
    assert runway["verdict"] == "BLOCKED" and runway["checks"][0]["status"] == "BLOCKED"


def test_assignment_fallback_is_limited_to_ams_lite() -> None:
    import bambu_preflight

    # The same telemetry from a non-lite AMS (AMS 2 Pro, type 3) keeps the strict state check.
    raw = _a1_raw_status()
    raw["ams"]["ams"]["ams"][0]["info"] = "1003"
    norm = bambu_preflight.normalize_printer_status(raw)
    assert norm["ams_slots"][0]["ams_type"] == "ams_2_pro"
    assert all(s["needs_manual_assignment"] for s in norm["ams_slots"])
    assert bambu_preflight.evaluate_runway({1: 10.0}, norm)["verdict"] == "BLOCKED"

    # Runway input without an AMS type (older status files) also keeps the strict check.
    lite = bambu_preflight.normalize_printer_status(_a1_raw_status())
    for slot in lite["ams_slots"]:
        slot.pop("ams_type")
    assert bambu_preflight.evaluate_runway({1: 10.0}, lite)["verdict"] == "BLOCKED"


def test_ams_lite_tray_without_a_state_field_is_ready() -> None:
    import bambu_preflight

    # Another A1 capture reports no `state` for its hand-assigned trays; readiness must not hinge on state=3.
    raw = _a1_raw_status()
    for tray in raw["ams"]["ams"]["ams"][0]["tray"]:
        tray.pop("state")
    norm = bambu_preflight.normalize_printer_status(raw)
    assert not any(s["needs_manual_assignment"] for s in norm["ams_slots"])
    assert bambu_preflight.evaluate_runway({1: 10.0}, norm)["verdict"] == "UNKNOWN_RUNWAY"


def test_rfid_follows_tag_uid_not_the_bbl_bit_on_other_printers() -> None:
    import bambu_preflight

    # P2S-shaped AMS 2 Pro: an RFID spool next to a hand-assigned generic one. The printer sets the bbl bit for
    # both, but only the RFID spool has a tag; the generic spool reports remain=-1 and tray_weight=0.
    rfid = {"id": "0", "state": 11, "tray_type": "PLA", "tray_info_idx": "GFA01", "tray_color": "FFFFFFFF",
            "remain": 41, "tray_weight": "1000", "tag_uid": "8A41A5A600000100"}
    generic = {"id": "1", "state": 11, "tray_type": "PLA", "tray_info_idx": "GFL99", "tray_color": "000000FF",
               "remain": -1, "tray_weight": "0", "tag_uid": "0000000000000000"}
    raw = _a1_raw_status()
    raw["printer"]["model"] = "N7"
    raw["ams"]["ams"]["ams"] = [{"id": "0", "info": "1003", "tray": [rfid, generic]}]
    raw["ams"]["ams"].update({"tray_exist_bits": "3", "tray_is_bbl_bits": "3", "tray_read_done_bits": "3"})
    norm = bambu_preflight.normalize_printer_status(raw)
    a1, a2 = norm["ams_slots"]
    assert (a1["rfid_verified"], a1["remain_grams"], a1["needs_manual_assignment"]) == (True, 410.0, False)
    assert (a2["rfid_verified"], a2["remain_unknown"], a2["needs_manual_assignment"]) == (False, True, False)
