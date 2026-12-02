import unittest
from datetime import datetime, timezone

from nhl.market_odds_capture import capture, normalize_response

NOW = "2026-12-02T18:00:00Z"
FIXTURE = {"event_id": "2026020001", "home": "BOS", "away": "MTL",
           "start_utc": "2026-12-02T23:00:00Z"}


def event(home_price=-150, away_price=130, update="2026-12-02T17:59:00Z"):
    return {
        "id": "odds-event-1",
        "home_team": "Boston Bruins",
        "away_team": "Montreal Canadiens",
        "commence_time": "2026-12-02T23:00:00Z",
        "bookmakers": [
            {"key": "book-a", "title": "Book A", "markets": [
                {"key": "h2h", "last_update": update, "outcomes": [
                    {"name": "Boston Bruins", "price": home_price},
                    {"name": "Montreal Canadiens", "price": away_price}]}]},
            {"key": "book-b", "title": "Book B", "markets": [
                {"key": "h2h", "last_update": "2026-12-02T17:58:00Z", "outcomes": [
                    {"name": "Boston Bruins", "price": -160},
                    {"name": "Montreal Canadiens", "price": 140}]}]},
        ],
    }


class MarketOddsCaptureTests(unittest.TestCase):
    def test_two_way_prices_produce_per_book_and_median_no_vig(self):
        result = normalize_response([event()], [FIXTURE], NOW)["2026020001"]
        self.assertEqual(result["status"], "two_way_no_vig_available")
        self.assertEqual(result["bookmaker_count"], 2)
        self.assertAlmostEqual(result["home_probability_no_vig"] + result["away_probability_no_vig"], 1)
        self.assertGreater(result["home_probability_no_vig"], .5)
        self.assertEqual(result["market"], "h2h")
        self.assertFalse(result["probabilities_modified"])

    def test_quotes_updated_after_capture_or_at_start_are_excluded(self):
        source = event(update="2026-12-02T18:01:00Z")
        result = normalize_response([source], [FIXTURE], NOW)["2026020001"]
        self.assertEqual(result["status"], "two_way_no_vig_available")
        self.assertEqual(result["bookmaker_count"], 1)
        result = normalize_response([event()], [FIXTURE], "2026-12-02T23:00:00Z")["2026020001"]
        self.assertEqual(result["status"], "capture_not_pregame")

    def test_wrong_fixture_and_missing_opponent_price_do_not_create_probabilities(self):
        result = normalize_response([event()], [{**FIXTURE, "away": "TOR"}], NOW)["2026020001"]
        self.assertEqual(result["status"], "event_not_matched")
        incomplete = event()
        incomplete["bookmakers"][0]["markets"][0]["outcomes"].pop()
        incomplete["bookmakers"][1]["markets"][0]["outcomes"].pop()
        result = normalize_response([incomplete], [FIXTURE], NOW)["2026020001"]
        self.assertEqual(result["status"], "no_fresh_two_way_h2h")

    def test_duplicate_event_and_invalid_fixture_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            normalize_response([event(), event()], [FIXTURE], NOW)
        with self.assertRaisesRegex(ValueError, "fixture identity"):
            normalize_response([], [{**FIXTURE, "home": "XXX"}], NOW)


    def test_opt_in_capture_sends_key_in_header_and_retains_quota(self):
        calls = []
        class Response:
            headers = {"x-requests-used": "1", "x-requests-remaining": "99", "x-requests-last": "1"}
            def raise_for_status(self): pass
            def json(self): return [event()]
        def getter(url, **kwargs):
            calls.append((url, kwargs))
            return Response()
        result = capture([FIXTURE], api_key="secret-value", getter=getter,
                         now=datetime.fromisoformat(NOW.replace("Z", "+00:00")))
        self.assertEqual(len(calls), 1)
        self.assertNotIn("secret-value", str(calls[0][1]["params"]))
        self.assertEqual(calls[0][1]["headers"]["x-api-key"], "secret-value")
        self.assertEqual(result["quota"]["x-requests-last"], "1")
        self.assertEqual(result["games"]["2026020001"]["status"], "two_way_no_vig_available")

    def test_provider_failure_is_reported_without_fabricating_prices(self):
        def fail(*args, **kwargs):
            raise OSError("offline")
        result = capture([FIXTURE], api_key="present", getter=fail,
                         now=datetime.fromisoformat(NOW.replace("Z", "+00:00")))
        self.assertEqual(result["status"], "source_error")
        self.assertEqual(result["games"]["2026020001"]["status"], "source_error")
        self.assertNotIn("home_probability_no_vig", result["games"]["2026020001"])
    def test_missing_key_does_not_call_provider(self):
        called = []
        result = capture([FIXTURE], api_key=None, getter=lambda *a, **k: called.append(True))
        self.assertEqual(result["status"], "skipped_no_api_key")
        self.assertEqual(called, [])
        self.assertFalse(result["probabilities_modified"])


if __name__ == "__main__":
    unittest.main()
