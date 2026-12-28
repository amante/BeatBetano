"""Prospective NHL research evaluation. Never writes production probabilities."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import re
from urllib.request import Request, urlopen

CLASSES = {"ml": ("home", "away"), "rt": ("home", "draw", "away")}
PATHS = {
    "integrated": ("markets",),
    "goalie_658": ("goalie_strength_reliability_658", "markets"),
    "goalie_659": ("goalie_integrity_659", "markets"),
    "xg_no_goalie_661": ("shot_quality_661", "without_goalie", "markets"),
    "xg_goalie_661": ("shot_quality_661", "with_goalie", "markets"),
    "legacy_base_662": ("schedule_overtime_662", "legacy_goal_rate_base", "markets"),
    "legacy_ot_662": ("schedule_overtime_662", "legacy_stage_ot_only_ablation", "markets"),
    "legacy_travel_ot_662": ("schedule_overtime_662", "legacy_with_travel_and_stage_ot_ablation", "markets"),
    "xg_base_662": ("schedule_overtime_662", "shot_quality_goal_rate_base", "markets"),
    "xg_ot_662": ("schedule_overtime_662", "shot_quality_stage_ot_only_ablation", "markets"),
    "xg_travel_ot_662": ("schedule_overtime_662", "shot_quality_with_travel_and_stage_ot_ablation", "markets"),
}
PAIRS = [("public_206", name) for name in PATHS] + [
    ("goalie_658", "goalie_659"), ("xg_no_goalie_661", "xg_goalie_661"),
    ("legacy_base_662", "legacy_ot_662"), ("legacy_ot_662", "legacy_travel_ot_662"),
    ("xg_base_662", "xg_ot_662"), ("xg_ot_662", "xg_travel_ot_662"),
    ("xg_base_662", "xg_travel_ot_662"),
]
CHALLENGER_VERSION = "nhl-challenger-2026-27.1-v1"
CHALLENGER = "challenger_664"
CHALLENGER_PATH = (CHALLENGER, "markets")
CALIBRATION_VERSION = "joint-temperature-ml-rt-v1"
CALIBRATED_NAMES = {"public_206":"public_206_calibrated",CHALLENGER:"challenger_664_calibrated"}
FOUR_MODELS = ("public_206","public_206_calibrated",CHALLENGER,"challenger_664_calibrated")
MIN_CALIBRATION_RESULTS = 100
TEMPERATURES = (0.7, 0.85, 1.0, 1.15, 1.3, 1.5)
EPS = 2e-5


def now():
    return datetime.now(timezone.utc).isoformat()


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc) if (
        isinstance(value, str) and datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo
    ) else None


def before(a, b, equal=False):
    try:
        x, y = stamp(a), stamp(b)
        return bool(x and y and (x <= y if equal else x < y))
    except (ValueError, TypeError, AttributeError):
        return False


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def sealed(obj):
    return {"payload": obj, "sha256": digest(obj)}


def verified(path):
    obj = read(path)
    if obj["sha256"] != digest(obj["payload"]):
        raise ValueError(f"archive checksum mismatch: {path}")
    return obj["payload"]


def write_once(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as f:
            json.dump(sealed(obj), f, sort_keys=True, indent=2, allow_nan=False)
            f.write("\n")
    except FileExistsError:
        if verified(path) != obj:
            raise ValueError(f"immutable archive conflict: {path}")


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def distribution(value, classes):
    if not isinstance(value, dict) or any(not number(value.get(k)) or
            not 0 <= value[k] <= 1 for k in classes):
        return None
    total = sum(value[k] for k in classes)
    if abs(total - 1) > EPS:
        return None
    return {k: value[k] / total for k in classes}  # rounding correction only


def probabilities(ml, rt):
    m, r = distribution(ml, CLASSES["ml"]), distribution(rt, CLASSES["rt"])
    if not m or not r or not r["home"] - EPS <= m["home"] <= r["home"] + r["draw"] + EPS:
        return None
    return {"ml": m, "rt": r}


def identity(g):
    return (str(g.get("game_id")), g.get("home"), g.get("away"), g.get("start_utc"))


def same_fixture(a, b):
    x, y = identity(a), identity(b)
    return x[:3] == y[:3] and before(x[3], y[3], True) and before(y[3], x[3], True)


def weighted(game, path, issued):
    scenarios = game.get("scenarios") or []
    weights = [s.get("scenario_weight") for s in scenarios]
    if not weights or any(not number(w) or not 0 <= w <= 1 for w in weights) or abs(sum(weights)-1) > EPS:
        return None, "unknown_or_invalid_scenario_weights"
    total = {m: dict.fromkeys(keys, 0.0) for m, keys in CLASSES.items()}
    for s, w in zip(scenarios, weights):
        if not w:
            continue
        node = s
        if path[0] != "markets":
            block = s.get(path[0]) or {}
            if block.get("official") is not False or block.get("odds_used", False) is not False:
                return None, "candidate_provenance_invalid"
            if path[0] == CHALLENGER and (block.get("model_version") != CHALLENGER_VERSION or block.get("calibrated") is not False):
                return None, "challenger_version_or_provenance_invalid"
            if path[0] in ("shot_quality_661", CHALLENGER) and not before(block.get("captured_at_utc"), issued, True):
                return None, "candidate_capture_invalid"
            if path[0] != "schedule_overtime_662" and block.get("status") != "experimental_conditional":
                return None, "candidate_unavailable"
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        p = probabilities(node.get("illustrative_ml"), node.get("regulation")) if isinstance(node, dict) else None
        if not p:
            return None, "missing_or_incoherent_candidate"
        for m, keys in CLASSES.items():
            for k in keys:
                total[m][k] += w * p[m][k]
    p = probabilities(total["ml"], total["rt"])
    return (p, None) if p else (None, "incoherent_mixture")


def freeze(integrated, public, issued, revision):
    run = str(integrated["run_id"])
    day = date.fromisoformat(integrated["date"]).isoformat()
    if not re.fullmatch(r"[0-9]+", run) or not before(integrated.get("forecast_completed_at_utc"), issued, True):
        raise ValueError("invalid run identity or completion time")
    if any(integrated.get(k) is not False for k in ("official", "odds_used", "calibrated", "public_base_replaced")):
        raise ValueError("integrated research provenance invalid")
    slate = (public or {}).get("slate") or {}
    valid_public = (public is not None and str(public.get("run_id")) == run
                    and public.get("date") == day and slate.get("date") == day
                    and str(slate.get("run_id")) == run and slate.get("odds_used") is False
                    and slate.get("official") is False and public.get("slate_sha256") == digest(slate))
    publ = {str(g["game_id"]): g for g in slate.get("games", [])} if valid_public else {}
    marker = integrated.get(CHALLENGER) or {}
    challenger_active = (marker.get("model_version") == CHALLENGER_VERSION and all(marker.get(k) is False for k in ("official","calibrated","odds_used")))
    paths = {**PATHS, CHALLENGER: CHALLENGER_PATH} if challenger_active else PATHS
    rows, skipped = [], Counter()
    seen = set()
    for g in integrated.get("games", []):
        gid, home, away, start = identity(g)
        if gid in seen:
            raise ValueError("duplicate integrated fixture")
        seen.add(gid)
        if (not re.fullmatch(r"[0-9]{10}", gid) or not home or not away or home == away
                or not before(issued, start) or not before(g.get("captured_at_utc"), issued, True)
                or g.get("source_cutoff_exclusive") != day or g.get("odds_used") is not False):
            skipped["invalid_or_late_capture"] += 1
            continue
        models, missing = {}, {}
        pg = publ.get(gid, {})
        p = probabilities(pg.get("ml"), pg.get("rt")) if (
            same_fixture(g, pg) and pg.get("status") == "experimental_forecast"
            and pg.get("model") == "outcome-only-206-rest-context-v1") else None
        if p:
            models["public_206"] = p
        else:
            missing["public_206"] = "public_snapshot_missing_or_ineligible"
        for name, path in paths.items():
            p, reason = weighted(g, path, issued)
            if p:
                models[name] = p
            else:
                missing[name] = reason
        rows.append({"game_id": gid, "home": home, "away": away, "start_utc": start,
                     "date": day, "issued_at_utc": issued, "run_id": run,
                     "model_version": g.get("model_version"), "models": models, "missing": missing,
                     "personnel_660_present": bool(g.get("personnel_integrity_660"))})
    # Baseline-only fixtures remain in the coverage denominator; do not silently
    # restrict the cohort to games where the integrated engine succeeded.
    for gid, pg in publ.items():
        if gid in {row["game_id"] for row in rows}:
            continue
        _, home, away, start = identity(pg)
        if not re.fullmatch(r"[0-9]{10}", gid) or not home or not away or home == away or not before(issued, start):
            continue
        p = probabilities(pg.get("ml"), pg.get("rt")) if (
            pg.get("status") == "experimental_forecast" and pg.get("model") == "outcome-only-206-rest-context-v1") else None
        if p:
            rows.append({"game_id": gid, "home": home, "away": away, "start_utc": start,
                         "date": day, "issued_at_utc": issued, "run_id": run, "model_version": None,
                         "models": {"public_206": p}, "missing": dict.fromkeys(paths, "integrated_fixture_unavailable"),
                         "personnel_660_present": False})
    return {"kind": "nhl_integrated_validation_forecast_663", "run_id": run, "date": day,
            "issued_at_utc": issued, "code_revision": revision,
            "integrated_sha256": digest(integrated), "public_sha256": digest(public) if valid_public else None,
            "challenger_version": CHALLENGER_VERSION if challenger_active else None,
            "scheduled_public_games": len(publ), "integrated_games": len(seen),
            "skipped": dict(skipped), "games": rows}


def first_forecasts(snapshots):
    result = {}
    for snap in sorted(snapshots, key=lambda s: (stamp(s["issued_at_utc"]), int(s["run_id"]))):
        for g in snap["games"]:
            result.setdefault(g["game_id"], g)
    return result


def official_outcome(g, raw, received, source, source_hash):
    if (not isinstance(raw, dict) or raw.get("gameState") not in ("FINAL", "OFF")
            or raw.get("gameType") != 2 or not before(g.get("issued_at_utc"), g.get("start_utc"))):
        return None
    h, a = raw.get("homeTeam") or {}, raw.get("awayTeam") or {}
    actual = {"game_id": raw.get("id"), "home": h.get("abbrev"), "away": a.get("abbrev"),
              "start_utc": raw.get("startTimeUTC")}
    if not same_fixture(g, actual) or not before(g["start_utc"], received):
        return None
    hs, aws = h.get("score"), a.get("score")
    stage = (raw.get("gameOutcome") or {}).get("lastPeriodType")
    descriptor = (raw.get("periodDescriptor") or {}).get("periodType")
    if stage and descriptor and stage != descriptor:
        return None
    stage = stage or descriptor
    if (type(hs) is not int or type(aws) is not int or min(hs, aws) < 0 or hs == aws
            or stage not in ("REG", "OT", "SO") or (stage != "REG" and abs(hs-aws) != 1)):
        return None
    winner = "home" if hs > aws else "away"
    return {**actual, "game_id": g["game_id"], "date": g["date"], "season": str(raw.get("season") or g["game_id"][:4]),
            "ml": winner, "rt": winner if stage == "REG" else "draw", "stage": stage,
            "home_score": hs, "away_score": aws, "settled_at_utc": received,
            "source": source, "source_sha256": source_hash}


NHL_API = "https://api-web.nhle.com/v1/"


def official_payload(url):
    request = Request(url, headers={"User-Agent": "PULSO-NHL-Postmortem/1.0",
                                    "Accept": "application/json"})
    with urlopen(request, timeout=12) as response:
        raw = response.read()
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("expected official JSON object")
    return payload, now(), hashlib.sha256(raw).hexdigest()


def postmortem_digest(value):
    # Same canonical JSON as daily_postmortem.py, including non-ASCII names.
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()


def archived_official_payload(repo, day, url):
    """Recover the exact official payload, not the postmortem's model labels."""
    for offset in (0, 1, -1):
        report_day = (date.fromisoformat(day) + timedelta(days=offset)).isoformat()
        try:
            report = read(repo / "frontend/data/nhl-postmortems" / f"{report_day}.json")
            revision = report["revision_sha256"]
            core = {k: v for k, v in report.items() if k not in
                    ("revision_sha256", "generated_at_utc", "archive_path")}
            if report.get("date") != report_day or postmortem_digest(core) != revision:
                continue
            relative = Path("reports/nhl/daily") / report_day / "revisions" / revision
            if report.get("archive_path") != relative.as_posix():
                continue
            expected = report["source_hashes"].get(url)
            if not expected:
                continue
            evidence = relative / "evidence" / (postmortem_digest(url) + ".json.gz")
            raw = gzip.decompress((repo / evidence).read_bytes())
            if hashlib.sha256(raw).hexdigest() != expected:
                continue
            payload = json.loads(raw)
            if isinstance(payload, dict):
                return payload, now(), expected, evidence.as_posix()
        except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None


