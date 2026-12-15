"""Facts sheet: every value the report may mention, each with an id (F1, F2, ...), unit and status.
Built only from stored results; no mesh and no patient identifiers."""
import hashlib
import json
import re

MODEL_CARD = {
    "name": "DilatedToothSegNet (epoch 35, global step 21104)",
    "baseline": [  # notebook cell 149: raw predictions, 16,000-face meshes, 240 Teeth3DS test scans
        ("Test accuracy (240 test scans)", 0.9422, None),
        ("Test mIoU", 0.7924, None),
        ("Test Dice (pooled)", 0.8639, None),
        ("Test Dice (mean per scan)", 0.9160, None),
        ("Test scans with a wrongly numbered tooth", 30, "of 240"),
    ],
    "limitations": [
        "Trained and tested on Teeth3DS natural dentitions; prepared teeth were not in the training data.",
        "All 30 test scans with a wrongly numbered tooth had missing teeth; check numbering when teeth are missing.",
        "Research prototype; results are not clinically validated.",
    ],
}


class Facts:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, group: str, label: str, value, unit: str | None = None, status: str = "measured",
            reason: str | None = None, key: str | None = None, **metadata) -> str:
        fid = f"F{len(self.items) + 1}"
        self.items.append({"id": fid, "group": group, "label": label, "value": value, "unit": unit,
                           "status": status, "reason": reason, "key": key, **metadata})
        return fid

    def by_key(self, key: str) -> dict | None:
        return next((f for f in self.items if f["key"] == key), None)

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.items, sort_keys=True, default=str).encode()).hexdigest()


def build(case: dict, segmentation: dict | None, modules: dict[str, dict | None]) -> Facts:
    """case: {case_number, target_fdi, material, shade, restoration, scans:[{jaw, metadata}]};
    segmentation: summary.json of the target jaw; modules: result.json per module (or None)."""
    f = Facts()
    f.add("case", "Case number", case["case_number"], key="case.number")
    f.add("case", "Target tooth (FDI)", case["target_fdi"], key="case.target_fdi")
    jaw = case.get("jaw") or (segmentation or {}).get("jaw")
    if jaw in ("upper", "lower"):
        f.add("case", "Target jaw", jaw, key="case.jaw")
    f.add("case", "Material", case["material"], key="case.material")
    f.add("case", "Shade", case["shade"], key="case.shade")
    for s in case.get("scans", []):
        m = s.get("metadata") or {}
        if m:
            f.add("scan", f"{s['jaw'].capitalize()} scan triangles", m.get("faces"), key=f"scan.{s['jaw']}.faces")
            f.add("scan", f"{s['jaw'].capitalize()} scan units check", m.get("units_check"),
                  key=f"scan.{s['jaw']}.units")
    f.add("model", "Segmentation model", MODEL_CARD["name"], key="model.name")
    for label, value, unit in MODEL_CARD["baseline"]:
        f.add("model", label, value, unit, key=f"model.{label}")
    for index, limitation in enumerate(MODEL_CARD["limitations"]):
        f.add("method", "Model limitation", limitation, key=f"limitation.{index}")
    if segmentation:
        teeth = segmentation.get("teeth", [])
        f.add("segmentation", "Teeth segmented in the target jaw", len(teeth), key="seg.teeth_count")
        f.add("segmentation", "Detected FDI teeth", sorted({t["fdi"] for t in teeth}), key="seg.detected_fdi")
        f.add("segmentation", "Orientation confidence", segmentation.get("orientation", {}).get("confidence"),
              key="seg.orientation_conf")
        f.add("segmentation", "Clean-up steps applied", ", ".join(segmentation.get("steps_applied", [])) or "none",
              key="seg.steps")
        t = next((t for t in teeth if t["fdi"] == case["target_fdi"]), None)
        if t:
            f.add("segmentation", f"Tooth {t['fdi']} mean confidence", t["confidence"], None, t["status"],
                  None if t["status"] == "measured" else "below the 0.80 confidence threshold",
                  key="seg.target_conf")
            f.add("segmentation", f"Tooth {t['fdi']} faces", t["face_count"], key="seg.target_faces")
        else:
            f.add("segmentation", f"Tooth {case['target_fdi']} mean confidence", None, None, "unavailable",
                  "the model did not label this tooth", key="seg.target_conf")
    else:
        f.add("segmentation", "Target segmentation", None, status="unavailable",
              reason="No current segmentation result is available.", key="seg.target_conf")
    dimensions = modules.get("dimensions")
    units = ((dimensions or {}).get("values") or {}).get("units") or (
        (dimensions or {}).get("inputs") or {}).get("units") or {"status": "unconfirmed"}
    _modules(f, modules, units)
    _dimensions(f, dimensions, units)
    return f


def _dimensions(f: Facts, result: dict | None, units: dict):
    f.add("dimensions", "Physical unit evidence", units["status"], reason=units.get("source"),
          key="dimensions.unit_evidence")
    if units.get("millimetres_per_native_unit") is not None:
        f.add("dimensions", "Scale", units["millimetres_per_native_unit"], "mm per native unit",
              key="dimensions.unit_scale")
    values = result.get("values") if result else None
    if values is None:
        f.add("dimensions", "Anatomical dimensions", None, status="unavailable",
              reason=(result or {}).get("reason") or "No current dimensions result is available.",
              key="dimensions.unavailable")
        return
    for scope, metrics in values["regions"].items():
        for name, metric in metrics.items():
            label = f"{scope.replace('_', ' ').capitalize()} · {name.replace('_', ' ')}"
            f.add("dimensions", label, metric["value"], metric["unit"], metric["quality_status"],
                  metric["warning_reason"], key=f"dimensions.{scope}.{name}", metric=name, scope=scope,
                  warning_codes=metric.get("warning_codes", []))
    comparison = values.get("component_comparison") or {}
    for name in comparison.get("significant_metrics", []):
        difference = comparison["relative_differences"][name] * 100
        f.add("dimensions", f"Full-region versus largest-component difference in {name.replace('_', ' ')}",
              difference, "%", "low_confidence", "Difference exceeds the component comparison threshold.",
              key=f"dimensions.comparison.{name}")


