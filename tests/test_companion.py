"""Tests for the companion's SavedVariables reader."""
import os
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
sys.path.insert(0, str(ROOT / "tools"))

import savedvars  # noqa: E402
import submission  # noqa: E402

EXPORT = ("GoldScout-export 2^abcdefghijkl^4\n"
          "3812^11^0^19^20^1440^0.1179^0.2989^11^Clattering Crawler^2674:4:4,3010:7:7^")

# Shaped like a real GoldScout.lua, with the quirks WoW writes: array index
# comments, escapes, nested tables, booleans and a second variable.
SAVED = r'''
GoldScoutDB = {
["settings"] = {
["autoScan"] = true,
["killsPerHour"] = 70,
},
["hunts"] = {
{
["item"] = 3685,
["label"] = "Say \"hi\"\\ok",
}, -- [1]
},
["installID"] = "abcdefghijkl",
["exports"] = {
["seq"] = 4,
["list"] = {
[3] = "GoldScout-export 2^abcdefghijkl^3\n3812^5^0^19^20^1440^0.1179^0.2989^5^Clattering Crawler^3010:3:3^",
[4] = "GoldScout-export 2^abcdefghijkl^4\n3812^11^0^19^20^1440^0.1179^0.2989^11^Clattering Crawler^2674:4:4,3010:7:7^",
},
},
["drops"] = {
[3812] = {
["k"] = 11,
["p"] = 0,
["i"] = {
[3010] = {
["q"] = 7,
["d"] = 7,
},
},
},
},
}
GoldScoutCharDB = nil
'''


class LuaReaderTests(unittest.TestCase):
    def test_parses_saved_variables(self):
        variables = savedvars.parse_saved_variables(SAVED)
        db = variables["GoldScoutDB"]
        self.assertIs(db["settings"]["autoScan"], True)
        self.assertEqual(db["hunts"][1]["label"], 'Say "hi"\\ok')
        self.assertEqual(db["drops"][3812]["i"][3010], {"q": 7, "d": 7})
        self.assertEqual(db["exports"]["list"][4], EXPORT)
        self.assertIsNone(variables["GoldScoutCharDB"])

    def test_decimal_escapes_are_utf8(self):
        variables = savedvars.parse_saved_variables('X = { ["n"] = "Caf\\195\\169", }')
        self.assertEqual(variables["X"]["n"], "Café")

    def test_rejects_code(self):
        with self.assertRaises(savedvars.LuaError):
            savedvars.parse_saved_variables("X = os.execute('calc')")


