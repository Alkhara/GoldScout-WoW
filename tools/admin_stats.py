#!/usr/bin/env python3
"""Builds the admin dashboard's statistics and sends them to the GoldScout server.

The hourly data merge workflow runs this after it has collected new data, so
the heavy counting (every export, the whole community data set, GitHub's API)
happens on GitHub, and the server only stores and serves the result
(PUT /v1/admin/stats; the dashboard at /admin reads it).

  python tools/admin_stats.py            build and send
  python tools/admin_stats.py --print    build and print, send nothing

Needs GOLDSCOUT_API_ADMIN (the server's ADMIN_TOKEN). GITHUB_TOKEN is optional
(without it, GitHub's public API is used, with its lower rate limit).
GOLDSCOUT_MY_INSTALLS (comma-separated install IDs) marks the maintainer's own
installs. Players appear only as short hashed tags, never install IDs.
CLOUDFLARE_ANALYTICS_TOKEN (Account Analytics: Read) and CLOUDFLARE_ACCOUNT_ID
add the Workers' daily request counts and the website's traffic (Cloudflare Web
Analytics); without the account ID, the token's own account is used when it has
just one, and without the token those cards say so.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "site"))

import data_pages  # noqa: E402
import latest_release as latest_flag  # noqa: E402
import merge_data  # noqa: E402
import stats  # noqa: E402
import wait_for_tests  # noqa: E402

DAY = 86400
REPO = os.environ.get("GITHUB_REPOSITORY", "Alkhara/GoldScout-WoW")
DEFAULT_API = "https://api.wowgoldscout.com"
USER_AGENT = "GoldScout-admin-stats/1.0 (+https://github.com/Alkhara/GoldScout-WoW)"
WORKFLOWS = [("ah-prices.yml", "Auction prices", 96), ("data-merge.yml", "Merge community data", 24),
             ("tests.yml", "Tests", None), ("server-deploy.yml", "Deploy server", None),
             ("release.yml", "Release", None), ("data-release.yml", "Data release", None),
             ("backup.yml", "Back up database", 1), ("site-refresh.yml", "Site refresh", 1),
             ("guide-notes.yml", "Guide notes", None)]
GOOD = 15          # attempts for "good" confidence (site/data_pages.py CONFIDENCE)
LISTS = 25         # rows in each list


# -- fetching ------------------------------------------------------------------
def get_json(url, headers=None, data=None, method=None):
    request = urllib.request.Request(url, data=data, method=method,
                                     headers=dict(headers or {}, **{"User-Agent": USER_AGENT}))
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read() or b"{}")


CF_GRAPHQL = "https://api.cloudflare.com/client/v4/graphql"
WORKER_REQUESTS_QUERY = """
query ($account: string!, $start: string!, $end: string!) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      workersInvocationsAdaptive(limit: 10000, filter: {datetime_geq: $start, datetime_leq: $end}) {
        sum { requests errors }
        dimensions { date scriptName }
      }
    }
  }
}
"""


def graphql(token, query, variables, post=None):
    """The account's part of a Cloudflare GraphQL analytics reply ({} if there is none)."""
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    reply = (post or get_json)(CF_GRAPHQL, headers, body, "POST")
    if reply.get("errors"):
        raise RuntimeError(reply["errors"][0].get("message", "Cloudflare analytics error"))
    accounts = ((reply.get("data") or {}).get("viewer") or {}).get("accounts") or []
    return accounts[0] if accounts else {}


