"""Local model narrative, one section per call, with fact markers and a semantic validator.

The model writes explanatory prose. Every value appears only as a marker such as {F12}; the renderer
replaces it with the trusted value, unit, status and scope, then appends the recorded reasons. The
validator rejects prose that carries its own numbers or units, cites facts outside its section, omits
required facts, overstates confidence, treats unavailable values as absent, contradicts a recorded
status, mislabels a side, scope, metric or module, compares values in the wrong direction or across
units, or draws clinical conclusions.
"""
import json
import re
import time

from . import guardrails
from .guardrails import SCOPES, STATUSES, TITLES, InvalidDraft

PROMPT_VERSION = "report-narrative-1"
MAX_PARAGRAPHS = 3
MAX_PARAGRAPH_CHARS = 900
EQUAL_TOLERANCE = 0.05

GUIDE = {
    "case_overview": "Introduce the case and the target tooth in one or two sentences.",
    "segmentation": "Explain what the AI segmentation found in the target jaw and how confident it is for the target tooth.",
    "dimensions": ("Explain the anatomical dimensions of the target tooth. Distinguish the full tooth region from the "
                   "largest connected component, explain what disconnected fragments or missing references mean for "
                   "the values, and state which values are unavailable."),
    "margin": "Explain the gum line and the preparation margin results and how far they can be relied upon.",
    "contacts": "Explain the mesial and distal contact findings separately, including any unavailable side.",
    "insertion_undercut": "Explain the insertion direction and the undercut findings and how they relate.",
    "reliability": ("Explain how reliable the measurements are: the physical unit evidence, differences between the "
                    "two measurement scopes, and the confidence of the main inputs."),
    "technician_review": "Explain which findings a dental technician should check and why, based on their statuses and warnings.",
    "limitations": "Explain the limitations of the model and of this research prototype.",
    "summary": "Summarise the most important findings and the main review points.",
}

SYSTEM_PROMPT = """You write one section of a technical research report about an AI analysis of a dental scan, for a dental technician.
Write clear, original explanatory prose in English. Base every statement only on the supplied facts.
Rules:
- Never write a number, digit, number word or unit, not even a tooth number. Values are not shown to you. Refer to a value only by its marker, e.g. "The mesiodistal width is {F12}." The marker is replaced by the exact value, unit and status.
- Use every required marker at least once. Use no marker that is not listed.
- Respect each fact's status: estimated, low_confidence and unavailable values must be described as uncertain or unavailable, never as reliable, accurate, precise or confirmed. An unavailable value is unknown, not zero or absent.
- Keep mesial and distal, full tooth region and largest connected component, and gum line and margin separate.
- Only compare two values using a statement from verified_comparisons, with both markers in the same sentence.
- No clinical conclusions: no diagnosis, treatment, recommendation, prognosis, patient advice, or claims about fit, safety or suitability.
- Plain text only, at most three short paragraphs. Return JSON: {"paragraphs": ["..."]}."""

_MARKER = re.compile(r"\{(F\d+)\}")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_ALLOWED_PHRASES = re.compile(r"\b(?:not|never) (?:been |yet )?clinically validated\b|\bnot a medical device\b|"
                              r"\b(?:lower|upper) (?:jaw|arch|scan)\b|\b(?:less|lower|higher|more|greater|reduced) "
                              r"(?:confidence|reliab\w*|certain\w*)\b", re.I)
_NUMBER_WORDS = re.compile(r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
                           r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|hundred|thousand|"
                           r"half|twice|double|triple|quarter|dozen)\b", re.I)
