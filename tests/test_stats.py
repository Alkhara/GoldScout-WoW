"""tools/stats.py: the counting, with fixed data (no server or GitHub)."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import stats  # noqa: E402

NOW = 1_800_000_000
DAY = stats.DAY


def install(install_id, joined_days_ago, last_days_ago, uploads=1, version="4"):
    return {"install_id": install_id, "created_at": NOW - joined_days_ago * DAY,
            "updated_at": NOW - last_days_ago * DAY, "uploads": uploads, "version": version}


class StatsTests(unittest.TestCase):
    def test_installs_leave_you_out_of_player_counts(self):
        rows = [install("me0000000000", 10, 0, uploads=20),
                install("aaaaaaaaaaaa", 0.5, 0.2, uploads=2),
                install("bbbbbbbbbbbb", 3, 2, uploads=5, version="3"),
                install("cccccccccccc", 30, 20)]
        s = stats.summarize_installs(rows, NOW, {"me0000000000"}, days=7)
        self.assertEqual((s["installs"], s["mine"], s["others"]), (4, 1, 3))
        self.assertEqual((s["new_24h"], s["new_7d"]), (1, 2))
        self.assertEqual((s["active_24h"], s["active_7d"]), (1, 2))
        self.assertEqual((s["uploads"], s["uploads_others"]), (28, 8))
        self.assertEqual(s["versions"], {"3": 1, "4": 3})
        self.assertEqual(len(s["daily"]), 7)
        self.assertEqual(sum(n for _, n in s["daily"]), 2)   # the 30-day-old one is outside the window

    def test_form_issues(self):
        def issue(login, labels, state="closed"):
            return {"user": {"login": login}, "state": state, "labels": [{"name": n} for n in labels]}
        f = stats.summarize_issues([issue("Alkhara", ["data-submission", "data-valid"]),
                                    issue("player1", ["data-submission", "data-needs-review"], "open"),
                                    issue("player1", ["data-submission", "data-invalid"]),
                                    issue("player2", ["data-submission"], "open")], {"Alkhara"})
        self.assertEqual((f["total"], f["open"], f["people"], f["others"]), (4, 2, 3, 2))
        self.assertEqual(f["by_status"], {"data-valid": 1, "data-needs-review": 1, "data-invalid": 1,
                                          "unchecked": 1})

    def test_merged_submissions(self):
        folder = Path(tempfile.mkdtemp())
        for name in ("c-me0000000000.txt", "29694443-me0000000000.txt", "c-aaaaaaaaaaaa.txt",
                     "123-bbbbbbbbbbbb.txt"):
            (folder / name).write_text("x", encoding="utf-8")
        m = stats.summarize_submissions(folder, {"me0000000000"})
        self.assertEqual((m["files"], m["installs"], m["others"], m["companion"], m["form"]), (4, 3, 2, 2, 2))

    def test_player_table(self):
        body = ("GoldScout-export 4^aaaaaaaaaaaa^3\n"
                "3809^20^2^21^22^1440^0.5400^0.5400^20^Ashenvale Bear^3730:8:8,3702:4:4^1205:1:1\n"
                "4054^10^0^24^25^1440^0.5800^0.5500^10^Laughing Sister^3730:2:2^\n")
        rows = [dict(install("aaaaaaaaaaaa", 2, 0.1, uploads=4), body=body, client="0.8.0", os="macOS",
                     region="eu"),
                dict(install("me0000000000", 9, 1, uploads=20), body="not an export", client=None)]
        players = stats.player_rows(rows, {"me0000000000"})
        self.assertEqual([p["you"] for p in players], [False, True])     # most kills first
        top = players[0]
        self.assertEqual((top["mobs"], top["kills"], top["picks"], top["drops"]), (2, 30, 2, 15))
        self.assertEqual((top["client"], top["os"], top["region"], top["uploads"]), ("0.8.0", "macOS", "eu", 4))
        self.assertEqual((players[1]["client"], players[1]["os"]), ("unknown", "not sent"))
        self.assertIsNone(players[1]["kills"])
        self.assertEqual(len(top["tag"]), 5)
        self.assertNotIn(top["tag"], "aaaaaaaaaaaa")                    # a hash, not the ID itself

        lines = stats.player_table(players, NOW, limit=1)
        self.assertIn("0.8.0", lines[1])
        self.assertIn("macOS", lines[1])
        self.assertIn("2 h ago", lines[1])
        self.assertTrue(any("1 more" in line for line in lines))
        self.assertNotIn("aaaaaaaaaaaa", "\n".join(lines))


class DownloadsTests(unittest.TestCase):
    def test_mac_app_isnt_counted_as_the_addon(self):
        import admin_stats
        release = {"tag_name": "v0.8.0", "published_at": "2026-11-20T12:00:00Z", "assets": [
            {"name": "GoldScout-v0.8.0.zip", "download_count": 10},
            {"name": "GoldScoutCompanion.exe", "download_count": 7},
            {"name": "GoldScoutCompanion-macOS.zip", "download_count": 3}]}
        [row] = admin_stats.downloads([release])
        self.assertEqual((row["zip"], row["exe"], row["mac"]), (10, 7, 3))


class DataReleaseTests(unittest.TestCase):
    """Whether community data is waiting for a release (server/src/alerts.js alerts after 30 h)."""

    def test_latest_published_release(self):
        import admin_stats
        releases = [{"tag_name": "v0.12.16", "published_at": None, "draft": True},
                    {"tag_name": "v0.12.15", "published_at": "2026-11-16T20:28:54Z"},
                    {"tag_name": "v0.12.14", "published_at": "2026-11-16T05:10:00Z"}]
        self.assertEqual(admin_stats.latest_release(releases), {"tag": "v0.12.15", "published": 1794860934})
        self.assertIsNone(admin_stats.latest_release([]))

    def test_oldest_data_change_since_the_release(self):
        import admin_stats
        latest = {"tag": "v0.12.15", "published": 1794860934}

        def commit(when):
            return {"commit": {"committer": {"date": when}}}
        found = admin_stats.data_release(latest, [commit("2026-11-17T09:17:40Z"), commit("2026-11-17T02:17:40Z"),
                                                  commit("2026-11-16T20:17:40Z")])   # before the release: shipped
        self.assertEqual(found, {"latest": "v0.12.15", "published": 1794860934, "waiting_since": 1794881860})
        self.assertIsNone(admin_stats.data_release(latest, [])["waiting_since"])


class HeldReleaseTests(unittest.TestCase):
    """A release players can't get all of yet (tools/latest_release.py; server/src/alerts.js alerts after 3 h)."""

    def release(self, tag, *names):
        return {"tag_name": tag, "published_at": "2026-11-16T20:28:54Z", "assets": [{"name": n} for n in names]}

    def test_missing_app_or_not_latest(self):
        import admin_stats
        both = ("GoldScoutCompanion.exe", "GoldScoutCompanion-macOS.zip")
        old = self.release("v0.12.9", *both)
        self.assertIsNone(admin_stats.held_release([], None))
        self.assertIsNone(admin_stats.held_release([self.release("v0.12.10", *both), old], "v0.12.10"))
        self.assertEqual(admin_stats.held_release([self.release("v0.12.10", both[0]), old], "v0.12.9"),
                         {"tag": "v0.12.10", "published": 1794860934, "latest": "v0.12.9", "missing": ["Mac"]})
        self.assertEqual(admin_stats.held_release([self.release("v0.12.10", *both), old], "v0.12.9")["missing"], [])


