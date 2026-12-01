"""Drafts a "farm of the week" post for Reddit and Discord from the community data and the latest auction prices.

Each week takes the next level range in turn (by ISO week number) and picks the farm that tops that range on
the most auction houses, ranked as the website's gold guides rank them (site/guides.py: the cautious gold an
hour, at the pace players kill each mob). Mobs whose kill pace players have timed come first, so the post
never promises a pace nobody measured. It only prints the drafts; posting them is up to you.

    python tools/farm_of_week.py               this week's level range
    python tools/farm_of_week.py --levels 21   the range with level 21 in it
"""
import argparse
import contextlib
import datetime
import io
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site"))
sys.path.insert(0, str(ROOT / "tools"))
import data_pages  # noqa: E402
import guides  # noqa: E402
import merge_data  # noqa: E402

CURSEFORGE = "https://www.curseforge.com/projects/1790110"   # site/build.py LINKS["curseforge"]
ITEMS = 3          # drops listed in the post
REGIONS = ("us", "eu")   # the auction houses an English post is for


def bracket_for(data, week, levels=None):
    """The level range this post is about: the one with `levels` in it, else the week's turn among the ranges
    with a farm (a mob with SOLID kills, looted outside dungeons, as guides.farms needs)."""
    if levels:
        return data_pages.bracket_of(levels)
    farmable = {data.bracket(npc) for npc, entry in data.mobs.items()
                if entry["k"] >= data_pages.SOLID and entry["maps"]}
    brackets = [bracket for bracket in data_pages.BRACKETS if bracket in farmable]
    return brackets[week % len(brackets)] if brackets else None


def pick(data, markets, bracket):
    """(npc, {market slug: farm}) for the farm that tops this level range on the most auction houses, timed
    farms first; ties go to the higher middle gold an hour. None if no market has a farm there."""
    wins, farms_of = {}, {}
    for market in markets:
        ranked = [farm for farm in guides.farms(data, market["prices"], market.get("usual"))
                  if data.bracket(farm["npc"]) == bracket]
        for farm in ranked:
            farms_of.setdefault(farm["npc"], {})[guides.slug(market)] = farm
        timed = [farm for farm in ranked if farm["timed"]]
        if ranked:
            best = (timed or ranked)[0]["npc"]
            wins[best] = wins.get(best, 0) + 1
    if not wins:
        return None

    def middle(npc):
        return statistics.median(farm["cautious"] * farm["pace"] for farm in farms_of[npc].values())
    npc = max(wins, key=lambda n: (bool(data.kills_per_hour(n)[1]), wins[n], middle(n), -n))
    return npc, farms_of[npc], wins[npc]


def per_hour(farm):
    return farm["cautious"] * farm["pace"]


def item_line(data, part):
    stack = "" if round(part["stack"], 1) <= 1 else ", %s at a time" % ("%.1f" % part["stack"]).rstrip("0").rstrip(".")
    return "%s (%s of kills%s)" % (data.item_name(part["item"]), data_pages.percent(part["rate"]), stack)


def draft(data, markets, bracket, links=None):
    """{"title", "reddit", "discord"} for this level range, or None if nothing is farmable there."""
    picked = pick(data, markets, bracket)
    if not picked:
        return None
    npc, by_market, wins = picked
    names = {guides.slug(market): guides.market_name(market) for market in markets}
    ordered = sorted(by_market.items(), key=lambda pair: (per_hour(pair[1]), pair[0]))
    (low_slug, low), (high_slug, high) = ordered[0], ordered[-1]
    middle = ordered[len(ordered) // 2][1]
    mob, zone, levels = data.english_mob_name(npc), data.zone(npc), data.levels(npc)
    label = data_pages.bracket_phrase(bracket)
    site = data_pages.SITE_URL
    mob_url, level_url = "%s/mob/%d" % (site, npc), site + data_pages.bracket_path(bracket)
    guides_url = site + "/guides"
    drops = ", ".join(item_line(data, part) for part in middle["parts"][:ITEMS])
    pace, timed = data.kills_per_hour(npc)
    pace_line = ("Players kill about %d an hour (from %s timed kills)." % (round(pace), data_pages.num(timed))
                 if timed else "Nobody has timed enough kills here yet, so the gold an hour assumes %d kills an hour."
                 % round(pace))
    if guides.money(per_hour(low)) == guides.money(per_hour(high)):
        gold = "about %s an hour" % guides.money(per_hour(low))
    else:
        gold = "from %s an hour (%s) to %s (%s)" % (guides.money(per_hour(low)), names[low_slug],
                                                    guides.money(per_hour(high)), names[high_slug])
    title = "Farm of the week, %s: %s%s" % (label, mob, " in " + zone if zone else "")
    lines = [
        "**%s** (level %s%s) tops the %s list on %d of %d auction houses this week." % (
            mob, levels, ", " + zone if zone else "", label, wins, len(markets)),
        "",
        "- **What sells:** %s" % drops,
        "- **Pace:** %s" % pace_line,
        "- **Gold:** %s, after the auction house cut, counting each drop at the low end of its likely range." % gold,
        "- **Data:** %s kills recorded by GoldScout players in WoW Forever." % data_pages.num(data.mobs[npc]["k"]),
        "",
        "Full loot table and where they are: %s" % mob_url,
        "Other farms at %s: %s" % (label, level_url),
        "The best farms on your own auction house: %s" % guides_url,
        "",
        "Every number comes from players' kills, nothing copied from old databases. The GoldScout addon does "
        "the same sums for your own character, at your own auction house's prices: %s" % (links or {}).get("curseforge", CURSEFORGE),
    ]
    reddit = "\n".join(lines)
    # Discord shows a preview for every link; <...> turns that off for all but the mob page.
    discord = "**%s**\n\n%s" % (title, reddit)
    for url in (level_url, guides_url, (links or {}).get("curseforge", CURSEFORGE)):
        discord = discord.replace(url, "<%s>" % url)
    return {"title": title, "reddit": reddit, "discord": discord}


def load_data():
    with contextlib.redirect_stdout(io.StringIO()):   # its notes on each install aren't for the post
        results = merge_data.load(ROOT / "data" / "submissions")
    merged = merge_data.merge([r.mobs for r in results], merge_data.MAX_PER_PLAYER)
    return data_pages.Dataset(results, merged)


def main():
    parser = argparse.ArgumentParser(description="Draft this week's farm of the week post.")
    parser.add_argument("--levels", type=int, help="a level in the range to write about (default: this week's)")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    data = load_data()
    week = datetime.date.today().isocalendar()[1]
    bracket = bracket_for(data, week, args.levels)
    markets = [market for market in guides.fetch_markets() if market["region"] in REGIONS]
    post = draft(data, markets, bracket) if bracket and markets else None
    if not post:
        sys.exit("Nothing to post: no farms with prices for that level range.")
    print("=== Reddit title ===\n%s\n\n=== Reddit post ===\n%s\n\n=== Discord ===\n%s"
          % (post["title"], post["reddit"], post["discord"]))


if __name__ == "__main__":
    main()