_UNIT_ALWAYS = re.compile(r"%|°|²|\bpercent\w*|\bdegrees?\b|\bsquare\b|\bmicrons?\b|µm|\bcm\b|\bcentimet\w*", re.I)
_UNIT_MM = re.compile(r"\bmm\b|\bmillimet\w*", re.I)
_UNIT_NATIVE = re.compile(r"\bnative (?:scan )?units?\b|\bscan units?\b", re.I)
_FORMAT = re.compile(r"<|>|https?:|www\.|```|^\s*#|\*\*|\[|\]", re.I | re.M)
_CLINICAL = re.compile(
    r"\b(?:diagnos\w*|treat(?:s|ed|ing|ment|ments)?|therap\w*|prescri\w*|prognos\w*|patients?\b|disease\w*|caries|"
    r"carious|decay\w*|patholog\w*|periodont\w*|inflam\w*|healthy|unhealthy|safe|safely|safety|harm\w*|"
    r"recommend\w*|advis\w*|should be (?:extracted|prepared|restored|replaced|treated)|fit|fits|seating|occlusion|"
    r"bite|ready for|suitable|suitability|acceptable|clinically|medical\w*|guarantee\w*)\b", re.I)
_POSITIVE = re.compile(
    r"\b(?:reliable|reliably|robust|accurate|accurately|precise|precisely|exact|exactly|confident|confidently|"
    r"trustworthy|dependable|definitive|definitively|certain|certainly|conclusive|conclusively|high[- ]quality|"
    r"high confidence|well[- ]defined|validated|confirm|confirms|confirmed|prove|proves|proven|correct|correctly)\b", re.I)
_NEGATION = re.compile(r"\b(?:not|no|cannot|can't|isn't|aren't|wasn't|weren't|without|limited|lacks?|lacking|"
                       r"neither|nor|never|less|unable|fails?|failed)\b|n't\b", re.I)
_FLAG_WORDS = re.compile(r"\b(?:low[- ]confidence|unreliable|uncertain\w*|estimated|unavailable|missing|"
                         r"could not be|cannot be)\b", re.I)
_ABSENCE = re.compile(r"\b(?:none|absent|absence|zero|nil|free of|no (?:undercuts?|contacts?|gaps?|issues?|"
                      r"problems?|margins?|deviations?|concerns?|fragments?))\b", re.I)
_MEASURED_CLAIM = re.compile(r"\b(?:was|were|is|are|has been|have been) (?:successfully |fully )?measured\b", re.I)
_NO_ISSUES = re.compile(r"\bno (?:issues|problems|concerns|findings|review)\b|\bnothing (?:to|requires|needs)\b", re.I)
_GT = re.compile(r"\b(?:larger|greater|wider|longer|higher|bigger|thicker|more than|exceeds?|exceeding|above)\b", re.I)
_LT = re.compile(r"\b(?:smaller|less|lesser|narrower|shorter|lower|thinner|fewer|below)\b", re.I)
_EQ = re.compile(r"\b(?:equal|equals|same|identical|similar|comparable|matches|match)\b", re.I)

# Exclusive tags: when a sentence names one and cites facts carrying another tag of the same group only.
TAG_WORDS = {
    "side": {"mesial": r"\bmesial\b", "distal": r"\bdistal\b"},
    "scope": {"full_region": r"\bfull[- ](?:tooth )?region|\bwhole (?:tooth )?region",
              "largest_component": r"\blargest[- ](?:connected[- ])?component"},
    "metric": {"mesiodistal_width": r"\bmesio-?distal", "buccolingual_width": r"\bbucco-?lingual",
               "visible_crown_height": r"\bcrown height|\bheight\b", "tooth_surface_area": r"\bsurface area",
               "connected_component_count": r"\bcomponent count|\bnumber of (?:connected )?components"},
    "module": {"gumline": r"\bgum ?line|\bgingival", "margin": r"\bmargins?\b", "insertion": r"\binsertion",
               "undercut": r"\bundercuts?\b", "contacts": r"\bcontacts?\b"},
}