def settlement_games(payload, kind):
    if kind == "score":
        games = payload["games"]
    elif kind == "schedule":
        games = [g for d in payload["gameWeek"] for g in d.get("games", [])]
    else:
        games = [payload]
    if not isinstance(games, list):
        raise ValueError("invalid official games")
    return {str(g["id"]): g for g in games if isinstance(g, dict) and "id" in g}


def settle(forecasts, outcomes, archive, cutoff, repo=None):
    repo = Path(repo) if repo is not None else Path(__file__).resolve().parents[1]
    pending = defaultdict(list)
    for gid, g in forecasts.items():
        if gid not in outcomes and g["date"] < cutoff:
            pending[g["date"]].append(g)
    errors = {}
    days = sorted(pending)
    if len(days) > 14:
        offset = date.fromisoformat(cutoff).toordinal() % len(days)
        days = (days[offset:] + days[:offset])[:14]
        for day in pending.keys() - set(days):
            errors[day] = "deferred_by_batch_limit"
    for day in days:
        remaining = {f["game_id"]: f for f in pending[day]}
        diagnostics = []

        def consume(url, kind, archived=False):
            try:
                if archived:
                    result = archived_official_payload(repo, day, url)
                    if result is None:
                        return
                    payload, received, sha, evidence = result
                else:
                    payload, received, sha = official_payload(url)
                    evidence = None
                games = settlement_games(payload, kind)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                status = getattr(exc, "code", None)
                diagnostics.append(f"{kind}:{type(exc).__name__}" + (f"({status})" if status else ""))
                return
            for gid, forecast in list(remaining.items()):
                try:
                    outcome = official_outcome(forecast, games.get(gid, {}), received, url, sha)
                except (TypeError, AttributeError, ValueError):
                    diagnostics.append(f"{kind}:invalid_game:{gid}")
                    continue
                if outcome:
                    if evidence:
                        outcome["source_archive_path"] = evidence
                    # Integrity/storage failures must fail the workflow, not become API warnings.
                    write_once(archive / "outcomes" / f"game-{gid}.json", outcome)
                    outcomes[gid] = outcome
                    del remaining[gid]

        score = NHL_API + f"score/{day}"
        consume(score, "score")
        if remaining:
            consume(score, "score", archived=True)
        if remaining:
            consume(NHL_API + f"schedule/{day}", "schedule")
        for gid in list(remaining):
            box = NHL_API + f"gamecenter/{gid}/boxscore"
            consume(box, "boxscore", archived=True)
            if gid in remaining:
                consume(box, "boxscore")
        if remaining:
            errors[day] = "; ".join(diagnostics + ["unresolved:" + ",".join(sorted(remaining))])
    return errors


