"""tools/latest_release.py: GitHub's Latest release always has both companion apps, so the download links and the
updater never point at a release whose Windows or Mac build didn't happen. Runs its commands against a small
stand-in for GitHub."""
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
sys.path.insert(0, str(ROOT / "tools"))

import latest_release  # noqa: E402
import updater  # noqa: E402

EXE, ZIP, NOTE = updater.WINDOWS_ASSET, updater.MAC_ASSET, updater.VERSION_FILE
PUBLISHED = "2026-12-20T15:10:00Z"
PUBLISHED_UNIX = 1797779400
HOUR = 3600


def release(tag, *names, **fields):
    return dict({"tag_name": tag, "draft": False, "prerelease": False, "published_at": PUBLISHED,
                 "assets": [{"name": name, "state": "uploaded"} for name in names]}, **fields)


class GitHub:
    """Answers the gh commands latest_release.py runs."""

    def __init__(self, releases, latest, runs=(), jobs=()):
        self.releases, self.latest, self.runs, self.jobs = releases, latest, list(runs), list(jobs)
        self.rerun = []

    def find(self, tag):
        return next(r for r in self.releases if r["tag_name"] == tag)

    def __call__(self, *args):
        if args[:3] == ("api", "--method", "POST"):
            self.rerun.append(args[3].split(latest_release.REPO + "/", 1)[1])
            return ""
        if args[0] == "api":
            path = args[1].split(latest_release.REPO + "/", 1)[1]
            if path == "releases/latest":
                if not self.latest:
                    raise RuntimeError("gh api: Not Found (HTTP 404)")
                return json.dumps(self.find(self.latest))
            if path.startswith("releases/tags/"):
                return json.dumps(self.find(path.rsplit("/", 1)[1]))
            if path.startswith("releases?"):
                return json.dumps(self.releases)
            if "/workflows/release.yml/runs" in path:
                return json.dumps({"workflow_runs": self.runs})
            if path.startswith("actions/runs/"):
                return json.dumps({"jobs": self.jobs})
        if args[:2] == ("release", "create"):
            assert "--latest=false" in args and "--verify-tag" in args
            self.releases.insert(0, release(args[2]))
            return ""
        if args[:2] == ("release", "edit") and args[-1] == "--latest":
            self.latest = args[2]
            return ""
        raise AssertionError(args)

    def run(self, command, *args, **kwargs):
        out = io.StringIO()
        with mock.patch.object(latest_release, "gh", self), contextlib.redirect_stdout(out):
            getattr(latest_release, command)(*args, **kwargs)
        return out.getvalue()