def _st(r):
    return (r or {}).get("status", "unavailable"), (r or {}).get("reason") or (None if r else "module not run")


_NATIVE_LENGTH = re.compile(r"(?<![\w.])([-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*mm(²|\^2)?\b")


def _geometry_add(facts: Facts, units: dict):
    scale = units.get("millimetres_per_native_unit") if units["status"] in ("declared", "verified") else None
    factor = scale if scale is not None else 1

    def coordinate_unit(squared: bool) -> str:
        return ("mm" if scale is not None else "native_unit") + ("²" if squared else "")

    def render_length(match):
        squared = bool(match[2])
        value = float(match[1]) * factor ** (2 if squared else 1)
        label = coordinate_unit(squared).replace("native_unit", "native scan units")
        return f"{value:.8g} {label}"

    def add(group, label, value, unit=None, status="measured", reason=None, *, key):
        if unit in ("mm", "mm²"):
            squared = unit == "mm²"
            value = value * factor ** (2 if squared else 1) if value is not None else None
            unit = coordinate_unit(squared)
        if reason:
            reason = _NATIVE_LENGTH.sub(render_length, reason)
        facts.add(group, label, value, unit, status, reason, key=key)

    return add


def _modules(f: Facts, mods: dict, units: dict):
    add = _geometry_add(f, units)
    g = mods.get("gumline")
    s, why = _st(g)
    if s == "unavailable":
        add("gumline", "Gum line", None, None, s, why, key="gum.length")
    else:
        v = g["values"]
        add("gumline", "Gum line length", v["length_mm"], "mm", s, why, key="gum.length")
        f.add("gumline", "Gum line closed", "yes" if v["closed"] else "no", None, s, key="gum.closed")
    m = mods.get("margin")
    s, why = _st(m)
    if s == "unavailable":
        add("margin", "Margin", None, None, s, why, key="margin.length")
    else:
        v = m["values"]
        add("margin", "Margin length", v["length_mm"], "mm", s, why, key="margin.length")
        add("margin", "Margin mean deviation", v["mean_deviation_mm"], "mm", s, why, key="margin.mean_dev")
        add("margin", "Margin max deviation", v["max_deviation_mm"], "mm", s, why, key="margin.max_dev")
        if "coverage" in v:
            add("margin", "Margin candidate coverage", round(v["coverage"] * 100), "%", s, why,
                  key="margin.coverage")
        f.add("margin", "Margin edited by the user", "yes" if v.get("edited_by_user") else "no", None, s,
              key="margin.edited")
    c = mods.get("contacts")
    for side in ("mesial", "distal"):
        sv = ((c or {}).get("values") or {}).get(side)
        if not sv:
            s, why = _st(c)
            add("contacts", f"{side.capitalize()} contact", None, None, "unavailable",
                  why or "module not run", key=f"contact.{side}.gap")
        elif sv["status"] == "unavailable":
            add("contacts", f"{side.capitalize()} contact", None, None, "unavailable", sv["reason"],
                  key=f"contact.{side}.gap")
        else:
            f.add("contacts", f"{side.capitalize()} neighbour (FDI)", sv["neighbour_fdi"], None, sv["status"],
                  key=f"contact.{side}.fdi")
            add("contacts", f"{side.capitalize()} minimum gap", sv["min_gap_mm"], "mm", sv["status"], sv["reason"],
                  key=f"contact.{side}.gap")
            add("contacts", f"{side.capitalize()} area within tolerance",
                  sv["area_within_tolerance_mm2"], "mm²", sv["status"], key=f"contact.{side}.area")
            add("contacts", f"{side.capitalize()} tolerance", sv["tolerance_mm"], "mm", sv["status"],
                key=f"contact.{side}.tolerance")
            if sv.get("shared_boundary_mm", 0) > 0:
                add("contacts", f"{side.capitalize()} joined scan surfaces, shared boundary",
                    sv["shared_boundary_mm"], "mm", "low_confidence",
                    "A shared scan boundary limits interpretation of the physical gap.", key=f"contact.{side}.joined")
    i = mods.get("insertion")
    s, why = _st(i)
    if s == "unavailable":
        add("insertion", "Insertion direction", None, None, s, why, key="ins.angle")
    else:
        v = i["values"]
        add("insertion", "Insertion direction angle to occlusal axis", v["angle_to_occlusal_axis_deg"], "°", s,
              why, key="ins.angle")
        f.add("insertion", "Insertion direction angle to tooth long axis", v["angle_to_long_axis_deg"], "°", s,
              key="ins.long")
        add("insertion", "Residual undercut area along that direction", v["residual_undercut_area_mm2"], "mm²",
              s, key="ins.residual")
    u = mods.get("undercut")
    s, why = _st(u)
    if s == "unavailable":
        add("undercut", "Undercut", None, None, s, why, key="uc.area")
    else:
        v = u["values"]
        add("undercut", "Undercut area", v["area_mm2"], "mm²", s, why, key="uc.area")
        add("undercut", "Undercut maximum depth", v["max_depth_mm"], "mm", s, key="uc.depth")