def loss(p, y, metric):
    if metric == "log_loss":
        return -math.log(max(p[y], 1e-15))
    if len(p) == 2:
        return (p["home"] - (y == "home")) ** 2
    return sum((v - (k == y)) ** 2 for k, v in p.items())


def metrics(rows, name, market):
    if not rows:
        return None
    scores = [(g["models"][name][market], o[market]) for g, o in rows]
    reliability = {}
    for k in CLASSES[market]:
        bins = defaultdict(list)
        for p, y in scores:
            bins[min(9, int(p[k]*10))].append((p[k], y == k))
        reliability[k] = [{"bin": i, "n": len(v), "mean_probability": sum(x for x, _ in v)/len(v),
                           "observed_frequency": sum(y for _, y in v)/len(v)} for i, v in sorted(bins.items())]
    return {"n": len(scores), **{m: sum(loss(p, y, m) for p, y in scores)/len(scores)
                               for m in ("brier", "log_loss")}, "reliability": reliability}


def paired_delta(rows, base, candidate, market, metric):
    blocks = defaultdict(list)
    for g, o in rows:
        p, q, y = g["models"][base][market], g["models"][candidate][market], o[market]
        blocks[g["date"]].append(loss(q, y, metric)-loss(p, y, metric))
    if not rows:
        return {"delta": None, "ci95": None}
    delta = sum(sum(v) for v in blocks.values())/len(rows)
    ci = None
    if len(blocks) >= 30:
        clusters = [(sum(v), len(v)) for v in blocks.values()]
        rng = random.Random(663)
        draws = []
        for _ in range(400):
            sampled = rng.choices(clusters, k=len(clusters))
            draws.append(sum(x for x, _ in sampled)/sum(n for _, n in sampled))
        draws.sort()
        ci = [draws[10], draws[389]]
    return {"delta": delta, "ci95": ci}


