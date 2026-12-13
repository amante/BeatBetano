"""Cross-sport model registry with separate validation and serving decisions."""
import hashlib
import json
from datetime import datetime, timezone

SPORTS = ("nba", "nfl", "nhl", "soccer", "tennis")
REQUIRED = (
    "sport", "model_name", "version", "feature_cutoff_utc",
    "training_cutoff_utc", "dataset_sha256", "code_revision",
    "calibration_report", "validation_state",
)
VALIDATION_STATES = ("research", "candidate", "independently_validated", "retired")
SERVING_STATES = ("not_served", "serving", "paused")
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
    seasons = report["holdout_seasons"]
    if not isinstance(seasons, list) or len(set(seasons)) < 2:
        raise ValueError("Two distinct holdout seasons required")


def _validate_serving_approval(record):
    approval = record.get("release_approval")
    if not isinstance(approval, dict) or not all(
        isinstance(approval.get(key), str) and approval[key].strip()
        for key in APPROVAL_FIELDS
    ):
        raise ValueError("Manual serving approval and rollback plan required")
    moment(approval["approved_at_utc"])


def validate_record(record):
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        raise ValueError("Missing model metadata: " + ",".join(missing))
    if record["sport"] not in SPORTS:
        raise ValueError("Unknown sport")
    validation_state = record["validation_state"]
    if validation_state not in VALIDATION_STATES:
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
    if validation_state == "independently_validated":
        _validate_independent_evidence(record)

    # Statistical certification and serving approval are independent axes.
    # A baseline may be explicitly served while prospective evidence matures,
    # but its report must keep that uncertified state visible.
    serving_state = record.get("serving_state", "not_served")
    if serving_state not in SERVING_STATES:
        raise ValueError("Invalid serving state")
    if serving_state == "serving":
        if validation_state == "retired":
            raise ValueError("A retired model cannot serve forecasts")
        _validate_serving_approval(record)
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
        validation_state = record["validation_state"]
        serving_state = record.get("serving_state", "not_served")
        certified = validation_state == "independently_validated"
        served = serving_state == "serving"
        if served and certified:
            release_status = "serving_certified"
        elif served:
            release_status = "serving_uncertified"
        elif serving_state == "paused":
            release_status = "paused"
        elif certified:
            release_status = "validated_not_served"
        else:
            release_status = "not_served"
        report.append(
            {
                "sport": record["sport"],
                "name": record["model_name"],
                "version": record["version"],
                "validation_state": validation_state,
                "serving_state": serving_state,
                "release_status": release_status,
                "statistically_certified": certified,
                "serving_approved": served,
                "release_eligible": served,
                "fingerprint": fingerprint(record),
                "release_approval_ref": (
                    record["release_approval"]["decision_ref"] if served else None
                ),
            }
        )
    return {
        "entries": report,
        "automatic_promotion": False,
        "note": (
            "Serving approval does not imply statistical certification. "
            "Validation and serving are separate; independently audit evidence and approval."
        ),
    }


def resolve_forecast_release(records, sport, forecast_model_version):
    """Resolve one exact forecast version to its service and validation state.

    Unregistered versions are returned as legacy_unregistered so migration
    does not silently relabel them as approved or statistically certified.
    """
    if not isinstance(records, list):
        raise ValueError("Model registry must be a list")
    matches = [
        record for record in records
        if record.get("sport") == sport
        and record.get("forecast_model_version") == forecast_model_version
    ]
    if len(matches) > 1:
        raise ValueError("Duplicate forecast model version in release registry")
    if not matches:
        return {
            "forecast_model_version": forecast_model_version,
            "serving_state": "legacy_unregistered",
            "release_status": "legacy_unregistered",
            "serving_approved": False,
            "statistically_certified": False,
            "release_approval_ref": None,
            "registry_fingerprint": None,
        }
    record = matches[0]
    validate_record(record)
    state = record.get("serving_state", "not_served")
    certified = record["validation_state"] == "independently_validated"
    if state == "serving":
        status = "serving_certified" if certified else "serving_uncertified"
    elif state == "paused":
        status = "paused"
    else:
        status = "not_served"
    return {
        "forecast_model_version": forecast_model_version,
        "serving_state": state,
        "release_status": status,
        "serving_approved": state == "serving",
        "statistically_certified": certified,
        "release_approval_ref": (
            record["release_approval"]["decision_ref"] if state == "serving" else None
        ),
        "registry_fingerprint": fingerprint(record),
    }
