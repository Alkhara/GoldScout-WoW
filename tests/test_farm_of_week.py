"""Farm of the week (tools/farm_of_week.py): a post drafted from the data and the gold guides' ranking."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "site"))
sys.path.insert(0, str(ROOT / "tests"))

import farm_of_week  # noqa: E402
from test_guides import LINKS, PRICES, dataset, paced  # noqa: E402


def market(faction, prices, region="us"):
    return {"region": region, "house": 1, "ruleset": "PvP", "faction": faction, "prices": prices, "usual": {}}


# Coyote Meat sells for ten times as much on the Horde house: the Coyote's gold an hour differs between them.
MARKETS = [market("Alliance", PRICES), market("Horde", {**PRICES, 2673: (15500, 176)})]


class BracketTests(unittest.TestCase):
    def test_each_week_takes_the_next_level_range_with_farms(self):
        data = dataset()
        # The Coyote, Packleader and Bear make three ranges with a farm; the dungeon boss (no zone) makes none.
        ranges = [farm_of_week.bracket_for(data, week) for week in range(4)]
        self.assertEqual(ranges, [(1, 10), (11, 20), (21, 30), (1, 10)])

    def test_a_level_picks_its_range(self):
        self.assertEqual(farm_of_week.bracket_for(dataset(), 3, levels=25), (21, 30))


class PickTests(unittest.TestCase):
    def test_the_farm_that_tops_the_range_on_most_houses(self):
        npc, by_market, wins = farm_of_week.pick(dataset(), MARKETS, (1, 10))
        self.assertEqual((npc, wins), (1109, 2))
        self.assertEqual(sorted(by_market), ["us/pvp-alliance", "us/pvp-horde"])

    def test_nothing_to_post_without_a_farm(self):
        self.assertIsNone(farm_of_week.pick(dataset(), MARKETS, (41, 50)))
        self.assertIsNone(farm_of_week.draft(dataset(), MARKETS, (41, 50), LINKS))

    def test_a_timed_farm_wins_over_an_untimed_one(self):
        # Untimed, the Coyote tops levels 1-10 on both houses. Timed at 10 kills an hour, it's still the only
        # farm there and wins: timing a farm never loses it the post.
        data = paced("@t^1109^40:14400", "@t^1109^40:14400")
        npc, _, wins = farm_of_week.pick(data, MARKETS, (1, 10))
        self.assertEqual((npc, wins), (1109, 2))
        self.assertTrue(data.kills_per_hour(1109)[1])


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.post = farm_of_week.draft(dataset(), MARKETS, (1, 10), LINKS)

    def test_title_names_the_mob_zone_and_levels(self):
        self.assertEqual(self.post["title"], "Farm of the week, levels 1-10: Coyote in Westfall")

    def test_post_has_the_facts_and_links(self):
        reddit = self.post["reddit"]
        self.assertIn("**Coyote** (level 10-11, Westfall) tops the levels 1-10 list on 2 of 2 auction houses", reddit)
        self.assertIn("Coyote Meat (40% of kills)", reddit)
        self.assertIn("(US PvP Alliance) to ", reddit)
        self.assertIn("(US PvP Horde)", reddit)
        self.assertIn("assumes %d kills an hour" % farm_of_week.data_pages.KILLS_PER_HOUR, reddit)
        self.assertIn("60 kills recorded", reddit)
        for url in ("https://wowgoldscout.com/mob/1109", "https://wowgoldscout.com/farms/levels-1-10",
                    "https://wowgoldscout.com/guides", LINKS["curseforge"]):
            self.assertIn(url, reddit)
        self.assertNotIn("free", reddit.lower())

    def test_discord_previews_only_the_mob_page(self):
        discord = self.post["discord"]
        self.assertTrue(discord.startswith("**Farm of the week, levels 1-10: Coyote in Westfall**"))
        self.assertIn(" https://wowgoldscout.com/mob/1109", discord)
        self.assertIn("<https://wowgoldscout.com/guides>", discord)
        self.assertIn("<%s>" % LINKS["curseforge"], discord)

    def test_a_timed_pace_is_stated(self):
        data = paced("@t^1109^40:3600", "@t^1109^40:3600")
        post = farm_of_week.draft(data, MARKETS, (1, 10), LINKS)
        self.assertIn("Players kill about 40 an hour (from 80 timed kills).", post["reddit"])


if __name__ == "__main__":
    unittest.main()
