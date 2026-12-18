"""Canonical single-season NHL Stats filter shared by pregame reports."""
import re


def season_filter(season):
    if not re.fullmatch(r"[0-9]{8}", season) or int(season[4:]) != int(season[:4]) + 1:
        raise ValueError("Invalid NHL season")
    # NHL Stats requires this exact order, including two bounds for one season.
    return f"gameTypeId=2 and seasonId<={season} and seasonId>={season}"