def temperature(p, t):
    q = {k: max(v, 1e-15)**(1/t) for k, v in p.items()}
    return {k: v/sum(q.values()) for k, v in q.items()}


def joint_temperature(p, t):
    """Four mutually exclusive outcomes, then marginalize; preserves ML/RT coherence."""
    checked=probabilities(p["ml"],p["rt"])
    if checked is None:
        raise ValueError("incoherent raw ML/RT")
    ml,rt=checked["ml"],checked["rt"]
    # Allow the same tiny rounding tolerance as the raw probability validator.
    draw_home=min(rt["draw"],max(0.,ml["home"]-rt["home"]))
    joint={"reg_home":rt["home"],"reg_away":rt["away"],
           "draw_home":draw_home,"draw_away":rt["draw"]-draw_home}
    q=temperature(joint,t)
    return {"ml":{"home":q["reg_home"]+q["draw_home"],"away":q["reg_away"]+q["draw_away"]},
            "rt":{"home":q["reg_home"],"draw":q["draw_home"]+q["draw_away"],"away":q["reg_away"]}}


def fit_prospective(snapshots, outcomes, target, name, min_results=MIN_CALIBRATION_RESULTS):
    # Base identity is enforced at freeze via the exact #206 version. Challenger
    # additionally requires the same contract and underlying integrated version.
    if name==CHALLENGER:
        snapshots=[s for s in snapshots if s.get("challenger_version")==CHALLENGER_VERSION]
    prior=[]
    for gid,g in first_forecasts(snapshots).items():
        o=outcomes.get(gid)
        if (not o or name not in g["models"] or g["date"]>=target["date"]
                or not same_fixture(g,o) or not before(g["issued_at_utc"],g["start_utc"])
                or not before(g["start_utc"],o.get("settled_at_utc"))
                or not before(o.get("settled_at_utc"),target["issued_at_utc"])
                or (name==CHALLENGER and g.get("model_version")!=target.get("model_version"))):
            continue
        # Draws must be consistent with the official ML winner and stage.
        if (o.get("ml") not in CLASSES["ml"] or o.get("rt") not in CLASSES["rt"]
                or (o["rt"]!="draw" and o["rt"]!=o["ml"])):
            continue
        prior.append((g,o))
    prior.sort(key=lambda r:(r[0]["date"],r[0]["game_id"]))
    evidence={"version":CALIBRATION_VERSION,"training_n":len(prior),"minimum_prior_results":min_results,
              "fitted_as_of_utc":target["issued_at_utc"],"source_cutoff_exclusive":target["date"],
              "objective":"mean_ml_and_rt_log_loss_equal_weight","temperature_grid":list(TEMPERATURES),
              "official":False,"odds_used":False,"production_changed":False}
    if len(prior)<min_results:
        return {**evidence,"status":"insufficient_prior_results","temperature":None}
    def objective(t):
        total=0.
        for g,o in prior:
            q=joint_temperature(g["models"][name],t)
            total+=sum(loss(q[m],o[m],"log_loss") for m in CLASSES)/2
        return total/len(prior)
    scores={t:objective(t) for t in TEMPERATURES}
    t=min(TEMPERATURES,key=lambda t:(scores[t],abs(t-1)))
    evidence.update(status="fitted_research",temperature=t,
                    training_sha256=digest([{"game_id":g["game_id"],"issued":g["issued_at_utc"],
                        "p":g["models"][name],"outcome":o} for g,o in prior]),
                    latest_result_observed_at_utc=max((o["settled_at_utc"] for _,o in prior),key=stamp),
                    training_loss=scores[t],identity_temperature_loss=scores[1.0])
    return evidence


