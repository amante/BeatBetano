import unittest

from nhl.daily_postmortem import official_game_stats


class FaceoffTeamTotalRegression(unittest.TestCase):
    def test_uses_team_total_after_zone_breakdown(self):
        game = {
            "awayTeam": {
                "placeName": {"default": "Florida"},
                "commonName": {"default": "Panthers"},
            },
            "homeTeam": {
                "placeName": {"default": "New York"},
                "commonName": {"default": "Islanders"},
            },
        }
        report = """
        TEAM SUMMARY / BREAKDOWN (Face-offs Won - Face-offs Total / Percentage)
        FLORIDA PANTHERS Per EV PP SH TOT
        1 8-19/42% 1-2/50% 9-21/43%
        2 13-17/76% 1-1/100% 2-4/50% 16-22/73%
        3 4-14/29% 1-2/50% 5-16/31%
        TOT 25-50/50% 3-5/60% 2-4/50% 30-59/51%
        Zone Strength Off. Def. Neu. TOT
        5v5 7-13/54% 9-16/56% 9-21/43% 25-50/50%
        5v4 2-4/50% 1-1/100% 3-5/60%
        4v5 2-4/50% 2-4/50%
        TOT 9-17/53% 11-20/55% 10-22/45% 30-59/51%
        NEW YORK ISLANDERS Per EV PP SH TOT
        1 11-19/58% 1-2/50% 12-21/57%
        2 4-17/24% 2-4/50% 0-1/0% 6-22/27%
        3 10-14/71% 1-2/50% 11-16/69%
        TOT 25-50/50% 2-4/50% 2-5/40% 29-59/49%
        Zone Strength Off. Def. Neu. TOT
        5v5 7-16/44% 6-13/46% 12-21/57% 25-50/50%
        4v5 2-4/50% 0-1/0% 2-5/40%
        5v4 2-4/50% 2-4/50%
        TOT 9-20/45% 8-17/47% 12-22/55% 29-59/49%
        PLAYER SUMMARY
        """
        stats = official_game_stats(
            {"id": 2026020438},
            "2026020438",
            game,
            "",
            report,
        )
        self.assertEqual(stats["faceoff_pct"], {"away": 50.8, "home": 49.2})


if __name__ == "__main__":
    unittest.main()
