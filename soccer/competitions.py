"""Approved soccer pool (PR 683). Registry is not predictor certification."""
from dataclasses import dataclass
from collections import Counter


@dataclass(frozen=True)
class Competition:
    slug: str
    country: str
    league: str
    region: str
    kind: str = "domestic_top"
    legacy: bool = False
    history_candidate: str = "historical_results_research"

    @property
    def predictor_status(self):
        # PR683 does not enable new predictors or certify the existing BASE.
        return "existing_base_candidate" if self.slug == "eng.1" else "calendar_only"


COMPETITIONS = (
    Competition("eng.1", "England", "Premier League", "Europe", legacy=True, history_candidate="openfootball:en.1"),
    Competition("esp.1", "Spain", "La Liga", "Europe", legacy=True, history_candidate="openfootball:es.1"),
    Competition("ita.1", "Italy", "Serie A", "Europe", legacy=True, history_candidate="openfootball:it.1"),
    Competition("ger.1", "Germany", "Bundesliga", "Europe", legacy=True, history_candidate="openfootball:de.1"),
    Competition("fra.1", "France", "Ligue 1", "Europe", legacy=True, history_candidate="openfootball:fr.1"),
    Competition("por.1", "Portugal", "Primeira Liga", "Europe", history_candidate="openfootball:pt.1"),
    Competition("ned.1", "Netherlands", "Eredivisie", "Europe", history_candidate="openfootball:nl.1"),
    Competition("bel.1", "Belgium", "Pro League", "Europe", history_candidate="openfootball:be.1"),
    Competition("tur.1", "Turkey", "Süper Lig", "Europe", history_candidate="openfootball:tr.1"),
    Competition("sco.1", "Scotland", "Premiership", "Europe", history_candidate="openfootball:sco.1"),
    Competition("aut.1", "Austria", "Bundesliga", "Europe", history_candidate="openfootball:at.1"),
    Competition("gre.1", "Greece", "Super League", "Europe", history_candidate="openfootball:gr.1"),
    Competition("sui.1", "Switzerland", "Super League", "Europe"),
    Competition("den.1", "Denmark", "Superliga", "Europe"),
    Competition("nor.1", "Norway", "Eliteserien", "Europe"),
    Competition("swe.1", "Sweden", "Allsvenskan", "Europe"),
    Competition("pol.1", "Poland", "Ekstraklasa", "Europe"),
    Competition("cze.1", "Czech Republic", "Chance Liga", "Europe"),
    Competition("eng.2", "England", "Championship", "Europe", "domestic_second", history_candidate="openfootball:en.2"),
    Competition("chi.1", "Chile", "Primera División", "Americas", legacy=True),
    Competition("usa.1", "USA", "MLS", "Americas", legacy=True, history_candidate="openfootball/world:major-league-soccer"),
    Competition("arg.1", "Argentina", "Primera División", "Americas", history_candidate="openfootball/south-america:argentina"),
    Competition("bra.1", "Brazil", "Série A", "Americas", history_candidate="openfootball/south-america:brazil"),
    Competition("col.1", "Colombia", "Primera A", "Americas", history_candidate="openfootball/south-america:colombia"),
    Competition("uru.1", "Uruguay", "Primera División", "Americas"),
    Competition("ecu.1", "Ecuador", "LigaPro", "Americas", history_candidate="openfootball/south-america:ecuador"),
    Competition("par.1", "Paraguay", "Primera División", "Americas", history_candidate="openfootball/south-america:paraguay"),
    Competition("per.1", "Peru", "Liga 1", "Americas"),
    Competition("mex.1", "Mexico", "Liga MX", "Americas", history_candidate="openfootball/world:mexico"),
    Competition("uefa.champions", "Europe", "Champions League", "International", "cup", True, "openfootball/champions-league"),
    Competition("uefa.europa", "Europe", "Europa League", "International", "cup", history_candidate="openfootball/champions-league"),
    Competition("uefa.europa.conf", "Europe", "Conference League", "International", "cup", history_candidate="openfootball/champions-league"),
    Competition("conmebol.libertadores", "South America", "Copa Libertadores", "International", "cup", history_candidate="openfootball/south-america:copa-libertadores"),
    Competition("conmebol.sudamericana", "South America", "Copa Sudamericana", "International", "cup"),
    Competition("jpn.1", "Japan", "J1 League", "Asia-Pacific"),
    Competition("kor.1", "South Korea", "K League 1", "Asia-Pacific"),
    Competition("ksa.1", "Saudi Arabia", "Saudi Pro League", "Asia-Pacific"),
    Competition("aus.1", "Australia", "A-League", "Asia-Pacific"),
)
BY_SLUG = {c.slug: c for c in COMPETITIONS}
LEGACY_SLUGS = {"eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "chi.1", "usa.1", "uefa.champions"}


def validate_registry():
    if len(COMPETITIONS) != 38 or len(BY_SLUG) != 38:
        raise ValueError("Expected exactly 38 unique approved competitions")
    if {c.slug for c in COMPETITIONS if c.legacy} != LEGACY_SLUGS:
        raise ValueError("Original eight competitions must be retained")
    if {c.slug for c in COMPETITIONS if c.kind == "domestic_second"} != {"eng.2"}:
        raise ValueError("Championship is the only approved second division")
    if Counter(c.region for c in COMPETITIONS) != {"Europe":19,"Americas":10,"International":5,"Asia-Pacific":4}:
        raise ValueError("Unexpected composition of approved pool")
    if len({(c.country,c.league) for c in COMPETITIONS}) != 38:
        raise ValueError("Ambiguous competition display identity")


validate_registry()


def feeds():
    return [(c.country,c.league,"soccer/"+c.slug) for c in COMPETITIONS]