def freeze_calibrated(current,snapshots,outcomes):
    """Only called for a NEW snapshot before it is sealed. No retroactive writes."""
    if current.get("challenger_version")!=CHALLENGER_VERSION:
        return current
    current["prospective_calibration_version"]=CALIBRATION_VERSION
    fits={}
    for g in current["games"]:
        g["calibration"]={}
        for raw,cal in CALIBRATED_NAMES.items():
            key=(raw,g.get("model_version") if raw==CHALLENGER else None)
            if key not in fits:
                fits[key]=fit_prospective(snapshots,outcomes,g,raw)
            fit=fits[key]
            g["calibration"][cal]=fit
            if raw not in g["models"]:
                g["missing"][cal]="raw_model_unavailable"
            elif fit["status"]!="fitted_research":
                g["missing"][cal]=fit["status"]
            else:
                g["models"][cal]=joint_temperature(g["models"][raw],fit["temperature"])
    return current


def calibrate(rows, name, market):
    raw, calibrated = [], []
    cache = {}
    for g, o in rows:
        key = (g["date"], g["issued_at_utc"], g["model_version"])
        if key not in cache:
            prior = [(h["models"][name][market], z[market]) for h, z in rows
                     if h["date"] < g["date"] and before(z["settled_at_utc"], g["issued_at_utc"])
                     and (name == "public_206" or h["model_version"] == g["model_version"])]
            cache[key] = min(TEMPERATURES, key=lambda t: (sum(loss(temperature(p, t), y, "log_loss")
                              for p, y in prior)/len(prior), abs(t-1))) if len(prior) >= 100 else None
        t = cache[key]
        if t is None:
            continue
        p, y = g["models"][name][market], o[market]
        raw.append((p, y))
        calibrated.append((temperature(p, t), y))
    return {"n": len(raw), "minimum_prior_results": 100,
            "raw": {m: sum(loss(p, y, m) for p, y in raw)/len(raw) for m in ("brier", "log_loss")} if raw else None,
            "calibrated": {m: sum(loss(p, y, m) for p, y in calibrated)/len(raw) for m in ("brier", "log_loss")} if raw else None,
            "applied_to_production": False}


