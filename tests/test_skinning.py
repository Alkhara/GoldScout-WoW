"""Skinning per mob (export version 10): @s lines are read and checked, merged with the per-player cap into
Data_Community.lua's ns.COMMUNITY_SKIN, wait out a new install's probation, and show on the website's mob and
item pages. The add-on side (recording, the export, Farm rows) is in test_community_lua.py and
test_engine_lua.py."""
import json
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

HEADER = "GoldScout-export 10^abcdefghijkl^4"
LINKS = {"curseforge": "https://cf", "companion": "https://exe"}

# Shardtooth Maulers: 40 kills, one of which "dropped" Warbear Leather (a skinning window taken for a kill), and
# 40 skins with Rugged Leather every time and Warbear Leather on 6.
MAULERS = """GoldScout-export 10^abcdefghijkl^4
7443^40^0^55^56^1452^0.5000^0.5000^40^Shardtooth Mauler^15419:1:1,12037:20:30^
@i^15419^Warbear Leather
@i^8170^Rugged Leather
@i^12037^Mystery Meat
@q^15419^1:7:1
@q^8170^1:7:1
@q^12037^1:7:1
@m^1452^Winterspring
@s^7443^40^8170:40:80,15419:6:6
"""


class SubmissionTests(unittest.TestCase):
    def parse(self, *lines, header=HEADER):
        return submission.parse("\n".join((header,) + lines) + "\n")

    def test_skinning_lines(self):
        result = self.parse("@s^7443^40^8170:40:80,15419:6:6", "@s^1216^3^")
        self.assertEqual(result.errors, [])
        self.assertEqual([(s.npc, s.n, s.i) for s in result.skins],
                         [(7443, 40, {8170: (40, 80), 15419: (6, 6)}), (1216, 3, {})])
        self.assertEqual(result.mobs, [])                        # skinning alone is a valid export
        self.assertIn("@s^1216^3^\n@s^7443^40^8170:40:80,15419:6:6\n", result.text())

    def test_bad_skinning_lines(self):
        for line, error in (
                ("@s^7443^4^8170:5:5", "dropped 5 times in only 4"),
                ("@s^7443^0^", "outside"),
                ("@s^0^4^", "outside"),
                ("@s^7443^4", "4 fields"),
                ("@s^7443^x^", "whole number")):
            with self.subTest(line):
                self.assertIn(error, " ".join(self.parse(line).errors))
        twice = self.parse("@s^7443^2^", "@s^7443^3^")
        self.assertIn("more than one skinning line", " ".join(twice.errors))
        old = self.parse("@s^7443^2^", header="GoldScout-export 9^abcdefghijkl^4")
        self.assertIn("need a version 10 export", " ".join(old.errors))

    def test_an_overfull_skin_or_a_target_dummy_is_left_out(self):
        many = ",".join("%d:1:1" % (100 + i) for i in range(9))      # 9 items from one corpse
        result = self.parse("@s^7443^1^" + many, "@s^2674^5^", "@s^1216^3^")
        self.assertEqual(result.errors, [])
        self.assertEqual([s.npc for s in result.skins], [1216])

    def test_the_server_and_share_page_take_two_digit_versions(self):
        for path, pattern in (("server/src/index.js", "const HEADER = /^GoldScout-export (?:[2-9]|[1-9][0-9])"),
                              ("server/src/players.js", "const HEADER = /^GoldScout-export ([2-9]|[1-9][0-9])"),
                              ("site/share.js", "var HEADER = /^GoldScout-export (?:[2-9]|[1-9][0-9])")):
            with self.subTest(path):
                self.assertIn(pattern, (ROOT / path).read_text(encoding="utf-8"))
        server = (ROOT / "server" / "src" / "index.js").read_text(encoding="utf-8")
        self.assertIn(r"const SKIN_LINE = /^@s\^[0-9]{1,9}\^[0-9]{1,9}\^[0-9:,]*$/;", server)
        self.assertTrue(submission.newer_format("GoldScout-export 12^abcdefghijkl^1\n@s^1^1^\n"))
        self.assertFalse(submission.newer_format(HEADER + "\n@s^1^1^\n"))   # this copy knows version 10