def worker_requests(token, account, now, days=30, post=None):
    """{"days": [{"date", "scripts": {name: requests}}], "month": {name: requests},
    "errors": {name: errors}} from Cloudflare's Workers analytics (GraphQL)."""
    end = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    start = (end - datetime.timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    account_data = graphql(token, WORKER_REQUESTS_QUERY, {
        "account": account, "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}, post)
    rows = account_data.get("workersInvocationsAdaptive") or []
    by_day, month, errors = defaultdict(lambda: defaultdict(int)), defaultdict(int), defaultdict(int)
    this_month = end.strftime("%Y-%m")
    for row in rows:
        day, script = row["dimensions"]["date"], row["dimensions"]["scriptName"]
        requests = int(row["sum"]["requests"] or 0)
        by_day[day][script] += requests
        if day.startswith(this_month):
            month[script] += requests
            errors[script] += int(row["sum"].get("errors") or 0)
    return {"days": [{"date": day, "scripts": dict(by_day[day])} for day in sorted(by_day)],
            "month": dict(month), "errors": dict(errors), "through": int(now)}


# Website traffic from Cloudflare Web Analytics, which Cloudflare adds to the site's pages (site/build.py
# lets its script run). It counts without cookies and keeps no IP addresses; we only get these totals.
# A page view is one page opened; a visit is a page view that came from another site or was typed in.
SITE_HOST = "wowgoldscout.com"
TRAFFIC_LIST = 25
SITE_TRAFFIC_QUERY = """
query ($account: string!) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      hosts: rumPageloadEventsAdaptiveGroups(limit: 10, filter: %(every)s, orderBy: [count_DESC]) {
        count sum { visits } dimensions { requestHost } }
      days: rumPageloadEventsAdaptiveGroups(limit: 100, filter: %(site)s) {
        count sum { visits } dimensions { date } }
      pages: rumPageloadEventsAdaptiveGroups(limit: %(list)d, filter: %(site)s, orderBy: [count_DESC]) {
        count sum { visits } dimensions { requestPath } }
      referrers: rumPageloadEventsAdaptiveGroups(limit: %(list)d, filter: %(site)s, orderBy: [sum_visits_DESC]) {
        count sum { visits } dimensions { refererHost } }
      countries: rumPageloadEventsAdaptiveGroups(limit: %(list)d, filter: %(site)s, orderBy: [sum_visits_DESC]) {
        count sum { visits } dimensions { countryName } }
      devices: rumPageloadEventsAdaptiveGroups(limit: 10, filter: %(site)s, orderBy: [sum_visits_DESC]) {
        count sum { visits } dimensions { deviceType } }
    }
  }
}
"""


def site_traffic(token, account, now, days=30, post=None, host=SITE_HOST):
    """The website's last days of traffic: {"days": [{"date", "views", "visits"}] (every day, oldest first),
    "pages": [{"path", "views", "visits"}], "referrers": [{"host", "visits"}], "countries": [{"name",
    "visits"}], "devices": [{"name", "visits"}], "hosts": [{"host", "views"}], "host", "through"}."""
    end = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    start = (end - datetime.timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    window = "datetime_geq: %s, datetime_leq: %s" % (json.dumps(start.strftime("%Y-%m-%dT%H:%M:%SZ")),
                                                      json.dumps(end.strftime("%Y-%m-%dT%H:%M:%SZ")))
    query = SITE_TRAFFIC_QUERY % {"every": "{%s}" % window, "list": TRAFFIC_LIST,
                                  "site": "{%s, requestHost: %s}" % (window, json.dumps(host))}
    data = graphql(token, query, {"account": account}, post)

    def rows(alias, dimension):
        for row in data.get(alias) or []:
            yield ((row.get("dimensions") or {}).get(dimension) or "", int(row.get("count") or 0),
                   int((row.get("sum") or {}).get("visits") or 0))

    by_day = {day: (views, visits) for day, views, visits in rows("days", "date")}
    every_day = [(start + datetime.timedelta(days=n)).date().isoformat() for n in range(days)]
    return {
        "host": host, "through": int(now),
        "days": [{"date": day, "views": by_day.get(day, (0, 0))[0], "visits": by_day.get(day, (0, 0))[1]}
                 for day in every_day],
        "pages": [{"path": path or "/", "views": views, "visits": visits}
                  for path, views, visits in rows("pages", "requestPath")],
        # Visits from the site's own pages are clicks within it, not arrivals; "" is typed in or unknown.
        "referrers": [{"host": name, "visits": visits} for name, _, visits in rows("referrers", "refererHost")
                      if visits and name != host],
        "countries": [{"name": name or "Unknown", "visits": visits}
                      for name, _, visits in rows("countries", "countryName") if visits],
        "devices": [{"name": name or "unknown", "visits": visits}
                    for name, _, visits in rows("devices", "deviceType") if visits],
        "hosts": [{"host": name, "views": views} for name, views, _ in rows("hosts", "requestHost")],
    }


def token_account(token, get=None):
    """The account ID the analytics token belongs to, when it can see exactly one
    account (Cloudflare lists the accounts a token has access to), else None."""
    try:
        reply = (get or get_json)("https://api.cloudflare.com/client/v4/accounts?per_page=5",
                                  {"Authorization": "Bearer " + token})
    except Exception:
        return None
    accounts = reply.get("result") or [] if reply.get("success") else []
    return accounts[0].get("id") if len(accounts) == 1 else None


def request_counts(now, attempt, environ=os.environ, fetch=None, lookup=None, name="Cloudflare analytics"):
    """worker_requests() for the dashboard, or why there are none: {"missing": [...]}
    when the workflow doesn't pass the token or account ID, {"error": "..."} when
    Cloudflare refuses (also a problem, through attempt). Without CLOUDFLARE_ACCOUNT_ID,
    the token's own account is used when it has just one."""
    token, account = environ.get("CLOUDFLARE_ANALYTICS_TOKEN"), environ.get("CLOUDFLARE_ACCOUNT_ID")
    if token and not account:
        account = (lookup or token_account)(token)
    missing = [name for name, value in (("the CLOUDFLARE_ANALYTICS_TOKEN secret", token),
                                        ("the CLOUDFLARE_ACCOUNT_ID variable", account)) if not value]
    if missing:
        return {"missing": missing}
    failure = []

    def counts():
        try:
            return (fetch or worker_requests)(token, account, now)
        except Exception as error:
            failure.append(str(error))
            raise

    return attempt(name, counts) or {"error": failure[0] if failure else "no reply"}


def github(path):
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return get_json("https://api.github.com/repos/%s%s" % (REPO, path), headers)


# -- pieces (pure, tested) -------------------------------------------------------
def day_of(unix):
    return datetime.datetime.fromtimestamp(unix, datetime.timezone.utc).date()


def growth(installs, now, days=30):
    """Daily new players, activity windows, quiet installs and weekly cohorts."""
    today = day_of(now)
    daily = []
    for back in range(days - 1, -1, -1):
        day = today - datetime.timedelta(days=back)
        daily.append([day.isoformat(), sum(1 for i in installs if day_of(i["created_at"]) == day)])
    cohorts = defaultdict(lambda: {"joined": 0, "after7": 0, "after14": 0, "after28": 0, "eligible7": 0,
                                   "eligible14": 0, "eligible28": 0})
    for i in installs:
        start = day_of(i["created_at"])
        week = (start - datetime.timedelta(days=start.weekday())).isoformat()
        cohort = cohorts[week]
        cohort["joined"] += 1
        kept = i["updated_at"] - i["created_at"]
        for span in (7, 14, 28):
            if now - i["created_at"] >= span * DAY:   # only installs old enough to tell
                cohort["eligible%d" % span] += 1
                cohort["after%d" % span] += kept >= span * DAY
    return {
        "daily_new": daily,
        "active": {"d1": sum(1 for i in installs if now - i["updated_at"] <= DAY),
                   "d7": sum(1 for i in installs if now - i["updated_at"] <= 7 * DAY),
                   "d30": sum(1 for i in installs if now - i["updated_at"] <= 30 * DAY)},
        "quiet14": sum(1 for i in installs if now - i["updated_at"] > 14 * DAY),
        "uploads": sum(i["uploads"] for i in installs),
        "cohorts": [dict(week=week, **values) for week, values in sorted(cohorts.items())][-12:],
    }


def coverage(results, merged, prices=None):
    """Where the community data is thin: by level bracket and zone, mobs close
    to good confidence, and valuable reagents with few good sources."""
    data = data_pages.Dataset(results, merged)
    brackets = {label: {"label": "%d-%d" % label, "mobs": 0, "good": 0, "kills": 0}
                for label in data_pages.BRACKETS}
    zones = {}
    for npc, entry in merged.items():
        attempts = entry["k"] + entry["p"]
        mid = (entry["lmin"] + entry["lmax"]) / 2 if entry["lmin"] else 0
        for low, high in data_pages.BRACKETS:
            if low <= mid <= high or (mid > high and (low, high) == data_pages.BRACKETS[-1]):
                row = brackets[(low, high)]
                row["mobs"] += 1
                row["good"] += attempts >= GOOD
                row["kills"] += entry["k"]
                break
        maps = entry["maps"]
        if maps:
            map_id = max(maps.items(), key=lambda pair: (pair[1][2], pair[0]))[0]
            name = data.map_names.get(map_id, "Map %d" % map_id)
            zone = zones.setdefault(name, {"name": name, "mobs": 0, "good": 0, "kills": 0})
            zone["mobs"] += 1
            zone["good"] += attempts >= GOOD
            zone["kills"] += entry["k"]

    def mob_row(npc, entry):
        names = entry["names"]
        levels = "" if not entry["lmin"] else (str(entry["lmin"]) if entry["lmin"] == entry["lmax"]
                                               else "%d-%d" % (entry["lmin"], entry["lmax"]))
        maps = entry["maps"]
        zone = ""
        if maps:
            map_id = max(maps.items(), key=lambda pair: (pair[1][2], pair[0]))[0]
            zone = data.map_names.get(map_id, "")
        return {"npc": npc, "name": max(names.items(), key=lambda p: (p[1], p[0]))[0] if names else "Mob %d" % npc,
                "levels": levels, "zone": zone, "kills": entry["k"], "picks": entry["p"],
                "attempts": entry["k"] + entry["p"]}

    rows = [mob_row(npc, entry) for npc, entry in merged.items()]
    close = sorted((r for r in rows if 0 < r["attempts"] < GOOD), key=lambda r: (-r["attempts"], r["name"]))
    top = sorted(rows, key=lambda r: (-r["attempts"], r["name"]))

    reagents = []
    for item, sources in data.reagent_sources.items():
        good = [s for s in sources if data.mobs[s[0]]["k"] >= GOOD]
        price = (prices or {}).get(str(item))
        reagents.append({"item": item, "name": data.item_name(item), "sources": len(sources),
                         "good_sources": len(good), "best_rate": round(sources[0][1], 4) if sources else 0,
                         "price": price[0] if price else None, "listed": price[1] if price else None})
    reagents.sort(key=lambda r: (r["good_sources"] >= 2, -(r["price"] or 0), r["name"]))
    return {
        "mobs_seen": len(merged), "mobs_shown": len(data.mobs),
        "mobs_good": sum(1 for e in merged.values() if e["k"] + e["p"] >= GOOD),
        "kills": sum(e["k"] for e in merged.values()), "picks": sum(e["p"] for e in merged.values()),
        "brackets": list(brackets.values()),
        "zones": sorted(zones.values(), key=lambda z: (-z["kills"], z["name"])),
        "close_to_good": close[:LISTS], "top_mobs": top[:LISTS], "thin_reagents": reagents[:LISTS],
    }


def no_machine(runs, jobs_of, now):
    """When the latest run failed only because GitHub had no machine free for a job (it gives up on a Mac after 15
    minutes): {"jobs": their names, "since": when the first run in a row went without, "failed": the run where one
    of those jobs last really failed, if it hasn't passed since}. None when the latest run is fine, unfinished or
    really failed. runs come newest first; jobs_of(run) is asked for no more than a day of them."""
    latest = runs[0] if runs else None
    if not latest or latest.get("status") != "completed" or latest.get("conclusion") != "failure":
        return None
    bad = [job for job in jobs_of(latest) if job["conclusion"] not in ("success", "skipped")]
    if not bad or not all(wait_for_tests.no_runner(job) for job in bad):
        return None
    out = {"jobs": sorted(job["name"] for job in bad), "since": parse_time(latest["created_at"]), "failed": None}
    waiting = set(out["jobs"])
    for run in runs[1:]:
        if run.get("head_branch") != latest.get("head_branch") or run.get("status") != "completed":
            continue
        if run.get("conclusion") == "success" or now - out["since"] >= DAY:
            break
        for job in jobs_of(run):
            if job["name"] not in waiting or wait_for_tests.no_runner(job):
                continue
            if job["conclusion"] == "success":
                waiting.discard(job["name"])
            elif job["conclusion"] not in ("cancelled", "skipped"):
                out["failed"] = run.get("html_url")
                return out
        if not waiting:
            break
        out["since"] = parse_time(run["created_at"])
    return out


def workflow_health(runs_by_workflow, now, no_machines=None):
    """Latest run and the last 24 hours, per workflow. no_machines is no_machine() per workflow file."""
    out = []
    for file, name, expected in WORKFLOWS:
        runs = runs_by_workflow.get(file, [])
        recent = [r for r in runs if now - parse_time(r["created_at"]) <= DAY]
        latest = runs[0] if runs else None
        out.append({
            "file": file, "name": name, "expected_24h": expected,
            "runs_24h": len(recent),
            "success_24h": sum(1 for r in recent if r.get("conclusion") == "success"),
            "by_event_24h": dict(sorted(count_by(recent, "event").items())),
            "latest": None if not latest else {
                "status": latest.get("status"), "conclusion": latest.get("conclusion"),
                "event": latest.get("event"), "created": parse_time(latest["created_at"]),
                "url": latest.get("html_url"), "no_machine": (no_machines or {}).get(file)},
        })
    return out


def count_by(rows, key):
    counts = defaultdict(int)
    for row in rows:
        counts[row.get(key) or "?"] += 1
    return counts


def parse_time(text):
    return int(datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def downloads(releases):
    out = []
    for release in releases[:10]:
        assets = {a["name"]: a.get("download_count", 0) for a in release.get("assets", [])}
        out.append({"tag": release.get("tag_name"), "published": parse_time(release["published_at"])
                    if release.get("published_at") else None,
                    "exe": sum(n for name, n in assets.items() if name.lower().endswith(".exe")),
                    "mac": sum(n for name, n in assets.items() if name == "GoldScoutCompanion-macOS.zip"),
                    "zip": sum(n for name, n in assets.items()
                               if name.lower().endswith(".zip") and name != "GoldScoutCompanion-macOS.zip")})
    return out


def latest_release(releases):
    """The newest published release, as {"tag", "published"}, or None."""
    published = [r for r in releases if r.get("published_at") and not r.get("draft") and not r.get("prerelease")]
    if not published:
        return None
    newest = max(published, key=lambda r: parse_time(r["published_at"]))
    return {"tag": newest.get("tag_name"), "published": parse_time(newest["published_at"])}


def held_release(releases, latest_tag):
    """The newest release while players can't get it all, for the dashboard and the Discord alerts
    (server/src/alerts.js): it lacks a companion app, or isn't GitHub's Latest release (latest_tag), which the
    download links and the companion's updater use (tools/latest_release.py). None when all is well."""
    release = latest_flag.newest(releases)
    if not release:
        return None
    lacks = latest_flag.missing(release)
    if not lacks and release["tag_name"] == latest_tag:
        return None
    return {"tag": release["tag_name"], "published": parse_time(release["published_at"]), "latest": latest_tag,
            "missing": lacks}


def data_release(latest, commits):
    """Whether community data on main is waiting for a release, for the Discord alerts (server/src/alerts.js):
    the latest release and when the oldest change to GoldScout/Data_Community.lua since it was committed
    (commits: GitHub's list for that file since the release), or None if there is none."""
    times = [parse_time(c["commit"]["committer"]["date"]) for c in commits
             if c.get("commit", {}).get("committer", {}).get("date")]
    waiting = [t for t in times if t > latest["published"]]
    return {"latest": latest["tag"], "published": latest["published"], "waiting_since": min(waiting) if waiting else None}


def stored_export(install, folder=ROOT / "data" / "submissions"):
    """An install's export as the data merge stored it (data/submissions/c-<install>.txt), or "" (held,
    rejected, or not merged yet)."""
    path = folder / ("c-%s.txt" % install)
    if not install.isalnum() or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


# -- building ------------------------------------------------------------------
def build(now, api, admin, mine):
    snapshot = {"generated": now, "problems": []}

    def attempt(name, fn):
        try:
            return fn()
        except Exception as error:   # one source failing shouldn't sink the rest
            snapshot["problems"].append("%s: %s" % (name, error))
            return None

    # Every install without its export (the server's ?bodies=0), each export read from the copy the data merge
    # keeps in data/submissions/, so this doesn't download every player's export every hour.
    uploads = attempt("upload server", lambda: get_json(
        api + "/v1/uploads?bodies=0", {"Authorization": "Bearer " + admin})["uploads"]) or []
    for upload in uploads:
        if "body" not in upload:
            upload["body"] = stored_export(upload.get("install_id", ""))
    installs = [u for u in uploads if "created_at" in u]
    def export_version(body):
        match = re.match(r"GoldScout-export (\d+)\^", body or "")
        return match.group(1) if match else ""
    rows = [dict(u, version=export_version(u.get("body"))) for u in installs]
    players = stats.player_rows(rows, mine)
    snapshot["players"] = players
    snapshot["growth"] = growth(installs, now)
    snapshot["mine"] = sum(1 for i in installs if i["install_id"] in mine)
    snapshot["versions"] = dict(sorted(count_by([{"c": p["client"]} for p in players], "c").items()))
    snapshot["export_versions"] = dict(sorted(count_by(rows, "version").items()))

    listing = attempt("prices", lambda: get_json(api + "/v1/prices")) or {}
    mapped = sorted((h for h in listing.get("houses", []) if h.get("ruleset") and h.get("items")
                     and h.get("region") == "us"), key=lambda h: -h["items"])
    prices = None
    if mapped:
        house = mapped[0]
        snapshot["price_house"] = {"house": house["house"], "ruleset": house.get("rulesetName"),
                                   "faction": house["faction"], "snapshot": house["snapshot"]}
        prices = attempt("house prices", lambda: get_json(
            "%s/v1/prices/%s/%d" % (api, house["region"], house["house"])).get("prices"))
    results = merge_data.load(ROOT / "data" / "submissions")
    merged = merge_data.merge([r.mobs for r in results], data_pages.PLAYER_CAP)
    snapshot["community"] = dict(coverage(results, merged, prices), contributors=len(results))

    releases = attempt("releases", lambda: github("/releases?per_page=10")) or []
    snapshot["downloads"] = downloads(releases)
    marked = attempt("latest release", lambda: github("/releases/latest"))
    if marked:
        snapshot["held_release"] = held_release(releases, marked.get("tag_name"))
    latest = latest_release(releases)
    if latest:
        since = datetime.datetime.fromtimestamp(latest["published"], datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        commits = attempt("data commits", lambda: github(
            "/commits?sha=main&path=GoldScout/Data_Community.lua&per_page=100&since=" + since))
        if commits is not None:
            snapshot["data_release"] = data_release(latest, commits)
    issues = attempt("share form", lambda: stats.github_issues())
    if issues is not None:
        snapshot["form"] = stats.summarize_issues(issues, {stats.MAINTAINER})
    runs = {}
    for file, _, _ in WORKFLOWS:
        found = attempt("workflow " + file, lambda f=file: github(
            "/actions/workflows/%s/runs?per_page=100" % f).get("workflow_runs", []))
        runs[file] = found or []
    # If the jobs can't be read, the run counts as failed, as it did before.
    no_machines = {file: attempt("jobs of " + file, lambda r=found: no_machine(r, lambda run: github(
        "/actions/runs/%d/jobs?per_page=100" % run["id"])["jobs"], now)) for file, found in runs.items()}
    snapshot["workflows"] = workflow_health(runs, now, no_machines)
    snapshot["requests"] = request_counts(now, attempt)
    snapshot["traffic"] = request_counts(now, attempt, fetch=site_traffic, name="Cloudflare web analytics")
    pulls = attempt("data pull request", lambda: github(
        "/pulls?state=open&head=%s:data/community-update" % REPO.split("/")[0])) or []
    snapshot["data_pr"] = data_pull(pulls[0]) if pulls else None
    snapshot["held_uploads"] = held_uploads(os.environ)
    return snapshot


def held_uploads(environ):
    """Companion uploads this merge run held for review (DATA_HELD, from data-merge.yml), and the run whose summary
    lists them, for the Discord alert; None outside that workflow."""
    held = environ.get("DATA_HELD", "")
    if not held.isdigit():
        return None
    return {"count": int(held), "url": environ.get("DATA_RUN_URL") or None}


def data_pull(pull):
    """The open community data pull request, for the dashboard and the Discord alerts (server/src/alerts.js):
    when it opened, and how many uploads its body (tools/data_bot.py) says are held for review or were
    rejected, either of which stops it merging itself. Counts only, never install IDs."""
    body = pull.get("body") or ""
    held = 0
    if "Held back for review" in body:
        held = sum(1 for line in body.split("Held back for review", 1)[1].splitlines() if line.startswith("- `"))
    rejected = re.search(r"^(\d+) upload\(s\) failed validation", body, re.M)
    return {"number": pull["number"], "url": pull["html_url"], "created": parse_time(pull["created_at"]),
            "updated": parse_time(pull["updated_at"]), "held": held,
            "rejected": int(rejected.group(1)) if rejected else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--print", action="store_true", help="print the statistics instead of sending them")
    args = parser.parse_args()
    api = (os.environ.get("GOLDSCOUT_API_URL") or DEFAULT_API).rstrip("/")
    admin = os.environ.get("GOLDSCOUT_API_ADMIN", "")
    if not admin:
        raise SystemExit("GOLDSCOUT_API_ADMIN isn't set.")
    mine = {i.strip() for i in os.environ.get("GOLDSCOUT_MY_INSTALLS", "").split(",") if i.strip()}
    snapshot = build(int(time.time()), api, admin, mine)
    body = json.dumps(snapshot, separators=(",", ":"), sort_keys=True)
    if args.print:
        print(json.dumps(snapshot, indent=2, sort_keys=True))
        return
    reply = get_json(api + "/v1/admin/stats", {"Authorization": "Bearer " + admin,
                                               "Content-Type": "application/json"},
                     body.encode("utf-8"), "PUT")
    print("Dashboard statistics: %s (%d KB, %d problem(s))" % (reply.get("status"), len(body) // 1024,
                                                              len(snapshot["problems"])))
    for problem in snapshot["problems"]:
        print("  " + problem)


if __name__ == "__main__":
    main()
