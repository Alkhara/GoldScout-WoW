"""Integration tests for the upload service in server/.

They run against a live server and are skipped unless GOLDSCOUT_TEST_SERVER is
set. Locally (from server/):
  npx wrangler d1 execute goldscout --local --file schema.sql
  npx wrangler dev --local --port 8787     (.dev.vars sets ADMIN_TOKEN etc.)
then:  GOLDSCOUT_TEST_SERVER=http://127.0.0.1:8787 python -m unittest tests.test_server

The cron test also needs the server started with --test-scheduled, .dev.vars
lines GITHUB_DISPATCH_TOKEN=local-dispatch-token and
GITHUB_API=http://127.0.0.1:8798, and GOLDSCOUT_TEST_GITHUB=8798 (the port the
test's stand-in for GitHub listens on).
"""
import http.server
import json
import os
import queue
import threading
import random
import string
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
sys.path.insert(0, str(ROOT / "tools"))

import uploader  # noqa: E402

SERVER = os.environ.get("GOLDSCOUT_TEST_SERVER", "")
ADMIN = os.environ.get("GOLDSCOUT_TEST_ADMIN", "local-admin-token")
GITHUB_PORT = os.environ.get("GOLDSCOUT_TEST_GITHUB", "")
ACCESS_PORT = os.environ.get("GOLDSCOUT_TEST_ACCESS", "")
# Loot pages read accepted exports from a stand-in for main's data/submissions on this port: start the server with
# --var SUBMISSIONS_URL:http://127.0.0.1:<port>/ and set GOLDSCOUT_TEST_SUBMISSIONS=<port>.
SUBMISSIONS_PORT = os.environ.get("GOLDSCOUT_TEST_SUBMISSIONS", "")
LINE = "3812^11^0^19^20^1440^0.1179^0.2989^11^Clattering Crawler^2674:4:4,3010:7:7^"


def export(install, seq):
    return "GoldScout-export 2^%s^%d\n%s\n" % (install, seq, LINE)


def new_install():
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(12))


def fake_ip():
    # Only works against a local server: on Cloudflare the real client address
    # always replaces this header.
    return "10.%d.%d.%d" % (random.randint(0, 255), random.randint(0, 255), random.randint(1, 254))


def register(install, ip=None):
    return raw("/v1/uploads", export(install, 1),
               {"X-GoldScout-Terms": uploader.TERMS_VERSION, "CF-Connecting-IP": ip or fake_ip()}, "POST")


