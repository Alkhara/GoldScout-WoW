"""tools/wait_for_tests.py: the daily release waits for Tests, and runs a job again only when GitHub had no machine
for it (on 2026-12-22 the Mac job got none in most runs, so nothing was released). Runs against a small stand-in
for GitHub."""
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import wait_for_tests  # noqa: E402

COMMIT = "c95610bf2" + "0" * 31
MAC = "companion (macos-latest)"


def job(number, name, conclusion, ran=True):
    return {"id": number, "name": name, "conclusion": conclusion, "runner_name": "GitHub Actions 1" if ran else "",
            "steps": [{"name": "Run every test", "conclusion": conclusion}] if ran else []}


PASSED = [job(1, "test", "success"), job(2, "companion (windows-latest)", "success"), job(3, MAC, "success")]
NO_MAC = PASSED[:2] + [job(3, MAC, "cancelled", ran=False)]     # as GitHub reports it
MAC_FAILED = PASSED[:2] + [job(3, MAC, "failure")]


class GitHub:
    """Tests on one commit: `attempts` holds each attempt's (conclusion, jobs). An attempt takes 15 minutes, and
    GitHub shows a finished run as finished for one more minute after it's started again."""

    def __init__(self, *attempts, running=False, exists=True, errors=()):
        self.attempts, self.exists, self.errors = attempts, exists, list(errors)
        self.now, self.attempt, self.rerun = 0, 1, []
        self.shown_from, self.done_at = 0, 900 if running else 0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self, *args):
        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise RuntimeError(error)
        if args[:3] == ("api", "--method", "POST"):
            assert self.now >= self.done_at, "GitHub refuses to run a job again while the run is going"
            self.rerun.append(args[3].split(wait_for_tests.latest_release.REPO + "/", 1)[1])
            self.attempt += 1
            self.shown_from, self.done_at = self.now + 60, self.now + 960
            return ""
        path = args[1].split(wait_for_tests.latest_release.REPO + "/", 1)[1]
        shown = self.attempt if self.now >= self.shown_from else self.attempt - 1
        done = shown < self.attempt or self.now >= self.done_at
        conclusion, jobs = self.attempts[shown - 1]
        if "/workflows/tests.yml/runs" in path:
            assert "head_sha=" + COMMIT in path and "branch=main" in path, path
            run = {"id": 7, "status": "completed" if done else "in_progress", "run_attempt": shown,
                   "conclusion": conclusion if done else None, "html_url": "https://github.com/x/runs/7"}
            return json.dumps({"workflow_runs": [run] if self.exists else []})
        assert path.startswith("actions/runs/7/jobs"), path
        return json.dumps({"jobs": jobs})

    def wait(self):
        with mock.patch.object(wait_for_tests.latest_release, "gh", self), contextlib.redirect_stderr(io.StringIO()):
            return wait_for_tests.wait(COMMIT, clock=lambda: self.now, sleep=self.sleep)


class WaitTests(unittest.TestCase):
    def test_already_passed(self):
        github = GitHub(("success", PASSED))
        self.assertTrue(github.wait()[0])
        self.assertEqual((github.now, github.rerun), (0, []))

    def test_waits_while_running(self):
        github = GitHub(("success", PASSED), running=True)
        self.assertTrue(github.wait()[0])
        self.assertEqual(github.now, 900)

    def test_no_mac_free_runs_that_job_again(self):
        github = GitHub(("failure", NO_MAC), ("failure", NO_MAC), ("success", PASSED))
        passed, why = github.wait()
        self.assertTrue(passed)
        self.assertIn("attempt 3", why)
        self.assertEqual(github.rerun, ["actions/jobs/3/rerun"] * 2)

    def test_a_real_failure_stops_at_once(self):
        github = GitHub(("failure", MAC_FAILED))
        passed, why = github.wait()
        self.assertFalse(passed)
        self.assertIn(MAC + " failure", why)
        self.assertEqual((github.now, github.rerun), (0, []))

    def test_a_real_failure_beside_a_missing_mac_stops_too(self):
        github = GitHub(("failure", [job(1, "test", "failure")] + NO_MAC[1:]))
        self.assertFalse(github.wait()[0])
        self.assertFalse(github.rerun)

    def test_a_real_failure_on_a_later_try(self):
        github = GitHub(("failure", NO_MAC), ("failure", MAC_FAILED))
        self.assertFalse(github.wait()[0])
        self.assertEqual(len(github.rerun), 1)

    def test_a_job_stopped_partway_is_not_run_again(self):
        github = GitHub(("failure", PASSED[:2] + [job(3, MAC, "cancelled")]))    # it started, then hit its time limit
        self.assertFalse(github.wait()[0])
        self.assertFalse(github.rerun)

    def test_a_run_cancelled_by_hand_is_left_alone(self):
        github = GitHub(("cancelled", NO_MAC))
        self.assertFalse(github.wait()[0])
        self.assertFalse(github.rerun)

    def test_gives_up_in_time(self):
        github = GitHub(*[("failure", NO_MAC)] * wait_for_tests.MAX_ATTEMPTS, running=True)
        passed, why = github.wait()
        self.assertFalse(passed)
        self.assertIn("got no machine", why)
        self.assertEqual(len(github.rerun), wait_for_tests.MAX_ATTEMPTS - 1)
        self.assertLess(github.now, wait_for_tests.WAIT)

    def test_github_not_answering_for_a_moment(self):
        # The first look, and then the request to run the job again.
        github = GitHub(("failure", NO_MAC), ("success", PASSED), errors=["HTTP 522", None, None, "HTTP 502"])
        self.assertTrue(github.wait()[0])
        self.assertEqual(len(github.rerun), 1)

    def test_no_run_for_the_commit(self):
        github = GitHub(("success", PASSED), exists=False)
        passed, why = github.wait()
        self.assertFalse(passed)
        self.assertIn("no run yet", why)
        self.assertEqual(github.now, wait_for_tests.NO_RUN)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / ".github" / "workflows" / "data-release.yml").read_text(encoding="utf-8")

    def test_the_job_outlasts_the_wait(self):
        minutes = int(re.search(r"timeout-minutes: (\d+)", self.text).group(1))
        self.assertGreaterEqual(minutes * 60, wait_for_tests.WAIT + 600)

    def test_it_tags_the_commit_it_waited_for(self):
        self.assertIn('wait_for_tests.py "$head"', self.text)
        self.assertIn('echo "commit=$head"', self.text)
        self.assertRegex(self.text, r'git tag -a "\$TAG" .*"\$COMMIT"')
        self.assertIn("actions: write", self.text)


if __name__ == "__main__":
    unittest.main()