class NoMachineTests(unittest.TestCase):
    """Runs that failed only because GitHub had no machine free (server/src/alerts.js stays quiet about them)."""
    NOW = 1794860934                                  # 2026-11-16T20:28:54Z
    MAC = "companion (macos-latest)"

    def run_of(self, number, hour, mac="none", test="success", **changes):
        """A finished Tests run and its jobs; mac "none" got no machine."""
        jobs = [{"name": "test", "conclusion": test, "runner_name": "GitHub Actions 1", "steps": [{}]},
                {"name": self.MAC, "conclusion": "cancelled", "runner_name": "", "steps": []} if mac == "none" else
                {"name": self.MAC, "conclusion": mac, "runner_name": "GitHub Actions 2", "steps": [{}]}]
        good = mac == test == "success"
        return dict({"id": number, "status": "completed", "conclusion": "success" if good else "failure",
                     "head_branch": "main", "created_at": hour, "html_url": "run/%d" % number, "jobs": jobs}, **changes)

    def found(self, *runs, now=NOW):
        import admin_stats
        self.asked = []

        def jobs_of(run):
            self.asked.append(run["id"])
            return run["jobs"]
        return admin_stats.no_machine(list(runs), jobs_of, now)

    def test_only_a_missing_machine_counts(self):
        at = "2026-11-16T20:00:00Z"
        self.assertEqual(self.found(self.run_of(1, at)), {"jobs": [self.MAC], "since": 1794859200, "failed": None})
        self.assertIsNone(self.found())
        self.assertIsNone(self.found(self.run_of(1, at, mac="success")))
        self.assertEqual(self.asked, [])                                       # a run that passed costs no request
        self.assertIsNone(self.found(self.run_of(1, at, mac="failure")))       # the Mac tests really failed
        self.assertIsNone(self.found(self.run_of(1, at, test="failure")))      # another job did
        self.assertIsNone(self.found(self.run_of(1, at, status="in_progress", conclusion=None)))

    def test_since_the_first_run_in_a_row(self):
        runs = [self.run_of(4, "2026-11-16T20:00:00Z"), self.run_of(3, "2026-11-16T19:00:00Z", head_branch="other"),
                self.run_of(2, "2026-11-16T18:00:00Z"), self.run_of(1, "2026-11-16T17:00:00Z", mac="success"),
                self.run_of(0, "2026-11-16T16:00:00Z")]
        self.assertEqual(self.found(*runs)["since"], 1794859200 - 7200)
        self.assertEqual(self.asked, [4, 2])
        # The Mac tests passing counts even when another job failed that time.
        runs[3] = self.run_of(1, "2026-11-16T17:00:00Z", mac="success", test="failure")
        self.assertEqual(self.found(*runs)["since"], 1794859200 - 7200)

    def test_an_earlier_real_failure_still_counts(self):
        found = self.found(self.run_of(3, "2026-11-16T20:00:00Z"), self.run_of(2, "2026-11-16T19:00:00Z"),
                           self.run_of(1, "2026-11-16T18:00:00Z", mac="failure"))
        self.assertEqual(found["failed"], "run/1")

    def test_looks_back_a_day_at_most(self):
        runs = [self.run_of(9 - day, "2026-11-%02dT20:00:00Z" % (16 - day)) for day in range(9)]
        self.assertEqual(self.found(*runs)["since"], 1794859200 - 86400)
        self.assertEqual(self.asked, [9, 8])

    def test_in_the_workflow_list(self):
        import admin_stats
        lacks = {"jobs": [self.MAC], "since": 1, "failed": None}
        rows = admin_stats.workflow_health({"tests.yml": [self.run_of(1, "2026-11-16T20:00:00Z")]}, self.NOW,
                                           {"tests.yml": lacks})
        latest = {row["file"]: row["latest"] for row in rows}
        self.assertEqual(latest["tests.yml"]["no_machine"], lacks)
        self.assertIsNone(latest["release.yml"])


