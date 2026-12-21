#!/usr/bin/env python3
"""Combine players' /gscout export strings into GoldScout/Data_Community.lua.

Accepted submissions live in data/submissions/, one file per contributor
(the GitHub workflow in .github/workflows/data-merge.yml keeps them there).
To merge by hand:

  python tools/merge_data.py                    merge data/submissions/
  python tools/merge_data.py --input DIR        use another folder of .txt exports
  python tools/merge_data.py --min-attempts 10

Every file is checked by tools/submission.py; files with errors are skipped.
Identical files are counted once. Each export holds everything that player
has ever looted, so keep only one file per player, or their loot counts twice.
No single player can outweigh the rest: their kills (and pickpockets) of any
one mob count up to --max-per-player, with their drops scaled to match. The
same goes for fishing: each player's catches at one spot (open water or a kind
of fishing pool, per zone) count up to --max-per-player, and for skinning: each
player's skins of one mob.
"""
import argparse
import hashlib
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import submission  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "data" / "submissions"
TARGET = ROOT / "GoldScout" / "Data_Community.lua"
MAX_PER_PLAYER = 1000   # most kills (and picks, and catches at a spot) of one mob counted from one player
INSTALL_DATES_NAME = "install-dates.json"   # beside the submissions folder; tools/data_bot.py keeps it
INSTALL_DATES = ROOT / "data" / INSTALL_DATES_NAME
PROBATION = 3 * 86400   # how long a new install's mobs that nobody else has recorded wait
# Only installs registered from when probation started (2026-11-17 01:00 UTC) are new: the ones before were
# already in the community data, and the first run that dated them took 196 shipped mobs back out.
PROBATION_FROM = 1794877200


