"""tools/companion_release.py: a release whose companion code hasn't changed gets the last one's signed apps, byte for
byte, and says which companion version they are."""
import contextlib
import hashlib
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import companion_release  # noqa: E402
import latest_release  # noqa: E402
import verify_release  # noqa: E402

EXE, ZIP, NOTE = latest_release.APPS["Windows"], latest_release.APPS["Mac"], latest_release.VERSION_FILE


def exe(version):
    """An exe's version details as Windows stores them."""
    def text(value):
        return (value + "\0").encode("utf-16-le")
    return b"MZ" + text("FileVersion") + b"\0\0" + text(version) + text("ProductVersion") + text(version)


def mac(version):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(verify_release.MAC_INFO, plistlib.dumps({"CFBundleShortVersionString": version}))
    return out.getvalue()


class VersionTests(unittest.TestCase):
    def version(self, tag, code):
        return companion_release.companion_version(tag, list(code) + ["v0.12.x", "vault"], code.get)

    def test_the_first_release_with_this_code(self):
        code = {"v0.12.9": "a", "v0.12.10": "b", "v0.12.11": "b", "v0.12.12": "b", "v0.12.13": "c"}
        self.assertEqual(self.version("v0.12.12", code), "0.12.10")
        self.assertEqual(self.version("v0.12.10", code), "0.12.10")   # changed here
        self.assertEqual(self.version("v0.12.13", code), "0.12.13")

    def test_code_that_came_back_is_a_new_version(self):
        self.assertEqual(self.version("v0.12.3", {"v0.12.1": "a", "v0.12.2": "b", "v0.12.3": "a"}), "0.12.3")


