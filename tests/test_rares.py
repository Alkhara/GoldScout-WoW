"""Rare spawns (export version 11): @r lines are read and checked, merged into Data_Community.lua's
ns.COMMUNITY_RARE once enough players' games call a mob rare, and kept out of the website's farm rankings. The
add-on side (noting ranks, the Farm tab) is in test_community_lua.py and test_engine_lua.py."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "site"))
import data_pages  # noqa: E402
import merge_data  # noqa: E402
import submission  # noqa: E402

HEADER = "GoldScout-export 11^abcdefghijkl^4"
LINKS = {"curseforge": "https://cf", "companion": "https://exe"}
LINE = "3812^11^0^19^20^1440^0.1179^0.2989^11^Clattering Crawler^2674:4:4,3010:7:7^"

# Fused Wiring from 7:XT (a rare spawn, 5 kills) and from Venture Co. Shredders (40 kills).
WIRING = """GoldScout-export 11^abcdefghijkl^4
14224^5^0^41^41^1418^0.5000^0.5000^5^7 XT^7191:5:20^
4260^40^0^37^38^1418^0.5000^0.5000^40^Venture Co. Shredder^7191:3:3^
@i^7191^Fused Wiring
@q^7191^1:7:1
@m^1418^Badlands
@r^14224^rare
"""


class SubmissionTests(unittest.TestCase):
    def parse(self, *lines, header=HEADER):
        return submission.parse("\n".join((header, LINE) + lines) + "\n")

    def test_rare_spawn_lines(self):
        result = self.parse("@r^14224^rare", "@r^8447^rareelite")
        self.assertEqual(result.errors, [])
        self.assertEqual(result.rares, {14224: "rare", 8447: "rareelite"})
        self.assertIn("@r^8447^rareelite\n@r^14224^rare\n", result.text())

    def test_bad_rare_spawn_lines(self):
        for line, error in (
                ("@r^14224^elite", "rare or rareelite"),
                ("@r^14224", "3 fields"),
                ("@r^x^rare", "whole number")):
            with self.subTest(line):
                self.assertIn(error, " ".join(self.parse(line).errors))
        twice = self.parse("@r^14224^rare", "@r^14224^rare")
        self.assertIn("more than one rare spawn line", " ".join(twice.errors))
        old = self.parse("@r^14224^rare", header="GoldScout-export 10^abcdefghijkl^4")
        self.assertIn("need a version 11 export", " ".join(old.errors))
        self.assertEqual(self.parse("@r^2674^rare").rares, {})      # a target dummy

    def test_the_server_takes_rare_spawn_lines(self):
        server = (ROOT / "server" / "src" / "index.js").read_text(encoding="utf-8")
        extra = re.search(r"const EXTRA_LINE = /(.*)/;", server).group(1)
        self.assertTrue(re.match(extra, "@r^14224^rare"))
        self.assertFalse(re.match(extra, "@r^14224^rare^more"))


class MergeTests(unittest.TestCase):
    def test_one_players_game_makes_a_rare_spawn(self):
        self.assertEqual(merge_data.merge_rares([{8447: "rare"}, {8447: "rare", 6000: "rare"}, {}]),
                         {6000, 8447} | merge_data.RARE_SPAWNS)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Data_Community.lua"
            merge_data.write_lua({}, 5, path, 2, rares={14224, 8447})
            text = path.read_text(encoding="utf-8")
        self.assertIn("ns.COMMUNITY_RARE = {\n  [8447] = true,\n  [14224] = true,\n}", text)

    @staticmethod
    def player(install, kills, others=1000, x=0.5):
        """An export from a player with `others` kills of other mobs and `kills` of NPC 1851."""
        lines = ["GoldScout-export 11^%s^1" % install,
                 "3812^%d^0^19^20^1440^0.1000^0.2000^%d^Clattering Crawler^3010:1:1^" % (others, others)]
        if kills:
            lines.append("1851^%d^0^62^62^1422^%.4f^%.4f^%d^The Husk^12803:%d:%d^" % (kills, x, x, kills, kills, kills))
        result = submission.parse("\n".join(lines) + "\n")
        assert result.ok, result.errors
        return result

    def test_a_mob_players_who_loot_a_lot_killed_once_is_one_off(self):
        players = [self.player("%012d" % i, 1) for i in range(5)] + [self.player("a%011d" % i, 2) for i in range(2)]
        self.assertEqual(merge_data.one_off_mobs(players), {1851})
        self.assertIn(1851, merge_data.unfarmed(players))
        self.assertEqual(merge_data.one_off_mobs(players[:6]), set())                  # 6 players: too few
        self.assertEqual(merge_data.one_off_mobs(players + [self.player("b%011d" % 0, 7)]), set())  # one farmed it
        light = [self.player("%012d" % i, 1, others=50) for i in range(7)]
        self.assertEqual(merge_data.one_off_mobs(light), set())        # players who barely loot prove nothing
        twice = [self.player("%012d" % i, 1) for i in range(3)] + [self.player("a%011d" % i, 2) for i in range(4)]
        self.assertEqual(merge_data.one_off_mobs(twice), set())         # most killed it more than once
        dungeon = [self.player("%012d" % i, 1, x=0) for i in range(7)]
        self.assertEqual(merge_data.one_off_mobs(dungeon), set())       # no position: inside a dungeon

    def test_the_hand_made_list_matches_the_addons(self):
        source = (ROOT / "GoldScout" / "Learn.lua").read_text(encoding="utf-8")
        listed = re.search(r"ns\.RARE_SPAWNS = \{(.*)\}", source).group(1)
        self.assertEqual({int(npc) for npc in re.findall(r"\[(\d+)\]", listed)}, set(merge_data.RARE_SPAWNS))


class PageTests(unittest.TestCase):
    def setUp(self):
        result = submission.parse(WIRING)
        assert result.ok, result.errors
        self.data = data_pages.Dataset([result], merge_data.merge([result.mobs], 1000), {}, {},
                                       merge_data.merge_rares([result.rares]))

    def test_a_rare_spawn_isnt_the_best_farm(self):
        sources = self.data.sources[7191]
        self.assertEqual(data_pages.best_farm(self.data, sources)[0], 4260)
        _, _, body = data_pages.item_page(self.data, 7191, LINKS)
        self.assertIn("the best farm is Venture Co. Shredder", body)
        self.assertNotIn(14224, self.data.farm_mobs(data_pages.bracket_of(41)))

    def test_a_rare_spawns_page_says_so(self):
        _, _, body = data_pages.mob_page(self.data, 14224, LINKS)
        self.assertIn("is a rare or one-off mob: players kill it once in a while", body)
        _, _, body = data_pages.mob_page(self.data, 4260, LINKS)
        self.assertNotIn("one-off mob", body)

    def test_every_rare_spawn_text_is_translated(self):
        for lang in ("de", "fr", "es"):
            data_pages.LANG = lang
            try:
                data_pages.mob_page(self.data, 14224, LINKS)
            finally:
                data_pages.LANG = "en"
            with self.subTest(lang):
                self.assertEqual(data_pages.MISSING, set())


if __name__ == "__main__":
    unittest.main()
