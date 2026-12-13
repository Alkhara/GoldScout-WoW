"""Loot pages (server/src/players.js, site/player.js): the server reads an accepted export the way
tools/submission.py does, so a player's page counts what the community data counts. The parser runs in Node
(tests/players_logic.mjs); skipped without node."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import submission  # noqa: E402

NODE = shutil.which("node")
SERVER = (ROOT / "server" / "src" / "players.js").read_text(encoding="utf-8")


def parse(*texts):
    done = subprocess.run([NODE, str(ROOT / "tests" / "players_logic.mjs")], input=json.dumps(texts),
                          capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)


def as_python(result):
    """A submission.Result in parseExport()'s shape."""
    def loot(table):
        return sorted([item, d, q] for item, (d, q) in table.items())
    return sorted([mob.npc, mob.n, mob.k, mob.p, mob.lmin, mob.lmax, mob.m, loot(mob.i), loot(mob.pi)]
                  for mob in result.mobs)


class ParserTests(unittest.TestCase):
    def test_same_rules_as_the_python_reader(self):
        constants = re.search(r"const PICKPOCKET_ONLY = new Set\(\[([0-9, ]+)\]\);", SERVER).group(1)
        self.assertEqual({int(n) for n in constants.split(",")}, set(submission.PICKPOCKET_ONLY))
        deployed = re.search(r"const PLAYER_DEPLOYED = new Set\(\[([0-9, ]+)\]\);", SERVER).group(1)
        self.assertEqual({int(n) for n in deployed.split(",")}, set(submission.PLAYER_DEPLOYED))
        self.assertIn("const FRESH_ROGUE_DUNGEONS = %d;" % submission.FRESH_ROGUE_DUNGEONS, SERVER)

    @unittest.skipUnless(NODE, "node isn't installed")
    def test_reads_exports_as_the_community_data_does(self):
        texts = [
            # A mob, its item names and zone, fishing, and the lines a loot page leaves out (@a, @t).
            "GoldScout-export 9^abcdefghijkl^12\n"
            "3812^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^2674:20:20,3010:12:15^\n"
            "@i^2674^Crawler Meat\n@m^1440^Ashenvale\n@a^3812^41:12,42:28\n@t^3812^30:900\n"
            "@f^1440^0^25^75^6303:20:20^41:25\n",
            # An old export of an account that pickpockets: its dungeon kill (no position) and the junkbox in kill
            # loot are left out; a mob it only picked stays.
            "GoldScout-export 7^abcdefghijkl^3\n"
            "3812^10^5^19^20^1440^0.1179^0.2989^10^Clattering Crawler^2674:4:4,16882:1:1^5428:1:1\n"
            "4345^30^0^40^41^1441^0.0^0.0^0^Dungeon Mob^2674:3:3^\n"
            "4346^0^8^40^41^1441^0.0^0.0^0^Picked Mob^^5373:2:2\n",
        ]
        mine = parse(*texts)
        for text, page in zip(texts, mine):
            result = submission.parse(text)
            self.assertTrue(result.ok, result.errors)
            self.assertEqual(sorted(page["mobs"]), as_python(result))
            self.assertEqual(page["snapshot"], result.seq)
        self.assertEqual(mine[0]["items"], {"2674": "Crawler Meat"})
        self.assertEqual(mine[0]["maps"], {"1440": "Ashenvale"})
        self.assertEqual(mine[0]["fishing"], [[1440, 0, 25, [[6303, 20, 20]]]])
        self.assertNotIn("41:12", json.dumps(mine[0]))           # no loot areas
        self.assertNotIn("900", json.dumps(mine[0]))             # no kill times
        self.assertEqual([mob[0] for mob in mine[1]["mobs"]], [3812, 4346])
        self.assertIsNone(parse("not an export")[0])

    @unittest.skipUnless(NODE, "node isn't installed")
    def test_the_shipped_submissions(self):
        paths = sorted((ROOT / "data" / "submissions").glob("c-*.txt"))[:150]
        texts = [path.read_text(encoding="utf-8") for path in paths]
        for path, text, page in zip(paths, texts, parse(*texts)):
            with self.subTest(path.name[:6]):
                self.assertEqual(sorted(page["mobs"]), as_python(submission.parse(text)))


class PageTests(unittest.TestCase):
    def test_the_site_and_companion_agree_with_the_server(self):
        page = re.search(r"export const PAGE = (/.*/);", SERVER).group(1)
        for name in ("player.js", "leaderboard.js", "champions.js", "share.js"):
            script = (ROOT / "site" / name).read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertIn(page, script)                      # only well-formed page ids become links
                self.assertIn("/player?p=", script)
                self.assertNotIn("innerHTML", script)
        app = (ROOT / "companion" / "app.py").read_text(encoding="utf-8")
        self.assertIn('PLAYER_URL = "https://wowgoldscout.com/player?p=%s"', app)
        board = (ROOT / "server" / "src" / "leaderboard.js").read_text(encoding="utf-8")
        self.assertIn("page: await page(row, h)", board)                     # leaderboard and zone champions
        self.assertIn("page: n ? await pageId(installId, h.sha256) : null", board)   # the player's own entry

    def test_a_page_in_every_language(self):
        from test_site import script_texts, site_build
        build = site_build()
        for lang in ("en", "de", "es", "fr"):
            with self.subTest(lang):
                title, description, body = build.player_page(lang)
                for marker in ('id="player-status"', '<div id="player"></div>', '<script src="/player.js" defer>',
                               "Show me on the public leaderboard, zone pages and a loot page"):
                    self.assertIn(marker, body)
                self.assertTrue(title and description)
        self.assertTrue(build.data_pages.is_local_page("/player"))     # language links on every version
        texts = script_texts("player.js")
        for lang in ("de", "es", "fr"):
            self.assertEqual(texts[lang], texts["en"])
        self.assertEqual(script_texts("share.js")["de"], script_texts("share.js")["en"])
        self.assertIn('write("player.html", *player_page(), index=False)',
                      (ROOT / "site" / "build.py").read_text(encoding="utf-8"))   # kept out of search engines

    def test_where_and_when_stay_off_the_page(self):
        # Only these lines are read; @a (where) and @t (how long kills took) never reach the page.
        self.assertEqual(sorted(set(re.findall(r'f\[0\] === "(@\w)"', SERVER))), ["@f", "@i", "@m"])


if __name__ == "__main__":
    unittest.main()
