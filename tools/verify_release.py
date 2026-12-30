#!/usr/bin/env python3
"""Checks a GoldScout release, or that the upload server is ready for one.

  python tools/verify_release.py assets DIR vX.Y.Z
      DIR holds the release's downloaded files. Checks the addon zip is there,
      its TOC version is the tag, every file the TOC lists is in the zip, it
      ships regional price estimates, and the companion exe is there (and
      signed, when checked on Windows), and the Mac app is in its zip when the
      release has one. Both apps report the version in companion.json
      (tools/companion_release.py; releases since December 2026 have it).

  python tools/verify_release.py server [URL]
      Checks the live upload server accepts the export version this addon
      writes (Learn.lua), so players' uploads won't be rejected. Sends a
      deliberately malformed export, so nothing is ever stored.

Exits 1 with a reason on the first problem.
"""
import json
import plistlib
import re
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SERVER = "https://api.wowgoldscout.com"
TERMS_VERSION = "2026-11-07"


def fail(message):
    print("FAIL: " + message)
    sys.exit(1)


MAC_INFO = "GoldScout Companion.app/Contents/Info.plist"


def wrong_companion(path, version):
    """Why this app (the exe, or the zipped Mac app) isn't companion `version`, or None when it is."""
    path = Path(path)
    if path.suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                found = plistlib.loads(archive.read(MAC_INFO)).get("CFBundleShortVersionString")
        except (KeyError, ValueError, zipfile.BadZipFile) as error:
            return "%s has no readable GoldScout Companion.app (%s)" % (path.name, error)
        return None if found == version else "%s is companion %s, not %s" % (path.name, found, version)
    # The exe's version details (companion/build.py), as Windows stores them: the
    # name, zeros up to a multiple of 4 bytes, the value.
    key = "FileVersion\0".encode("utf-16-le")
    values = re.findall(re.escape(key) + rb"(?:\0\0)?((?:[0-9.]\0)+)\0\0", path.read_bytes())
    found = [value.decode("utf-16-le") for value in values]
    return None if found == [version] else "%s is companion %s, not %s" % (
        path.name, " and ".join(found) or "without a version", version)


def check_assets(folder, tag):
    folder = Path(folder)
    zips = sorted(folder.glob("GoldScout-%s*.zip" % tag))
    if not zips:
        fail("no GoldScout-%s*.zip in %s" % (tag, folder))
    with zipfile.ZipFile(zips[0]) as archive:
        names = set(archive.namelist())
        toc = archive.read("GoldScout/GoldScout.toc").decode("utf-8", "replace")
        bundled = archive.read("GoldScout/Data_Prices.lua").decode("utf-8", "replace") \
            if "GoldScout/Data_Prices.lua" in names else ""
    version = re.search(r"^## Version:\s*(\S+)", toc, re.M)
    if not version or version.group(1) != tag:
        fail("TOC version is %r, expected %s" % (version and version.group(1), tag))
    listed = [line.strip() for line in toc.splitlines() if line.strip().endswith(".lua")]
    missing = [name for name in listed if "GoldScout/" + name not in names]
    if missing:
        fail("files listed in the TOC are missing from the zip: %s" % ", ".join(missing))
    print("ok   %s: version %s, %d Lua files" % (zips[0].name, tag, len(listed)))
    regions = re.findall(r"^  (\w+) = \{ snapshot = \d+, houses = \d+, items = \"\d", bundled, re.M)
    if not regions:
        fail("Data_Prices.lua in the zip has no regional price estimates (the empty stub was packaged)")
    print("ok   regional price estimates for %s" % ", ".join(regions))

    exe = folder / "GoldScoutCompanion.exe"
    if not exe.is_file() or exe.stat().st_size < 1_000_000:
        fail("GoldScoutCompanion.exe is missing or too small")
    if sys.platform == "win32":
        status = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-AuthenticodeSignature '%s').Status" % exe],
            capture_output=True, text=True).stdout.strip()
        if status != "Valid":
            fail("companion signature is %r" % status)
        print("ok   GoldScoutCompanion.exe: signature Valid")
    else:
        print("ok   GoldScoutCompanion.exe present (%d MB); signature checked in the companion job"
              % (exe.stat().st_size // 1_000_000))

    # The Mac app is attached only once Apple signing is set up.
    mac = folder / "GoldScoutCompanion-macOS.zip"
    if mac.is_file():
        with zipfile.ZipFile(mac) as archive:
            names = archive.namelist()
        if "GoldScout Companion.app/Contents/MacOS/GoldScout Companion" not in names:
            fail("GoldScoutCompanion-macOS.zip doesn't contain GoldScout Companion.app")
        print("ok   GoldScoutCompanion-macOS.zip: the app is there; signing checked in the companion-mac job")

    note = folder / "companion.json"
    if not note.is_file():
        fail("companion.json is missing, so every companion would be offered this release again and again")
    companion = str(json.loads(note.read_text(encoding="utf-8")).get("version"))
    if not re.fullmatch(r"\d+\.\d+\.\d+", companion) or key(companion) > key(tag[1:]):
        fail("companion.json says version %r, which can't be in %s" % (companion, tag))
    for app in (exe, mac):
        problem = app.is_file() and wrong_companion(app, companion)
        if problem:
            fail(problem)
    print("ok   both apps are companion %s" % companion if mac.is_file() else "ok   the exe is companion " + companion)


def key(version):
    return tuple(int(part) for part in version.split("."))


def export_version():
    source = (ROOT / "GoldScout" / "Learn.lua").read_text(encoding="utf-8")
    match = re.search(r"^local EXPORT_VERSION = (\d+)", source, re.M)
    if not match:
        fail("can't find EXPORT_VERSION in Learn.lua")
    return int(match.group(1))


def check_server(url=DEFAULT_SERVER):
    version = export_version()
    # A mob line with too few fields is malformed in every export version, so
    # the server rejects it before touching its database. (Never use an @ line
    # here: a later version may make it valid, and then the probe gets stored.)
    body = ("GoldScout-export %d^probeprobepr^1\nnot^a^mob^line\n" % version).encode("utf-8")
    request = urllib.request.Request(url.rstrip("/") + "/v1/uploads", data=body, method="POST", headers={
        "Content-Type": "text/plain; charset=utf-8", "X-GoldScout-Terms": TERMS_VERSION,
        "User-Agent": "GoldScout-release-check"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            fail("the probe was accepted (HTTP %d); expected it to be rejected as malformed" % response.status)
    except urllib.error.HTTPError as error:
        message = json.loads(error.read() or b"{}").get("error", "")
    except (urllib.error.URLError, OSError) as error:
        fail("can't reach %s: %s" % (url, error))
    if "malformed" not in message.lower():
        fail("the server doesn't accept export version %d (it said: %s). Deploy the server first."
             % (version, message))
    print("ok   server at %s accepts export version %d" % (url, version))


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "server":
        check_server(*sys.argv[2:3])
    elif len(sys.argv) == 4 and sys.argv[1] == "assets":
        check_assets(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
