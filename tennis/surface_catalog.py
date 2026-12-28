"""Conservative tournament surface metadata, separate from ESPN results.

Only exact normalized names with an explicit edition year and cited evidence.
The registry is a partial seed, not proof of tour coverage. Metadata acquired
2026-12-28; use only from the recorded conservative verification time.
"""
import re
import unicodedata
from collections import defaultdict
from tennis.surface_editions import ROWS, VERIFIED_AT
from datetime import datetime, timezone

AVAILABLE_FROM = datetime(2026, 12, 28, 3, 19, 9, tzinfo=timezone.utc)
ITF = "https://www.itftennis.com/media/2153/equipment-footwear.pdf"
ATP24 = "https://www.atptour.com/-/media/files/final-2024-atp-calendar.pdf"
ATP25 = "https://www.atptour.com/en/news/what-is-the-2025-atp-tour-calendar"
ATP26 = "https://www.atptour.com/-/media/files/media-guide/2026/2026-atp-media-guide-intro-administration-tournament-updated.pdf"
ATP27 = "https://www.atptour.com/-/media/files/calendar-pdfs/2026/2027-atp-tour-calendar-14-january-2026-updated.pdf"
CLAY26 = "https://www.atptour.com/en/news/what-is-the-2026-atp-tour-clay-season-calendar"
GRASS26 = "https://www.atptour.com/en/news/what-is-the-2026-atp-tour-grass-season-calendar"
WTA26 = "https://wtafiles.wtatennis.com/pdf/calendar/calendar.pdf"

# Each row is (tours, editions, surface, exact aliases, independent source).
RULES = [
    (("ATP","WTA"), (2024,2025,2026,2027), "hard", ("Australian Open","US Open"), ITF),
    (("ATP","WTA"), (2024,2025,2026,2027), "clay", ("Roland Garros","French Open"), ITF),
    (("ATP","WTA"), (2024,2025,2026,2027), "grass", ("Wimbledon","The Championships, Wimbledon"), ITF),
    (("ATP",), (2024,), "hard", ("Adelaide International","ASB Classic"), ATP24),
    (("ATP",), (2025,), "hard", ("Brisbane International","Brisbane International presented by Evie","Bank of China Hong Kong Tennis Open","Adelaide International","ASB Classic","Dallas Open","ABN AMRO Open","Open Occitanie","Open 13 Provence","Delray Beach Open","Qatar ExxonMobil Open"), ATP25),
    (("ATP",), (2025,), "clay", ("IEB+ Argentina Open","Argentina Open"), ATP25),
    (("ATP",), (2026,), "hard", ("Bank of China Hong Kong Tennis Open","Adelaide International","Dallas Open"), ATP26),
    (("ATP",), (2026,), "hard", ("BNP Paribas Open","Miami Open"), CLAY26),
    (("ATP",), (2026,), "clay", ("Tiriac Open presented by UniCredit Bank","U.S. Men's Clay Court Championship","Fayez Sarofim & Co. U.S. Men's Clay Court Championship","Grand Prix Hassan II","Rolex Monte-Carlo Masters","Barcelona Open Banc Sabadell","BMW Open by Bitpanda","BMW Open","Mutua Madrid Open","Internazionali BNL d'Italia","Bitpanda Hamburg Open","Gonet Geneva Open"), CLAY26),
    (("ATP",), (2026,), "grass", ("BOSS OPEN","Libema Open","Terra Wortmann Open","HSBC Championships","Vanda Pharmaceuticals Mallorca Championships","Lexus Eastbourne Open"), GRASS26),
    (("ATP",), (2027,), "hard", ("Brisbane International","Brisbane International presented by ANZ","Bank of China Hong Kong Tennis Open","Adelaide International","ASB Classic","Open Occitanie","Nexo Dallas Open","Dallas Open","ABN AMRO Open"), ATP27),
    (("WTA",), (2026,), "hard", ("ASB Classic","Brisbane International","Adelaide International","Hobart International","Mubadala Abu Dhabi Open presented by Abu Dhabi Sports Council","Transylvania Open powered by Kaufland","Ostrava","Qatar TotalEnergies Open 2026","Dubai Duty Free Tennis Championships","Merida Open AKRON"), WTA26),
    (("WTA",), (2027,), "hard", ("Brisbane International","Brisbane International presented by ANZ"), "https://www.wtatennis.com/tournaments/800/brisbane/2027/"),
    (("WTA",), (2024,), "hard", ("ASB Classic",), "https://www.wtatennis.com/tournaments/1049/auckland/2024"),
    (("WTA",), (2025,), "hard", ("ASB Classic",), "https://www.wtatennis.com/tournaments/1049/auckland/2025/"),
    (("WTA",), (2027,), "hard", ("ASB Classic",), "https://www.wtatennis.com/tournaments/1049/auckland/2027/"),
    (("WTA",), (2027,), "hard", ("Hobart International",), "https://www.wtatennis.com/tournaments/1050/hobart/2027/"),
]


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


# Build once rather than repeatedly normalizing every alias in walk-forward.
_INDEX = defaultdict(list)
for tours, years, surface, aliases, source in RULES:
    for tour in tours:
        for year in years:
            for alias in aliases:
                _INDEX[(tour,year,normalize(alias))].append(
                    (surface,None,source,1,AVAILABLE_FROM))
for tour,year,name,surface,setting,source,priority in ROWS:
    _INDEX[(tour,year,normalize(name))].append(
        (surface,setting,source,priority,VERIFIED_AT))


def resolve(row, as_of):
    if as_of < AVAILABLE_FROM:
        return None
    tour = str(row.get("league") or row.get("competition") or "").upper()
    edition = re.fullmatch(r"\d+-(20\d{2})", str(row.get("tournament_id") or ""))
    if not edition:
        return None
    year = int(edition.group(1))
    try:
        starts = datetime.fromisoformat(str(row["start_utc"]).replace("Z","+00:00"))
        if starts.tzinfo is None:
            return None
        starts = starts.astimezone(timezone.utc)
    except (KeyError, ValueError, TypeError):
        return None
    if not (starts.year == year or (starts.year == year-1 and starts.month == 12)):
        return None
    name = normalize(row.get("tournament_name"))
    matches = [m for m in _INDEX.get((tour,year,name),()) if m[4] <= as_of]
    if len({m[0] for m in matches}) != 1:
        return None
    # Any surface disagreement is unsafe, even with an official source.
    # Setting conflicts are independently withheld, not silently guessed.
    settings={m[1] for m in matches if m[1] is not None}
    setting=next(iter(settings)) if len(settings)==1 else None
    priority=min(m[3] for m in matches)
    return {"surface":matches[0][0], "court_setting":setting,
            "edition":row["tournament_id"],
            "source_urls":sorted({m[2] for m in matches},key=lambda url:(
                min(m[3] for m in matches if m[2]==url),url)),
            "source_tier":"official" if priority==1 else "fallback",
            "available_from_utc":max(m[4] for m in matches).isoformat(),
            "method":"exact_tournament_name_circuit_edition_year",
            "setting_scope":"scheduled_tournament_not_actual_roof"}