class AccountTests(unittest.TestCase):
    def make_install(self, tmp, saved_text, account="ACCOUNT1"):
        forever = Path(tmp) / "World of Warcraft" / "_forever_"
        folder = forever / "WTF" / "Account" / account / "SavedVariables"
        folder.mkdir(parents=True)
        (folder / "GoldScout.lua").write_text(saved_text, encoding="utf-8")
        return forever

    def test_reads_latest_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            forever = self.make_install(tmp, SAVED)
            accounts = savedvars.read_accounts(forever)
            self.assertEqual(len(accounts), 1)
            account = accounts[0]
            self.assertEqual((account.name, account.install_id, account.seq), ("ACCOUNT1", "abcdefghijkl", 4))
            self.assertEqual(account.export, EXPORT)
            self.assertTrue(account.has_loot)
            self.assertEqual(submission.parse(account.export).errors, [])

    def test_reads_recovery_secret(self):
        secret = "0123456789abcdefghijklmnopqrstuv"
        for value, expected in ((secret, secret), ("short", None)):
            with tempfile.TemporaryDirectory() as tmp:
                saved = SAVED.replace("GoldScoutDB = {", 'GoldScoutDB = { ["recoverySecret"] = "%s",' % value, 1)
                self.assertEqual(savedvars.read_accounts(self.make_install(tmp, saved))[0].recovery, expected)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(savedvars.read_accounts(self.make_install(tmp, SAVED))[0].recovery)

    def test_upload_sends_recovery_secret(self):
        import uploader
        sent = {}

        def fake_send(request, timeout):
            sent.update({k.lower(): v for k, v in request.header_items()})
            return {"status": "stored"}

        with mock.patch.object(uploader, "_send", fake_send), \
                mock.patch.dict(os.environ, {"GOLDSCOUT_UPLOAD_URL": "https://example.invalid"}):
            uploader.upload("x", "tok", recovery="0123456789abcdefghijklmnopqrstuv")
            self.assertEqual(sent["x-goldscout-recovery"], "0123456789abcdefghijklmnopqrstuv")
            sent.clear()
            uploader.upload("x", "tok")
            self.assertNotIn("x-goldscout-recovery", sent)

    def test_old_addon_without_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            forever = self.make_install(tmp, 'GoldScoutDB = { ["drops"] = { [1] = { ["k"] = 3, }, }, }')
            account = savedvars.read_accounts(forever)[0]
            self.assertIsNone(account.export)
            self.assertTrue(account.has_loot)

    def test_region_is_the_most_recently_played(self):
        saved = (SAVED.replace("GoldScoutDB = {", 'GoldScoutDB = {\n["seenMarkets"] = { ["A-Horde"] = 100, '
                               '["B-Horde"] = 200 },\n["marketRegions"] = { ["A-Horde"] = "us", '
                               '["B-Horde"] = "eu", ["C-Horde"] = "mars" },', 1))
        with tempfile.TemporaryDirectory() as tmp:
            account = savedvars.read_accounts(self.make_install(tmp, saved))[0]
            self.assertEqual(account.region, "eu")
            account.market_regions = {}
            self.assertIsNone(account.region)   # an addon from before 0.9.0

    def test_finds_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            forever = self.make_install(tmp, SAVED)
            self.assertEqual(savedvars.normalize_wow_folder(Path(tmp) / "World of Warcraft"), forever)
            self.assertEqual(savedvars.normalize_wow_folder(forever / "WTF" / "Account"), forever)
            self.assertIsNone(savedvars.normalize_wow_folder(Path(tmp)))
            self.assertEqual(len(savedvars.saved_variables_files(forever)), 1)


class GameRunningTests(unittest.TestCase):
    """Update notifications wait while any WoW client is open."""

    def test_any_wow_client_counts(self):
        import system
        for name in ("wow.exe", "wowclassic.exe"):
            self.assertTrue(system.game_running({"explorer.exe", name}))
        self.assertFalse(system.game_running({"explorer.exe", "battle.net.exe", "wowup.exe"}))

    def test_mac_clients_count(self):
        import system
        names = system.parse_ps("/sbin/launchd\n/Applications/World of Warcraft/_forever_/World of Warcraft.app/"
                                "Contents/MacOS/World of Warcraft\n/Applications/Battle.net.app/Contents/MacOS/"
                                "Battle.net\n")
        self.assertIn("world of warcraft", names)
        self.assertTrue(system.game_running(names))
        self.assertTrue(system.game_running({"world of warcraft classic"}))
        self.assertFalse(system.game_running(system.parse_ps("/sbin/launchd\n/Applications/Battle.net.app/"
                                                             "Contents/MacOS/Battle.net\n")))

    def test_ps_failure_means_nothing_running(self):
        import system

        def broken(*args, **kwargs):
            raise OSError("no ps")
        self.assertEqual(system._ps_process_names(run=broken), set())

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_sees_this_process(self):
        import system
        names = system.running_process_names()
        self.assertIn(Path(sys.executable).name.lower(), names)
        self.assertTrue(all(name == name.lower() for name in names))