class LatestTests(unittest.TestCase):
    def test_the_same_files_as_the_updater(self):
        self.assertEqual(latest_release.APPS, {"Windows": updater.WINDOWS_ASSET, "Mac": updater.MAC_ASSET})
        self.assertEqual(latest_release.VERSION_FILE, updater.VERSION_FILE)

    def test_a_new_release_waits_for_both_apps(self):
        github = GitHub([release("v0.12.9", EXE, ZIP)], "v0.12.9")
        github.run("hold", "v0.12.10", "RELEASE_NOTES.md")
        self.assertEqual(github.latest, "v0.12.9")
        github.find("v0.12.10")["assets"] = release("", EXE)["assets"]
        with self.assertRaises(SystemExit) as stopped:      # no Mac app: the job fails and Latest doesn't move
            github.run("promote", "v0.12.10")
        self.assertIn("no Mac companion", str(stopped.exception))
        self.assertEqual(github.latest, "v0.12.9")
        github.find("v0.12.10")["assets"] = release("", EXE, ZIP)["assets"]
        with self.assertRaises(SystemExit) as stopped:      # nor without the companion's own version
            github.run("promote", "v0.12.10")
        self.assertIn(NOTE, str(stopped.exception))
        self.assertEqual(github.latest, "v0.12.9")
        github.find("v0.12.10")["assets"] = release("", EXE, ZIP, NOTE)["assets"]
        github.run("promote", "v0.12.10")
        self.assertEqual(github.latest, "v0.12.10")         # 10 is newer than 9

    def test_hold_steps_back_from_an_incomplete_latest(self):
        # The packager made it Latest after all, or it was from before this tool: v0.12.113 on 2026-12-21.
        github = GitHub([release("v0.12.113", EXE), release("v0.12.112", EXE), release("v0.12.111", EXE, ZIP),
                         release("v0.12.110", EXE, ZIP)], "v0.12.113")
        github.run("hold", "v0.12.113")
        self.assertEqual(github.latest, "v0.12.111")
        self.assertEqual(len(github.releases), 4)           # already there: not created again

    def test_hold_leaves_a_complete_latest_alone(self):
        # The maintainer went back to an older release by hand.
        github = GitHub([release("v0.12.111", EXE, ZIP), release("v0.12.110", EXE, ZIP)], "v0.12.110")
        github.run("hold", "v0.12.112", "RELEASE_NOTES.md")
        self.assertEqual(github.latest, "v0.12.110")

    def test_hold_without_any_complete_release(self):
        github = GitHub([], None)
        github.run("hold", "v0.1.0", "RELEASE_NOTES.md")
        self.assertIsNone(github.latest)

    def test_an_older_release_finishing_late_isnt_promoted(self):
        github = GitHub([release("v0.12.10", EXE, ZIP), release("v0.12.9", EXE, ZIP, NOTE)], "v0.12.10")
        github.run("promote", "v0.12.9")
        self.assertEqual(github.latest, "v0.12.10")

    def test_drafts_prereleases_and_unfinished_uploads_dont_count(self):
        half = release("v0.12.12", EXE, ZIP)
        half["assets"][1]["state"] = "starter"
        releases = [half, release("v0.12.13", EXE, ZIP, draft=True), release("v0.12.14", EXE, ZIP, prerelease=True),
                    release("v0.12.11", EXE, ZIP)]
        self.assertEqual(latest_release.missing(half), ["Mac"])
        self.assertEqual(latest_release.fallback(releases, half), "v0.12.11")

    def test_mac_users_arent_offered_an_update_they_cant_finish(self):
        """An app kept from v0.12.111 on v0.12.113 is still v0.12.111 once installed. Without companion.json it would
        be offered v0.12.113 again after every update."""
        def offered(latest, tag, names, companion=None):
            assets = [{"name": n, "size": 1, "browser_download_url": "https://example/" + n,
                       "digest": "sha256:" + "0" * 64} for n in names]
            found = updater.check(latest, asset_name=updater.MAC_ASSET, fetch=lambda url, version: (
                {"version": companion} if url.endswith(NOTE) else {"tag_name": tag, "assets": assets}))
            return found and found.version
        self.assertEqual(offered("0.12.111", "v0.12.113", [EXE, ZIP]), "0.12.113")   # the loop
        self.assertIsNone(offered("0.12.111", "v0.12.113", [EXE, ZIP, NOTE], "0.12.111"))        # and its end
        self.assertEqual(offered("0.12.110", "v0.12.113", [EXE, ZIP, NOTE], "0.12.111"), "0.12.111")
        self.assertIsNone(offered("0.12.111", "v0.12.111", [EXE, ZIP]))              # held back
        self.assertIsNone(offered("0.12.113", "v0.12.111", [EXE, ZIP]))              # never a downgrade


