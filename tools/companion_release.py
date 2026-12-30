#!/usr/bin/env python3
"""Gives a release its companion apps without building them again when their code hasn't changed.

Antivirus programs distrust files they have never seen. A release goes out
every day, and building the companion each time meant a new exe every day, which
Windows Defender's machine learning once called a trojan. So a release whose
companion code is the same as the last one's gets the very same signed files,
and players' companions aren't offered an update that changes nothing.

  python tools/companion_release.py version vX.Y.Z
      Attaches companion.json to the release: {"version": "0.12.130"}, the
      companion's own version. That's the first release with this companion
      code, so it can be older than the release. The updater
      (companion/updater.py) goes by it instead of the release's version;
      without it, a companion kept from an older release would be offered again
      after every update.

  python tools/companion_release.py reuse vX.Y.Z
      Attaches the apps an earlier release already has of that companion
      version, byte for byte (checked against GitHub's SHA-256, and that each
      app reports that version). An app no earlier release has, or that can't
      be copied, is left for the release workflow to build.

Both write what they found to $GITHUB_OUTPUT for the release workflow:
version=0.12.130, and windows=reused and mac=reused.

What counts as the companion's code is INPUTS below, without the VERSION line
in app.py, which every release made by hand changes. The workflow's own build
steps don't count: to have both apps built again after changing those, or to
pick up a newer Python, change the comment in companion/requirements-build.txt.

Needs the full git history with tags, the gh command line tool and GH_TOKEN
(contents: write).
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import latest_release  # noqa: E402
import stamp_companion  # noqa: E402
import verify_release  # noqa: E402

APP = "companion/app.py"
INPUTS = ["companion", "tools/submission.py", "docs/logo/goldscout-logo-1024.png"]   # what build.py bundles
NOT_BUNDLED = {"companion/README.md"}


def git(*args):
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True)
    return done.stdout.decode("utf-8")


# -- which version ---------------------------------------------------------------
def fingerprint(ref):
    """The same for two commits exactly when their companion code is."""
    lines = []
    for line in git("ls-tree", "-r", ref, "--", *INPUTS).splitlines():
        path = line.split("\t", 1)[1]
        if path == APP:
            text = stamp_companion.LINE.sub("VERSION", git("show", "%s:%s" % (ref, path)), count=1)
            line = "%s\t%s" % (hashlib.sha256(text.encode("utf-8")).hexdigest(), path)
        if path not in NOT_BUNDLED:
            lines.append(line)
    return "\n".join(lines)


def companion_version(tag, tags, code=fingerprint):
    """The first of the releases up to this one that all have its companion code: "0.12.130"."""
    this = latest_release.version(tag)
    earlier = sorted((t for t in tags if latest_release.version(t) and latest_release.version(t) < this),
                     key=latest_release.version, reverse=True)
    mine, first = code(tag), tag
    for older in earlier:
        if code(older) != mine:
            break
        first = older
    return first[1:]


# -- which files -----------------------------------------------------------------
def source(releases, tag, version, name):
    """The newest earlier release with this app at this companion version: (its tag, the asset), or None."""
    span = range_of(releases, tag, version)
    for release in sorted(span, key=lambda r: latest_release.version(r["tag_name"]), reverse=True):
        assets = {a["name"]: a for a in release.get("assets") or [] if a.get("state", "uploaded") == "uploaded"}
        if latest_release.VERSION_FILE in assets and re.fullmatch(
                r"sha256:[0-9a-f]{64}", (assets.get(name) or {}).get("digest") or ""):
            return release["tag_name"], assets[name]
    return None


def range_of(releases, tag, version):
    first, this = latest_release.version("v" + version), latest_release.version(tag)
    return [r for r in releases if latest_release.version(r["tag_name"]) and not r.get("draft")
            and first <= latest_release.version(r["tag_name"]) < this]


def copy(tag, version, name, found):
    """Attaches an earlier release's app to this one. Raises when it isn't exactly what it should be."""
    older, asset = found
    with tempfile.TemporaryDirectory() as folder:
        latest_release.gh("release", "download", older, "--repo", latest_release.REPO,
                          "--pattern", name, "--dir", folder)
        path = Path(folder) / name
        if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != asset["digest"]:
            raise RuntimeError("the download doesn't match GitHub's SHA-256")
        problem = verify_release.wrong_companion(path, version)
        if problem:
            raise RuntimeError(problem)
        latest_release.gh("release", "upload", tag, str(path), "--repo", latest_release.REPO, "--clobber")


# -- commands --------------------------------------------------------------------
def output(name, value):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write("%s=%s\n" % (name, value))


def version_of(tag):
    return companion_version(tag, git("tag", "--list", "v*").split())


def attach_version(tag):
    version = version_of(tag)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / latest_release.VERSION_FILE
        path.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")
        latest_release.gh("release", "upload", tag, str(path), "--repo", latest_release.REPO, "--clobber")
    output("version", version)
    print("%s has companion %s%s." % (tag, version, "" if "v" + version == tag else ": its code hasn't changed since"))


def reuse(tag):
    version = version_of(tag)
    if "v" + version == tag:
        print("The companion's code changed in %s, so both apps are built." % tag)
        return
    releases = latest_release.api("releases?per_page=100")
    for system, name in latest_release.APPS.items():
        found = source(releases, tag, version, name)
        if not found:
            print("%s: no earlier release has companion %s, so it's built." % (system, version))
            continue
        try:
            copy(tag, version, name, found)
        except (RuntimeError, OSError) as error:
            print("%s: couldn't use %s's app (%s), so it's built." % (system, found[0], error))
            continue
        output(system.lower(), "reused")
        print("%s: the same file as in %s." % (system, found[0]))


def main():
    commands = {"version": attach_version, "reuse": reuse}
    if len(sys.argv) != 3 or sys.argv[1] not in commands or not latest_release.version(sys.argv[2]):
        sys.exit(__doc__)
    commands[sys.argv[1]](sys.argv[2])


if __name__ == "__main__":
    main()