class MacBuildTests(unittest.TestCase):
    def test_the_mac_build_refuses_apples_old_tk(self):
        import importlib.util  # site/build.py is also "build", so load this one by path
        spec = importlib.util.spec_from_file_location("companion_build", ROOT / "companion" / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        self.assertIn("python.org", build.mac_tk_problem(8.5, "8.5.9"))
        self.assertIsNone(build.mac_tk_problem(8.6, "8.6.15"))
        self.assertIsNone(build.mac_tk_problem(9.0, "9.0.1"))



class HttpsTests(unittest.TestCase):
    def test_clients_use_the_api_domain_not_workers_dev(self):
        # Installed copies keep their address for good, so it must be ours.
        # Only the server's own config and deploy check name workers.dev
        # (kept on for copies from v0.12.0 and earlier).
        import uploader
        self.assertEqual(uploader.UPLOAD_URL, "https://api.wowgoldscout.com")
        root = Path(__file__).resolve().parent.parent
        for rel in ("site/build.py", "site/prices.js", "tools/ah_prices.py", "tools/admin_stats.py",
                    "tools/bundle_prices.py", "tools/verify_release.py", ".github/workflows/data-merge.yml"):
            self.assertNotIn("workers.dev", (root / rel).read_text(encoding="utf-8"), rel)

    def test_every_request_checks_certificates(self):
        import ssl
        import uploader
        uploader.https_context.cache_clear()
        context = uploader.https_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_certifis_certificates_are_trusted_with_the_systems(self):
        # Windows can lack a root a site uses (GitHub's failed the update check):
        # certifi's list is added to the system's, never instead of it.
        import types
        import uploader
        from unittest import mock
        fake = types.SimpleNamespace(where=lambda: "/bundled/cacert.pem")
        uploader.https_context.cache_clear()
        try:
            with mock.patch.dict(sys.modules, {"certifi": fake}), \
                    mock.patch.object(uploader.ssl, "create_default_context") as create:
                context = uploader.https_context()
            create.assert_called_once_with()
            context.load_verify_locations.assert_called_once_with(cafile="/bundled/cacert.pem")
        finally:
            uploader.https_context.cache_clear()

    def test_without_certifi_the_systems_certificates_are_used(self):
        import uploader
        from unittest import mock
        uploader.https_context.cache_clear()
        try:
            with mock.patch.dict(sys.modules, {"certifi": None}), \
                    mock.patch.object(uploader.ssl, "create_default_context") as create:
                context = uploader.https_context()
            self.assertIs(context, create.return_value)
            context.load_verify_locations.assert_not_called()
        finally:
            uploader.https_context.cache_clear()

    def test_every_build_bundles_certifi(self):
        root = Path(__file__).resolve().parent.parent / "companion"
        pins = {name: re.search(r"^certifi==(\S+)$", (root / name).read_text(encoding="utf-8"), re.M)
                for name in ("requirements.txt", "requirements-mac.txt")}
        self.assertTrue(all(pins.values()), pins)
        self.assertEqual(pins["requirements.txt"].group(1), pins["requirements-mac.txt"].group(1))
        build = (root / "build.py").read_text(encoding="utf-8")
        self.assertEqual(build.count('"--hidden-import", "certifi"'), 2)   # Windows and Mac

    def test_no_companion_module_calls_urlopen_itself(self):
        for path in (ROOT / "companion").glob("*.py"):
            if path.name != "uploader.py":
                self.assertNotIn("urlopen(", path.read_text(encoding="utf-8"), path.name)


try:
    import app  # noqa: E402  (needs tkinter)
except ImportError:
    app = None


@unittest.skipUnless(app, "tkinter isn't available")
class UpdateNoticeTests(unittest.TestCase):
    """Data releases ship daily; the desktop notice about a new version comes at most weekly."""
    DAY = 86400

    def test_the_first_update_is_told(self):
        self.assertTrue(app.should_notify({}, "0.12.2", 1_800_000_000))

    def test_a_version_is_told_once(self):
        config = {"update_notified": "0.12.2", "update_notified_at": 0}
        self.assertFalse(app.should_notify(config, "0.12.2", 1_800_000_000))

    def test_a_newer_version_waits_a_week_after_the_last_notice(self):
        config = {"update_notified": "0.12.2", "update_notified_at": 1_800_000_000}
        self.assertFalse(app.should_notify(config, "0.12.3", 1_800_000_000 + self.DAY))
        self.assertFalse(app.should_notify(config, "0.12.8", 1_800_000_000 + 7 * self.DAY - 1))
        self.assertTrue(app.should_notify(config, "0.12.8", 1_800_000_000 + 7 * self.DAY))

    def test_a_notice_from_an_older_companion_has_no_time_and_doesnt_block(self):
        self.assertTrue(app.should_notify({"update_notified": "0.12.1"}, "0.12.2", 1_800_000_000))



class FakeButton:
    def __init__(self):
        self.shown = False

    def pack(self, **_):
        self.shown = True

    def pack_forget(self):
        self.shown = False


@unittest.skipUnless(app, "tkinter isn't available")
class CheckButtonTests(unittest.TestCase):
    """The window's Check for updates shows when the tray menu's does, and hides while a check runs."""

    def window(self, packaged=True, **state):
        values = dict(update=None, updating=False, checking=False, check_button=FakeButton(),
                      can_update=lambda: packaged)
        values.update(state)
        return _Window(values)

    def shown(self, **state):
        window = self.window(**state)
        app.App.show_check_button(window)
        return window.check_button.shown

    def test_shown_with_no_update_waiting(self):
        self.assertTrue(self.shown())

    def test_hidden_while_an_update_waits_or_installs_or_a_check_runs(self):
        self.assertFalse(self.shown(update=object()))
        self.assertFalse(self.shown(updating=True))
        self.assertFalse(self.shown(checking=True))

    def test_hidden_when_running_from_source(self):
        self.assertFalse(self.shown(packaged=False))


class SameThread:
    """threading.Thread that does its work in start(), so a test sees the result."""
    def __init__(self, target, daemon=None):
        self.start = target


@unittest.skipUnless(app, "tkinter isn't available")
class UpdateFlowTests(unittest.TestCase):
    """Update installs the latest version, not the one found hours ago; and with
    Update automatically on, it happens by itself while nobody's busy."""

    def setUp(self):
        self.latest = self.release("0.12.123")   # what GitHub says now
        self.state, self.game, self.writable = "withdrawn", False, True
        self.downloaded, self.launched, self.cleaned, self.told = [], [], [], []
        self.during_download = lambda: None
        window = self.window = app.App.__new__(app.App)   # no window, tray or timers
        window.root = mock.Mock()
        window.root.state.side_effect = lambda: self.state
        window.root.after.side_effect = lambda ms, job: (ms, job)
        window.config, window.events = {}, app.queue.Queue()
        window.update, window.updating, window.checking = self.release("0.12.121"), False, False
        window.uploading = window.pricing = window.sending_errors = False
        window.tray = window.instance = window.notify_timer = None
        window.update_label = mock.Mock()
        window.can_update = lambda: True
        window.exe = lambda: Path("companion") / "GoldScoutCompanion.exe"
        window.set_update_text = lambda text, button=None: setattr(self, "shown", (text, button))
        window.update_controls = lambda: None
        window.wait_for_handover = lambda deadline: None
        window.notify_update = lambda: self.told.append(window.update and window.update.version)
        for target, name, value in (
                (app.threading, "Thread", SameThread), (app, "save_config", lambda config: None),
                (app.updater, "check", self.check), (app.updater, "download", self.download),
                (app.updater, "prepare", lambda new, folder: new), (app.updater, "verify", lambda new: None),
                (app.updater, "can_install", lambda: True),
                (app.updater, "can_write", lambda folder: self.writable),
                (app.updater, "swap", lambda current, new: None),
                (app.updater, "clean_up", self.cleaned.append),
                (app.updater, "launch", lambda exe, args: self.launched.append(args)),
                (app.system, "game_running", lambda: self.game),
                (app.webbrowser, "open", mock.Mock()), (app.messagebox, "showinfo", mock.Mock())):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def release(version):
        return app.updater.Update(version, "https://example.invalid/exe", 1, "0" * 64, "page of " + version)

    def check(self, current):
        if isinstance(self.latest, Exception):
            raise self.latest
        return self.latest

    def download(self, update, folder, current, progress=None):
        self.downloaded.append(update.version)
        self.during_download()
        return Path(folder) / "new.exe"

    def run_events(self):
        while not self.window.events.empty():
            self.window.events.get_nowait()()

    def found(self, version):
        self.window.update_found(self.release(version))
        self.run_events()

    # -- clicking Update
    def test_update_installs_the_latest_version_not_the_one_on_offer(self):
        self.window.start_update()
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123"])
        self.assertEqual(self.shown, ("Starting 0.12.123...", None))
        self.assertEqual(self.launched, [["--after-update", "--tray"]])

    def test_a_second_click_during_the_check_does_nothing(self):
        self.window.start_update()
        self.window.start_update()
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123"])

    def test_github_not_answering_still_tries_the_known_version(self):
        self.latest = app.updater.UpdateError("offline")
        self.window.start_update()
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.121"])

    def test_a_withdrawn_release_isnt_installed(self):
        self.latest = None
        self.window.start_update()
        self.run_events()
        self.assertEqual(self.downloaded, [])
        self.assertEqual(self.shown, ("You have the latest version.", None))
        self.assertFalse(self.window.updating)

    def test_where_it_cant_replace_itself_the_latest_versions_page_opens(self):
        self.writable = False
        self.window.start_update()
        self.run_events()
        app.webbrowser.open.assert_called_once_with("page of 0.12.123")
        self.assertEqual(self.downloaded, [])
        self.assertFalse(self.window.updating)

    # -- Update automatically
    def test_off_unless_turned_on(self):
        self.assertFalse(self.window.auto_update())
        self.found("0.12.121")
        self.assertEqual((self.downloaded, self.told), ([], ["0.12.121"]))

    def test_installs_the_latest_by_itself_and_stays_in_the_tray(self):
        self.window.config["auto_update"] = True
        self.state = "iconic"
        self.found("0.12.121")
        self.assertEqual((self.downloaded, self.told), (["0.12.123"], []))
        self.assertEqual(self.launched, [["--after-update", "--tray"]])

    def test_waits_while_someone_or_something_is_busy(self):
        self.window.config["auto_update"] = True
        for busy in ("window", "game", "uploading", "pricing", "sending_errors"):
            self.state, self.game = "normal" if busy == "window" else "withdrawn", busy == "game"
            for name in ("uploading", "pricing", "sending_errors"):
                setattr(self.window, name, busy == name)
            self.found("0.12.121")
            self.assertEqual((self.downloaded, self.told), ([], []), busy)
            self.assertEqual(self.window.notify_timer[0], app.GAME_CHECK_MS, busy)
        self.window.sending_errors = False
        self.window.notify_timer[1]()   # a minute later, all quiet
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123"])

    def test_opening_the_game_during_the_download_puts_it_off(self):
        self.window.config["auto_update"] = True
        self.during_download = lambda: setattr(self, "game", True)
        self.found("0.12.121")
        self.assertEqual((self.launched, self.cleaned), ([], [Path("companion")]))
        self.assertFalse(self.window.updating)
        self.assertEqual(self.shown, ("Version 0.12.123 is available.", "Update"))
        self.assertEqual(self.window.notify_timer[0], app.GAME_CHECK_MS)

    def test_a_version_that_didnt_start_isnt_retried_by_itself(self):
        self.window.config.update(auto_update=True, update_failed="0.12.123")
        self.found("0.12.121")   # an older one on offer leads to the failed one
        self.found("0.12.123")
        self.assertEqual((self.downloaded, self.told), ([], ["0.12.123", "0.12.123"]))
        self.assertFalse(self.window.updating)
        self.window.start_update()   # by hand it is
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123"])

    # -- an antivirus blocks it
    def test_a_blocked_update_is_explained_and_not_retried_by_itself(self):
        self.window.config["auto_update"] = True
        self.window.tray = mock.Mock(HAS_NOTIFICATION=True)
        with mock.patch.object(app.updater, "verify", side_effect=app.updater.BlockedError()):
            self.found("0.12.121")
        self.assertEqual((self.downloaded, self.launched), (["0.12.123"], []))
        self.assertEqual(self.shown, ("Your antivirus blocked version 0.12.123.", "Try again"))
        self.assertIn("blocked GoldScout Companion 0.12.123", self.window.tray.notify.call_args[0][0])
        app.messagebox.showinfo.assert_not_called()
        self.assertFalse(self.window.updating)
        self.found("0.12.123")   # six hours later
        self.assertEqual(self.downloaded, ["0.12.123"])
        self.assertEqual(self.shown, ("Version 0.12.123 was blocked by antivirus.", "Update"))
        self.latest = self.release("0.12.130")
        self.found("0.12.130")   # the next one is worth a try
        self.assertEqual(self.downloaded, ["0.12.123", "0.12.130"])

    def test_no_notice_about_a_blocked_version(self):
        self.window.tray = mock.Mock(HAS_NOTIFICATION=True)
        self.window.config["update_blocked"] = "0.12.121"
        app.App.notify_update(self.window)
        self.window.tray.notify.assert_not_called()
        self.window.update = self.release("0.12.122")
        app.App.notify_update(self.window)
        self.window.tray.notify.assert_called_once()

    def test_a_blocked_update_by_hand_gets_a_message_and_another_try(self):
        self.state = "normal"
        with mock.patch.object(app.updater, "swap", side_effect=app.updater.BlockedError()):
            self.window.start_update()
            self.run_events()
        self.assertIn("still works", app.messagebox.showinfo.call_args[0][1])
        self.assertEqual(self.launched, [])
        self.window.start_update()
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123", "0.12.123"])
        self.assertEqual(len(self.launched), 1)

    def test_blocked_when_it_starts_puts_the_old_one_back(self):
        self.window.start_tray = lambda: None
        error = OSError(22, "virus")
        error.winerror = 225
        with mock.patch.object(app.updater, "launch", side_effect=error), \
                mock.patch.object(app.updater, "rollback") as rollback, \
                mock.patch.object(app.updater, "taken_away", lambda path: False):
            self.window.start_update()
            self.run_events()
        rollback.assert_called_once()
        self.assertEqual(self.window.config, {"update_blocked": "0.12.123"})

    def test_where_it_cant_replace_itself_it_only_tells(self):
        self.window.config["auto_update"] = True
        self.writable = False
        self.found("0.12.121")
        self.assertEqual((self.downloaded, self.told), ([], ["0.12.121"]))
        app.webbrowser.open.assert_not_called()

    def test_turning_it_on_installs_a_waiting_update_and_off_stops_waiting(self):
        self.game = True
        self.window.set_auto_update(True)
        timer = self.window.notify_timer
        self.assertEqual((timer[0], self.downloaded), (app.GAME_CHECK_MS, []))
        self.window.set_auto_update(False)
        self.window.root.after_cancel.assert_called_once_with(timer)
        self.assertIsNone(self.window.notify_timer)
        self.game = False
        self.window.set_auto_update(True)
        self.run_events()
        self.assertEqual(self.downloaded, ["0.12.123"])


class _Window:
    def __init__(self, values):
        self.__dict__.update(values)


if __name__ == "__main__":
    unittest.main()


class ThemeTests(unittest.TestCase):
    """The window follows Windows' app mode: light keeps the vista look, dark recolors everything."""

    def test_reads_windows_app_mode(self):
        import theme
        for value, dark in ((0, True), (1, False)):
            fake = mock.MagicMock()
            fake.QueryValueEx.return_value = (value, 4)
            with mock.patch.object(theme.system, "WINDOWS", True), mock.patch.dict(sys.modules, {"winreg": fake}):
                self.assertIs(theme.windows_dark(), dark)
        fake = mock.MagicMock()
        fake.OpenKey.side_effect = OSError("no key")
        with mock.patch.object(theme.system, "WINDOWS", True), mock.patch.dict(sys.modules, {"winreg": fake}):
            self.assertFalse(theme.windows_dark())   # older Windows: light
        with mock.patch.object(theme.system, "WINDOWS", False):
            self.assertFalse(theme.windows_dark())

    @unittest.skipUnless(sys.platform == "win32", "Windows' themes")
    def test_switches_live(self):
        import tkinter as tk
        from tkinter import ttk
        import theme
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            root.withdraw()
            current = theme.Theme(root, watch=False)
            text = tk.Text(root)
            current.text(text)
            dialog = tk.Toplevel(root)
            current.window(dialog)
            for dark in (True, False, True):
                current.apply(dark=dark)
                self.assertEqual(current.style.theme_use(), "clam" if dark else "vista")
                muted = current.style.lookup(theme.MUTED, "foreground")
                self.assertEqual(muted, theme.DARK["muted"] if dark else theme.LIGHT_INKS["muted"])
                self.assertEqual(str(text.cget("background")), theme.DARK["bg"] if dark else current.light_bg)
                self.assertEqual(str(dialog.cget("background")), theme.DARK["bg"] if dark else current.light_bg)
            dialog.destroy()
            current.apply(dark=False)   # a closed dialog is dropped, not an error
            self.assertEqual(current.windows, [root])
            self.assertIsInstance(ttk.Label(root, style=theme.LINK), ttk.Label)
        finally:
            root.destroy()