def _tags(fact: dict) -> dict[str, set[str]]:
    key = fact.get("key") or ""
    tags: dict[str, set[str]] = {}
    side = re.match(r"contact\.(mesial|distal)\.", key)
    if side:
        tags["side"] = {side[1]}
    if fact.get("scope"):
        tags["scope"] = {fact["scope"]}
    if fact.get("metric"):
        tags["metric"] = {fact["metric"]}
    if key.startswith("dimensions.comparison."):
        tags["metric"] = {key.rsplit(".", 1)[1]}
        tags["scope"] = set(SCOPES)
    module = {"gum": {"gumline"}, "margin": {"margin"}, "ins": {"insertion"}, "uc": {"undercut"},
              "contact": {"contacts"}}.get(key.split(".", 1)[0])
    if module:
        tags["module"] = module | ({"undercut"} if key == "ins.residual" else set())
    return tags


def _numeric(fact: dict) -> bool:
    return isinstance(fact.get("value"), (int, float)) and not isinstance(fact["value"], bool) \
        and fact["status"] != "unavailable"


def fact_clause(fact: dict) -> str:
    """The trusted replacement for a marker: value, unit, status and scope from the same record."""
    value, status = fact["value"], fact["status"]
    if fact["group"] == "method" and isinstance(value, str):
        return f"{value.rstrip('.')} [{fact['id']}]"
    if status == "unavailable" or value is None:
        return f"unavailable [{fact['id']}]"
    unit = guardrails.display_unit(fact.get("unit"))
    text = guardrails._display_value(value) + (unit if unit in ("%", "°") else f" {unit}" if unit else "")
    notes = [] if fact["group"] == "case" and status == "measured" else [STATUSES[status]]
    if fact.get("scope") in SCOPES:
        notes.append(SCOPES[fact["scope"]].lower())
    suffix = f" ({'; '.join(notes)})" if notes else ""
    return f"{text}{suffix} [{fact['id']}]"


def model_fact(fact: dict) -> dict:
    """What the model sees: no numeric values (it cannot copy them), no digits in labels, no free text."""
    from .writer import _model_fact  # same redaction as the plan writer: no free text, provenance or coordinates
    shown = _model_fact(fact)
    label = re.sub(r"\d", "", re.sub(r"\b[Tt]ooth \d+", "Target tooth", shown["label"])).replace("()", "").strip()
    out = {"marker": "{" + fact["id"] + "}", "label": label, "status": shown["status"]}
    if shown.get("scope"):
        out["scope"] = shown["scope"]
    if shown.get("warning_codes"):
        out["warnings"] = shown["warning_codes"]
    if isinstance(shown.get("value"), str):
        out["value"] = shown["value"]
    elif fact["status"] == "unavailable" or fact["value"] is None:
        out["value"] = "unavailable"
    return out


def comparisons(required: list[str], facts: list[dict]) -> list[str]:
    """Verified relations between the two measurement scopes, so the model can compare without numbers."""
    indexed = {f["id"]: f for f in facts}
    by_metric: dict[str, dict[str, dict]] = {}
    for fid in required:
        f = indexed[fid]
        if f.get("scope") in SCOPES and f.get("metric") and _numeric(f):
            by_metric.setdefault(f["metric"], {})[f["scope"]] = f
    out = []
    for metric, pair in by_metric.items():
        if len(pair) == 2:
            a, b = pair["full_region"], pair["largest_component"]
            x, y = float(a["value"]), float(b["value"])
            rel = ("is equal to" if abs(x - y) <= EQUAL_TOLERANCE * max(abs(x), abs(y), 1e-12)
                   else "is larger than" if x > y else "is smaller than")
            out.append(f"{{{a['id']}}} {rel} {{{b['id']}}}")
    return out