class MergeTests(unittest.TestCase):
    def test_skinning_is_merged_per_mob_with_a_cap(self):
        def player(install, *lines):
            return submission.parse("\n".join(["GoldScout-export 10^%s^1" % install] + list(lines)) + "\n")

        first = player("aaaaaaaaaaaa", "@s^7443^4000^8170:4000:8000,15419:400:400")
        second = player("bbbbbbbbbbbb", "@s^7443^10^8170:10:20,15419:2:2", "@s^1216^3^2318:3:3")
        self.assertEqual((first.errors, second.errors), ([], []))
        merged = merge_data.merge_skins([first.skins, second.skins], 1000)
        self.assertEqual(merged[7443]["n"], 1010)
        self.assertEqual(dict(merged[7443]["i"]), {8170: [1010, 2020], 15419: [102, 102]})   # 400 scaled to 100
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Data_Community.lua"
            merge_data.write_lua({}, 5, path, 2, skins=merged)
            text = path.read_text(encoding="utf-8")
        self.assertIn("ns.COMMUNITY_SKIN = {\n  [7443] = { n = 1010, i = { [8170] = { d = 1010, q = 2020 }, "
                      "[15419] = { d = 102, q = 102 } } },\n}", text)
        self.assertNotIn("[1216]", text)                        # 3 skins: under --min-attempts

    def test_a_record_with_anything_but_skins_is_left_out(self):
        def player(install, *lines):
            result = submission.parse("\n".join(["GoldScout-export 11^%s^1" % install] + list(lines)) + "\n")
            assert result.ok, result.errors
            return result.skins

        merged = merge_data.merge_skins([
            player("aaaaaaaaaaaa", "@s^252096^5^14047:1:3,1973:1:1", "@s^7443^40^8170:30:30,15419:4:4,12037:9:9"),
            player("bbbbbbbbbbbb", "@s^7443^10^8170:9:9,15419:1:1")], 1000)
        self.assertEqual({npc: (e["n"], dict(e["i"])) for npc, e in merged.items()},
                         {7443: (10, {8170: [9, 9], 15419: [1, 1]})})

    def test_the_addon_has_the_same_list_of_skins(self):
        learn = (ROOT / "GoldScout" / "Learn.lua").read_text(encoding="utf-8")
        data = (ROOT / "GoldScout" / "Data.lua").read_text(encoding="utf-8")
        rare = re.search(r"\nns\.SKIN_ITEMS = \{\n(.*?)\n\}", learn, re.S).group(1)
        regular = re.search(r"\nns\.SKINNING = \{\n(.*?)\n\}", data, re.S).group(1)
        listed = {int(i) for i in re.findall(r"\[(\d+)\] = true", rare)}
        listed |= {int(i) for i in re.findall(r"(?:leather|hide) = (\d+)", regular)} | {2934}
        self.assertEqual(listed, set(merge_data.SKIN_ITEMS))

    def test_a_new_install_waits_to_add_skinning_nobody_else_has(self):
        now = 1_800_000_000
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "submissions"
            folder.mkdir()
            (folder / "c-zzzzzzzzzzzz.txt").write_text(
                "GoldScout-export 10^zzzzzzzzzzzz^1\n@s^7443^10^8170:10:10\n", encoding="utf-8")
            (folder / "c-abcdefghijkl.txt").write_text(
                HEADER + "\n@s^7443^10^8170:10:10\n@s^1216^3^2318:3:3\n", encoding="utf-8")
            (Path(tmp) / "install-dates.json").write_text(json.dumps({"abcdefghijkl": now - 86400}), encoding="utf-8")
            loaded = {r.install_id: r for r in merge_data.load(folder, now=now)}
            self.assertEqual([s.npc for s in loaded["abcdefghijkl"].skins], [7443])   # 1216 waits
            loaded = {r.install_id: r for r in merge_data.load(folder, now=now + 3 * 86400)}
            self.assertEqual(sorted(s.npc for s in loaded["abcdefghijkl"].skins), [1216, 7443])


class PageTests(unittest.TestCase):
    def setUp(self):
        result = submission.parse(MAULERS)
        assert result.ok, result.errors
        self.data = data_pages.Dataset([result], merge_data.merge([result.mobs], 1000), {},
                                       merge_data.merge_skins([result.skins], 1000))

    def test_mob_page_has_a_skinning_table(self):
        _, _, body = data_pages.mob_page(self.data, 7443, LINKS)
        self.assertIn("<h2>Skinning</h2><p class=sub>Chance per skin, over 40 skins.", body)
        self.assertIn("<th class=num>Per skin</th>", body)
        self.assertIn('<a href="/item/15419">Warbear Leather</a>', body)

    def test_a_rare_skins_page_leads_with_skinning(self):
        # One Warbear Leather in 40 kills is a skin taken for a kill; 6 in 40 skins is the farm.
        self.assertTrue(data_pages.skin_first(self.data, 15419))
        title, description, body = data_pages.item_page(self.data, 15419, LINKS)
        self.assertEqual(title, "Where to farm Warbear Leather (WoW Forever)")
        self.assertIn("GoldScout players have skinned it from 1 mob; the best farm is Shardtooth Mauler "
                      "(level 55-56, Winterspring), which gave it on 15% of 40 skins.", body)
        self.assertLess(body.index("<th>Skinned from</th>"), body.index("<th>Dropped by</th>"))
        self.assertTrue(description.startswith("Warbear Leather is skinned from Shardtooth Mauler (15%)"))
        self.assertTrue(self.data.has_page(8170))                # Rugged Leather: skinned only

    def test_a_drop_that_is_also_skinned_keeps_its_drop_page(self):
        result = submission.parse(MAULERS.replace("15419:1:1,12037:20:30", "15419:1:1,12037:20:30,8170:30:30"))
        data = data_pages.Dataset([result], merge_data.merge([result.mobs], 1000), {},
                                  merge_data.merge_skins([result.skins], 1000))
        self.assertFalse(data_pages.skin_first(data, 12037))     # never skinned
        _, _, body = data_pages.item_page(data, 12037, LINKS)
        self.assertNotIn("Skinned from", body)

    def test_every_skinning_text_is_translated(self):
        for lang in ("de", "fr", "es"):
            data_pages.LANG = lang
            try:
                data_pages.mob_page(self.data, 7443, LINKS)
                data_pages.item_page(self.data, 15419, LINKS)
                data_pages.item_page(self.data, 8170, LINKS)
                data_pages.item_need(self.data, 15419)
            finally:
                data_pages.LANG = "en"
            with self.subTest(lang):
                self.assertEqual(data_pages.MISSING, set())


if __name__ == "__main__":
    unittest.main()