class HeldUploadsTests(unittest.TestCase):
    def test_from_the_merge_workflow_only(self):
        import admin_stats
        self.assertEqual(admin_stats.held_uploads({"DATA_HELD": "2", "DATA_RUN_URL": "https://github.com/x/runs/5"}),
                         {"count": 2, "url": "https://github.com/x/runs/5"})
        self.assertEqual(admin_stats.held_uploads({"DATA_HELD": "0"}), {"count": 0, "url": None})
        self.assertIsNone(admin_stats.held_uploads({}))          # run by hand, or the store step didn't run
        self.assertIsNone(admin_stats.held_uploads({"DATA_HELD": ""}))


class DataPullTests(unittest.TestCase):
    """The open data pull request's held and rejected counts, read from the body tools/data_bot.py writes."""

    def pull(self, body):
        import admin_stats
        return admin_stats.data_pull({"number": 147, "html_url": "https://github.com/x/pull/147", "body": body,
                                      "created_at": "2026-11-16T05:18:12Z", "updated_at": "2026-11-16T19:34:34Z"})

    def test_held_and_rejected_counts(self):
        body = ("### Companion uploads\n\n| Install | Snapshot | Mobs | Rate warnings |\n|---|---|---|---|\n"
                "| `aaaaaaaaaaaa` | 5 | 24 | 0 |\n\nHeld back for review, and left out until accepted. "
                "To accept one, add its install ID to `data/approved-installs.txt` and run the "
                "workflow again:\n\n- `bbbbbbbbbbbb` (4 mobs): NPC 1, item 2: 0.0% over 86 attempts\n"
                "- `cccccccccccc` (2 mobs): NPC 3, item 4: 0.0% over 90 attempts\n\n"
                "2 upload(s) failed validation and were skipped.\n")
        pr = self.pull(body)
        self.assertEqual((pr["held"], pr["rejected"], pr["number"]), (2, 2, 147))
        self.assertEqual(pr["created"], 1794806292)
        self.assertNotIn("bbbbbbbbbbbb", repr(pr))   # counts only, never install IDs

    def test_a_clean_pull_request(self):
        pr = self.pull("### Companion uploads\n\n| Install | Snapshot | Mobs | Rate warnings |\n")
        self.assertEqual((pr["held"], pr["rejected"]), (0, 0))
        self.assertEqual((self.pull(None)["held"], self.pull(None)["rejected"]), (0, 0))

    def test_the_wording_matches_data_bot(self):
        source = (ROOT / "tools" / "data_bot.py").read_text(encoding="utf-8")
        self.assertIn('"Held back for review', source)
        self.assertIn('"- `%s` (%d mobs)', source)
        self.assertIn('"%d upload(s) failed validation', source)


