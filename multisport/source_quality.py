"""Shared source-quality contract for point-in-time sports evidence."""
from datetime import datetime, timezone
from urllib.parse import urlparse

SCHEMA = "multisport_source_quality_v1"
COVERAGE = {"complete", "partial", "missing", "unknown"}
IDENTITY = {"reconciled", "partial", "unresolved", "not_applicable", "unknown"}
CONFLICT = {"none", "conflict", "unknown"}


def _utc(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def assess_source_quality(source, *, event_start_utc=None, cutoff_utc=None,
                          coverage_status="unknown", expected_count=None,
                          observed_count=None, identity_status="unknown",
                          identity_scope="fixture", conflict_status="unknown",
                          freshness_max_age_seconds=None):
    """Capture time never substitutes for a provider update timestamp."""
    source = source if isinstance(source, dict) else {}
    captured = source.get("captured_at_utc") or source.get("observed_at_utc")
    provider_updated = source.get("provider_updated_at_utc")
    start, cutoff = _utc(event_start_utc), _utc(cutoff_utc)
    capture_dt, update_dt = _utc(captured), _utc(provider_updated)
    timing = ("unknown" if not capture_dt or not start else
              "post_start" if capture_dt >= start else
              "after_cutoff" if cutoff and capture_dt > cutoff else "pregame")
    max_age = freshness_max_age_seconds
    if not update_dt or not cutoff or not isinstance(max_age, (int, float)) or max_age < 0:
        freshness = "unknown"
    else:
        age = (cutoff - update_dt).total_seconds()
        freshness = "stale" if age < 0 or age > max_age else "fresh"
    coverage = coverage_status if coverage_status in COVERAGE else "unknown"
    identity = identity_status if identity_status in IDENTITY else "unknown"
    conflict = conflict_status if conflict_status in CONFLICT else "unknown"
    url = source.get("url") or source.get("source_url")
    provider = source.get("provider") or source.get("source_provider")
    if not provider and isinstance(url, str) and url.startswith("https://"):
        host = urlparse(url).hostname or ""
        provider = host.removeprefix("www.").split(".")[0] or None
    reason = ("provider_update_timestamp_unavailable" if not update_dt else
              "freshness_policy_unavailable" if not isinstance(max_age, (int, float)) else
              "provider_update_outside_allowed_age" if freshness == "stale" else
              "provider_update_within_allowed_age")
    return {
        "schema": SCHEMA, "provider": provider,
        "source_url": url,
        "captured_at_utc": captured, "provider_updated_at_utc": provider_updated,
        "event_start_utc": event_start_utc, "cutoff_utc": cutoff_utc,
        "timing_status": timing, "freshness_status": freshness, "freshness_reason": reason,
        "coverage_status": coverage, "expected_count": expected_count, "observed_count": observed_count,
        "identity_status": identity, "identity_scope": identity_scope, "conflict_status": conflict,
    }