def evaluate(forecasts, outcomes, pairs_to_compare=PAIRS, common_names=None, replay=True):
    rows = [(g, outcomes[gid]) for gid, g in forecasts.items() if gid in outcomes
            and same_fixture(g, outcomes[gid]) and before(g["issued_at_utc"], outcomes[gid]["settled_at_utc"])]
    rows.sort(key=lambda r: (r[0]["date"], r[0]["game_id"]))
    pairs = {}
    for base, name in pairs_to_compare:
        cohort = [(g, o) for g, o in rows if base in g["models"] and name in g["models"]]
        denom = sum(base in g["models"] for g, _ in rows)
        coverage = len(cohort)/denom if denom else 0
        seasons = Counter(o["season"] for _, o in cohort)
        comparisons = {m: {"baseline": metrics(cohort, base, m), "candidate": metrics(cohort, name, m),
                           **{k: paired_delta(cohort, base, name, m, k) for k in ("brier", "log_loss")}}
                       for m in CLASSES}
        versions = (Counter({"outcome-only-206-rest-context-v1":len(cohort)}) if cohort and
                    (base,name)==("public_206","public_206_calibrated") else
                    Counter(g["model_version"] or "unknown" for g, _ in cohort))
        enough = len(versions) == 1 and "unknown" not in versions and len(cohort) >= 300 and coverage >= .9 and sum(n >= 100 for n in seasons.values()) >= 2
        improves = all(d[k]["ci95"] is not None and d[k]["ci95"][1] < 0
                       for d in comparisons.values() for k in ("brier", "log_loss"))
        stable = all(paired_delta([(g, o) for g, o in cohort if o["season"] == season], base, name, m, k)["delta"] < 0
                     for season, n in seasons.items() if n >= 100 for m in CLASSES for k in ("brier", "log_loss"))
        pairs[f"{base}__vs__{name}"] = {"n": len(cohort), "baseline_settled_n": denom, "coverage": coverage,
            "seasons": dict(seasons), "model_versions": dict(versions), "metrics": comparisons, "verdict": "eligible_for_manual_review" if enough and improves and stable
            else "do_not_promote" if enough else "experiment_insufficient_evidence"}
    common_names = common_names or ("public_206", "integrated", "goalie_659", "xg_goalie_661", "xg_travel_ot_662")
    common = [(g, o) for g, o in rows if all(n in g["models"] for n in common_names)]
    return {"unique_first_forecasts": len(forecasts), "settled": len(rows),
            "pending": len(forecasts)-len(rows), "coverage": dict(Counter(n for g in forecasts.values() for n in g["models"])),
            "missing": dict(Counter(f"{n}:{r}" for g in forecasts.values() for n, r in g["missing"].items())),
            "personnel_660_present": sum(g["personnel_660_present"] for g in forecasts.values()),
            "personnel_660_ablation": "not_identifiable_no_frozen_pre660_counterfactual",
            "pairs": pairs, "common_cohort_n": len(common),
            "common_cohort": {n: {m: metrics(common, n, m) for m in CLASSES} for n in common_names},
            "walk_forward_temperature": {n: {m: calibrate([(g,o) for g,o in rows if n in g["models"]], n,m)
                                              for m in CLASSES} for n in common_names} if replay else {}}