def raw(path, body=None, headers=None, method=None):
    request = urllib.request.Request(SERVER + path, data=body.encode() if body is not None else None,
                                     headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


@unittest.skipUnless(SERVER, "set GOLDSCOUT_TEST_SERVER to run against a live upload service")
class ServerTests(unittest.TestCase):
    def setUp(self):
        os.environ["GOLDSCOUT_UPLOAD_URL"] = SERVER

    def test_register_update_and_protect(self):
        install = new_install()
        status, first = register(install)
        self.assertEqual((status, first["status"]), (201, "registered"))
        token = first["token"]
        self.assertEqual(len(token), 64)

        self.assertEqual(uploader.upload(export(install, 1), token)["status"], "unchanged")
        self.assertEqual(uploader.upload(export(install, 2), token)["status"], "stored")

        with self.assertRaises(uploader.UploadError) as stolen:
            uploader.upload(export(install, 3), "0" * 64)
        self.assertEqual(stolen.exception.status, 403)
        with self.assertRaises(uploader.UploadError) as missing:
            uploader.upload(export(install, 3))
        self.assertEqual(missing.exception.status, 403)

        status, listing = raw("/v1/uploads", headers={"Authorization": "Bearer " + ADMIN})
        self.assertEqual(status, 200)
        mine = [u for u in listing["uploads"] if u["install_id"] == install]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["seq"], 2)
        self.assertEqual(mine[0]["body"], export(install, 2))

    def test_recovery_secret_gets_a_new_token(self):
        install = new_install()
        secret = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(32))
        status, first = raw("/v1/uploads", export(install, 1),
                            {"X-GoldScout-Terms": uploader.TERMS_VERSION, "CF-Connecting-IP": fake_ip(),
                             "X-GoldScout-Recovery": secret}, "POST")
        self.assertEqual(status, 201)
        old = first["token"]

        # A companion that lost its token: a wrong secret doesn't help, the right one gets a new token.
        with self.assertRaises(uploader.UploadError) as wrong:
            uploader.upload(export(install, 1), recovery=secret[::-1])
        self.assertEqual(wrong.exception.status, 403)
        reply = uploader.upload(export(install, 1), recovery=secret)
        self.assertEqual(reply["status"], "unchanged")
        new = reply["token"]
        self.assertNotEqual(new, old)

        # The old token stops working; the new one uploads, and a normal upload hands out no token.
        with self.assertRaises(uploader.UploadError) as stale:
            uploader.upload(export(install, 2), old)
        self.assertEqual(stale.exception.status, 403)
        reply = uploader.upload(export(install, 2), new, recovery=secret)
        self.assertEqual(reply, {"status": "stored"})

        # Recovering again hands over a token, even within the upload interval (MIN_SECONDS_BETWEEN_UPLOADS),
        # where the export waits for the next upload.
        reply = uploader.upload(export(install, 3), recovery=secret)
        self.assertIn(reply["status"], ("stored", "unchanged"))
        self.assertIn("token", reply)

    def test_secret_added_by_a_later_upload(self):
        # Installs registered before recovery secrets: the token holder's next upload stores one.
        install = new_install()
        status, first = register(install)
        secret = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(32))
        with self.assertRaises(uploader.UploadError) as none_yet:
            uploader.upload(export(install, 1), recovery=secret)
        self.assertEqual(none_yet.exception.status, 403)
        uploader.upload(export(install, 1), first["token"], recovery=secret)
        self.assertIn("token", uploader.upload(export(install, 1), recovery=secret))

    def test_rejects_bad_uploads(self):
        headers = {"X-GoldScout-Terms": uploader.TERMS_VERSION}
        cases = {
            "no terms": (export(new_install(), 1), {}),
            "old format": ("GoldScout-export 1\n" + LINE + "\n", headers),
            "garbage": ("hello", headers),
            "bad line": ("GoldScout-export 2^%s^1\n1^2^3\n" % new_install(), headers),
            "too large": (export(new_install(), 1) + "x" * 260000, headers),
        }
        for name, (body, extra) in cases.items():
            with self.subTest(name):
                status, reply = raw("/v1/uploads", body, extra, "POST")
                self.assertIn(status, (400, 413))
                self.assertIn("error", reply)

    def test_accepts_exports_past_the_share_forms_limit(self):
        # A long-time player's export: past the share form's 60 KB, within the companion's limit.
        install = new_install()
        names = "".join("@i^%d^Some Long Item Name Number %d\n" % (item, item) for item in range(10000, 12500))
        body = "GoldScout-export 3^%s^1\n%s\n%s" % (install, LINE, names)
        self.assertGreater(len(body.encode()), 70000)
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_accepts_version_three(self):
        install = new_install()
        body = ("GoldScout-export 3^%s^1\n%s\n@i^3010^Crawler Meat\n@m^1440^Ashenvale\n@c^2996^\n"
                % (install, LINE))
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))
        bad = body.replace("@c^2996^", "@z^1^x")
        status, _ = raw("/v1/uploads", bad.replace(install, new_install()),
                        {"X-GoldScout-Terms": uploader.TERMS_VERSION, "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual(status, 400)

    def test_accepts_version_four(self):
        body = ("GoldScout-export 4^%s^1\n%s\n@i^3010^Crawler Meat\n@q^3010^1:7:1\n@m^1440^Ashenvale\n"
                % (new_install(), LINE))
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_accepts_version_six_with_a_dungeon_zone(self):
        # Version 6: a mob with its zone but no position (inside a dungeon).
        dungeon = "3812^40^0^19^20^291^0.0000^0.0000^0^Defias Miner^3010:7:7^"
        body = "GoldScout-export 6^%s^1\n%s\n@m^291^The Deadmines\n" % (new_install(), dungeon)
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))
        status, _ = raw("/v1/uploads", body.replace("export 6^", "export 100^"),
                        {"X-GoldScout-Terms": uploader.TERMS_VERSION, "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual(status, 400)

    def test_accepts_version_seven_with_kill_times(self):
        # Version 7: @t lines, how long a mob's kills took.
        mob = "1109^60^0^10^11^1436^0.5000^0.5000^60^Coyote^2673:24:24^"
        body = "GoldScout-export 7^%s^1\n%s\n@m^1436^Westfall\n@t^1109^40:2400\n" % (new_install(), mob)
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_accepts_version_eight(self):
        # Version 8: a rogue's dungeon mobs hold only what was recorded since the add-on started them over.
        dungeon = "3812^40^12^19^20^291^0.0000^0.0000^0^Defias Miner^3010:7:7^16882:3:3"
        body = "GoldScout-export 8^%s^1\n%s\n@m^291^The Deadmines\n" % (new_install(), dungeon)
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_accepts_version_nine_with_hunting_time(self):
        # Version 9: kill times count the hunt between kills, so a kill can take up to ten minutes (twice that
        # scaled to your own level).
        mob = "6560^30^0^60^61^1449^0.6300^0.4700^30^Stone Guardian^12809:13:13^"
        body = "GoldScout-export 9^%s^1\n%s\n@m^1449^Un'Goro Crater\n@t^6560^20:18000\n" % (new_install(), mob)
        status, reply = raw("/v1/uploads", body, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_list_needs_admin_token(self):
        self.assertEqual(raw("/v1/uploads")[0], 401)
        self.assertEqual(raw("/v1/uploads", headers={"Authorization": "Bearer wrong"})[0], 401)
        self.assertEqual(raw("/v1/uploads?bodies=0", headers={"Authorization": "Bearer wrong"})[0], 401)

    def test_list_without_exports_then_just_the_ones_wanted(self):
        # tools/fetch_uploads.py: the hourly merge lists every install light, then downloads only what changed.
        install, other = new_install(), new_install()
        self.assertEqual(register(install)[0], 201)
        self.assertEqual(register(other)[0], 201)
        admin = {"Authorization": "Bearer " + ADMIN}
        status, light = raw("/v1/uploads?bodies=0", headers=admin)
        self.assertEqual(status, 200)
        row = next(u for u in light["uploads"] if u["install_id"] == install)
        self.assertNotIn("body", row)
        self.assertEqual((row["seq"], row["terms"]), (1, uploader.TERMS_VERSION))
        status, picked = raw("/v1/uploads?ids=" + install, headers=admin)
        self.assertEqual(status, 200)
        self.assertEqual([u["install_id"] for u in picked["uploads"]], [install])
        self.assertTrue(picked["uploads"][0]["body"].startswith("GoldScout-export"))
        for bad in ("NOT-AN-ID", ",".join([install] * 51)):
            self.assertEqual(raw("/v1/uploads?ids=" + bad, headers=admin)[0], 400)

    def test_companion_version_is_recorded(self):
        def client_of(install):
            status, listing = raw("/v1/uploads?since=%d" % (time.time() - 3600),
                                  headers={"Authorization": "Bearer " + ADMIN})
            self.assertEqual(status, 200)
            return next(u["client"] for u in listing["uploads"] if u["install_id"] == install)

        install = new_install()
        status, first = register(install)          # Python's own User-Agent: not the companion
        self.assertEqual(status, 201)
        self.assertEqual(client_of(install), "other")
        self.assertEqual(uploader.upload(export(install, 1), first["token"], "9.8.7")["status"], "unchanged")
        self.assertEqual(client_of(install), "9.8.7")
        self.assertEqual(uploader.upload(export(install, 2), first["token"], "9.8.8")["status"], "stored")
        self.assertEqual(client_of(install), "9.8.8")

    def test_the_websites_share_page_can_upload(self):
        # site/share.js posts from the browser: the CORS preflight passes, replies are readable, and the
        # upload is recorded as client "web".
        request = urllib.request.Request(SERVER + "/v1/uploads", method="OPTIONS", headers={
            "Origin": "https://wowgoldscout.com", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-goldscout-terms"})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
            self.assertIn("POST", response.headers["Access-Control-Allow-Methods"])
            allowed = response.headers["Access-Control-Allow-Headers"].lower()
            for header in ("authorization", "content-type", "x-goldscout-terms"):
                self.assertIn(header, allowed)

        install = new_install()
        request = urllib.request.Request(SERVER + "/v1/uploads", data=export(install, 1).encode(), method="POST",
                                         headers={"Origin": "https://wowgoldscout.com",
                                                  "Content-Type": "text/plain; charset=utf-8",
                                                  "X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 201)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        status, listing = raw("/v1/uploads?since=%d" % (time.time() - 3600),
                              headers={"Authorization": "Bearer " + ADMIN})
        self.assertEqual(status, 200)
        self.assertEqual(next(u["client"] for u in listing["uploads"] if u["install_id"] == install), "web")

        # Errors are readable too, so the page can show them.
        request = urllib.request.Request(SERVER + "/v1/uploads", data=b"not an export", method="POST",
                                         headers={"Origin": "https://wowgoldscout.com",
                                                  "X-GoldScout-Terms": uploader.TERMS_VERSION})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(caught.exception.headers["Access-Control-Allow-Origin"], "*")

    def test_companion_system_is_recorded(self):
        def listed(install):
            status, listing = raw("/v1/uploads?since=%d" % (time.time() - 3600),
                                  headers={"Authorization": "Bearer " + ADMIN})
            self.assertEqual(status, 200)
            return next(u for u in listing["uploads"] if u["install_id"] == install)

        def send(install, seq, token, agent):
            return raw("/v1/uploads", export(install, seq), {
                "Content-Type": "text/plain; charset=utf-8", "X-GoldScout-Terms": uploader.TERMS_VERSION,
                "Authorization": "Bearer " + token, "User-Agent": agent}, "POST")

        install = new_install()
        status, first = register(install)
        self.assertEqual(status, 201)
        self.assertIsNone(listed(install)["os"])            # no companion system sent yet
        token = first["token"]
        self.assertEqual(send(install, 1, token, "GoldScoutCompanion/0.7.0")[0], 200)
        self.assertIsNone(listed(install)["os"])            # companions before 0.8.0 send none
        self.assertEqual(send(install, 1, token, "GoldScoutCompanion/0.8.0 (macOS)")[0], 200)
        self.assertEqual((listed(install)["client"], listed(install)["os"]), ("0.8.0", "macOS"))
        self.assertEqual(send(install, 1, token, "GoldScoutCompanion/0.8.0 (Linux)")[0], 200)
        self.assertEqual((listed(install)["client"], listed(install)["os"]), ("0.8.0", "macOS"))  # unknown: kept
        self.assertEqual(send(install, 2, token, "GoldScoutCompanion/0.8.1 (Windows)")[0], 200)
        self.assertEqual((listed(install)["client"], listed(install)["os"]), ("0.8.1", "Windows"))

        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        self.assertEqual(status, 200)
        systems = {row["os"]: row for row in json.loads(text)["live"]["systems"]}
        self.assertGreaterEqual(systems["Windows"]["n"], 1)
        self.assertGreaterEqual(systems["Windows"]["d7"], 1)

    def test_version_five_exports_with_a_language_are_accepted(self):
        install = new_install()
        text = "GoldScout-export 5^%s^1\n%s\n@a^3812^205:3,206:1\n@l^0^deDE\n" % (install, LINE)
        status, reply = raw("/v1/uploads", text, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                                  "CF-Connecting-IP": fake_ip()}, "POST")
        self.assertEqual((status, reply.get("status")), (201, "registered"))

    def test_fishing_only_exports_are_accepted(self):
        def upload(lines):
            text = "GoldScout-export 5^%s^1\n%s\n" % (new_install(), "\n".join(lines))
            return raw("/v1/uploads", text, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                             "CF-Connecting-IP": fake_ip()}, "POST")

        status, reply = upload(["@f^1413^0^20^75^6303:12:12,6291:5:5^335:10", "@f^1413^180683^6^0^6358:6:9^",
                                "@l^0^enUS"])
        self.assertEqual((status, reply.get("status")), (201, "registered"))
        for bad in ("@f^1413^0^20^75^6303:12:12", "@f^1413^0^20^75^Raw Fish^", "@f^x^0^20^75^^"):
            with self.subTest(bad):
                self.assertEqual(upload([bad])[0], 400)

    def test_version_ten_exports_with_skinning_are_accepted(self):
        def upload(version, lines):
            text = "GoldScout-export %d^%s^1\n%s\n" % (version, new_install(), "\n".join(lines))
            return raw("/v1/uploads", text, {"X-GoldScout-Terms": uploader.TERMS_VERSION,
                                             "CF-Connecting-IP": fake_ip()}, "POST")

        status, reply = upload(10, [LINE, "@s^7443^40^8170:40:80,15419:6:6", "@s^1216^3^", "@l^0^enUS"])
        self.assertEqual((status, reply.get("status")), (201, "registered"))
        for bad in ("@s^7443^40", "@s^7443^40^Warbear Leather", "@s^x^40^"):
            with self.subTest(bad):
                self.assertEqual(upload(10, [bad])[0], 400)
        self.assertEqual(upload(1, [LINE])[0], 400)            # version 1 had no install ID
        status, reply = upload(11, [LINE, "@r^14224^rare", "@r^8447^rareelite", "@l^0^enUS"])
        self.assertEqual((status, reply.get("status")), (201, "registered"))
        self.assertEqual(upload(11, [LINE, "@r^14224^rare^again"])[0], 400)

    def report(self, reporter, errors, ip=None):
        """An error report, from its own network unless ip says (new reporters are limited per network)."""
        body = json.dumps({"reporter": reporter, "errors": errors})
        return raw("/v1/errors", body, {"Content-Type": "application/json", "CF-Connecting-IP": ip or fake_ip(),
                                        "User-Agent": "GoldScoutCompanion/0.11.0 (Windows)"}, "POST")

    def test_a_flood_from_one_network_is_turned_away(self):
        # wrangler.toml: writes are limited to 20 a minute per network, every /v1/ request to 120.
        ip = fake_ip()
        statuses = [raw("/v1/errors", "{}", {"Content-Type": "application/json", "CF-Connecting-IP": ip}, "POST")[0]
                    for _ in range(21)]
        self.assertEqual(statuses[:20], [400] * 20)                    # bad reports, but counted
        self.assertEqual(statuses[20], 429)
        self.assertEqual(raw("/v1/errors", "{}", {"Content-Type": "application/json", "CF-Connecting-IP": fake_ip()},
                             "POST")[0], 400)                            # another network: fine
        reads = [raw("/v1/prices", headers={"CF-Connecting-IP": ip})[0] for _ in range(100)]
        self.assertEqual(reads[-1], 429)                                 # 21 + 100 is past 120
        self.assertIn(200, reads)
        # GitHub's workflows use the admin token and aren't limited.
        self.assertEqual(raw("/v1/uploads", headers={"CF-Connecting-IP": ip,
                                                      "Authorization": "Bearer " + ADMIN})[0], 200)

    def test_one_network_adds_only_two_new_error_reporters_a_day(self):
        # Reporter IDs are chosen by the sender: without this, one computer could pose as the 3 players the
        # Discord errors alert needs.
        ip = fake_ip()
        error = {"m": "GoldScout/UI.lua:%d: test" % random.randint(1, 10 ** 9), "s": "", "n": 1}
        reporters = ["".join(random.choice("0123456789abcdef") for _ in range(16)) for _ in range(3)]
        self.assertEqual(self.report(reporters[0], [error], ip)[0], 200)
        self.assertEqual(self.report(reporters[1], [error], ip)[0], 200)
        self.assertEqual(self.report(reporters[2], [error], ip)[0], 429)
        self.assertEqual(self.report(reporters[2], [error])[0], 200)      # from another network: fine

    def test_other_addons_errors_from_an_old_goldscout_are_dropped(self):
        # GoldScout before v0.11.1 saved its own error handler as every stack's first line; old companions sent
        # those errors as GoldScout's (a Questie error in a report).
        tag = random.randint(1, 10 ** 9)
        handler = "GoldScout/Core.lua:390: in function <GoldScout/Core.lua:389>"
        questie = {"m": "Questie/Database/QuestieXP.lua:%d: attempt to index global 'LibQuestieDB'" % tag,
                   "s": handler, "n": 1, "v": "v0.11.0"}
        ours = {"m": "GoldScout/UI.lua:%d: attempt to index a nil value" % tag,
                "s": handler + "\nGoldScout/UI.lua:5: in function 'Refresh'", "n": 1, "v": "v0.10.1"}
        newer = dict(questie, m=questie["m"] + " (newer)", v="v0.12.0")   # a newer GoldScout's stack is its own
        reporter = "".join(random.choice("0123456789abcdef") for _ in range(16))
        self.assertEqual(self.report(reporter, [questie, ours, newer])[0], 200)
        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        errors = {e["message"]: e for e in json.loads(text)["live"]["errors"]}
        self.assertNotIn(questie["m"], errors)
        self.assertEqual(errors[ours["m"]]["stack"], "GoldScout/UI.lua:5: in function 'Refresh'")
        self.assertIn(newer["m"], errors)

    def test_error_reports_are_grouped_and_rate_limited(self):
        report = self.report

        message = "GoldScout/UI.lua:%d: attempt to index a nil value" % random.randint(1, 10 ** 9)
        error = {"m": message, "s": "GoldScout/UI.lua:1: in function 'Refresh'", "n": 3, "v": "v0.10.1"}
        first, second = new_install() + "abcd", new_install() + "ef01"
        first, second = "".join("0123456789abcdef"[ord(c) % 16] for c in first[:16]), \
            "".join("0123456789abcdef"[ord(c) % 16] for c in second[:16])
        self.assertEqual(report(first, [error])[0], 200)
        self.assertEqual(report(first, [error])[0], 429)                 # at most every 30 minutes
        self.assertEqual(report(second, [dict(error, n=2)])[0], 200)
        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        self.assertEqual(status, 200)
        live = json.loads(text)["live"]
        row = next(e for e in live["errors"] if e["message"] == message)
        self.assertEqual((row["players"], row["occurrences"], row["reports"]), (2, 5, 2))
        self.assertGreaterEqual(live["errors24"]["players"], 2)
        # Dismissed on the dashboard: gone, and later reports of it are ignored.
        def dismiss(body, headers=None):
            headers = dict({"Authorization": "Bearer " + ADMIN, "Content-Type": "application/json"}, **(headers or {}))
            request = urllib.request.Request(SERVER + "/admin/api/errors/dismiss", data=body.encode(),
                                             headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                return error.code

        fingerprint = row["fingerprint"]
        self.assertEqual(dismiss(json.dumps({"fingerprint": fingerprint}), {"Authorization": "Bearer wrong"}), 403)
        self.assertEqual(dismiss(json.dumps({"fingerprint": fingerprint}), {"Origin": "https://evil.example"}), 403)
        self.assertEqual(dismiss(json.dumps({"fingerprint": fingerprint}), {"Content-Type": "text/plain"}), 403)
        self.assertEqual(dismiss(json.dumps({"fingerprint": "nope"})), 400)
        self.assertEqual(dismiss(json.dumps({"fingerprint": fingerprint})), 200)
        third = "".join("0123456789abcdef"[ord(c) % 16] for c in (new_install() + "9999")[:16])
        self.assertEqual(report(third, [error])[0], 200)
        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        self.assertFalse(any(e["message"] == message for e in json.loads(text)["live"]["errors"]))
        for bad in ({"reporter": "nope", "errors": [error]}, {"reporter": first, "errors": []},
                    {"reporter": first, "errors": [dict(error, n=0)]}, {"reporter": first, "errors": [{"m": 5}]}):
            with self.subTest(bad):
                self.assertEqual(raw("/v1/errors", json.dumps(bad), {"Content-Type": "application/json"}, "POST")[0],
                                 400)

    def test_region_is_recorded(self):
        def region_of(install):
            status, listing = raw("/v1/uploads?since=%d" % (time.time() - 3600),
                                  headers={"Authorization": "Bearer " + ADMIN})
            return next(u["region"] for u in listing["uploads"] if u["install_id"] == install)

        install = new_install()
        status, first = register(install)
        self.assertEqual(status, 201)
        self.assertIsNone(region_of(install))
        self.assertEqual(uploader.upload(export(install, 1), first["token"], "0.9.0", region="eu")["status"],
                         "unchanged")
        self.assertEqual(region_of(install), "eu")
        status, _ = raw("/v1/uploads", export(install, 1), {
            "Content-Type": "text/plain; charset=utf-8", "X-GoldScout-Terms": uploader.TERMS_VERSION,
            "Authorization": "Bearer " + first["token"], "X-GoldScout-Region": "atlantis"}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(region_of(install), "eu")      # not a region: ignored, the last one kept
        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        regions = {row["region"]: row["n"] for row in json.loads(text)["live"]["regions"]}
        self.assertGreaterEqual(regions["eu"], 1)

    def test_new_installs_are_rate_limited_per_network(self):
        ip = fake_ip()
        statuses = [register(new_install(), ip)[0] for _ in range(7)]
        self.assertEqual(statuses[:5], [201] * 5)
        self.assertEqual(statuses[5:], [429, 429])
        self.assertEqual(register(new_install())[0], 201)  # another network is unaffected

    # -- auction prices -------------------------------------------------------------
    def put_prices(self, house, snapshot, prices='{"2589":[15,20699],"2770":[135,3780]}', admin=ADMIN, **extra):
        headers = {"Authorization": "Bearer " + admin, "X-Snapshot": str(snapshot), "X-Items": "2",
                   "X-House-Name": "Horde Auction House", "X-Faction": "Horde",
                   "X-Ruleset": "1", "X-Ruleset-Name": "PvP"}
        headers.update(extra)
        return raw("/v1/admin/prices/kr/%d" % house, prices, headers, "PUT")

    def test_prices_round_trip(self):
        house = random.randint(100000, 999999)  # region kr: never used by the real fetcher
        now = int(time.time())
        self.assertEqual(self.put_prices(house, now - 600), (200, {"status": "stored"}))
        self.assertEqual(self.put_prices(house, now - 600)[1]["status"], "unchanged")
        self.assertEqual(self.put_prices(house, now - 1200)[1]["status"], "older")

        status, prices = raw("/v1/prices/kr/%d" % house)
        self.assertEqual(status, 200)
        self.assertEqual(prices["prices"], {"2589": [15, 20699], "2770": [135, 3780]})
        self.assertEqual((prices["ruleset"], prices["rulesetName"], prices["faction"]), (1, "PvP", "Horde"))
        self.assertEqual(prices["snapshot"], now - 600)
        self.assertIn("Blizzard", prices["source"])

        status, listing = raw("/v1/prices")
        self.assertEqual(status, 200)
        self.assertIn("Blizzard", listing["source"])
        mine = [h for h in listing["houses"] if h["region"] == "kr" and h["house"] == house]
        self.assertEqual(len(mine), 1)
        self.assertNotIn("prices", mine[0])

        # An unmapped house: no ruleset headers.
        unmapped = house + 1 if house < 999999 else house - 1
        status, _ = self.put_prices(unmapped, now, **{"X-Ruleset": "", "X-Ruleset-Name": ""})
        self.assertEqual(status, 200)
        self.assertIsNone(raw("/v1/prices/kr/%d" % unmapped)[1]["ruleset"])
        self.assertEqual(raw("/v1/prices/kr/1")[0], 404)

    def test_each_days_first_snapshot_is_kept_for_trends(self):
        house = random.randint(100000, 999999)
        now = int(time.time())
        day = 86400
        # Snapshots 9 days ago (two that day: the first is kept) and today.
        nine = now - 9 * day
        self.assertEqual(self.put_prices(house, nine, '{"2589":[10,100]}')[0], 200)
        self.assertEqual(self.put_prices(house, nine + 60, '{"2589":[99,100]}')[0], 200)
        self.assertEqual(self.put_prices(house, now - 60, '{"2589":[15,200]}')[0], 200)

        status, week = raw("/v1/prices/kr/%d?ago=7" % house)   # no snapshot 7 days ago: the nearest day before
        self.assertEqual(status, 200)
        self.assertEqual(week["prices"], {"2589": [10, 100]})
        self.assertEqual(week["day"], time.strftime("%Y-%m-%d", time.gmtime(nine)))
        self.assertEqual(week["snapshot"], nine)
        self.assertIn("Blizzard", week["source"])
        self.assertEqual(raw("/v1/prices/kr/%d" % house)[1]["prices"], {"2589": [15, 200]})   # current unchanged
        self.assertEqual(raw("/v1/prices/kr/%d?ago=10" % house)[0], 404)                       # nothing that old
        for bad in ("0", "30", "x", "-1"):
            with self.subTest(bad):
                self.assertEqual(raw("/v1/prices/kr/%d?ago=%s" % (house, bad))[0], 400)

    def test_prices_need_admin_and_valid_input(self):
        now = int(time.time())
        house = random.randint(100000, 999999)
        self.assertEqual(self.put_prices(house, now, admin="wrong")[0], 401)
        cases = {
            "malformed prices": dict(prices='{"2589":[15,20699],}'),
            "not json": dict(prices="hello"),
            "names in prices": dict(prices='{"x":[1,2]}'),
            "too old for the 30-day limit": dict(snapshot=now - 31 * 86400),
            "in the future": dict(snapshot=now + 3600),
            "bad faction": {"X-Faction": "Pirates"},
            "ruleset without name": {"X-Ruleset-Name": ""},
        }
        for name, case in cases.items():
            with self.subTest(name):
                case = dict(case)
                status, reply = self.put_prices(house, case.pop("snapshot", now), case.pop("prices", "{}"), **case)
                self.assertEqual(status, 400)
                self.assertIn("error", reply)
        self.assertEqual(raw("/v1/prices/kr/%d" % house)[0], 404)

    def put_scores(self, scores, admin=ADMIN):
        return raw("/v1/admin/leaderboard", json.dumps({"generated": int(time.time()), "scores": scores}),
                   {"Authorization": "Bearer " + admin, "Content-Type": "application/json"}, "PUT")

    def me(self, install, token, settings=None):
        headers = {"X-GoldScout-Install": install, "Authorization": "Bearer " + token}
        if settings is None:
            return raw("/v1/leaderboard/me", None, headers, "GET")
        headers["Content-Type"] = "application/json"
        return raw("/v1/leaderboard/me", json.dumps(settings), headers, "PUT")

    def board(self):
        status, board = raw("/v1/leaderboard")
        self.assertEqual(status, 200)
        return [(row["rank"], row["name"], row["kills"]) for row in board["top"]], board

    def test_the_share_page_can_set_its_leaderboard_entry(self):
        # site/share.js reads and changes the uploader's own entry from the browser: preflight and replies.
        request = urllib.request.Request(SERVER + "/v1/leaderboard/me", method="OPTIONS", headers={
            "Origin": "https://wowgoldscout.com", "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type,x-goldscout-install"})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
            self.assertIn("PUT", response.headers["Access-Control-Allow-Methods"])
            allowed = response.headers["Access-Control-Allow-Headers"].lower()
            for header in ("authorization", "content-type", "x-goldscout-install"):
                self.assertIn(header, allowed)
        install = new_install()
        token = register(install)[1]["token"]
        request = urllib.request.Request(SERVER + "/v1/leaderboard/me", method="PUT",
                                         data=json.dumps({"public": True, "name": None}).encode(), headers={
                                             "Origin": "https://wowgoldscout.com", "X-GoldScout-Install": install,
                                             "Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
            self.assertTrue(json.loads(response.read())["public"])
        request = urllib.request.Request(SERVER + "/v1/leaderboard/me", headers={
            "Origin": "https://wowgoldscout.com", "X-GoldScout-Install": install, "Authorization": "Bearer " + "0" * 64})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 403)
        self.assertEqual(caught.exception.headers["Access-Control-Allow-Origin"], "*")

    @unittest.skipUnless(SUBMISSIONS_PORT, "set GOLDSCOUT_TEST_SUBMISSIONS to test loot pages")
    def test_a_named_player_has_a_loot_page(self):
        named, waiting = new_install(), new_install()
        files = {"/c-%s.txt" % named: export(named, 4) + "@i^2674^Crawler Meat\n@a^3812^41:11\n@t^3812^9:613\n"}

        class Submissions(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                text = files.get(self.path)
                self.send_response(200 if text else 404)
                self.end_headers()
                self.wfile.write((text or "").encode())

            def log_message(self, *args):
                pass
        stand_in = http.server.ThreadingHTTPServer(("127.0.0.1", int(SUBMISSIONS_PORT)), Submissions)
        threading.Thread(target=stand_in.serve_forever, daemon=True).start()
        self.addCleanup(stand_in.server_close)
        self.addCleanup(stand_in.shutdown)
        tokens = {install: register(install)[1]["token"] for install in (named, waiting)}
        self.put_scores({named: [11, 1], waiting: [5, 1]})
        self.assertIsNone(self.me(named, tokens[named])[1]["page"])          # anonymous: no page
        page = self.me(named, tokens[named], {"public": True, "name": None})[1]["page"]
        self.assertRegex(page, r"^[0-9a-f]{12}$")
        self.assertEqual(self.me(named, tokens[named])[1]["page"], page)
        rows, board = self.board()
        self.assertIn(page, [row["page"] for row in board["top"]])
        self.assertTrue(all(row["page"] is None for row in board["top"] if row["name"] is None))

        status, loot = raw("/v1/players/" + page)
        self.assertEqual(status, 200)
        self.assertEqual(loot["player"]["kills"], 11)
        self.assertRegex(loot["player"]["name"], r"^[A-Z][a-z]+ [A-Z][a-z]+$")
        self.assertEqual(loot["mobs"], [[3812, "Clattering Crawler", 11, 0, 19, 20, 1440,
                                         [[2674, 4, 4], [3010, 7, 7]], []]])
        self.assertEqual(loot["items"], {"2674": "Crawler Meat"})
        text = json.dumps(loot)
        self.assertNotIn(named, text)
        self.assertNotIn("41:11", text)
        self.assertNotIn("613", text)

        # Shown, but nothing accepted yet: no page until the data merge takes it in.
        other = self.me(waiting, tokens[waiting], {"public": True, "name": None})[1]["page"]
        self.assertEqual(raw("/v1/players/" + other), (404, {"error": "This player's data isn't in the community "
                                                                      "data yet.", "reason": "not-yet"}))
        self.assertEqual(raw("/v1/players/" + "0" * 12)[1]["reason"], "unknown")
        self.assertEqual(raw("/v1/players/NOT-A-PAGE")[0], 404)
        # Leaving the leaderboard takes the page down; coming back brings the same link.
        self.me(named, tokens[named], {"public": False})
        self.assertEqual(raw("/v1/players/" + page)[0], 404)
        self.assertEqual(self.me(named, tokens[named], {"public": True, "name": None})[1]["page"], page)

    def test_leaderboard_ranks_everyone_and_names_only_who_asked(self):
        first, second, unclaimed = new_install(), new_install(), new_install()
        token = register(first)[1]["token"]
        register(second)
        self.assertEqual(self.put_scores({first: [500, 10], second: [900, 20], unclaimed: [500, 4]}),
                         (200, {"status": "stored", "scores": 3, "zones": 0}))
        rows, board = self.board()
        self.assertEqual(rows, [(1, None, 900), (2, None, 500), (2, None, 500)])   # ties share a rank
        self.assertEqual((board["contributors"], board["kills"]), (3, 1900))
        self.assertNotIn(first, json.dumps(board))

        status, mine = self.me(first, token)
        self.assertEqual(status, 200)
        self.assertEqual((mine["rank"], mine["contributors"], mine["kills"], mine["public"]), (2, 3, 500, False))
        self.assertEqual(self.me(first, "0" * 64)[0], 403)
        self.assertEqual(self.me(new_install(), token)[0], 404)
        self.assertEqual(raw("/v1/leaderboard/me")[0], 401)

        # Opting in shows a made-up alias.
        status, mine = self.me(first, token, {"public": True, "name": None})
        self.assertEqual((status, mine["public"], mine["name"]), (200, True, None))
        alias = mine["alias"]
        self.assertRegex(alias, r"^[A-Z][a-z]+ [A-Z][a-z]+$")
        self.assertIn((2, alias, 500), self.board()[0])

        # A name of their own waits for approval; the alias shows meanwhile.
        for bad in ("x", "<script>", "a" * 21, 7):
            with self.subTest(bad):
                self.assertEqual(self.me(first, token, {"public": True, "name": bad})[0], 400)
        status, mine = self.me(first, token, {"public": True, "name": "  Gold   Digger "})
        self.assertEqual((mine["name"], mine["approved"], mine["alias"]), ("Gold Digger", False, alias))
        self.assertIn((2, alias, 500), self.board()[0])

        status, summary = raw("/admin/api/summary", None, {"Authorization": "Bearer " + ADMIN})
        pending = [n for n in summary["live"]["names"] if n["name"] == "Gold Digger" and n["alias"] == alias]
        self.assertEqual(len(pending), 1)

        def review(approve, name="Gold Digger"):
            return raw("/admin/api/names/review", json.dumps({"id": pending[0]["id"], "name": name, "approve": approve}),
                       {"Authorization": "Bearer " + ADMIN, "Content-Type": "application/json"}, "POST")
        self.assertEqual(review(True, name="Someone Else")[0], 409)   # not the name the dashboard showed
        self.assertEqual(raw("/admin/api/names/review", "{}", {"Authorization": "Bearer " + ADMIN,
                                                                "Content-Type": "text/plain"}, "POST")[0], 403)
        self.assertEqual(review(True)[0], 200)
        self.assertEqual(review(True)[0], 409)                         # already reviewed
        self.assertIn((2, "Gold Digger", 500), self.board()[0])
        self.assertTrue(self.me(first, token)[1]["approved"])

        # Turning it off is anonymous again, at once.
        status, mine = self.me(first, token, {"public": False})
        self.assertEqual((mine["public"], mine["alias"], mine["name"]), (False, None, None))
        self.assertNotIn("Gold Digger", json.dumps(self.board()[1]))

    def test_zone_champions_name_only_who_asked(self):
        first, second, third, fourth = new_install(), new_install(), new_install(), new_install()
        token = register(first)[1]["token"]
        zone = str(random.randint(900000, 999999))   # a zone no other test uses
        zones = {zone: [[second, 300], [first, 200], [third, 200], [fourth, 50]]}
        body = json.dumps({"generated": int(time.time()), "zones": zones,
                           "scores": {first: [200, 3], second: [300, 4], third: [200, 2], fourth: [50, 1]}})
        status, reply = raw("/v1/admin/leaderboard", body,
                            {"Authorization": "Bearer " + ADMIN, "Content-Type": "application/json"}, "PUT")
        self.assertEqual((status, reply["zones"]), (200, 1))
        self.me(first, token, {"public": True, "name": None})

        status, champions = raw("/v1/leaderboard/zones")
        self.assertEqual(status, 200)
        rows = champions["zones"][zone]
        alias = self.me(first, token)[1]["alias"]
        # The top 3, ties sharing a rank; only the one who opted in is named.
        self.assertEqual(sorted((r["rank"], r["name"] or "", r["kills"]) for r in rows),
                         [(1, "", 300), (2, "", 200), (2, alias, 200)])
        text = json.dumps(champions)
        for install in (first, second, third, fourth):
            self.assertNotIn(install, text)

        # A new upload replaces every zone.
        self.assertEqual(self.put_scores({first: [1, 1]})[0], 200)
        self.assertNotIn(zone, raw("/v1/leaderboard/zones")[1]["zones"])

    def test_zone_champions_need_valid_input(self):
        install = new_install()
        for bad in ({"0": [[install, 1]]}, {"x": [[install, 1]]}, {"1440": [[install, 0]]},
                    {"1440": [["NOT-AN-ID", 1]]}, {"1440": [[install, 1], [install, 2]]},
                    {"1440": [[new_install(), 1] for _ in range(11)]}, {"1440": {install: 1}}, [1440]):
            with self.subTest(bad):
                body = json.dumps({"generated": int(time.time()), "scores": {install: [1, 1]}, "zones": bad})
                self.assertEqual(raw("/v1/admin/leaderboard", body, {"Authorization": "Bearer " + ADMIN,
                                                                      "Content-Type": "application/json"}, "PUT")[0],
                                 400)

    def test_leaderboard_scores_need_admin_and_valid_input(self):
        self.assertEqual(self.put_scores({new_install(): [1, 1]}, admin="wrong")[0], 401)
        for bad in ({"NOT-AN-ID": [1, 1]}, {new_install(): [1]}, {new_install(): [-1, 1]},
                    {new_install(): [0, 0]}, {new_install(): ["1", 1]}):
            with self.subTest(bad):
                self.assertEqual(self.put_scores(bad)[0], 400)

    def test_realm_map_round_trip(self):
        def put(body, admin=ADMIN):
            return raw("/v1/admin/realms/kr", body, {"Authorization": "Bearer " + admin,
                                                     "Content-Type": "application/json"}, "PUT")
        self.assertEqual(put('{"A": 1}', admin="wrong")[0], 401)
        for bad in ('[1, 2]', '{"A": "PvP"}', '{"<script>": 1}', '{"A": 0}', "nope"):
            with self.subTest(bad):
                self.assertEqual(put(bad)[0], 400)
        self.assertEqual(put('{"TestRealm PvP": 1, "Other\'s Realm": 2}'), (200, {"status": "stored", "realms": 2}))
        self.assertEqual(raw("/v1/prices")[1]["realms"]["kr"], {"Other's Realm": 2, "TestRealm PvP": 1})
        self.assertEqual(put('{"TestRealm PvP": 3}')[0], 200)          # replaces the whole region
        self.assertEqual(raw("/v1/prices")[1]["realms"]["kr"], {"TestRealm PvP": 3})
        self.assertEqual(put("{}")[0], 200)
        self.assertNotIn("kr", raw("/v1/prices")[1]["realms"])


@unittest.skipUnless(SERVER and GITHUB_PORT, "set GOLDSCOUT_TEST_SERVER and GOLDSCOUT_TEST_GITHUB to test the crons")
class CronTests(unittest.TestCase):
    """The server's cron triggers start GitHub workflows (a local stand-in for
    GitHub's API records the requests), and the hourly one sends alerts
    (.dev.vars ALERT_WEBHOOK_URL=http://127.0.0.1:<GOLDSCOUT_TEST_GITHUB>/alert,
    the same stand-in)."""

    @classmethod
    def setUpClass(cls):
        cls.calls = queue.Queue()
        calls = cls.calls

        class GitHub(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                calls.put((self.path, self.headers.get("Authorization"), json.loads(body or b"{}")))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        cls.github = http.server.HTTPServer(("127.0.0.1", int(GITHUB_PORT)), GitHub)
        threading.Thread(target=cls.github.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.github.shutdown()
        cls.github.server_close()

    def run_cron(self, cron):
        url = SERVER + "/cdn-cgi/handler/scheduled?cron=" + cron.replace(" ", "+")   # wrangler 4
        with urllib.request.urlopen(url, timeout=10) as response:
            response.read()

    alerts = []   # every alert posted while these tests ran

    def started(self):
        """The workflows started since the last look; alerts are set aside."""
        calls = []
        while True:
            try:
                call = self.calls.get(timeout=3)
            except queue.Empty:
                return calls
            if call[0] == "/alert":
                CronTests.alerts.append(call[2])
            else:
                calls.append(call)

    def test_alerts_go_out_once_and_never_mention_anyone(self):
        self.run_cron("17 * * * *")
        self.started()
        before = len(self.alerts)
        self.run_cron("17 * * * *")
        self.started()
        self.assertEqual(len(self.alerts), before)          # nothing new: nothing repeats within the day
        if os.environ.get("GOLDSCOUT_TEST_FRESH_DB"):        # CI: the first run ever says alerts are on
            self.assertTrue(any("alerts are on" in a["content"] for a in self.alerts))
        for alert in self.alerts:
            self.assertEqual(alert["allowed_mentions"], {"parse": []})
            self.assertTrue(alert["content"])

    def test_a_name_waiting_for_review_is_announced_without_the_name(self):
        install = new_install()
        token = register(install)[1]["token"]
        headers = {"X-GoldScout-Install": install, "Authorization": "Bearer " + token,
                   "Content-Type": "application/json"}
        name = "Cron Tester %d" % random.randint(100, 999)
        self.assertEqual(raw("/v1/leaderboard/me", json.dumps({"public": True, "name": name}), headers, "PUT")[0], 200)
        before = len(self.alerts)
        self.run_cron("17 * * * *")
        self.started()
        sent = [a["content"] for a in self.alerts[before:]]
        self.assertTrue(any("waiting for your approval" in text and "#names" in text for text in sent), sent)
        self.assertFalse(any(name in text for text in sent))
        before = len(self.alerts)
        self.run_cron("17 * * * *")
        self.started()
        self.assertEqual(self.alerts[before:], [])                       # once, not every hour
        raw("/v1/leaderboard/me", json.dumps({"public": False}), headers, "PUT")

    def test_each_cron_starts_its_workflow(self):
        for cron, workflows in (("7,22,37,52 * * * *", ["ah-prices.yml"]), ("17 * * * *", ["data-merge.yml"]),
                                ("0 15 * * *", ["data-release.yml", "site-refresh.yml", "backup.yml"])):
            with self.subTest(cron):
                self.run_cron(cron)
                self.assertEqual(self.started(), [(
                    "/repos/Alkhara/GoldScout-WoW/actions/workflows/%s/dispatches" % workflow,
                    "Bearer local-dispatch-token", {"ref": "main"}) for workflow in workflows])

    def test_other_crons_start_nothing(self):
        self.run_cron("0 0 * * *")
        self.assertEqual(self.started(), [])


def fetch(path, headers=None, method="GET", body=None):
    """(status, headers, text) for any response."""
    request = urllib.request.Request(SERVER + path, headers=headers or {}, method=method,
                                     data=body.encode() if body is not None else None)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read().decode()


@unittest.skipUnless(SERVER and ACCESS_PORT, "set GOLDSCOUT_TEST_SERVER and GOLDSCOUT_TEST_ACCESS to test the admin page")
class AdminTests(unittest.TestCase):
    """The admin dashboard opens only with a valid Cloudflare Access token (or
    the admin token for its API). Needs .dev.vars ACCESS_TEAM_DOMAIN=
    test.cloudflareaccess.com, ACCESS_AUD=test-audience and ACCESS_CERTS_URL=
    http://127.0.0.1:<GOLDSCOUT_TEST_ACCESS>/certs; a stand-in serves the keys."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        made = subprocess.run(["node", str(ROOT / "tests" / "access_jwt.mjs")], capture_output=True, text=True,
                              check=True)
        data = json.loads(made.stdout)
        cls.tokens = data["tokens"]
        keys = json.dumps(data["jwks"]).encode()

        class Certs(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(keys)

            def log_message(self, *args):
                pass

        cls.certs = http.server.HTTPServer(("127.0.0.1", int(ACCESS_PORT)), Certs)
        threading.Thread(target=cls.certs.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.certs.shutdown()
        cls.certs.server_close()

    def as_user(self, token):
        return {"Cf-Access-Jwt-Assertion": token}

    def test_closed_without_a_valid_access_token(self):
        self.assertEqual(fetch("/admin")[0], 403)
        self.assertEqual(fetch("/admin/api/summary")[0], 403)
        for name in ("wrongAudience", "expired", "wrongIssuer", "wrongKey", "unknownKey", "tampered", "unsigned"):
            with self.subTest(name):
                status, _, text = fetch("/admin/api/summary", self.as_user(self.tokens[name]))
                self.assertEqual(status, 403)
                self.assertNotIn("live", text)
        self.assertEqual(fetch("/admin", {"Authorization": "Bearer " + ADMIN})[0], 403)   # the page needs Access

    def test_open_with_access(self):
        status, headers, page = fetch("/admin", self.as_user(self.tokens["good"]))
        self.assertEqual(status, 200)
        self.assertIn("GoldScout admin", page)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, script = fetch("/admin/app.js", self.as_user(self.tokens["good"]))
        self.assertEqual((status, headers["Content-Type"].split(";")[0]), (200, "text/javascript"))
        self.assertNotIn("innerHTML", script)
        status, _, text = fetch("/admin/api/summary", self.as_user(self.tokens["good"]))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text)["live"]["who"], "admin@example.com")

    def test_stats_snapshot_round_trip(self):
        def put(body, admin=ADMIN):
            return fetch("/v1/admin/stats", {"Authorization": "Bearer " + admin,
                                             "Content-Type": "application/json"}, "PUT", body)
        self.assertEqual(put('{"generated": 1}', admin="wrong")[0], 401)
        for bad in ("nope", "[1]", '{"no": "generated"}'):
            with self.subTest(bad):
                self.assertEqual(put(bad)[0], 400)
        generated = int(time.time())
        self.assertEqual(put(json.dumps({"generated": generated, "players": [{"tag": "abcde"}]}))[0], 200)
        status, _, text = fetch("/admin/api/summary", {"Authorization": "Bearer " + ADMIN})
        self.assertEqual(status, 200)
        summary = json.loads(text)
        self.assertEqual(summary["snapshot"]["generated"], generated)
        self.assertEqual(summary["live"]["who"], "admin token")
        self.assertIn("installs", summary["live"])


if __name__ == "__main__":
    unittest.main()