class WorkerRequestsTests(unittest.TestCase):
    def test_daily_counts_per_worker_and_this_month(self):
        import admin_stats
        sent = {}

        def post(url, headers, body, method):
            sent.update(url=url, auth=headers["Authorization"], body=body)
            row = lambda date, script, n, e=0: {"dimensions": {"date": date, "scriptName": script},  # noqa: E731
                                                "sum": {"requests": n, "errors": e}}
            return {"data": {"viewer": {"accounts": [{"workersInvocationsAdaptive": [
                row("2026-10-31", "goldscout-api", 500), row("2026-11-01", "goldscout-api", 900, 2),
                row("2026-11-01", "goldscout-wow", 100), row("2026-11-10", "goldscout-api", 300, 1)]}]}}}

        now = 1794297600   # 2026-11-10
        usage = admin_stats.worker_requests("token", "acct", now, post=post)
        self.assertEqual(sent["auth"], "Bearer token")
        self.assertIn(b'"account": "acct"', sent["body"])
        self.assertEqual([d["date"] for d in usage["days"]], ["2026-10-31", "2026-11-01", "2026-11-10"])
        self.assertEqual(usage["days"][1]["scripts"], {"goldscout-api": 900, "goldscout-wow": 100})
        self.assertEqual(usage["month"], {"goldscout-api": 1200, "goldscout-wow": 100})   # November only
        self.assertEqual(usage["errors"]["goldscout-api"], 3)

    def test_cloudflare_errors_are_reported(self):
        import admin_stats
        with self.assertRaises(RuntimeError):
            admin_stats.worker_requests("t", "a", 0, post=lambda *a: {"errors": [{"message": "not authorized"}]})

    def test_the_dashboard_is_told_why_there_are_no_request_counts(self):
        import admin_stats
        problems = []

        def attempt(name, fn):
            try:
                return fn()
            except Exception as error:
                problems.append("%s: %s" % (name, error))

        def refused(*_):
            raise RuntimeError("not authorized")

        both = {"CLOUDFLARE_ANALYTICS_TOKEN": "t", "CLOUDFLARE_ACCOUNT_ID": "a"}
        token_only = {"CLOUDFLARE_ANALYTICS_TOKEN": "t"}
        self.assertEqual(admin_stats.request_counts(0, attempt, token_only, lookup=lambda _: None),
                         {"missing": ["the CLOUDFLARE_ACCOUNT_ID variable"]})
        # Without the account ID, the token's one account is used.
        seen = []
        self.assertEqual(admin_stats.request_counts(0, attempt, token_only,
                                                    lambda t, a, n: seen.append(a) or {"days": []},
                                                    lambda _: "acct1"), {"days": []})
        self.assertEqual(seen, ["acct1"])
        one = {"success": True, "result": [{"id": "acct1", "name": "Mine"}]}
        self.assertEqual(admin_stats.token_account("t", lambda *_: one), "acct1")
        two = {"success": True, "result": [{"id": "a"}, {"id": "b"}]}
        self.assertIsNone(admin_stats.token_account("t", lambda *_: two))
        self.assertIsNone(admin_stats.token_account("t", lambda *_: {"success": False, "errors": [{}]}))

        def offline(*_):
            raise OSError("no network")
        self.assertIsNone(admin_stats.token_account("t", offline))
        self.assertEqual(admin_stats.request_counts(0, attempt, both, refused), {"error": "not authorized"})
        self.assertEqual(problems, ["Cloudflare analytics: not authorized"])
        self.assertEqual(admin_stats.request_counts(0, attempt, both, lambda *_: {"days": []}), {"days": []})


