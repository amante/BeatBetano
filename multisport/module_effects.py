"""Canonical per-game effect records for sport-specific model modules.

This is an evidence/reporting contract only. It does not calculate or authorize
sport probabilities. A module is "applied" only when its consumer explicitly
records that it entered a candidate or baseline calculation.
"""
import math
import re

STATUSES = (
    "missing",
    "captured_not_used",
    "blocked",
    "not_applicable",
    "applied_baseline",
    "applied_experimental",
)
VALIDATION_STATES = ("not_evaluated", "experimental")


def _probability(value):
    return type(value) in (int, float) and math.isfinite(value) and 0.0 <= value <= 1.0


def stable_module_id(value):
    token = re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")
    if not token:
        raise ValueError("Module ID required")
    return token


def build_effect(module_id, status, *, entered_prediction, target_markets=(),
                 probability_before=None, probability_after=None,
                 evidence=None, validation_state="not_evaluated", reason=None):
    """Build one truthful module record; per-module deltas are never inferred."""
    if status not in STATUSES:
        raise ValueError("Unknown module effect status")
    if type(entered_prediction) is not bool:
        raise ValueError("entered_prediction must be boolean")
    applied = status in ("applied_baseline", "applied_experimental")
    if applied != entered_prediction:
        raise ValueError("Applied status must match entered_prediction")
    if validation_state not in VALIDATION_STATES:
        raise ValueError("Unknown module validation state")
    if (probability_before is None) != (probability_after is None):
        raise ValueError("Both probabilities are required to calculate a module delta")
    if probability_before is not None and (
        not _probability(probability_before) or not _probability(probability_after)
    ):
        raise ValueError("Module effect probabilities must be finite and in [0, 1]")
    markets = list(dict.fromkeys(str(x) for x in target_markets if str(x)))
    if any(not x.strip() for x in markets):
        raise ValueError("Target markets cannot be blank")
    if evidence is None:
        evidence_rows = []
    elif isinstance(evidence, list):
        evidence_rows = [dict(x) if isinstance(x, dict) else {"reference": str(x)} for x in evidence]
    elif isinstance(evidence, dict):
        evidence_rows = [dict(evidence)] if evidence else []
    else:
        raise ValueError("Evidence must be an object or list")
    delta = None
    if probability_before is not None:
        delta = round((probability_after - probability_before) * 100.0, 6)
    return {
        "schema": "multisport_module_effect_v1",
        "module_id": stable_module_id(module_id),
        "status": status,
        "entered_prediction": entered_prediction,
        "target_markets": markets,
        "probability_before": probability_before,
        "probability_after": probability_after,
        "delta_percentage_points": delta,
        "evidence": evidence_rows,
        "validation_state": validation_state,
        "reason": str(reason) if reason else None,
    }
