"""Optional, pregame two-way NHL odds capture. Odds never enter the sport model."""
import hashlib
import json
import math
import re
import statistics
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlencode

import requests

from nhl.pulso_goalie_multisource_257 import TEAM_NAMES

BASE_URL = "https://api.the-odds-api.com/v4/sports/icehockey_nhl/odds"
PROVIDER = "the-odds-api"
MAX_START_OFFSET_SECONDS = 6 * 60 * 60


def _utc(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _name(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _american_probability(price):
    if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price):
        raise ValueError("American odds price must be finite numeric")
    if int(price) != price or price == 0:
        raise ValueError("American odds price must be a nonzero integer")
    price = int(price)
    return (-price / (-price + 100)) if price < 0 else (100 / (price + 100))


def _empty(event_id, status, fixture):
    return {
        "event_id": str(event_id),
        "home": fixture.get("home"),
        "away": fixture.get("away"),
        "start_utc": fixture.get("start_utc"),
        "provider": PROVIDER,
        "status": status,
        "market": "h2h",
        "odds_format": "american",
        "probabilities_modified": False,
    }


def normalize_response(payload, fixtures, captured_at_utc, source_url=BASE_URL):
    """Map a live odds response to NHL fixtures and derive book-level no-vig H2H probabilities."""
    captured = _utc(captured_at_utc)
    if not isinstance(payload, list):
        raise ValueError("Odds API response must be an event list")
    names = {_name(full_name): code for code, full_name in TEAM_NAMES.items()}
    events = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        home = names.get(_name(item.get("home_team")))
        away = names.get(_name(item.get("away_team")))
        if not home or not away or home == away:
            continue
        key = (home, away)
        if key in events:
            raise ValueError("Duplicate Odds API fixture for team pair")
        events[key] = item

    result = {}
    for fixture in fixtures:
        event_id = str(fixture.get("event_id") or "")
        home, away = fixture.get("home"), fixture.get("away")
        if not event_id or home not in TEAM_NAMES or away not in TEAM_NAMES or home == away:
            raise ValueError("Invalid official NHL fixture identity")
        start = _utc(fixture["start_utc"])
        if captured >= start:
            result[event_id] = _empty(event_id, "capture_not_pregame", fixture)
            continue
        item = events.get((home, away))
        if item is None:
            result[event_id] = _empty(event_id, "event_not_matched", fixture)
            continue
        try:
            api_start = _utc(item["commence_time"])
        except (KeyError, TypeError, ValueError):
            result[event_id] = _empty(event_id, "invalid_event_start", fixture)
            continue
        if abs((api_start - start).total_seconds()) > MAX_START_OFFSET_SECONDS:
            result[event_id] = _empty(event_id, "event_start_mismatch", fixture)
            continue

        book_rows = []
        for bookmaker in item.get("bookmakers", []):
            for market in bookmaker.get("markets", []):
                if market.get("key") != "h2h":
                    continue
                try:
                    updated = _utc(market["last_update"])
                except (KeyError, TypeError, ValueError):
                    continue
                if updated > captured or updated >= start:
                    continue
                outcomes = market.get("outcomes")
                if not isinstance(outcomes, list) or len(outcomes) != 2:
                    continue
                prices = {}
                for outcome in outcomes:
                    code = names.get(_name(outcome.get("name")))
                    if code not in (home, away) or code in prices:
                        continue
                    try:
                        raw_price = outcome["price"]
                        _american_probability(raw_price)
                        prices[code] = int(raw_price)
                    except (KeyError, TypeError, ValueError, OverflowError):
                        prices.pop(code, None)
                if set(prices) != {home, away}:
                    continue
                implied_home = _american_probability(prices[home])
                implied_away = _american_probability(prices[away])
                total = implied_home + implied_away
                if not math.isfinite(total) or total <= 0:
                    continue
                book_rows.append({
                    "bookmaker_key": str(bookmaker.get("key") or ""),
                    "bookmaker": str(bookmaker.get("title") or bookmaker.get("key") or ""),
                    "market_updated_at_utc": updated.isoformat().replace("+00:00", "Z"),
                    "home_american_odds": prices[home],
                    "away_american_odds": prices[away],
                    "home_implied_probability_with_vig": round(implied_home, 8),
                    "away_implied_probability_with_vig": round(implied_away, 8),
                    "home_probability_no_vig": round(implied_home / total, 8),
                    "away_probability_no_vig": round(implied_away / total, 8),
                })
        if not book_rows:
            result[event_id] = _empty(event_id, "no_fresh_two_way_h2h", fixture)
            continue
        home_probs = [row["home_probability_no_vig"] for row in book_rows]
        p_home = round(statistics.median(home_probs), 8)
        result[event_id] = {
            **_empty(event_id, "two_way_no_vig_available", fixture),
            "odds_api_event_id": item.get("id"),
            "api_home_team": item.get("home_team"),
            "api_away_team": item.get("away_team"),
            "api_commence_time_utc": api_start.isoformat().replace("+00:00", "Z"),
            "captured_at_utc": captured.isoformat().replace("+00:00", "Z"),
            "source_url": source_url,
            "home_probability_no_vig": p_home,
            "away_probability_no_vig": round(1 - p_home, 8),
            "aggregation": "median of per-bookmaker two-outcome no-vig probabilities",
            "bookmaker_count": len(book_rows),
            "bookmakers": sorted(book_rows, key=lambda row: row["bookmaker_key"]),
            "probabilities_modified": False,
        }
    return result


def capture(fixtures, api_key=None, getter=requests.get, now=None):
    """Make one opt-in live h2h request; a missing API key never makes a network request."""
    if not api_key:
        return {
            "kind": "nhl_two_way_market_capture_v1",
            "provider": PROVIDER,
            "status": "skipped_no_api_key",
            "captured_at_utc": None,
            "response_sha256": None,
            "quota": {},
            "games": {str(f["event_id"]): _empty(str(f["event_id"]), "skipped_no_api_key", f)
                      for f in fixtures},
            "probabilities_modified": False,
        }
    request_time = _utc(now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    params = {"regions": "us", "markets": "h2h", "oddsFormat": "american", "dateFormat": "iso"}
    try:
        response = getter(BASE_URL, params=params, headers={"x-api-key": api_key}, timeout=25)
        response.raise_for_status()
        payload = response.json()
        captured = _utc(now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    except Exception as error:
        return {
            "kind": "nhl_two_way_market_capture_v1",
            "provider": PROVIDER,
            "status": "source_error",
            "captured_at_utc": request_time,
            "source_url": BASE_URL,
            "source_error": type(error).__name__ + ": " + str(error)[:180],
            "response_sha256": None,
            "quota": {},
            "games": {str(f["event_id"]): _empty(str(f["event_id"]), "source_error", f)
                      for f in fixtures},
            "probabilities_modified": False,
        }
    games = normalize_response(payload, fixtures, captured)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    response_sha = hashlib.sha256(raw).hexdigest()
    for evidence in games.values():
        if evidence.get("status") == "two_way_no_vig_available":
            evidence["response_sha256"] = response_sha
    headers = getattr(response, "headers", {}) or {}
    return {
        "kind": "nhl_two_way_market_capture_v1",
        "provider": PROVIDER,
        "status": "captured" if any(g["status"] == "two_way_no_vig_available" for g in games.values()) else "no_matched_two_way_markets",
        "captured_at_utc": captured,
        "source_url": BASE_URL,
        "response_sha256": response_sha,
        "quota": {key: headers.get(key) for key in ("x-requests-used", "x-requests-remaining", "x-requests-last") if headers.get(key) is not None},
        "games": games,
        "probabilities_modified": False,
    }