def user_prompt(section: str, facts: list[dict], feedback: str | None = None) -> str:
    required = [fid for group in guardrails.section_facts(facts)[section] for fid in group]
    indexed = {f["id"]: f for f in facts}
    evidence = next((f["value"] for f in facts if f.get("key") == "dimensions.unit_evidence"), "unconfirmed")
    payload = {"section": TITLES[section], "purpose": GUIDE[section],
               "required_markers": ["{" + fid + "}" for fid in required],
               "physical_unit_evidence": evidence,
               "facts": [model_fact(indexed[fid]) for fid in required]}
    if relations := comparisons(required, facts):
        payload["verified_comparisons"] = relations
    if feedback:
        payload["previous_attempt_rejected_because"] = feedback
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def schema() -> dict:
    return {"type": "object", "additionalProperties": False, "required": ["paragraphs"], "properties": {
        "paragraphs": {"type": "array", "minItems": 1, "maxItems": MAX_PARAGRAPHS,
                       "items": {"type": "string", "minLength": 1, "maxLength": MAX_PARAGRAPH_CHARS}}}}


def _negated(sentence: str, start: int) -> bool:
    before = sentence[:start].split()[-3:]
    return bool(_NEGATION.search(" ".join(before))) or bool(re.search(r"\bun$", sentence[:start]))


def _check_sentence(sentence: str, cited: list[dict], evidence: str) -> list[str]:
    errors = []
    prose = _ALLOWED_PHRASES.sub(" ", _MARKER.sub(" ", sentence))
    if re.search(r"\d", prose):
        errors.append("Numbers may only appear through {F..} markers.")
    if _NUMBER_WORDS.search(prose):
        errors.append(f"Do not write number words such as '{_NUMBER_WORDS.search(prose)[0]}'.")
    if _UNIT_ALWAYS.search(prose) or (_UNIT_MM.search(prose) and evidence not in ("declared", "verified")) \
            or (_UNIT_NATIVE.search(prose) and evidence != "unconfirmed"):
        errors.append("Units may only appear through {F..} markers.")
    if _FORMAT.search(prose):
        errors.append("Plain text only: no markup, brackets or links.")
    if m := _CLINICAL.search(prose):
        errors.append(f"No clinical conclusions or advice ('{m[0]}').")
    if _NO_ISSUES.search(prose):
        errors.append("Do not claim that there are no issues to review.")
    flagged = [f for f in cited if f["status"] != "measured"]
    for m in _POSITIVE.finditer(prose):
        if not _negated(prose, m.start()):
            errors.append(f"Unsupported confidence claim '{m[0]}'"
                          + (" about a flagged fact." if flagged else "."))
            break
    unavailable = [f for f in cited if f["status"] == "unavailable" or f["value"] is None]
    if unavailable and (m := _ABSENCE.search(prose)):
        errors.append(f"An unavailable value is unknown, not absent ('{m[0]}').")
    if unavailable and (m := _MEASURED_CLAIM.search(prose)) and not _negated(prose, m.start()):
        errors.append("An unavailable value cannot be described as measured.")
    if cited and not flagged and (m := _FLAG_WORDS.search(prose)) and not _negated(prose, m.start()):
        errors.append(f"'{m[0]}' contradicts the measured status of the cited facts.")
    lowered = prose.lower()
    for group, words in TAG_WORDS.items():
        named = {tag for tag, pattern in words.items() if re.search(pattern, lowered)}
        carried = set().union(*(_tags(f).get(group, set()) for f in cited)) if cited else set()
        if named and carried and not named & carried:
            errors.append(f"The sentence names {', '.join(sorted(named))} but cites facts about "
                          f"{', '.join(sorted(carried))}.")
    errors += _check_comparison(prose, cited)
    return errors