class FingerprintTests(unittest.TestCase):
    """On a small git repository."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        patch = mock.patch.object(companion_release, "ROOT", self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        # In a git hook, GIT_DIR points at GoldScout's own repository: init and commit would change that one.
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in [name for name in os.environ if name.startswith("GIT_")]:
            del os.environ[name]
        self.git("init", "-q")
        self.assertTrue((self.folder / ".git").is_dir())
        self.first = self.commit({"companion/app.py": 'VERSION = "0.1.0"  # x\nprint(1)\n', "companion/README.md": "a",
                                  "tools/submission.py": "1", "GoldScout/Data.lua": "1"})

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              cwd=self.folder, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def same(self, files):
        return companion_release.fingerprint(self.commit(files)) == companion_release.fingerprint(self.first)

    def test_what_isnt_a_change(self):
        self.assertTrue(self.same({"companion/app.py": 'VERSION = "0.2.0"  # x\nprint(1)\n',
                                   "companion/README.md": "b", "GoldScout/Data.lua": "2"}))

    def test_what_is(self):
        for name, text in (("companion/app.py", 'VERSION = "0.1.0"  # x\nprint(2)\n'), ("tools/submission.py", "2"),
                           ("companion/requirements-build.txt", "pyinstaller==7"), ("companion/new.py", "")):
            with self.subTest(name=name):
                self.first = self.git("rev-parse", "HEAD")
                self.assertFalse(self.same({name: text}))

    def test_everything_build_bundles_counts(self):
        source = (ROOT / "companion" / "build.py").read_text(encoding="utf-8")
        self.assertIn('"--hidden-import", "submission"', source)
        self.assertIn('LOGO = ROOT / "docs" / "logo" / "goldscout-logo-1024.png"', source)
        self.assertNotRegex((ROOT / "tools" / "submission.py").read_text(encoding="utf-8"),
                            r"(?m)^(import|from) (?!math|re\b|unicodedata|collections)")


class GitHub:
    """The releases and files behind the gh commands."""

    def __init__(self, releases):
        self.files = {tag: dict(files) for tag, files in releases.items()}
        self.broken = set()

    def api(self, path):
        return [{"tag_name": tag, "draft": False, "assets": [
            {"name": name, "state": "uploaded", "digest": "sha256:" + hashlib.sha256(body).hexdigest()}
            for name, body in files.items()]} for tag, files in self.files.items()]

    def gh(self, *args):
        action, tag = args[1:3]
        if action == "download":
            name = args[args.index("--pattern") + 1]
            body = self.files[tag][name] + (b"?" if name in self.broken else b"")
            (Path(args[args.index("--dir") + 1]) / name).write_bytes(body)
        else:
            assert action == "upload" and "--clobber" in args
            self.files[tag][Path(args[3]).name] = Path(args[3]).read_bytes()

    def run(self, command, tag, version):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            out.touch()
            with mock.patch.object(latest_release, "gh", self.gh), mock.patch.object(latest_release, "api", self.api), \
                    mock.patch.object(companion_release, "version_of", lambda tag: version), \
                    mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(out)}), \
                    contextlib.redirect_stdout(io.StringIO()):
                getattr(companion_release, command)(tag)
            return out.read_text(encoding="utf-8").split()


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.github = GitHub({"v0.12.132": {NOTE: b"{}"}, "v0.12.131": {NOTE: b"{}", EXE: exe("0.12.130")},
                              "v0.12.130": {NOTE: b"{}", EXE: exe("0.12.130"), ZIP: mac("0.12.130")},
                              "v0.12.128": {EXE: b"old", ZIP: b"old"}})

    def test_the_same_files(self):
        self.assertEqual(self.github.run("reuse", "v0.12.132", "0.12.130"), ["windows=reused", "mac=reused"])
        self.assertEqual(self.github.files["v0.12.132"][EXE], exe("0.12.130"))
        self.assertEqual(self.github.files["v0.12.132"][ZIP], mac("0.12.130"))

    def test_new_code_is_built(self):
        self.assertEqual(self.github.run("reuse", "v0.12.132", "0.12.132"), [])
        self.assertEqual(list(self.github.files["v0.12.132"]), [NOTE])

    def test_an_app_nobody_built_yet_is_built(self):
        del self.github.files["v0.12.130"][ZIP]   # no Mac was free
        self.assertEqual(self.github.run("reuse", "v0.12.132", "0.12.130"), ["windows=reused"])

    def test_a_bad_copy_isnt_attached(self):
        self.github.broken.add(EXE)
        self.github.files["v0.12.130"][ZIP] = mac("0.12.129")
        self.assertEqual(self.github.run("reuse", "v0.12.132", "0.12.130"), [])
        self.assertEqual(list(self.github.files["v0.12.132"]), [NOTE])

    def test_attaches_the_version(self):
        self.assertEqual(self.github.run("attach_version", "v0.12.132", "0.12.130"), ["version=0.12.130"])
        self.assertEqual(json.loads(self.github.files["v0.12.132"][NOTE]), {"version": "0.12.130"})


class AppVersionTests(unittest.TestCase):
    def problem(self, name, body, version="0.12.130"):
        path = Path(tempfile.mkdtemp()) / name
        path.write_bytes(body)
        return verify_release.wrong_companion(path, version)

    def test_reads_both_apps(self):
        self.assertIsNone(self.problem(EXE, exe("0.12.130")))
        self.assertIsNone(self.problem(ZIP, mac("0.12.130")))
        self.assertIn("companion 0.12.13,", self.problem(EXE, exe("0.12.13")))
        self.assertIn("without a version", self.problem(EXE, b"MZ"))
        self.assertIn("companion 0.12.1,", self.problem(ZIP, mac("0.12.1")))
        self.assertIn("no readable", self.problem(ZIP, b"not a zip"))

    def test_the_exe_says_what_it_is(self):
        details = build.version_info("0.12.130")
        self.assertIn("filevers=(0, 12, 130, 0)", details)
        self.assertIn("StringStruct('ProductName', 'GoldScout Companion')", details)
        compile(details, "version_info", "eval")


if __name__ == "__main__":
    unittest.main()
