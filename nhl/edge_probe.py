"""Minimal manual NHL EDGE availability probe; no bulk requests or model promotions."""
import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import requests

ROOT = "https://api-web.nhle.com/v1/edge"
STATS = "https://api.nhle.com/stats/rest/en"
def endpoints(season):
    if not isinstance(season, str) or len(season) != 8 or not season.isdigit() or int(season[4:]) != int(season[:4]) + 1:
        raise ValueError("Season must use NHL YYYYyyyy format")
    return {
        "team_detail": f"/team-detail/9/{season}/2",
        "skater_detail": f"/skater-detail/8482116/{season}/2",
        "goalie_detail": f"/goalie-detail/8476945/{season}/2",
        "core_skater_summary": STATS + f"/skater/summary?cayenneExp=seasonId={season}&limit=2",
        "core_goalie_summary": STATS + f"/goalie/summary?cayenneExp=seasonId={season}&limit=2",
        "core_team_summary": STATS + f"/team/summary?cayenneExp=seasonId={season}&limit=2",
    }


def current_season(today=None):
    today = today or datetime.now(timezone.utc).date()
    start = today.year if today.month >= 7 else today.year - 1
    return f"{start}{start + 1}"


def run(fetch, pause=lambda: None, season=None):
    season = season or current_season()
    rows = []
    for name, path in endpoints(season).items():
        try:
            url = path if path.startswith("https://") else ROOT + path
            r = fetch(url)
            status = r.status_code
            result = {"endpoint": name, "http_status": status,
                      "url_path": url.split("?")[0], "json_ok": False, "top_level_keys": [], "records": 0}
            if status == 200:
                try:
                    payload = r.json()
                    result["json_ok"] = isinstance(payload, dict) and bool(payload)
                    if isinstance(payload, dict):
                        result["top_level_keys"] = sorted(payload.keys())[:30]
                        if isinstance(payload.get("data"),list):
                            result["records"] = len(payload["data"])
                except ValueError:
                    pass
            if status == 429:
                result["retry_after"] = r.headers.get("Retry-After")
            rows.append(result)
        except requests.RequestException as e:
            rows.append({"endpoint": name, "http_status": None,
                         "url_path": path, "json_ok": False,
                         "error": type(e).__name__})
        pause()
    return {"source": "NHL Stats REST and NHL EDGE", "season": season, "purpose": "non-calibrated availability check",
            "endpoint_results": rows, "usable": any(x["json_ok"] for x in rows)}

def markdown(data):
    lines = ["## NHL Core Stats + EDGE — direct endpoint check", "",
             "Small, manual, rate-limited probe. No sports ratings or betting probabilities are produced.",
             "", "| Endpoint | HTTP | JSON | Response fields |",
             "|---|---:|---|---|"]
    for x in data["endpoint_results"]:
        lines.append("| {} | {} | {} | {} |".format(
            x["endpoint"], x["http_status"] if x["http_status"] is not None else "error",
            "yes" if x["json_ok"] else "no", ", ".join(x.get("top_level_keys", [])[:8]) or "—"))
    lines += ["", "**Usable EDGE endpoint:** " + ("Yes" if data["usable"] else "No"),
              "", "A 429 means rate-limited; do not retry in a tight loop."]
    return "\n".join(lines) + "\n"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--summary", required=True)
    p.add_argument("--season", default=current_season(), help="NHL season in YYYYyyyy format; defaults to current UTC season")
    args = p.parse_args()
    # Explicitly slow down requests; never attempt bulk collection here.
    session = requests.Session()
    data = run(lambda url: session.get(url, timeout=20), lambda: time.sleep(2), args.season)
    for path, content in ((args.output, json.dumps(data, indent=2)),
                          (args.summary, markdown(data))):
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content)
    print(json.dumps({"usable": data["usable"],
                      "statuses": [r["http_status"] for r in data["endpoint_results"]]}))
    if not data["usable"]:
        raise SystemExit("No NHL EDGE data retrieved; see Actions Summary")

if __name__ == "__main__":
    main()