class RetryTests(unittest.TestCase):
    RUN = {"id": 7, "head_branch": "v0.12.113", "status": "completed", "conclusion": "failure", "run_attempt": 1,
           "html_url": "https://github.com/x/runs/7"}

    def jobs(self, **results):
        # As on 2026-12-21: a job that never got a runner ends as cancelled.
        results = dict({"release": "success", "companion": "success", "companion-mac": "cancelled"},
                       **{name.replace("_", "-"): result for name, result in results.items()})
        return [{"id": number, "name": name, "conclusion": result}
                for number, (name, result) in enumerate(results.items(), 1)]

    def retried(self, names=(EXE,), hours=2, jobs=None, **run):
        github = GitHub([release("v0.12.113", *names), release("v0.12.111", EXE, ZIP)], "v0.12.111",
                        [dict(self.RUN, **run)], jobs or self.jobs())
        github.run("retry", now=PUBLISHED_UNIX + hours * HOUR)
        return github.rerun

    def test_a_build_that_got_no_runner_runs_again(self):
        self.assertEqual(self.retried(), ["actions/jobs/3/rerun"])
        self.assertEqual(self.retried(jobs=self.jobs(companion_mac="failure")), ["actions/jobs/3/rerun"])

    def test_one_job_at_a_time(self):
        both = self.jobs(companion="failure", verify="skipped")
        self.assertEqual(self.retried(names=(), jobs=both), ["actions/jobs/2/rerun"])      # Windows first
        self.assertEqual(self.retried(names=(EXE,), run_attempt=2), ["actions/jobs/3/rerun"])

    def test_nothing_missing(self):
        self.assertFalse(self.retried(names=(EXE, ZIP)))

    def test_not_while_it_is_still_running(self):
        self.assertFalse(self.retried(status="in_progress", conclusion=None))

    def test_gives_up(self):
        self.assertTrue(self.retried(run_attempt=latest_release.MAX_ATTEMPTS - 1))
        self.assertFalse(self.retried(run_attempt=latest_release.MAX_ATTEMPTS))
        self.assertFalse(self.retried(hours=25))

    def test_never_packages_twice(self):
        self.assertFalse(self.retried(names=(), jobs=self.jobs(release="failure", companion="skipped",
                                                              companion_mac="skipped")))

    def test_no_run_for_the_release(self):
        self.assertFalse(self.retried(head_branch="v0.12.111"))


class WorkflowTests(unittest.TestCase):
    """The release workflow uses the tool where it has to."""

    def setUp(self):
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        parts = re.split(r"^  ([\w-]+):\n", text.split("\njobs:\n", 1)[1], flags=re.M)
        self.jobs = dict(zip(parts[1::2], parts[2::2]))

    def test_job_names(self):
        self.assertLessEqual(set(latest_release.COMPANION_JOBS.values()) | {"release"}, set(self.jobs))

    def test_the_release_is_created_before_the_packager_would(self):
        steps = self.jobs["release"]
        self.assertLess(steps.index("latest_release.py hold"), steps.index("BigWigsMods/packager"))

    def test_builds_only_what_wasnt_reused(self):
        steps = self.jobs["release"]
        # The version before the packager publishes anything, the apps after it (else a failed release could look complete).
        self.assertLess(steps.index("companion_release.py version"), steps.index("BigWigsMods/packager"))
        self.assertGreater(steps.index("companion_release.py reuse"), steps.index("BigWigsMods/packager"))
        for system, job in latest_release.COMPANION_JOBS.items():
            self.assertIn("if: needs.release.outputs.%s != 'reused'" % system.lower(), self.jobs[job])
            self.assertIn("%s: ${{ steps.reuse.outputs.%s }}" % (system.lower(), system.lower()), steps)
            self.assertIn('tools/stamp_companion.py "$COMPANION"', self.jobs[job])

    def test_a_skipped_build_doesnt_skip_the_rest(self):
        # GitHub skips every later job after a skipped one unless its own condition says otherwise.
        for job in ("verify", "latest", "announce"):
            self.assertRegex(self.jobs[job], r"(?s)^    needs: [^\n]+\n    if: .{0,12}\$\{\{ !cancelled\(\) && needs\.")

    def test_latest_waits_for_every_build(self):
        self.assertIn("needs: [verify, companion-mac]", self.jobs["latest"])
        self.assertIn("latest_release.py promote", self.jobs["latest"])


if __name__ == "__main__":
    unittest.main()
