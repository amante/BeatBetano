"""Cross-sport model registry and manual production-release gate."""
import hashlib
import json
from datetime import datetime, timezone

SPORTS = ("nba", "nfl", "nhl", "soccer", "tennis")
REQUIRED = (
    "sport", "model_name", "version", "feature_cutoff_utc",
    "training_cutoff_utc", "dataset_sha256", "code_revision",
    "calibration_report", "validation_state",
)
STATES = ("research", "candidate", "independently_validated", "production", "retired")
VALIDATION_STATES = ("independently_validated", "production")
APPROVAL_FIELDS = ("approved_by", "approved_at_utc", "decision_ref", "rollback_version")


def moment(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone required")
    return dt.astimezone(timezone.utc)


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _validate_independent_evidence(record):
    report = record["calibration_report"]
    required = ("report_ref", "holdout_seasons", "independent_review_passed")
    if not isinstance(report, dict) or not all(report.get(key) for key in required):
        raise ValueError("Independent validation evidence required")
    if report["independent_review_passed"] is not True:
        raise ValueError("Independent review must explicitly pass")
    if not isinstance(report["holdout_seasons"], list) or len(set(report["holdout_seasons"])) < 2:
        raise ValueError("Two distinct holdout seasons required")


def _validate_production_approval(record):
    approval = record.get("release_approval")
    if not isinstance(approval, dict) or not all(
        isinstance(approval.get(key), str) and approval[key].strip()
        for key in APPROVAL_FIELDS
    ):
        raise ValueError("Manual production approval and rollback plan required")
    moment(approval["approved_at_utc"])


def validate_record(record):
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        raise ValueError("Missing model metadata: " + ",".join(missing))
    if record["sport"] not in SPORTS:
        raise ValueError("Unknown sport")
    state = record["validation_state"]
    if state not in STATES:
        raise ValueError("Invalid validation state")
    if not all(
        isinstance(record[key], str) and record[key].strip()
        for key in ("model_name", "version", "code_revision")
    ):
        raise ValueError("Model name/version/revision required")
    digest = record["dataset_sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or any(
        char not in "0123456789abcdef" for char in digest
    ):
        raise ValueError("Dataset SHA256 required")
    if moment(record["training_cutoff_utc"]) > moment(record["feature_cutoff_utc"]):
        raise ValueError("Training after features: leakage")
    if state in VALIDATION_STATES:
        _validate_independent_evidence(record)
    if state == "production":
        _validate_production_approval(record)
    return True


def registry_report(records):
    if not isinstance(records, list):
        raise ValueError("Registry must be list")
    seen = set()
    report = []
    for record in records:
        validate_record(record)
        key = (record["sport"], record["model_name"], record["version"])
        if key in seen:
            raise ValueError("Duplicate version")
        seen.add(key)
        state = record["validation_state"]
        report.append(
            {
                "sport": record["sport"],
                "name": record["model_name"],
                "version": record["version"],
                "state": state,
                "fingerprint": fingerprint(record),
                "independently_validated": state in VALIDATION_STATES,
                "release_eligible": state == "production",
                "release_approval_ref": (
                    record["release_approval"]["decision_ref"] if state == "production" else None
                ),
            }
        )
    return {
        "entries": report,
        "automatic_promotion": False,
        "note": (
            "Validation and production release are separate. Registry metadata is an "
            "attestation; independently audit the source data, evaluation and approval."
        ),
    }