class SiteTrafficTests(unittest.TestCase):
    """Website traffic from Cloudflare Web Analytics (tools/admin_stats.py site_traffic, tools/traffic.py)."""

    NOW = 1794297600 + 3600   # 2026-11-10 09:00 UTC

    def fetch(self):
        import admin_stats
        sent = {}

        def row(dimension, value, views, visits):
            return {"dimensions": {dimension: value}, "count": views, "sum": {"visits": visits}}

        def post(url, headers, body, method):
            sent.update(url=url, auth=headers["Authorization"], body=json.loads(body))
            return {"data": {"viewer": {"accounts": [{
                "hosts": [row("requestHost", "wowgoldscout.com", 90, 30), row("requestHost", "admin.wowgoldscout.com", 4, 1)],
                "days": [row("date", "2026-11-08", 40, 12), row("date", "2026-11-10", 50, 18)],
                "pages": [row("requestPath", "/", 30, 20), row("requestPath", "/guides/", 12, 3)],
                "referrers": [row("refererHost", "www.curseforge.com", 20, 14), row("refererHost", "", 9, 9),
                              row("refererHost", "wowgoldscout.com", 60, 0), row("refererHost", "www.google.com", 3, 0)],
                "countries": [row("countryName", "US", 70, 25), row("countryName", "", 2, 0)],
                "devices": [row("deviceType", "desktop", 80, 26), row("deviceType", "mobile", 10, 4)],
            }]}}}

        return admin_stats.site_traffic("token", "acct", self.NOW, days=3, post=post), sent

    def test_traffic_by_day_page_and_source(self):
        traffic, sent = self.fetch()
        self.assertEqual(sent["auth"], "Bearer token")
        self.assertEqual(sent["body"]["variables"], {"account": "acct"})
        query = sent["body"]["query"]
        self.assertIn('datetime_geq: "2026-11-08T00:00:00Z", datetime_leq: "2026-11-10T09:00:00Z"', query)
        self.assertIn('requestHost: "wowgoldscout.com"', query)
        # Every day, with the quiet one filled in.
        self.assertEqual(traffic["days"], [{"date": "2026-11-08", "views": 40, "visits": 12},
                                           {"date": "2026-11-09", "views": 0, "visits": 0},
                                           {"date": "2026-11-10", "views": 50, "visits": 18}])
        self.assertEqual(traffic["pages"][1], {"path": "/guides/", "views": 12, "visits": 3})
        # Clicks within the site and sources without visits aren't arrivals; "" (typed in) stays.
        self.assertEqual(traffic["referrers"], [{"host": "www.curseforge.com", "visits": 14}, {"host": "", "visits": 9}])
        self.assertEqual(traffic["countries"], [{"name": "US", "visits": 25}])
        self.assertEqual([h["host"] for h in traffic["hosts"]], ["wowgoldscout.com", "admin.wowgoldscout.com"])

    def test_the_report(self):
        import traffic as traffic_tool
        traffic, _ = self.fetch()
        text = traffic_tool.report(traffic, 2)
        self.assertIn("wowgoldscout.com: 18 visits, 50 page views in the last 2 days", text)
        self.assertNotIn("2026-11-08 ", text)                                    # only the last 2 days
        self.assertIn("(typed in, bookmark, or hidden)", text)
        self.assertIn("Also counted on: admin.wowgoldscout.com (4 page views)", text)
        self.assertIn("Top pages (last 3 days)", text)

    def test_the_report_from_the_dashboard_snapshot(self):
        import traffic as traffic_tool
        stored, _ = self.fetch()

        class Done:
            returncode = 0
            stdout = json.dumps([{"results": [{"traffic": json.dumps(stored)}]}])
            stderr = ""
        self.assertEqual(traffic_tool.saved(lambda *a, **k: Done()), stored)
        Done.stdout = json.dumps([{"results": [{"traffic": json.dumps({"error": "not authorized"})}]}])
        with self.assertRaises(SystemExit) as raised:
            traffic_tool.saved(lambda *a, **k: Done())
        self.assertIn("not authorized", str(raised.exception))