def install_dates(path):
    """{install ID: when the upload service first registered it}, or {} without the file."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, int)} if isinstance(data, dict) else {}


def probation(results, dates, now):
    """Leaves out a new install's mobs (and fishing spots and skinned mobs) that no established install has recorded, until
    it's PROBATION old, so a made-up upload can't add drop rates on its own the moment it arrives. Installs
    without a date (from before dates were kept, and form submissions, which need a GitHub account) are
    established. Leaving whole mobs out keeps the addon's own-loot subtraction exact (Community.lua
    Subtract only touches mobs that are in the community data)."""
    new = {install for install, when in dates.items() if when >= PROBATION_FROM and now - when < PROBATION}
    if not new or not any(result.install_id in new for result in results):
        return results
    established = [result for result in results if result.install_id not in new]
    mobs = {mob.npc for result in established for mob in result.mobs if mob.k or mob.p}
    spots = {(fish.m, fish.spot) for result in established for fish in result.fishing}
    skinned = {skin.npc for result in established for skin in getattr(result, "skins", ())}
    for result in results:
        if result.install_id in new:
            kept = [mob for mob in result.mobs if mob.npc in mobs]
            kept_fish = [fish for fish in result.fishing if (fish.m, fish.spot) in spots]
            skins = getattr(result, "skins", [])
            kept_skins = [skin for skin in skins if skin.npc in skinned]
            waiting = len(result.mobs) - len(kept), len(result.fishing) - len(kept_fish), len(skins) - len(kept_skins)
            if any(waiting):
                print("wait %s: %d mobs, %d fishing spots and %d skinned mobs only new installs have recorded join "
                      "after %d days" % (result.install_id, waiting[0], waiting[1], waiting[2], PROBATION // 86400))
            result.mobs, result.fishing = kept, kept_fish
            if skins:
                result.skins = kept_skins
    return results


def load(folder, now=None):
    """Reads and validates every .txt export in a folder. Returns a list of
    Results, one per install: a companion upload (c-<install>.txt, which only
    that install's token can update) beats an issue submission for the same
    install, and otherwise the newest snapshot wins. New installs are on
    probation (see probation()), using the dates file beside the folder."""
    seen, best = set(), {}
    for path in sorted(Path(folder).glob("*.txt")):
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
        if digest in seen:
            print("skip duplicate: %s" % path.name)
            continue
        result = submission.parse(text)
        if not result.ok:
            print("skip %s: %s" % (path.name, result.errors[0]))
            continue
        seen.add(digest)
        submission.keep_english_names(result)   # shared names stay English
        rank = (path.name.startswith("c-"), result.seq)
        current = best.get(result.install_id)
        if current is None or rank > current[0]:
            if current is not None:
                print("skip %s: replaced by a newer or companion export" % current[2])
            best[result.install_id] = (rank, result, path.name)
        else:
            print("skip %s: replaced by a newer or companion export" % path.name)
    results = [result for _, result, _ in best.values()]
    return probation(results, install_dates(Path(folder).parent / INSTALL_DATES_NAME),
                     time.time() if now is None else now)


def half_up(value):
    """Rounds like Community.lua does, so clients can undo a player's capped
    contribution exactly."""
    return int(math.floor(value + 0.5))


def _scaled(items, factor):
    if factor >= 1:
        return items
    scaled = {}
    for item, (d, q) in items.items():
        d2 = half_up(d * factor)
        if d2 > 0:
            scaled[item] = (d2, max(d2, half_up(q * factor)))
    return scaled


def sources_of(submissions):
    """Install ID -> the snapshot number included for it."""
    sources = {}
    for result in submissions:
        sources[result.install_id] = max(result.seq, sources.get(result.install_id, 0))
    return sources


# A mob's own pace (export version 7 @t lines; from version 9 alone once there are enough) replaces the default kills an hour once this many of its kills
# were timed, by at least this many players: one player's pace is their character and play style, not the farm's.
# The add-on (Data_Community.lua t and s) and the website (site/data_pages.py) both go by these.
PACE_MIN_KILLS = 30
PACE_MIN_PLAYERS = 2


def has_pace(entry):
    """True when enough of a merged mob's kills were timed, by enough players, to use its own pace."""
    return (entry.get("t", 0) >= PACE_MIN_KILLS and entry.get("tp", 0) >= PACE_MIN_PLAYERS
            and entry.get("s", 0) > 0)


def _add_pace(entry, prefix, mob, max_per_player):
    timed = min(mob.t, max_per_player)
    entry[prefix + "t"] += timed
    entry[prefix + "s"] += mob.s * timed / mob.t
    entry[prefix + "tp"] += 1


def _settle_paces(merged):
    """Each mob's pace from version 9 kill times alone (they count the hunt between kills, submission.HUNT_PACE)
    once those are enough for has_pace, else from every player's: older times leave that hunt out, so they run
    fast for mobs there are only a few of, but they're better than no pace at all."""
    for entry in merged.values():
        hunt = {"t": entry.pop("ht"), "s": entry.pop("hs"), "tp": entry.pop("htp")}
        if has_pace(hunt):
            entry.update(hunt)


def merge(submissions, max_per_player):
    merged = {}
    for mobs in submissions:
        for mob in mobs:
            kill_factor = min(1.0, max_per_player / mob.k) if mob.k else 1.0
            pick_factor = min(1.0, max_per_player / mob.p) if mob.p else 1.0
            entry = merged.setdefault(mob.npc, {
                "k": 0, "p": 0, "lmin": 0, "lmax": 0, "names": defaultdict(int),
                "maps": defaultdict(lambda: [0.0, 0.0, 0]),
                "zones": Counter(),   # zones reported without a position (dungeons), by kills
                "areas": defaultdict(lambda: defaultdict(float)),
                "i": defaultdict(lambda: [0, 0]), "pi": defaultdict(lambda: [0, 0]),
                # Timed kills, the seconds they took at your own level's pace, and the players who timed them.
                "t": 0, "s": 0.0, "tp": 0,
                "ht": 0, "hs": 0.0, "htp": 0,   # the same from version 9 exports alone (_settle_paces)
            })
            entry["k"] += min(mob.k, max_per_player)
            if getattr(mob, "t", 0):
                _add_pace(entry, "", mob, max_per_player)
                if getattr(mob, "hunt", False):
                    _add_pace(entry, "h", mob, max_per_player)
            entry["p"] += min(mob.p, max_per_player)
            if mob.lmin:
                entry["lmin"] = min(entry["lmin"] or mob.lmin, mob.lmin)
            entry["lmax"] = max(entry["lmax"], mob.lmax)
            if mob.n:
                entry["names"][mob.n] += 1
            if mob.m and not mob.c:
                entry["zones"][mob.m] += min(mob.k, max_per_player)
            if mob.m and mob.c:
                count = min(mob.c, max_per_player)
                spot = entry["maps"][mob.m]
                spot[0] += mob.x * count
                spot[1] += mob.y * count
                spot[2] += count
                cells = getattr(mob, "a", None) or {}
                looted = sum(cells.values())
                area_factor = min(1.0, max_per_player / looted) if looted else 1.0
                for cell, n in cells.items():
                    entry["areas"][mob.m][cell] += n * area_factor
            for key, factor in (("i", kill_factor), ("pi", pick_factor)):
                for item, (d, q) in _scaled(getattr(mob, key), factor).items():
                    entry[key][item][0] += d
                    entry[key][item][1] += q
    _settle_paces(merged)
    return merged


def merge_fish(submissions, max_per_player):
    """Every player's fishing, per zone and spot: {(map, spot): {"n", "s", "i", "a"}}."""
    merged = {}
    for fishing in submissions:
        for fish in fishing:
            factor = min(1.0, max_per_player / fish.n)
            entry = merged.setdefault((fish.m, fish.spot), {
                "n": 0, "s": 0, "i": defaultdict(lambda: [0, 0]), "a": defaultdict(float)})
            entry["n"] += min(fish.n, max_per_player)
            if fish.s:
                entry["s"] = min(entry["s"] or fish.s, fish.s)
            for item, (d, q) in _scaled(fish.i, factor).items():
                entry["i"][item][0] += d
                entry["i"][item][1] += q
            placed = sum(fish.a.values())
            cell_factor = min(1.0, max_per_player / placed) if placed else 1.0
            for cell, n in fish.a.items():
                entry["a"][cell] += n * cell_factor
    return merged


# Everything skinning gives: leather, hides and scraps by level (GoldScout/Data.lua's ns.SKINNING), then the
# rarer skins, the same list as GoldScout/Learn.lua's ns.SKIN_ITEMS, which says how it was made.
SKIN_ITEMS = frozenset((
    783, 2318, 2319, 2934, 4232, 4234, 4235, 4304, 8169, 8170, 8171,
    7286, 7287, 7392, 7428, 8154, 8165, 8167, 8368, 11512, 12731, 15408, 15410, 15412, 15414, 15415, 15416,
    15417, 15419, 15422, 15423, 17012, 20381, 20498, 20499, 20500, 20501, 248824, 248825, 249427, 249428,
    249429))


def merge_skins(submissions, max_per_player):
    """Every player's skinning, per mob: {npc: {"n": skins, "i": {item: [times, quantity]}}}.

    Add-ons from v0.12.96 to v0.12.112 also took other corpses' ordinary loot for skins (Orb of Deception off a
    furbolg nobody can skin). A player's record of a mob with anything but skins in it is left out whole: its count
    of skins has those corpses in it too, so what's left would make real skins look too rare."""
    merged = {}
    for skins in submissions:
        for skin in skins:
            if not SKIN_ITEMS.issuperset(skin.i):
                continue
            entry = merged.setdefault(skin.npc, {"n": 0, "i": defaultdict(lambda: [0, 0])})
            entry["n"] += min(skin.n, max_per_player)
            for item, (d, q) in _scaled(skin.i, min(1.0, max_per_player / skin.n)).items():
                entry["i"][item][0] += d
                entry["i"][item][1] += q
    return merged


# Rare spawns players have confirmed, flagged before enough exports say so: 7:XT. GoldScout/Learn.lua's
# ns.RARE_SPAWNS has the same list.
# Stormwind Royal Guards (1756) are on it too: only the ones that turn into dragonkin in Onyxia's Stormwind event
# can be skinned for dragonscales.
RARE_SPAWNS = frozenset((14224, 1756))
RARE_MIN_PLAYERS = 1        # players whose game called a mob rare before it's left out of farms for everyone
# One-off mobs: named quest targets and single spawns the game doesn't call rare (The Husk, Kurdros, Deepmoss
# Matriarch). Players who loot a lot still killed them about once each, and nobody has ever farmed one. A
# handful of lucky kills could otherwise make one the best farm on the Farm tab. Tuned on 2,600 exports
# (2026-12-15): this catches those and spares quiet mobs people do farm (Kurzen War Tigers: 7 kills by one
# player). A mob comes back once anyone kills it more than ONE_OFF_MOST_KILLS times.
ONE_OFF_HEAVY = 1000        # a player's kills of every mob, to count them as someone who farms
ONE_OFF_MIN_PLAYERS = 7     # such players who killed the mob
ONE_OFF_ONCE = 0.55         # share of them who killed it only once
ONE_OFF_MOST_KILLS = 6      # nobody has killed it more often than this


def merge_rares(rares):
    """The mobs at least RARE_MIN_PLAYERS players' games called rare spawns, plus RARE_SPAWNS."""
    seen = defaultdict(int)
    for found in rares:
        for npc in found:
            seen[npc] += 1
    return set(RARE_SPAWNS) | {npc for npc, players in seen.items() if players >= RARE_MIN_PLAYERS}


def one_off_mobs(submissions):
    """Outdoor mobs nobody farms (see ONE_OFF_HEAVY): most players who loot a lot killed them only once.
    Dungeon mobs (no position) are left alone: a run kills each once, and players farm them by running again."""
    kills, heavy, outdoor = defaultdict(list), defaultdict(list), set()
    for result in submissions:
        mobs = [mob for mob in result.mobs if mob.k > 0]
        farms = sum(mob.k for mob in mobs) >= ONE_OFF_HEAVY
        for mob in mobs:
            kills[mob.npc].append(mob.k)
            if farms:
                heavy[mob.npc].append(mob.k)
            if mob.x or mob.y:
                outdoor.add(mob.npc)
    return {npc for npc, found in heavy.items()
            if npc in outdoor and len(found) >= ONE_OFF_MIN_PLAYERS and max(kills[npc]) <= ONE_OFF_MOST_KILLS
            and sum(1 for k in found if k == 1) >= ONE_OFF_ONCE * len(found)}


def unfarmed(submissions):
    """Mobs left out of farm rankings: rare spawns and one-off mobs."""
    return merge_rares([getattr(result, "rares", {}) for result in submissions]) | one_off_mobs(submissions)


def lua_items(items):
    parts = ["[%d] = { d = %d, q = %d }" % (item_id, d, q) for item_id, (d, q) in sorted(items.items())]
    return "{ " + ", ".join(parts) + " }" if parts else "{}"


def lua_string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_lua(merged, min_attempts, path, contributors, sources=None, cap=1000, crafted=(), fish=None, skins=None,
              rares=()):
    out = [
        "-- GoldScout community data: drop rates and spawn spots collected by players",
        "-- with /gscout export and combined by tools/merge_data.py. Generated file;",
        "-- don't edit by hand. Built from %d submission(s)." % contributors,
        "-- Covered by the GoldScout Data License (DATA_LICENSE.md), not the MIT",
        "-- License: no use outside GoldScout without permission.",
        "local _, ns = ...",
        "",
        "ns.COMMUNITY = {",
    ]
    kept = 0
    for npc in sorted(merged):
        entry = merged[npc]
        if entry["k"] + entry["p"] < min_attempts:
            continue
        kept += 1
        fields = ["k = %d" % entry["k"], "p = %d" % entry["p"]]
        if entry["lmin"]:
            fields += ["lmin = %d" % entry["lmin"], "lmax = %d" % entry["lmax"]]
        if entry["names"]:
            name = max(entry["names"].items(), key=lambda pair: (pair[1], pair[0]))[0]
            fields.append("n = %s" % lua_string(name))
        if entry["maps"]:
            map_id, (sx, sy, count) = max(entry["maps"].items(), key=lambda pair: (pair[1][2], pair[0]))
            fields += ["m = %d" % map_id, "x = %.4f" % (sx / count), "y = %.4f" % (sy / count), "c = %d" % count]
            cells = {cell: half_up(n) for cell, n in entry["areas"].get(map_id, {}).items() if half_up(n) > 0}
            if cells:
                # Where on that map it was looted: 20x20 grid squares (Learn.lua's AreaCell).
                fields.append("a = { %s }" % ", ".join("[%d] = %d" % pair for pair in sorted(cells.items())))
        elif entry["zones"]:
            # Only a zone (inside a dungeon the game gives no position): the one reported most.
            fields.append("m = %d" % max(entry["zones"].items(), key=lambda pair: (pair[1], pair[0]))[0])
        if has_pace(entry):
            # How fast players kill it: t timed kills in s seconds, at the pace on mobs of your own level.
            fields += ["t = %d" % entry["t"], "s = %d" % round(entry["s"])]
        fields += ["i = %s" % lua_items(entry["i"]), "pi = %s" % lua_items(entry["pi"])]
        out.append("  [%d] = { %s }," % (npc, ", ".join(fields)))
    out.append("}")
    out.append("")
    out.append("-- What players fished up, by zone (uiMapID) and spot: 0 is open water,")
    out.append("-- other numbers are fishing pools (the pool's object ID). n catches, s the")
    out.append("-- lowest Fishing skill seen, i items, a where (20x20 grid squares).")
    out.append("ns.COMMUNITY_FISH = {")
    by_map = defaultdict(list)
    for (map_id, spot), entry in sorted((fish or {}).items()):
        if entry["n"] >= min_attempts:
            by_map[map_id].append((spot, entry))
    for map_id in sorted(by_map):
        out.append("  [%d] = {" % map_id)
        for spot, entry in by_map[map_id]:
            fields = ["n = %d" % entry["n"]]
            if entry["s"]:
                fields.append("s = %d" % entry["s"])
            fields.append("i = %s" % lua_items(entry["i"]))
            cells = {cell: half_up(n) for cell, n in entry["a"].items() if half_up(n) > 0}
            if cells:
                fields.append("a = { %s }" % ", ".join("[%d] = %d" % pair for pair in sorted(cells.items())))
            out.append("    [%d] = { %s }," % (spot, ", ".join(fields)))
        out.append("  },")
    out.append("}")
    out.append("")
    out.append("-- What players skinned, by mob (NPC ID): n skins, i items.")
    out.append("ns.COMMUNITY_SKIN = {")
    for npc, entry in sorted((skins or {}).items()):
        if entry["n"] >= min_attempts:
            out.append("  [%d] = { n = %d, i = %s }," % (npc, entry["n"], lua_items(entry["i"])))
    out.append("}")
    out.append("")
    out.append("-- Rare spawns and one-off mobs (NPC IDs): left out of the Farm tab unless Show rare spawns is on.")
    out.append("ns.COMMUNITY_RARE = {")
    for npc in sorted(rares):
        out.append("  [%d] = true," % npc)
    out.append("}")
    out.append("")
    out.append("-- The export snapshot of each install included above, so a player's own")
    out.append("-- client can take its shared loot back out (see Community.lua).")
    out.append("ns.COMMUNITY_SOURCES = {")
    for install_id, seq in sorted((sources or {}).items()):
        out.append('  ["%s"] = %d,' % (install_id, seq))
    out.append("}")
    out.append("ns.COMMUNITY_CAP = %d" % cap)
    out.append("")
    out.append("-- Items players' professions can make, so Market rows leave them out.")
    ids = sorted(crafted)
    out.append("ns.COMMUNITY_CRAFTED = {")
    for start in range(0, len(ids), 10):
        out.append("  " + " ".join("[%d] = true," % item for item in ids[start:start + 10]))
    out.append("}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    return kept


def main():
    parser = argparse.ArgumentParser(description="Merge GoldScout exports into Data_Community.lua.")
    parser.add_argument("--input", default=str(DEFAULT_INPUT), help="folder of export .txt files")
    parser.add_argument("--min-attempts", type=int, default=5, help="minimum kills plus picks per mob")
    parser.add_argument("--max-per-player", type=int, default=MAX_PER_PLAYER,
                        help="most kills (and picks) of one mob counted from any one player")
    args = parser.parse_args()

    folder = Path(args.input)
    if not folder.is_dir():
        sys.exit("No submissions folder at %s" % folder)
    submissions = load(folder)
    if not submissions:
        print("No valid submissions in %s; writing an empty data file." % folder)
    merged = merge([result.mobs for result in submissions], args.max_per_player)
    crafted = set().union(*(result.crafted for result in submissions)) if submissions else set()
    fish = merge_fish([result.fishing for result in submissions], args.max_per_player)
    skins = merge_skins([result.skins for result in submissions], args.max_per_player)
    rares = unfarmed(submissions)
    kept = write_lua(merged, args.min_attempts, TARGET, len(submissions), sources_of(submissions),
                     args.max_per_player, crafted, fish, skins, rares)
    print("Wrote %s: %d mobs, %d fishing spots, %d skinned mobs and %d rare spawns from %d submission(s)."
          % (TARGET, kept, sum(1 for entry in fish.values() if entry["n"] >= args.min_attempts),
             sum(1 for entry in skins.values() if entry["n"] >= args.min_attempts), len(rares), len(submissions)))


if __name__ == "__main__":
    main()