def four_way(cohort,outcomes):
    pairs=[("public_206","public_206_calibrated"),
           (CHALLENGER,"challenger_664_calibrated"),
           ("public_206_calibrated","challenger_664_calibrated")]
    result=evaluate(cohort,outcomes,pairs,FOUR_MODELS,replay=False)
    return {"version":CALIBRATION_VERSION,"pairs":result["pairs"],
            "common_n":result["common_cohort_n"],"common":result["common_cohort"],
            "coverage":result["coverage"],"promotion_automatic":False}


def head_to_head(snapshots, outcomes):
    """Separate prospective cohort starts only at the new contract; no backfill."""
    cohort = first_forecasts([s for s in snapshots if s.get("challenger_version") == CHALLENGER_VERSION])
    base = "public_206"
    evaluated = evaluate(cohort, outcomes, [(base, CHALLENGER)], (base, CHALLENGER))
    pair = evaluated["pairs"][f"{base}__vs__{CHALLENGER}"]
    daily = {}
    recent = {}
    for gid, g in sorted(cohort.items(), key=lambda item:(item[1]["date"],item[0])):
        o = outcomes.get(gid)
        valid = bool(o and same_fixture(g,o) and before(g["issued_at_utc"],o["settled_at_utc"]))
        bucket = daily.setdefault(g["date"], {"frozen":0,"baseline_available":0,"challenger_available":0,
                                               "settled":0,"paired_settled":0,"paired_base":{m:[] for m in CLASSES},
                                               "paired_challenger":{m:[] for m in CLASSES},
                                               "four_common_n":0,"four_available":dict.fromkeys(FOUR_MODELS,0),
                                               "four_common":{n:{m:[] for m in CLASSES} for n in FOUR_MODELS}})
        bucket["frozen"] += 1
        bucket["baseline_available"] += base in g["models"]
        bucket["challenger_available"] += CHALLENGER in g["models"]
        bucket["settled"] += valid
        for name in FOUR_MODELS:
            bucket["four_available"][name]+=name in g["models"]
        if valid and all(name in g["models"] for name in FOUR_MODELS):
            bucket["four_common_n"]+=1
            for name in FOUR_MODELS:
                for market in CLASSES:
                    bucket["four_common"][name][market].append((g["models"][name][market],o[market]))
        if valid and base in g["models"] and CHALLENGER in g["models"]:
            bucket["paired_settled"] += 1
            for market in CLASSES:
                for key,name in (("paired_base",base),("paired_challenger",CHALLENGER)):
                    bucket[key][market].append((g["models"][name][market],o[market]))
        recent.setdefault(g["date"],[]).append({
            "game_id":gid,"home":g["home"],"away":g["away"],"start_utc":g["start_utc"],
            "issued_at_utc":g["issued_at_utc"],"baseline":g["models"].get(base),
            "challenger":g["models"].get(CHALLENGER),"challenger_missing":g["missing"].get(CHALLENGER),
            "baseline_calibrated":g["models"].get("public_206_calibrated"),
            "challenger_calibrated":g["models"].get("challenger_664_calibrated"),
            "calibration":g.get("calibration",{}),
            "calibration_missing":{n:g["missing"].get(n) for n in CALIBRATED_NAMES.values()},
            "result":{k:o[k] for k in ("ml","rt","stage","home_score","away_score")} if valid else None})
    for bucket in daily.values():
        for name,markets in bucket["four_common"].items():
            for market,values in markets.items():
                markets[market]={m:sum(loss(p,y,m) for p,y in values)/len(values) if values else None
                                 for m in ("brier","log_loss")}
        for key in ("paired_base","paired_challenger"):
            for market,values in bucket[key].items():
                bucket[key][market]={m:sum(loss(p,y,m) for p,y in values)/len(values) if values else None
                                     for m in ("brier","log_loss")}
    return {"model_version":CHALLENGER_VERSION,"baseline_model":"outcome-only-206-rest-context-v1",
            "cohort_policy":"first_pre_game_capture_since_challenger_version; same_games_and_same_snapshot",
            "frozen":len(cohort),"coverage":evaluated["coverage"],"settled":evaluated["settled"],
            "pending":evaluated["pending"],"comparison":pair,"daily":daily,"four_way":four_way(cohort,outcomes),
            "recent_games":{day:recent[day] for day in sorted(recent)[-30:]},
            "walk_forward_temperature":evaluated["walk_forward_temperature"],"official":False,
            "odds_used":False,"production_changed":False}