class StampTests(unittest.TestCase):
    def test_release_builds_report_the_version_theyre_given(self):
        import stamp_companion
        text = 'HERE = 1\nVERSION = "0.8.0"  # comment\nOTHER = "VERSION = 1"\n'
        self.assertEqual(stamp_companion.stamp(text, "v0.8.1"),
                         'HERE = 1\nVERSION = "0.8.1"  # comment\nOTHER = "VERSION = 1"\n')
        for bad in ("main", "v0.8", "v0.8.1-beta"):
            with self.assertRaises(ValueError):
                stamp_companion.stamp(text, bad)
        with self.assertRaises(ValueError):
            stamp_companion.stamp("no version here", "v0.8.1")
        app = (ROOT / "companion" / "app.py").read_text(encoding="utf-8")
        self.assertIn('VERSION = "9.9.9"', stamp_companion.stamp(app, "v9.9.9"))


class UserAgentTests(unittest.TestCase):
    def test_names_the_system(self):
        sys.path.insert(0, str(ROOT / "companion"))
        import uploader
        from unittest import mock
        with mock.patch.object(uploader, "OS_NAME", "macOS"):
            self.assertEqual(uploader.user_agent("0.8.0"), "GoldScoutCompanion/0.8.0 (macOS)")
        with mock.patch.object(uploader, "OS_NAME", None):
            self.assertEqual(uploader.user_agent("0.8.0"), "GoldScoutCompanion/0.8.0")


class GithubIssuesTests(unittest.TestCase):
    """The share-form count: with the workflow's GITHUB_TOKEN, since runners share the public API's limit."""

    def fetch(self, environ):
        seen = []

        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def urlopen(request, timeout=None):
            seen.append(request)
            return Reply(json.dumps([{"number": 1}, {"number": 2, "pull_request": {}}]).encode())
        with mock.patch.dict(os.environ, environ, clear=False), mock.patch("urllib.request.urlopen", urlopen):
            if "GITHUB_TOKEN" not in environ:
                os.environ.pop("GITHUB_TOKEN", None)
            issues = stats.github_issues()
        return issues, seen[0]

    def test_sends_the_workflows_token(self):
        issues, request = self.fetch({"GITHUB_TOKEN": "t0ken"})
        self.assertEqual(issues, [{"number": 1}])                 # pull requests left out
        self.assertEqual(request.get_header("Authorization"), "Bearer t0ken")

    def test_without_a_token_asks_anonymously(self):
        _, request = self.fetch({})
        self.assertIsNone(request.get_header("Authorization"))


if __name__ == "__main__":
    unittest.main()
