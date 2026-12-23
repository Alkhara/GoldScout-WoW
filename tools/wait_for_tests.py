#!/usr/bin/env python3
"""Waits for the Tests workflow on one commit of main, for the daily release (data-release.yml).

  python tools/wait_for_tests.py COMMIT

Exits 0 once Tests passed on it, else 1. Its last line on stdout says why; progress goes to stderr.

When GitHub has no macOS runner free, it gives up on that job after 15 minutes and the whole run counts as
failed, though no test did (11 of 15 runs on 2026-12-22, so that day's release never went out). A job that
got no runner is run again here, up to MAX_ATTEMPTS runs in all. A job that started and failed never is: a
real failure ends the wait at once and still blocks the release.

Needs the gh command line tool and GH_TOKEN (actions: write).
"""
import re
import sys
import time

import latest_release

MAX_ATTEMPTS = 4
WAIT = 70 * 60      # four tries at 15 minutes each, and a full run of the Mac job; data-release.yml allows 85
NO_RUN = 10 * 60    # the data merge starts Tests seconds after merging
POLL = 30


# -- decisions (pure, tested) ----------------------------------------------------
def no_runner(job):
    """Whether GitHub gave up on this job before any machine took it."""
    return job["conclusion"] in ("cancelled", "failure") and not job.get("runner_name") and not job.get("steps")


def job_to_retry(run, jobs):
    """The job to run again on a finished run that didn't pass, or None when a test really failed or it's out of
    tries. A run someone cancelled ends as cancelled, not failure, and is left alone."""
    if run["conclusion"] != "failure" or run.get("run_attempt", 1) >= MAX_ATTEMPTS:
        return None
    bad = [job for job in jobs if job["conclusion"] not in ("success", "skipped")]
    return bad[0] if bad and all(no_runner(job) for job in bad) else None


# -- waiting ---------------------------------------------------------------------
def wait(commit, clock=time.monotonic, sleep=time.sleep):
    """(whether Tests passed on the commit, why)."""
    short, start = commit[:7], clock()
    retried = 0         # the attempt last run again: GitHub can show it as finished for a moment longer
    run, state = None, "no run yet"
    while True:
        try:
            runs = latest_release.api("actions/workflows/tests.yml/runs?branch=main&head_sha=%s&per_page=5"
                                      % commit)["workflow_runs"]
            run = runs[0] if runs else None
            attempt = run.get("run_attempt", 1) if run else 0
            if run and run["status"] != "completed":
                state = "still running (attempt %d)" % attempt
            elif run and attempt > retried:
                if run["conclusion"] == "success":
                    return True, "Tests passed on %s (attempt %d)." % (short, attempt)
                jobs = latest_release.api("actions/runs/%d/jobs?per_page=100" % run["id"])["jobs"]
                job = job_to_retry(run, jobs)
                if not job:
                    bad = ["%s %s" % (j["name"], "got no machine" if no_runner(j) else j["conclusion"])
                           for j in jobs if j["conclusion"] not in ("success", "skipped")]
                    return False, "Tests ended as %s on %s after %d attempt%s (%s). %s" % (
                        run["conclusion"], short, attempt, "" if attempt == 1 else "s",
                        ", ".join(bad) or "no failed job", run["html_url"])
                latest_release.gh("api", "--method", "POST",
                                  "repos/%s/actions/jobs/%d/rerun" % (latest_release.REPO, job["id"]))
                retried = attempt
                state = "%s got no machine; running it again (attempt %d of %d)" % (
                    job["name"], attempt + 1, MAX_ATTEMPTS)
        except RuntimeError as error:       # GitHub not answering for a moment: try again
            state = str(error)
        print("Tests on %s: %s" % (short, state), file=sys.stderr, flush=True)
        waited = clock() - start
        if waited >= (WAIT if run else NO_RUN):
            return False, "Tests hadn't finished on %s after %d minutes (%s)." % (short, waited // 60, state)
        sleep(POLL)


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9a-f]{40}", sys.argv[1]):
        sys.exit(__doc__)
    passed, why = wait(sys.argv[1])
    print(why)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
