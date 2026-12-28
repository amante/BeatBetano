"""Research-only, exact-ID technical evidence. No invented counts or timestamps."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from urllib.parse import urlparse
from tennis.player_elo import _moment, _tour
from tennis.scoreboard import event_key

# Explicit denominators: second serve attempts include double faults.
FIELDS = ("serve_points", "first_in", "first_won", "second_won", "aces",
          "double_faults", "bp_converted", "bp_opportunities")
OFFICIAL_HOSTS = {"atptour.com", "www.atptour.com", "wtatennis.com",
                  "www.wtatennis.com", "wtafiles.wtatennis.com"}
VERSION = "tennis-technical-evidence-v1"


def counts(raw):
    if not isinstance(raw, dict) or set(raw) - set(FIELDS):
        raise ValueError("unknown technical fields")
    r = {k: raw.get(k) for k in FIELDS}
    for value in r.values():
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("only explicit nonnegative integer counts")
    n, f, w1, w2, ac, df, bp, bpn = (r[k] for k in FIELDS)
    if n is not None and n == 0:
        raise ValueError("zero serve opportunities")
    if n is not None and f is not None and f > n:
        raise ValueError("first serves exceed serve points")
    if f is not None and w1 is not None and w1 > f:
        raise ValueError("first serve wins exceed first serves")
    if n is not None and f is not None:
        if w2 is not None and w2 > n-f:
            raise ValueError("second serve wins exceed second attempts")
        if df is not None and (df > n-f or (w2 is not None and df+w2 > n-f)):
            raise ValueError("double faults incompatible with second serve counts")
    if None not in (n, ac) and ac > n:
        raise ValueError("aces exceed serve points")
    if None not in (w1, w2, ac) and ac > w1+w2:
        raise ValueError("aces exceed service points won")
    if None not in (bp,bpn) and bp > bpn:
        raise ValueError("break points converted exceed opportunities")
    return r


def evidence(row, raw, observed_at):
    """Import reviewed, match-level, exact-ID official counters.
    
    Caller supplies raw evidence from a permitted source, not guessed from percentages.
    observed_at is capture time supplied by the importer, not the historical match date.
    """
    if row.get("normal_completion") is not True or row.get("completed") is not True:
        raise ValueError("not a standard final")
    t = _moment(observed_at)
    if not _moment(row["start_utc"]) < _moment(row["available_at_utc"]) <= t:
        raise ValueError("invalid capture chronology")
    ids = {str(row["home_player_id"]), str(row["away_player_id"])}
    if len(ids) != 2 or "" in ids:
        raise ValueError("invalid identities")
    if (raw.get("tour"), str(raw.get("match_id")), str(raw.get("tournament_id"))) != (
            _tour(row), str(row["source_event_id"]), str(row["tournament_id"])):
        raise ValueError("match or edition mismatch")
    if str(raw.get("winner_id")) != str(row["winner_player_id"]):
        raise ValueError("winner mismatch")
    if set(raw.get("players", {})) != ids:
        raise ValueError("player identity mismatch")
    url = urlparse(raw.get("source_url", ""))
    if url.scheme != "https" or url.hostname not in OFFICIAL_HOSTS or not url.path.strip("/"):
        raise ValueError("reviewed official match source required")
    if raw.get("scope") != "completed_match" or raw.get("reviewed") is not True:
        raise ValueError("match scope and source review required")
    players = {p: counts(v) for p, v in raw["players"].items()}
    if not any(v is not None for p in players.values() for v in p.values()):
        raise ValueError("no explicit counts")
    digest = hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"version":VERSION, "tour":_tour(row), "match_id":str(row["source_event_id"]),
            "tournament_id":str(row["tournament_id"]), "winner_id":str(row["winner_player_id"]),
            "players":players, "source_url":raw["source_url"], "payload_sha256":digest,
            "observed_at_utc":t.isoformat(), "available_at_utc":t.isoformat()}


def visible_evidence(ledger, row, cutoff):
    """First valid non-conflicting observation; conflicting counts withhold."""
    ids = {str(row["home_player_id"]),str(row["away_player_id"])}
    visible = []
    for e in ledger:
        if (e.get("tour"), e.get("match_id")) != (_tour(row),str(row["source_event_id"])):
            continue
        try:
            if e.get("version") != VERSION or not (
                _moment(row["available_at_utc"]) <= _moment(e["observed_at_utc"])
                <= _moment(e["available_at_utc"]) < cutoff):
                continue
            if (e.get("tournament_id") != str(row["tournament_id"])
                or e.get("winner_id") != str(row["winner_player_id"])
                or set(e["players"]) != ids):
                return None
            visible.append({p: counts(v) for p,v in e["players"].items()})
        except (KeyError, ValueError, TypeError):
            return None
    if not visible:
        return None
    # Complementary observations may fill nulls, never silently overwrite a count.
    merged = {p:{k:None for k in FIELDS} for p in ids}
    for item in visible:
        for p in ids:
            for k,value in item[p].items():
                old = merged[p][k]
                if old is not None and value is not None and old != value:
                    return None
                if value is not None:
                    merged[p][k] = value
    try:
        return {p:counts(v) for p,v in merged.items()}
    except ValueError:
        return None


def ratios(own, opponent):
    """Sufficient statistics (numerator, denominator); missing is None, not zero."""
    def ratio(n,d):
        return (n,d) if n is not None and d is not None and 0 <= n <= d and d > 0 else None
    def second(p):
        n,f=p["serve_points"],p["first_in"]
        return n-f if n is not None and f is not None else None
    def won(p):
        a,b=p["first_won"],p["second_won"]
        return a+b if a is not None and b is not None else None
    opn,opw=opponent["serve_points"],won(opponent)
    return {"first_in":ratio(own["first_in"],own["serve_points"]),
            "first_won":ratio(own["first_won"],own["first_in"]),
            "second_won":ratio(own["second_won"],second(own)),
            "serve_won":ratio(won(own),own["serve_points"]),
            "return_won":ratio(opn-opw if None not in (opn,opw) else None,opn),
            "ace_rate":ratio(own["aces"],own["serve_points"]),
            "df_rate":ratio(own["double_faults"],second(own)),
            "bp_conversion":ratio(own["bp_converted"],own["bp_opportunities"]),
            "bp_saved":ratio(opponent["bp_opportunities"]-opponent["bp_converted"]
                             if None not in (opponent["bp_opportunities"],opponent["bp_converted"]) else None,
                             opponent["bp_opportunities"])}


def inspect_scoreboard(payload):
    """Inventory actual ESPN statistic names without assuming a schema or copying odds."""
    out = Counter()
    for e in payload.get("events", []):
        groups = e.get("groupings") or [{"competitions":e.get("competitions",[])}]
        for group in groups:
            for match in group.get("competitions",[]):
                for p in match.get("competitors",[]):
                    out["competitors"]+=1
                    data=p.get("statistics")
                    if isinstance(data,list) and data:
                        out["competitors_with_statistics"]+=1
                        for s in data:
                            if isinstance(s,dict):
                                out["stat:"+str(s.get("name") or s.get("abbreviation") or "unknown")]+=1
    return dict(out)
