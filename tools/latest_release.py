#!/usr/bin/env python3
"""Keeps GitHub's "Latest" release one that has both companion apps.

The website's and READMEs' download links (releases/latest/download/...) and
the companion's updater (companion/updater.py) all read the Latest release. A
release is published before its apps are built, and sometimes GitHub has no
macOS runner to build one, so a new release only becomes Latest once
GoldScoutCompanion.exe and GoldScoutCompanion-macOS.zip are both attached.
Until then the links and the updater stay on the last complete release.

  python tools/latest_release.py hold vX.Y.Z [NOTES.md]
      Creates the release, not as Latest, if it isn't there yet (the packager
      then fills it in). If Latest lacks an app, makes the newest complete
      release Latest instead. The release workflow runs this around packaging.

  python tools/latest_release.py promote vX.Y.Z
      Makes the release Latest, if it has both apps and companion.json and
      Latest isn't already newer. The release workflow's last job; fails if one
      of them is missing.

  python tools/latest_release.py retry
      When the newest release lacks an app, runs that companion job (and the
      jobs that wait for it) again: up to MAX_ATTEMPTS runs in all, in the
      release's first day. The hourly data merge runs this.

Each release also carries companion.json, the companion's own version. A
release whose companion code hasn't changed has the same apps as the one before
(tools/companion_release.py), and that file is what stops the updater offering
them again after every update. So a release without it never becomes Latest.

Needs the gh command line tool and GH_TOKEN (contents: write; for retry,
actions: write).
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

REPO = os.environ.get("GITHUB_REPOSITORY", "Alkhara/GoldScout-WoW")
APPS = {"Windows": "GoldScoutCompanion.exe", "Mac": "GoldScoutCompanion-macOS.zip"}
VERSION_FILE = "companion.json"   # the companion's own version (tools/companion_release.py)
COMPANION_JOBS = {"Windows": "companion", "Mac": "companion-mac"}   # their names in release.yml
MAX_ATTEMPTS = 4
RETRY_FOR = 86400


def gh(*args):
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise RuntimeError("gh %s: %s" % (" ".join(args[:3]), done.stderr.strip()))
    return done.stdout


def api(path):
    return json.loads(gh("api", "repos/%s/%s" % (REPO, path)))


# -- decisions (pure, tested) ----------------------------------------------------
def version(tag):
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(int(part) for part in match.groups()) if match else None


def missing(release):
    """The systems whose companion app isn't (fully) uploaded to this release: [], ["Mac"], ..."""
    there = {a["name"] for a in release.get("assets") or [] if a.get("state", "uploaded") == "uploaded"}
    return [system for system, name in APPS.items() if name not in there]


def newest(releases):
    """The published release with the highest version, or None."""
    published = [r for r in releases if version(r.get("tag_name")) and not r.get("draft") and not r.get("prerelease")]
    return max(published, key=lambda r: version(r["tag_name"]), default=None)


def fallback(releases, latest):
    """The tag that should be Latest instead, when Latest lacks an app; None to leave it."""
    if latest and not missing(latest):
        return None
    complete = newest([r for r in releases if not missing(r)])
    return complete["tag_name"] if complete else None


def should_promote(release, latest):
    """Whether a complete release becomes Latest: not when Latest is a newer complete one."""
    if not latest or missing(latest):
        return True
    return (version(latest["tag_name"]) or (0,)) < version(release["tag_name"])


def job_to_retry(run, jobs, lacks, published, now):
    """The companion job to run again for a release that lacks these apps, or None. One at a time (GitHub re-runs
    one job or all failed ones, and a job that got no runner ends as cancelled, not failed). Never when packaging
    itself failed: running that again could upload the addon to CurseForge twice."""
    if not run or run["status"] != "completed" or run.get("run_attempt", 1) >= MAX_ATTEMPTS \
            or now - published >= RETRY_FOR:
        return None
    by_name = {job["name"]: job for job in jobs}
    if by_name.get("release", {}).get("conclusion") != "success":
        return None
    return next((by_name[COMPANION_JOBS[system]] for system in lacks if COMPANION_JOBS[system] in by_name), None)


# -- commands --------------------------------------------------------------------
def current_latest():
    try:
        return api("releases/latest")
    except RuntimeError as error:
        if "HTTP 404" in str(error):   # no Latest release at all
            return None
        raise


def make_latest(tag):
    gh("release", "edit", tag, "--repo", REPO, "--latest")
    print("%s is now the Latest release." % tag)


def hold(tag, notes=None):
    releases = api("releases?per_page=100")
    if not any(r["tag_name"] == tag for r in releases):
        gh("release", "create", tag, "--repo", REPO, "--verify-tag", "--latest=false", "--title", tag,
           *(["--notes-file", notes] if notes else ["--notes", ""]))
        print("Created %s; it becomes Latest once both companion apps are attached." % tag)
    latest = current_latest()
    better = fallback(releases, latest)
    if better:
        make_latest(better)
    else:
        print("Latest stays %s." % (latest["tag_name"] if latest else "unset: no release has both companion apps"))


def promote(tag):
    release = api("releases/tags/" + tag)
    lacks = missing(release)
    if lacks:
        sys.exit("%s has no %s companion, so it doesn't become Latest." % (tag, " or ".join(lacks)))
    if VERSION_FILE not in {a["name"] for a in release["assets"]}:
        sys.exit("%s has no %s, so it doesn't become Latest: every companion would be offered it again and again."
                 % (tag, VERSION_FILE))
    latest = current_latest()
    if should_promote(release, latest):
        make_latest(tag)
    else:
        print("Latest stays %s." % latest["tag_name"])


def retry(now=None):
    now = time.time() if now is None else now
    release = newest(api("releases?per_page=20"))
    lacks = missing(release) if release else []
    if not lacks:
        print("The newest release has both companion apps.")
        return
    tag = release["tag_name"]
    published = datetime.datetime.fromisoformat(release["published_at"].replace("Z", "+00:00")).timestamp()
    runs = api("actions/workflows/release.yml/runs?per_page=30")["workflow_runs"]
    run = next((r for r in runs if r["head_branch"] == tag), None)
    jobs = api("actions/runs/%d/jobs?per_page=100" % run["id"])["jobs"] if run else []
    what = "%s has no %s companion" % (tag, " or ".join(lacks))
    job = job_to_retry(run, jobs, lacks, published, now)
    if not job:
        print(what + "; not building it again (still building, out of tries, or packaging failed).")
        return
    gh("api", "--method", "POST", "repos/%s/actions/jobs/%d/rerun" % (REPO, job["id"]))
    print("%s: running %s again (attempt %d of %d). %s" % (
        what, job["name"], run.get("run_attempt", 1) + 1, MAX_ATTEMPTS, run["html_url"]))


def main():
    args = sys.argv[1:]
    if args == ["retry"]:
        retry()
    elif len(args) in (2, 3) and args[0] == "hold" and version(args[1]):
        hold(*args[1:])
    elif len(args) == 2 and args[0] == "promote" and version(args[1]):
        promote(args[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