def report_archive(archive, current, report_path, cutoff, rerun=False, daily_refresh_day=None):
    snapshots=[verified(p) for p in (archive / "forecasts").glob("run-*.json")]
    forecasts=first_forecasts(snapshots)
    outcomes={o["game_id"]:o for p in (archive / "outcomes").glob("game-*.json") for o in [verified(p)]}
    errors=settle(forecasts,outcomes,archive,cutoff)
    report={"kind":"nhl_integrated_validation_663","official":False,"odds_used":False,
            "production_changed":False,"generated_at_utc":now(),"current_capture":current,
            "rerun_input_differs":rerun,"settlement_errors":errors,
            "settlement_through_exclusive":cutoff,"daily_refresh_day":daily_refresh_day,
            **evaluate(forecasts,outcomes),"champion_challenger":head_to_head(snapshots,outcomes)}
    report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n")
    print(f"NHL #663/#664: {report['unique_first_forecasts']} frozen, {report['settled']} settled; research only")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("runs", "public-snapshot", "archive", "report"):
        parser.add_argument("--"+arg, type=Path, required=arg in ("archive","report"))
    parser.add_argument("--code-revision")
    parser.add_argument("--settle-only", metavar="NHL_DAY")
    args = parser.parse_args()
    if args.settle_only:
        cutoff=date.fromisoformat(args.settle_only).isoformat()
        if args.report.exists():
            previous=read(args.report)
            if previous.get("daily_refresh_day")==cutoff and not previous.get("settlement_errors"):
                # A new frozen forecast may have arrived since the last refresh.
                known = {verified(p)["game_id"] for p in (args.archive/"outcomes").glob("game-*.json")}
                frozen = first_forecasts([verified(p) for p in (args.archive/"forecasts").glob("run-*.json")])
                if not any(gid not in known and g["date"] < cutoff for gid, g in frozen.items()):
                    print("NHL daily comparison already refreshed")
                    return
        snapshots=[verified(p) for p in (args.archive/"forecasts").glob("run-*.json")]
        if not snapshots:
            print("No frozen forecasts yet")
            return
        current=max(snapshots,key=lambda s:stamp(s["issued_at_utc"]))
        report_archive(args.archive,current,args.report,cutoff,daily_refresh_day=cutoff)
        return
    if not all((args.runs,args.public_snapshot,args.code_revision)):
        parser.error("forecast capture requires runs, public-snapshot and code-revision")
    i = read(args.runs)
    public = read(args.public_snapshot) if args.public_snapshot.exists() else None
    run = str(i["run_id"])
    if not re.fullmatch(r"[0-9]+", run):
        raise ValueError("invalid run ID")
    path = args.archive / "forecasts" / f"run-{run}.json"
    if path.exists():
        current = verified(path)
        if current["integrated_sha256"] != digest(i):
            print("NHL #663: rerun differs; preserving original immutable capture")
    else:
        history=[verified(p) for p in (args.archive/"forecasts").glob("run-*.json")]
        observed={o["game_id"]:o for p in (args.archive/"outcomes").glob("game-*.json") for o in [verified(p)]}
        # Fit before the actual issuance. Recheck time after computation so a
        # calibration that finishes after puck drop cannot be frozen pregame.
        current = freeze(i, public, now(), args.code_revision)
        freeze_calibrated(current,history,observed)
        completed=now()
        before_count=len(current["games"])
        current["games"]=[g for g in current["games"] if before(completed,g["start_utc"])]
        if before_count!=len(current["games"]):
            current["skipped"]["calibration_completed_after_start"]=before_count-len(current["games"])
        current["issued_at_utc"]=completed
        for g in current["games"]:
            g["issued_at_utc"]=completed
        current["calibration_completed_at_utc"]=completed
        write_once(path, current)
    previous=read(args.report) if args.report.exists() else {}
    report_archive(args.archive,current,args.report,current["date"],
                   current["integrated_sha256"]!=digest(i),previous.get("daily_refresh_day"))


if __name__ == "__main__":
    main()