def _check_comparison(prose: str, cited: list[dict]) -> list[str]:
    gt, lt, eq = _GT.search(prose), _LT.search(prose), _EQ.search(prose)
    if not (gt or lt or eq) or any((f.get("key") or "").startswith("dimensions.comparison.") for f in cited):
        return []
    numeric = [f for f in cited if _numeric(f)]
    if len(numeric) < 2:
        return [f"The comparison '{(gt or lt or eq)[0]}' needs two available values cited in the same sentence."]
    if sum(bool(x) for x in (gt, lt, eq)) > 1:
        return ["Make one comparison per sentence."]
    a, b = numeric[0], numeric[1]
    if a.get("unit") != b.get("unit"):
        return [f"{a['id']} and {b['id']} have different units and cannot be compared."]
    x, y = float(a["value"]), float(b["value"])
    if gt and not x > y or lt and not x < y or eq and abs(x - y) > EQUAL_TOLERANCE * max(abs(x), abs(y), 1e-12):
        return [f"The comparison of {a['id']} with {b['id']} is in the wrong direction or not supported by the values."]
    return []


def render_section(paragraphs, section: str, facts: list[dict]) -> list[str]:
    """Validate the model's prose for one section and insert trusted values. Raises InvalidDraft."""
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= MAX_PARAGRAPHS \
            or not all(isinstance(p, str) and p.strip() and len(p) <= MAX_PARAGRAPH_CHARS for p in paragraphs):
        raise InvalidDraft(f"Return one to {MAX_PARAGRAPHS} non-empty paragraphs of at most "
                           f"{MAX_PARAGRAPH_CHARS} characters.")
    indexed = {f["id"]: f for f in facts}
    required = {fid for group in guardrails.section_facts(facts)[section] for fid in group}
    evidence = next((f["value"] for f in facts if f.get("key") == "dimensions.unit_evidence"), "unconfirmed")
    errors, used = [], set()
    for paragraph in paragraphs:
        for sentence in _SENTENCE.split(paragraph.strip()):
            refs = _MARKER.findall(sentence)
            unknown = [r for r in refs if r not in required]
            if unknown:
                errors.append(f"Markers {', '.join('{' + r + '}' for r in unknown)} are not allowed in this section.")
            used.update(refs)
            cited = list({r: indexed[r] for r in refs if r in required}.values())
            errors += [f"\"{sentence[:80]}\": {e}" for e in _check_sentence(sentence, cited, evidence)]
    if missing := required - used:
        errors.append(f"Required markers missing: {', '.join('{' + r + '}' for r in sorted(missing, key=lambda r: int(r[1:])))}.")
    if errors:
        raise InvalidDraft(" ".join(dict.fromkeys(errors).keys())[:1500])
    out = []
    for paragraph in paragraphs:
        refs = list(dict.fromkeys(_MARKER.findall(paragraph)))
        text = _MARKER.sub(lambda m: fact_clause(indexed[m[1]]), paragraph.strip())
        reasons: dict[str, list[str]] = {}
        for ref in refs:
            reason = indexed[ref].get("reason")
            if reason and indexed[ref]["group"] != "method":
                reasons.setdefault(reason.rstrip("."), []).append(ref)
        for reason, ids in reasons.items():
            text += f" Recorded reason for {', '.join(ids)}: {reason}."
        out.append(text)
    return out


class NarrativeWriter:
    """Section-by-section local model writer. complete(system, user, schema, timeout) -> str."""

    def __init__(self, provider: str, complete, model: str | None = None):
        self.provider, self.complete, self.model = provider, complete, model
        self.name = f"llm:{provider}"

    def draft_section(self, facts: list[dict], section: str, feedback: str | None = None,
                      timeout: float | None = None) -> tuple[list[str], dict]:
        started = time.monotonic()
        text = self.complete(SYSTEM_PROMPT, user_prompt(section, facts, feedback), schema(), timeout)
        stats = dict(getattr(self.complete, "last_stats", None) or {}) | {
            "seconds": round(time.monotonic() - started, 2)}
        try:
            reply = json.loads(text)
        except (ValueError, TypeError) as exc:
            raise InvalidDraft("Return JSON with a paragraphs array.") from exc
        if not isinstance(reply, dict) or set(reply) != {"paragraphs"}:
            raise InvalidDraft("Return JSON with only a paragraphs array.")
        return render_section(reply["paragraphs"], section, facts), stats
