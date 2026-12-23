"""Tests for the drop data pipeline: validator, submission bot and merge tool.

Run from the repository root:  python -m unittest discover -s tests
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import data_bot  # noqa: E402
import merge_data  # noqa: E402
import submission  # noqa: E402

# A real export: two Zoram Strand crawlers.
GOOD = """GoldScout-export 2^abcdefghijkl^3
3812^11^0^19^20^1440^0.1179^0.2989^11^Clattering Crawler^4874:2:2,3010:7:7,2675:5:5,5523:4:4,2674:4:4^
3814^7^0^20^21^1440^0.1215^0.3092^7^Spined Crawler^5569:4:4,2674:4:4,2675:3:3,17057:2:2,5523:2:2,3010:1:1^
"""
CLATTERING = GOOD.splitlines()[1]


def errors(text):
    return submission.parse(text).errors


def form_body(export, ticked=True):
    box = "- [X] " if ticked else "- [ ] "
    return ("%s\n\n```text\n%s\n```\n\n%s\n\n%s%s\n%s%s\n" % (
        data_bot.EXPORT_HEADING, export.strip(), data_bot.TERMS_HEADING,
        box, data_bot.REQUIRED_CONSENT[0], box, data_bot.REQUIRED_CONSENT[1]))


class ValidatorTests(unittest.TestCase):
    def test_real_export_is_valid(self):
        result = submission.parse(GOOD)
        self.assertEqual(result.errors, [])
        self.assertEqual([mob.npc for mob in result.mobs], [3812, 3814])

    def test_windows_line_endings(self):
        self.assertEqual(errors(GOOD.replace("\n", "\r\n")), [])

    def test_round_trip(self):
        result = submission.parse(GOOD)
        self.assertEqual((result.install_id, result.seq), ("abcdefghijkl", 3))
        rebuilt = submission.parse(result.text())
        self.assertEqual(rebuilt.text(), result.text())
        self.assertEqual([m.to_line() for m in rebuilt.mobs], [m.to_line() for m in result.mobs])

    def test_old_exports_get_a_clear_message(self):
        message = errors(GOOD.replace("export 2^abcdefghijkl^3", "export 1"))[0]
        self.assertIn("older GoldScout", message)

    def test_rejects_bad_structure(self):
        cases = {
            "no header": GOOD.replace("GoldScout-export 2^abcdefghijkl^3\n", ""),
            "old version 1 header": GOOD.replace("export 2^abcdefghijkl^3", "export 1"),
            "short install ID": GOOD.replace("abcdefghijkl", "abc"),
            "uppercase install ID": GOOD.replace("abcdefghijkl", "ABCDEFGHIJKL"),
            "snapshot zero": GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl^0"),
            "no snapshot": GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl"),
            "header only": "GoldScout-export 2^abcdefghijkl^3\n",
            "garbage": "hello world",
            "missing field": GOOD.replace("^Spined Crawler", ""),
            "duplicate mob": GOOD + CLATTERING,
            "too large": "GoldScout-export 2^abcdefghijkl^3\n" + "x" * 260000,
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(errors(text))

    def test_long_time_players_exports_fit(self):
        # Past the share form's 60 KB (GitHub issues), within what the companion uploads.
        names = "".join("@i^%d^Some Long Item Name Number %d\n" % (item, item) for item in range(10000, 12500))
        big = GOOD.replace("export 2^", "export 3^") + names
        self.assertGreater(len(big.encode()), submission.FORM_MAX_BYTES)
        self.assertEqual(errors(big), [])
        # The share form still can't carry it, and says where to go instead.
        status, result, _, _ = data_bot.review(form_body(big), 1)
        self.assertEqual(status, "invalid")
        self.assertIn("GoldScout Companion can share it", result.errors[0])
        self.assertEqual(data_bot.review(form_body(GOOD), 1)[0], "valid")

    def test_rejects_bad_numbers(self):
        cases = {
            "negative kills": GOOD.replace("^11^0^", "^-11^0^"),
            "fractional kills": GOOD.replace("^11^0^", "^11.5^0^"),
            "huge kills": GOOD.replace("^11^0^", "^999999^0^"),
            "leading zero": GOOD.replace("^11^0^", "^011^0^"),
            "level 99": GOOD.replace("^19^20^", "^19^99^"),
            "levels reversed": GOOD.replace("^19^20^", "^20^19^"),
            "position off map": GOOD.replace("0.1179", "1.5000"),
            "position without map": GOOD.replace("^1440^0.1179", "^0^0.1179", 1),
            "more positions than kills": GOOD.replace("^0.2989^11^", "^0.2989^12^"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(errors(text))

    def test_rejects_impossible_loot(self):
        cases = {
            "more drops than kills": GOOD.replace("3010:7:7", "3010:12:12"),
            "impossible stack": GOOD.replace("4874:2:2", "4874:2:900"),
            "less quantity than drops": GOOD.replace("4874:2:2", "4874:2:1"),
            "item listed twice": GOOD.replace("4874:2:2", "4874:2:2,4874:1:1"),
            "pickpocket items without picks": GOOD.rstrip("\n").rstrip("^") + "^9:1:1\n",
            "bad item entry": GOOD.replace("4874:2:2", "4874:2"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(errors(text))

    def test_a_mob_with_more_loot_than_its_corpses_hold_is_left_out(self):
        # Several corpses' loot counted as one kill (seen inside a dungeon): only that mob goes, not the export.
        many = ",".join("%d:11:11" % (100 + i) for i in range(10))
        text = (GOOD.replace("Clattering Crawler^", "Clattering Crawler^" + many + ",")
                .replace("GoldScout-export 2^", "GoldScout-export 9^")
                + "@a^3812^245:11\n@t^3812^5:300\n@a^3814^245:7\n")
        result = submission.parse(text)
        self.assertEqual(result.errors, [])
        self.assertEqual([mob.npc for mob in result.mobs], [3814])
        self.assertEqual(result.overfull, [3812])
        self.assertNotIn("3812", result.text())
        pockets = ",".join("%d:1:1" % (200 + i) for i in range(9))
        pocket = GOOD.replace("3814^7^0^", "3814^7^1^").rstrip("\n").rstrip("^") + "^" + pockets + "\n"
        self.assertEqual([mob.npc for mob in submission.parse(pocket).mobs], [3812])   # pockets too

    def test_a_target_dummy_is_left_out(self):
        # Put down by a player and looted for the parts it's made from: not a farm.
        dummy = "2674^5^0^37^37^1456^0.3964^0.5503^5^Advanced Target Dummy^7191:1:1,4234:5:8^\n"
        text = (GOOD.replace("GoldScout-export 2^", "GoldScout-export 9^") + dummy
                + "@a^2674^227:5\n@t^2674^5:300\n")
        result = submission.parse(text)
        self.assertEqual(result.errors, [])
        self.assertEqual([mob.npc for mob in result.mobs], [3812, 3814])
        self.assertEqual(result.deployed, [2674])
        self.assertNotIn("2674^", result.text())

    def test_a_boss_dropping_a_full_stack_of_ammo_is_fine(self):
        # Lord Roccor drops Rockshard Pellets 200 at a time: 3 kills, 3 drops, 600 pellets.
        self.assertEqual(errors(GOOD.replace("4874:2:2", "4874:2:400")), [])

    def test_an_event_mob_dropping_a_full_stack_of_a_quest_item_is_fine(self):
        # Nascent Undead Ravager drops Well Cursed Bone 213 at a time: 2 kills, 2 drops, 426 bones.
        self.assertEqual(errors(GOOD.replace("4874:2:2", "4874:2:426")), [])

    def test_junkboxes_in_kill_loot_are_dropped(self):
        # Only pickpockets give junkboxes: in kill loot they're a pick recorded as a kill. Picked, they stay.
        line = CLATTERING.replace("3812^11^0^", "3812^11^4^").replace("4874:2:2", "4874:2:2,16882:3:3") + "16883:1:1"
        result = submission.parse(GOOD.splitlines()[0] + "\n" + line + "\n")
        self.assertEqual(result.errors, [])
        mob = result.mobs[0]
        self.assertNotIn(16882, mob.i)
        self.assertEqual(mob.pi, {16883: (1, 1)})
        self.assertNotIn("16882", result.text())

    def test_a_negative_zero_count_reads_as_zero(self):
        # Lua writes a negative zero as "-0"; one player's every pickpocket count came out that way.
        line = CLATTERING.replace("3812^11^0^", "3812^11^-0^")
        result = submission.parse(GOOD.splitlines()[0] + "\n" + line + "\n")
        self.assertEqual(result.errors, [])
        self.assertEqual(result.mobs[0].p, 0)
        self.assertIn("3812^11^0^", result.text())

    def test_pocket_watches_in_kill_loot_are_dropped_too(self):
        # A rogue whose pockets all ended up on corpses: the watches go, the mob's own loot stays.
        line = CLATTERING.replace("4874:2:2", "4874:2:2,5374:3:3")
        mob = submission.parse(GOOD.splitlines()[0] + "\n" + line + "\n").mobs[0]
        self.assertNotIn(5374, mob.i)
        self.assertIn(4874, mob.i)

    def test_unsafe_name_characters_are_removed_not_the_export(self):
        # Quotes, backslashes and the game's | codes become spaces: harmless, and the rest of the export counts.
        for name, kept in (('Spined" Crawler', "Spined Crawler"), ("|cffff0000Spined", "cffff0000Spined"),
                           ("Spined\\Crawler", "Spined Crawler")):
            with self.subTest(name):
                result = submission.parse(GOOD.replace("Spined Crawler", name))
                self.assertEqual(result.errors, [])
                self.assertIn(kept, [mob.n for mob in result.mobs])
        self.assertTrue(errors(GOOD.replace("Spined Crawler", "x" * 70)))

    def test_other_languages_typography_is_kept_plain(self):
        # French: a no-break space before ":", curly apostrophes, guillemets; Chinese: full-width punctuation.
        text = (V3.replace("Spined Crawler", "Ours d\u2019Orneval\u2026")
                .replace("@i^4874^Pattern: Hillman's Cloak, Belt", "@i^4874^Patron\u00a0: Cape \u00ab\u00a0Rouge\u00a0\u00bb")
                .replace("@m^1440^Ashenvale", "@m^1440^\u517b\u6b96\u573a\uff1a\u6d4b\u8bd5\uff08\u4e00\uff09"))
        result = submission.parse(text)
        self.assertEqual(result.errors, [])
        self.assertIn("Ours d'Orneval...", [mob.n for mob in result.mobs])
        self.assertEqual(result.item_names[4874], "Patron : Cape ' Rouge '")
        self.assertEqual(result.map_names[1440], "\u517b\u6b96\u573a:\u6d4b\u8bd5(\u4e00)")
        self.assertIn("^Ours d'Orneval...^", result.text())          # kept as cleaned
        self.assertTrue(errors(V3.replace("@m^1440^Ashenvale", "@m^1440^\u2605\u2605")))   # nothing left of it

    def test_allows_normal_names(self):
        for name in ("Gath'Ilzogg", "Ol' Sooty", "Dun Garok Mountaineer", "Death's Head Acolyte", ""):
            with self.subTest(name):
                self.assertEqual(errors(GOOD.replace("Spined Crawler", name)), [])


V3 = (GOOD.replace("export 2^", "export 3^")
      + "@i^3010^Crawler Meat\n@i^4874^Pattern: Hillman's Cloak, Belt\n@m^1440^Ashenvale\n@c^2996^\n@c^4231^\n")


class VersionThreeTests(unittest.TestCase):
    def test_names_and_crafted_round_trip(self):
        result = submission.parse(V3)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.version, 3)
        self.assertEqual(result.item_names[3010], "Crawler Meat")
        self.assertEqual(result.item_names[4874], "Pattern: Hillman's Cloak, Belt")
        self.assertEqual(result.map_names, {1440: "Ashenvale"})
        self.assertEqual(result.crafted, {2996, 4231})
        self.assertEqual(len(result.mobs), 2)
        self.assertEqual(submission.parse(result.text()).text(), result.text())

    def test_version_two_still_accepted_and_kept(self):
        result = submission.parse(GOOD)
        self.assertEqual((result.errors, result.version), ([], 2))
        self.assertTrue(result.text().startswith("GoldScout-export 2^"))

    def test_rejects_bad_extra_lines(self):
        cases = {
            "names in a v2 export": GOOD + "@i^3010^Crawler Meat\n",
            "unknown kind": V3 + "@x^1^thing\n",
            "empty name": V3.replace("Crawler Meat", ""),
            "too long": V3.replace("Crawler Meat", "x" * 70),
            "crafted with a name": V3.replace("@c^2996^", "@c^2996^Bolt"),
            "bad id": V3.replace("@m^1440^", "@m^-4^"),
            "extra field": V3.replace("@m^1440^Ashenvale", "@m^1440^Ash^envale"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertTrue(errors(text))

    def test_merge_writes_community_crafted(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Data_Community.lua"
            results = [submission.parse(V3)]
            merge_data.write_lua(merge_data.merge([r.mobs for r in results], 1000), 5, target, 1,
                                 merge_data.sources_of(results), 1000, results[0].crafted)
            text = target.read_text(encoding="utf-8")
            self.assertIn("ns.COMMUNITY_CRAFTED = {", text)
            self.assertIn("[2996] = true, [4231] = true,", text)


class OutlierTests(unittest.TestCase):
    OTHERS = submission.parse(
        "GoldScout-export 2^abcdefghijkl^3\n"
        "3812^2000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^2674:20:20,3010:1200:1200^\n").mobs

    def test_sharply_different_rates_are_flagged(self):
        big = (CLATTERING.replace("3812^11^0", "3812^100^0").replace("^11^Clattering", "^100^Clattering")
               .replace("2674:4:4", "2674:90:90"))
        result = submission.compare(submission.parse("GoldScout-export 2^abcdefghijkl^3\n" + big), [self.OTHERS])
        self.assertTrue(result.warnings)

    def test_one_lucky_drop_is_not_flagged(self):
        # Held uploads: one green world drop from a mob nobody else saw it from, in 30-40 kills.
        def export(drops):
            mob = (CLATTERING.replace("3812^11^0", "3812^40^0").replace("^11^Clattering", "^40^Clattering")
                   .replace("2674:4:4", "2674:4:4,9999:%d:%d" % (drops, drops)))
            return submission.parse("GoldScout-export 2^abcdefghijkl^3\n" + mob)
        self.assertFalse(any("item 9999" in w for w in submission.compare(export(1), [self.OTHERS]).warnings))
        self.assertTrue(any("item 9999" in w for w in submission.compare(export(3), [self.OTHERS]).warnings))

    def test_small_samples_are_not_flagged(self):
        result = submission.compare(submission.parse(GOOD), [self.OTHERS])
        self.assertEqual(result.warnings, [])

    def test_quest_items_are_not_compared(self):
        # Two players held for 0% of a quest item others saw 40% of: it drops only while you're on the quest.
        big = (CLATTERING.replace("3812^11^0", "3812^100^0").replace("^11^Clattering", "^100^Clattering")
               .replace("2674:4:4", "2674:90:90"))
        export = "GoldScout-export 2^abcdefghijkl^3\n" + big
        flagged = submission.compare(submission.parse(export), [self.OTHERS]).warnings
        self.assertTrue(any("item 2674" in w for w in flagged))
        # Known as a quest item from other players' exports...
        result = submission.compare(submission.parse(export), [self.OTHERS], quest_items={2674})
        self.assertFalse(any("item 2674" in w for w in result.warnings))
        # ...or from this export's own item details.
        own = submission.parse(export)
        own.item_meta[2674] = (1, submission.QUEST_ITEM_CLASS, False)
        self.assertFalse(any("item 2674" in w for w in submission.compare(own, [self.OTHERS]).warnings))


    def test_items_whose_rate_depends_on_the_player_are_not_compared(self):
        # Mote of Unstable Magic: some players get it 50-70% of the time, most under 10%.
        self.assertIn(274964, submission.NOT_COMPARED)
        # The "Scroll: ..." items: likewise, from under a third to over three times the average.
        self.assertLessEqual({211780, 211855, 213543, 213547, 281015, 281018}, submission.NOT_COMPARED)
        big = (CLATTERING.replace("3812^11^0", "3812^100^0").replace("^11^Clattering", "^100^Clattering")
               .replace("2674:4:4", "2674:90:90"))
        export = submission.parse("GoldScout-export 2^abcdefghijkl^3\n" + big)
        with mock.patch.object(submission, "NOT_COMPARED", frozenset((2674,))):
            self.assertFalse(any("item 2674" in w for w in submission.compare(export, [self.OTHERS]).warnings))

class BotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.old_submissions = data_bot.SUBMISSIONS
        data_bot.SUBMISSIONS = Path(self.tmp.name) / "submissions"
        data_bot.SUBMISSIONS.mkdir()

    def tearDown(self):
        data_bot.SUBMISSIONS = self.old_submissions
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def test_review(self):
        self.assertEqual(data_bot.review(form_body(GOOD), 1)[0], "valid")
        self.assertEqual(data_bot.review(form_body(GOOD).replace("\n", "\r\n"), 1)[0], "valid")
        self.assertEqual(data_bot.review(form_body(GOOD, ticked=False), 1)[0], "invalid")
        self.assertEqual(data_bot.review("random issue text", 1)[0], "invalid")
        self.assertEqual(data_bot.review(form_body("GoldScout-export 2^abcdefghijkl^3\nbad"), 1)[0], "invalid")

    def run_check(self, issue):
        event = Path("event.json")
        event.write_text(json.dumps({"action": "opened", "issue": issue}), encoding="utf-8")
        data_bot.check(str(event))
        return Path("comment.md").read_text(encoding="utf-8") if Path("comment.md").exists() else ""

    def test_check_comment_never_quotes_the_issue(self):
        # A hostile line that fails the checks, and a hostile name that's only cleaned: neither is quoted back.
        for evil, verdict in ((GOOD + "@everyone `rm -rf` <script>\n", "can't be accepted"),
                              (GOOD.replace("Spined Crawler", "@everyone `rm -rf` <script>"), "passed every check")):
            comment = self.run_check({"number": 1, "body": form_body(evil),
                                      "user": {"id": 5, "login": "x", "type": "User"}})
            self.assertIn(verdict, comment)
            for fragment in ("@everyone", "rm -rf", "<script>"):
                self.assertNotIn(fragment, comment)

    def test_check_points_blank_issues_to_the_form(self):
        comment = self.run_check({"number": 1, "body": GOOD,
                                  "user": {"id": 5, "login": "x", "type": "User"}})
        self.assertIn("regular issue", comment)
        self.assertIn(data_bot.FORM_URL, comment)

    def test_check_skips_bots(self):
        Path("comment.md").unlink(missing_ok=True)
        self.assertEqual(self.run_check({"number": 1, "body": form_body(GOOD),
                                         "user": {"id": 5, "login": "b", "type": "Bot"}}), "")

    def test_collect_keeps_latest_valid_export_per_player(self):
        def issue(number, body, user_id, kind="User", labels=("data-valid",)):
            return {"number": number, "body": body, "labels": list(labels),
                    "user": {"id": user_id, "login": "p%d" % user_id, "type": kind}}
        issues = [
            issue(5, form_body(GOOD), 1),
            issue(9, form_body(GOOD.replace("3010:7:7", "3010:8:8")), 1),
            issue(7, form_body("GoldScout-export 2^abcdefghijkl^3\nbad"), 2),
            issue(10, form_body(GOOD), 4, kind="Bot"),
        ]
        Path("issues.jsonl").write_text("\n".join(json.dumps(i) for i in issues), encoding="utf-8")
        data_bot.collect("issues.jsonl")
        self.assertEqual(sorted(p.name for p in data_bot.SUBMISSIONS.glob("*.txt")), ["1-abcdefghijkl.txt"])
        self.assertIn("3010:8:8", (data_bot.SUBMISSIONS / "1-abcdefghijkl.txt").read_text(encoding="utf-8"))
        body = Path("pr_body.md").read_text(encoding="utf-8")
        self.assertIn("Closes #5", body)
        self.assertIn("Closes #9", body)
        self.assertNotIn("Closes #7", body)
        self.assertNotIn("Closes #10", body)

    def test_merged_lists_issues_main_already_has(self):
        # Main holds player 1's export at snapshot 3 for this install. #5 (snapshot 3) and #4 (an older
        # snapshot 2) are in the data; #6 (snapshot 7, newer) isn't yet; #8 is another player with nothing on main.
        def issue(number, export, user_id=1):
            return {"number": number, "body": form_body(export), "labels": ["data-valid"],
                    "user": {"id": user_id, "login": "p%d" % user_id, "type": "User"}}
        issues = [issue(5, GOOD), issue(4, GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl^2")),
                  issue(6, GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl^7")), issue(8, GOOD, 2),
                  {"number": 9, "body": "no export here", "labels": [], "user": {"id": 1, "type": "User"}}]
        Path("issues.jsonl").write_text("\n".join(json.dumps(i) for i in issues), encoding="utf-8")
        on_main = {"1-abcdefghijkl.txt": GOOD}
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            data_bot.merged("issues.jsonl", read=lambda path: on_main.get(path.name))
        self.assertEqual(printed.getvalue().split(), ["4", "5"])

    def test_collect_keeps_newest_snapshot_per_install(self):
        def issue(number, export):
            return {"number": number, "body": form_body(export), "labels": ["data-valid"],
                    "user": {"id": 1, "login": "p1", "type": "User"}}
        newer = GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl^7").replace("3010:7:7", "3010:8:8")
        other_install = GOOD.replace("abcdefghijkl", "zzzzzzzzzzzz")
        (data_bot.SUBMISSIONS / "1.txt").write_text("GoldScout-export 1\nold format\n", encoding="utf-8")
        issues = [issue(20, newer), issue(21, GOOD), issue(22, other_install)]
        Path("issues.jsonl").write_text("\n".join(json.dumps(i) for i in issues), encoding="utf-8")
        data_bot.collect("issues.jsonl")
        names = sorted(p.name for p in data_bot.SUBMISSIONS.glob("*.txt"))
        self.assertEqual(names, ["1-abcdefghijkl.txt", "1-zzzzzzzzzzzz.txt"])  # old format removed
        kept = submission.parse((data_bot.SUBMISSIONS / "1-abcdefghijkl.txt").read_text(encoding="utf-8"))
        self.assertEqual(kept.seq, 7)  # snapshot 7 wins over 3, though its issue is older
        body = Path("pr_body.md").read_text(encoding="utf-8")
        for number in (20, 21, 22):
            self.assertIn("Closes #%d" % number, body)

    def test_an_upload_already_stored_is_skipped_without_its_export(self):
        # The hourly merge downloads only new and changed exports (tools/fetch_uploads.py).
        self.upload(seq=5)
        stored = (data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").read_text(encoding="utf-8")
        listing = {"uploads": [{"install_id": "abcdefghijkl", "seq": 5, "terms": "2026-11-07",
                                "created_at": 1_800_000_000}]}                  # no body
        Path("uploads.json").write_text(json.dumps(listing), encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        self.assertEqual((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").read_text(encoding="utf-8"), stored)
        body = Path("pr_body.md").read_text(encoding="utf-8")
        self.assertIn("No new companion uploads.", body)
        self.assertNotIn("failed validation", body)

    def test_checks_against_everyone_else_once_added_up(self):
        # submission.tally of every file, minus the player's own, gives what others() used to: the player's own
        # earlier file never counts against them.
        (data_bot.SUBMISSIONS / "9-zzzzzzzzzzzz.txt").write_text(
            "GoldScout-export 2^zzzzzzzzzzzz^3\n3812^2000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^"
            "2674:20:20,3010:1200:1200^\n", encoding="utf-8")
        big = (CLATTERING.replace("3812^11^0", "3812^100^0").replace("^11^Clattering", "^100^Clattering")
               .replace("2674:4:4", "2674:90:90"))
        export = "GoldScout-export 2^abcdefghijkl^%d\n" + big + "\n"
        (data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").write_text(export % 3, encoding="utf-8")
        files = {p.name: submission.parse(p.read_text(encoding="utf-8")) for p in data_bot.SUBMISSIONS.glob("*.txt")}
        totals = submission.tally(f.mobs for f in files.values())
        own = submission.tally([files["c-abcdefghijkl.txt"].mobs])
        fresh = submission.parse(export % 4)
        expected = submission.compare(submission.parse(export % 4), data_bot.others(exclude_install="abcdefghijkl"))
        self.assertTrue(expected.warnings)
        self.assertEqual(submission.compare(fresh, None, totals=totals, minus=own).warnings, expected.warnings)

    def test_collect_uploads(self):
        newer = GOOD.replace("^abcdefghijkl^3", "^abcdefghijkl^5")
        listing = {"uploads": [
            {"install_id": "abcdefghijkl", "seq": 5, "body": newer, "terms": "2026-11-07"},
            {"install_id": "zzzzzzzzzzzz", "seq": 3, "body": GOOD, "terms": "2026-11-07"},  # ID mismatch
            {"install_id": "badtermsxxxx", "seq": 3, "body": GOOD.replace("abcdefghijkl", "badtermsxxxx"),
             "terms": "1999-01-01"},
        ]}
        Path("uploads.json").write_text(json.dumps(listing), encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        names = sorted(p.name for p in data_bot.SUBMISSIONS.glob("*.txt"))
        self.assertEqual(names, ["c-abcdefghijkl.txt"])
        self.assertEqual(submission.parse((data_bot.SUBMISSIONS / names[0]).read_text(encoding="utf-8")).seq, 5)
        body = Path("pr_body.md").read_text(encoding="utf-8")
        self.assertIn("`abcdefghijkl` | 5 |", body)
        self.assertIn("2 upload(s) failed validation", body)

    def upload(self, install="abcdefghijkl", seq=5, created=None):
        entry = {"install_id": install, "seq": seq, "terms": "2026-11-07",
                 "body": GOOD.replace("abcdefghijkl", install).replace("^3\n", "^%d\n" % seq, 1)}
        if created is not None:
            entry["created_at"] = created
        Path("uploads.json").write_text(json.dumps({"uploads": [entry]}), encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        return Path("pr_body.md").read_text(encoding="utf-8")

    def test_a_companion_upload_for_an_install_from_the_form_waits_for_review(self):
        # Form submissions make install IDs public, so someone else could register one on the upload service.
        (data_bot.SUBMISSIONS / "7-abcdefghijkl.txt").write_text(GOOD, encoding="utf-8")
        body = self.upload()
        self.assertFalse((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").exists())
        self.assertIn("first shared through the GitHub form", body)
        self.assertIn("Held back for review", body)
        with mock.patch.object(data_bot, "approved_installs", return_value={"abcdefghijkl"}):
            self.upload()
        self.assertTrue((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").exists())
        self.upload(seq=6)   # once its companion file exists, later uploads go straight in
        self.assertEqual(submission.parse((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").read_text(
            encoding="utf-8")).seq, 6)

    def lucky_uploads(self, *drops):
        # Everyone else: one 2675 in 3,000 Clattering Crawler kills. Each upload: 40 kills, with that many 2675s.
        (data_bot.SUBMISSIONS / "9-zzzzzzzzzzzz.txt").write_text(
            "GoldScout-export 2^zzzzzzzzzzzz^3\n3812^3000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^"
            "2675:1:1^\n", encoding="utf-8")
        uploads = []
        for number, count in enumerate(drops):
            install = "lucky%07d" % number
            uploads.append({"install_id": install, "seq": 4, "terms": "2026-11-07", "body":
                            "GoldScout-export 2^%s^4\n3812^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^"
                            "2675:%d:%d^\n" % (install, count, count)})
        Path("uploads.json").write_text(json.dumps({"uploads": uploads}), encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        return Path("pr_body.md").read_text(encoding="utf-8")

    def test_a_lucky_streak_goes_in_without_review(self):
        # 4 in 40 against 1 in 3,000 is far apart, but taking it in moves the rate from 0.03% to 0.16%.
        body = self.lucky_uploads(4)
        self.assertTrue((data_bot.SUBMISSIONS / "c-lucky0000000.txt").exists())
        self.assertIn("Accepted without review", body)
        self.assertIn("- `lucky0000000` (1 mobs): NPC 3812, item 2675: 4 in 40 against 0.03% from everyone else; "
                      "the rate goes to 0.16%.", body)
        self.assertNotIn("Held back for review", body)

    def test_rates_that_would_move_the_community_rate_wait_for_review(self):
        # 30 in 40 would take the rate from 0.03% to 1.02%; the lucky one beside it still goes in.
        body = self.lucky_uploads(30, 4)
        self.assertFalse((data_bot.SUBMISSIONS / "c-lucky0000000.txt").exists())
        self.assertTrue((data_bot.SUBMISSIONS / "c-lucky0000001.txt").exists())
        self.assertIn("- `lucky0000000` (1 mobs): NPC 3812, item 2675: 75.0% over 40 attempts", body)
        self.assertLess(body.index("Accepted without review"), body.index("Held back for review"))
        import admin_stats   # the dashboard counts held uploads only, not the ones accepted without review
        pull = admin_stats.data_pull({"number": 1, "html_url": "", "body": body,
                                      "created_at": "2026-11-20T00:00:00Z", "updated_at": "2026-11-20T00:00:00Z"})
        self.assertEqual(pull["held"], 1)

    def big_upload(self, mobs, drops=30):
        # Everyone else: one 2675 in 3,000 Clattering Crawler kills. The upload: 40 Clattering Crawler kills with
        # that many 2675s, and mobs - 1 other mobs nobody else has recorded.
        (data_bot.SUBMISSIONS / "9-zzzzzzzzzzzz.txt").write_text(
            "GoldScout-export 2^zzzzzzzzzzzz^3\n3812^3000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^"
            "2675:1:1^\n", encoding="utf-8")
        lines = ["GoldScout-export 2^bigexport000^4",
                 "3812^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^2675:%d:%d^" % (drops, drops)]
        lines += ["%d^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^2674:3:3^" % (4000 + n)
                  for n in range(mobs - 1)]
        Path("uploads.json").write_text(json.dumps({"uploads": [
            {"install_id": "bigexport000", "seq": 4, "terms": "2026-11-07", "body": "\n".join(lines) + "\n"}]}),
            encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        return Path("pr_body.md").read_text(encoding="utf-8")

    def test_a_big_upload_goes_in_without_the_mob_that_stands_out(self):
        # 30 in 40 would move the rate too far to take in, but it's one mob of 20: the other 19 go in.
        body = self.big_upload(20)
        stored = submission.parse((data_bot.SUBMISSIONS / "c-bigexport000.txt").read_text(encoding="utf-8"))
        self.assertEqual(len(stored.mobs), 19)
        self.assertNotIn(3812, [mob.npc for mob in stored.mobs])
        self.assertIn("Accepted without the mobs whose rates differ sharply", body)
        self.assertIn("- `bigexport000` (19 mobs kept): left out NPC 3812. NPC 3812, item 2675: 30 in 40 against "
                      "0.0% from everyone else.", body)
        self.assertNotIn("Held back for review", body)
        self.assertNotIn("Accepted without review", body)
        import admin_stats
        pull = admin_stats.data_pull({"number": 1, "html_url": "", "body": body,
                                      "created_at": "2026-11-20T00:00:00Z", "updated_at": "2026-11-20T00:00:00Z"})
        self.assertEqual(pull["held"], 0)

    def test_a_small_upload_with_a_mob_that_stands_out_still_waits(self):
        body = self.big_upload(10)   # one mob of 10 is too big a share to leave out
        self.assertFalse((data_bot.SUBMISSIONS / "c-bigexport000.txt").exists())
        self.assertIn("Held back for review", body)
        with mock.patch.object(data_bot, "approved_installs", return_value={"bigexport000"}):
            self.big_upload(20)     # approved: everything goes in, the odd mob too
        stored = submission.parse((data_bot.SUBMISSIONS / "c-bigexport000.txt").read_text(encoding="utf-8"))
        self.assertEqual(len(stored.mobs), 20)

    def test_odd_rates_on_many_mobs_wait_for_review(self):
        result = submission.Result()
        result.mobs = [None] * 1000
        result.outliers = [submission.Outlier(npc, "i", 1, 30, 40, 1, 3000) for npc in (1, 2, 3, 4, 5, 5)]
        self.assertEqual(data_bot.mobs_to_leave_out(result), [1, 2, 3, 4, 5])   # two odd rates on one mob: one mob
        result.outliers.append(submission.Outlier(6, "pi", 1, 30, 40, 1, 3000))
        self.assertIsNone(data_bot.mobs_to_leave_out(result))                    # six mobs
        result.outliers, result.mobs = result.outliers[:1], [None] * 19
        self.assertIsNone(data_bot.mobs_to_leave_out(result))              # one of 19 is over 5%
        result.outliers = []
        self.assertIsNone(data_bot.mobs_to_leave_out(result))

    def test_drops_seen_twice_dont_count_toward_the_mob_limit(self):
        # Merges #774 and #805: 500- to 700-mob uploads waited over 6 or 7 mobs, each a rare item that came twice.
        def twice(npc):
            return submission.Outlier(npc, "i", 10233, 2, 46, 4, 2749)
        result = submission.Result()
        result.mobs = [None] * 559
        result.outliers = [twice(npc) for npc in range(1, 8)]
        self.assertEqual(data_bot.mobs_to_leave_out(result), list(range(1, 8)))       # all left out, none held
        # Five mobs flagged for more than that still fit; a sixth makes the upload wait, as before.
        result.outliers += [submission.Outlier(npc, "i", 274964, 34, 50, 500, 2857) for npc in range(11, 16)]
        self.assertEqual(len(data_bot.mobs_to_leave_out(result)), 12)
        result.outliers.append(submission.Outlier(16, "i", 274964, 34, 50, 500, 2857))
        self.assertIsNone(data_bot.mobs_to_leave_out(result))
        # Seen twice still counts toward the share: 7 of 100 mobs is more than 5%.
        result.outliers, result.mobs = [twice(npc) for npc in range(1, 8)], [None] * 100
        self.assertIsNone(data_bot.mobs_to_leave_out(result))
        # Three drops, or two where everyone else gets it more often, is more than a lucky double.
        self.assertFalse(data_bot.seen_twice(submission.Outlier(1, "i", 1, 3, 84, 1, 3428)))
        self.assertFalse(data_bot.seen_twice(submission.Outlier(1, "i", 1, 2, 90, 900, 3000)))
        self.assertTrue(data_bot.seen_twice(twice(1)))

    def test_a_big_upload_with_many_doubles_goes_in_without_them(self):
        # Everyone else: one 2675 in 3,000 kills of each of 7 mobs. The upload: 2 in 40 on each, and 193 more.
        (data_bot.SUBMISSIONS / "9-zzzzzzzzzzzz.txt").write_text(
            "GoldScout-export 2^zzzzzzzzzzzz^3\n" + "".join(
                "%d^3000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^2675:1:1^\n" % (3000 + n)
                for n in range(7)), encoding="utf-8")
        lines = ["GoldScout-export 2^bigexport000^4"]
        lines += ["%d^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^2675:2:2^" % (3000 + n) for n in range(7)]
        lines += ["%d^40^0^19^20^1440^0.1179^0.2989^40^Clattering Crawler^2674:3:3^" % (4000 + n)
                  for n in range(193)]
        Path("uploads.json").write_text(json.dumps({"uploads": [
            {"install_id": "bigexport000", "seq": 4, "terms": "2026-11-07", "body": "\n".join(lines) + "\n"}]}),
            encoding="utf-8")
        Path("pr_body.md").write_text("", encoding="utf-8")
        data_bot.collect_uploads("uploads.json")
        body = Path("pr_body.md").read_text(encoding="utf-8")
        stored = submission.parse((data_bot.SUBMISSIONS / "c-bigexport000.txt").read_text(encoding="utf-8"))
        self.assertEqual(len(stored.mobs), 193)
        self.assertIn("- `bigexport000` (193 mobs kept): left out NPC 3000, 3001, 3002, 3003, 3004, 3005, 3006.",
                      body)
        self.assertIn("not counting drops seen twice", body)
        self.assertNotIn("Held back for review", body)

    def test_many_small_differences_wait_for_review(self):
        result = submission.Result()
        result.outliers = [submission.Outlier(3812, "i", item, 2, 40, 0, 3000) for item in (1, 2, 3)]
        self.assertFalse(data_bot.small_differences(result))     # three odd rates: not one lucky streak
        result.outliers = result.outliers[:2]
        self.assertTrue(data_bot.small_differences(result))
        result.outliers = []
        self.assertFalse(data_bot.small_differences(result))

    def test_a_player_dropping_far_less_than_everyone_waits_for_review(self):
        # 0 in 93 against 40.7% in 86 would halve the rate.
        result = submission.Result()
        result.outliers = [submission.Outlier(2735, "i", 4626, 0, 93, 35, 86)]
        self.assertFalse(data_bot.small_differences(result))

    def test_an_install_on_the_held_list_always_waits(self):
        with mock.patch.object(data_bot, "held_installs", return_value={"abcdefghijkl"}):
            body = self.upload()
        self.assertFalse((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").exists())
        self.assertIn("on data/held-installs.txt", body)
        with mock.patch.object(data_bot, "held_installs", return_value={"abcdefghijkl"}), \
                mock.patch.object(data_bot, "approved_installs", return_value={"abcdefghijkl"}):
            self.upload()
        self.assertTrue((data_bot.SUBMISSIONS / "c-abcdefghijkl.txt").exists())   # approving still lets it in

    def test_upload_dates_are_recorded_once(self):
        dates = data_bot.SUBMISSIONS.parent / "install-dates.json"
        self.upload(created=1_800_000_000)
        self.assertEqual(json.loads(dates.read_text(encoding="utf-8")), {"abcdefghijkl": 1_800_000_000})
        self.upload(seq=6, created=1_900_000_000)
        self.upload(install="zzzzzzzzzzzz", created=1_800_000_500)
        self.assertEqual(json.loads(dates.read_text(encoding="utf-8")),
                         {"abcdefghijkl": 1_800_000_000, "zzzzzzzzzzzz": 1_800_000_500})

    def test_review_label_needs_approval(self):
        (data_bot.SUBMISSIONS / "999.txt").write_text(
            "GoldScout-export 2^abcdefghijkl^3\n3812^2000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^"
            "2674:20:20,3010:1200:1200^\n", encoding="utf-8")
        big = (CLATTERING.replace("3812^11^0", "3812^100^0").replace("^11^Clattering", "^100^Clattering")
               .replace("2674:4:4", "2674:90:90"))
        body = form_body("GoldScout-export 2^abcdefghijkl^3\n" + big)
        for labels, stored in ((["data-valid"], False), (["data-approved"], True)):
            with self.subTest(labels=labels):
                (data_bot.SUBMISSIONS / "3-abcdefghijkl.txt").unlink(missing_ok=True)
                issue = {"number": 8, "body": body, "labels": labels,
                         "user": {"id": 3, "login": "c", "type": "User"}}
                Path("issues.jsonl").write_text(json.dumps(issue), encoding="utf-8")
                data_bot.collect("issues.jsonl")
                self.assertEqual((data_bot.SUBMISSIONS / "3-abcdefghijkl.txt").exists(), stored)


class MergeTests(unittest.TestCase):
    def test_one_file_per_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "7-abcdefghijkl.txt").write_text(GOOD.replace("^3\n", "^9\n", 1), encoding="utf-8")
            (folder / "c-abcdefghijkl.txt").write_text(GOOD.replace("3010:7:7", "3010:6:6"), encoding="utf-8")
            (folder / "8-zzzzzzzzzzzz.txt").write_text(GOOD.replace("abcdefghijkl", "zzzzzzzzzzzz"), encoding="utf-8")
            loaded = {r.install_id: r for r in merge_data.load(folder)}
            self.assertEqual(sorted(loaded), ["abcdefghijkl", "zzzzzzzzzzzz"])
            # The companion upload wins over a higher-numbered issue submission.
            self.assertEqual(loaded["abcdefghijkl"].seq, 3)
            self.assertIn("3010:6:6", loaded["abcdefghijkl"].text())

    def test_new_installs_wait_to_add_mobs_nobody_else_has(self):
        now = 1_800_000_000
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "submissions"
            folder.mkdir()
            # An established player has only the Clattering Crawler; a day-old install has both crawlers.
            (folder / "8-zzzzzzzzzzzz.txt").write_text("GoldScout-export 2^zzzzzzzzzzzz^3\n" + CLATTERING + "\n",
                                                        encoding="utf-8")
            (folder / "c-abcdefghijkl.txt").write_text(GOOD, encoding="utf-8")
            (Path(tmp) / "install-dates.json").write_text(json.dumps({"abcdefghijkl": now - 86400}), encoding="utf-8")
            loaded = {r.install_id: r for r in merge_data.load(folder, now=now)}
            self.assertEqual([m.npc for m in loaded["abcdefghijkl"].mobs], [3812])   # 3814 waits
            self.assertEqual([m.npc for m in loaded["zzzzzzzzzzzz"].mobs], [3812])
            loaded = {r.install_id: r for r in merge_data.load(folder, now=now + 3 * 86400)}
            self.assertEqual(sorted(m.npc for m in loaded["abcdefghijkl"].mobs), [3812, 3814])   # three days on

    def test_installs_from_before_probation_started_are_established(self):
        # The first run that dated every install held back 196 mobs already shipped; those players weren't new.
        start = merge_data.PROBATION_FROM
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "submissions"
            folder.mkdir()
            (folder / "8-zzzzzzzzzzzz.txt").write_text("GoldScout-export 2^zzzzzzzzzzzz^3\n" + CLATTERING + "\n",
                                                        encoding="utf-8")
            (folder / "c-abcdefghijkl.txt").write_text(GOOD, encoding="utf-8")
            dates = Path(tmp) / "install-dates.json"
            dates.write_text(json.dumps({"abcdefghijkl": start - 3600}), encoding="utf-8")   # an hour before
            loaded = {r.install_id: r for r in merge_data.load(folder, now=start + 3600)}
            self.assertEqual(len(loaded["abcdefghijkl"].mobs), 2)
            dates.write_text(json.dumps({"abcdefghijkl": start + 60}), encoding="utf-8")       # just after
            loaded = {r.install_id: r for r in merge_data.load(folder, now=start + 3600)}
            self.assertEqual(len(loaded["abcdefghijkl"].mobs), 1)

    def test_installs_without_a_date_are_established(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "submissions"
            folder.mkdir()
            (folder / "c-abcdefghijkl.txt").write_text(GOOD, encoding="utf-8")
            self.assertEqual(len(merge_data.load(folder)[0].mobs), 2)
            (Path(tmp) / "install-dates.json").write_text("not json", encoding="utf-8")
            self.assertEqual(len(merge_data.load(folder)[0].mobs), 2)

    def test_one_player_is_capped(self):
        heavy = submission.parse(
            "GoldScout-export 2^abcdefghijkl^3\n3812^2000^0^19^20^1440^0.1179^0.2989^500^Clattering Crawler^3010:1200:1200^\n").mobs
        merged = merge_data.merge([heavy, submission.parse(GOOD).mobs], max_per_player=1000)
        self.assertEqual(merged[3812]["k"], 1011)
        self.assertEqual(merged[3812]["i"][3010][0], 600 + 7)

    def test_kill_times(self):
        # Version 7: @t^npcID^timed kills:seconds, checked against the mob's kills.
        mob = "3812^40^0^19^20^1440^0.5000^0.5000^40^Clattering Crawler^3010:7:7^"
        v7 = "GoldScout-export 7^abcdefghijkl^3\n%s\n" % mob
        good = submission.parse(v7 + "@t^3812^30:1500\n")
        self.assertEqual(good.errors, [])
        self.assertEqual((good.mobs[0].t, good.mobs[0].s), (30, 1500))
        self.assertIn("@t^3812^30:1500\n", good.text())                    # kept when stored
        self.assertEqual(submission.parse(good.text()).errors, [])
        for bad in ("@t^3812^41:1500",          # more timed kills than kills
                    "@t^3812^30:99999",         # longer than 6 minutes a kill
                    "@t^3812^0:0", "@t^3812^30", "@t^3812^x:5",
                    "@t^4000^5:300",            # a mob that isn't in the export
                    "@t^3812^30:1500\n@t^3812^30:1500"):
            self.assertTrue(submission.parse(v7 + bad + "\n").errors, bad)
        self.assertTrue(submission.parse(v7.replace("export 7^", "export 6^") + "@t^3812^30:1500\n").errors)
        # Merged across players under the per-player cap: the seconds shrink with the kills.
        other = submission.parse(v7.replace("abcdefghijkl", "zzzzzzzzzzzz").replace("^40^0^", "^3000^0^")
                                 + "@t^3812^2000:60000\n")
        none = submission.parse(v7.replace("abcdefghijkl", "yyyyyyyyyyyy"))
        merged = merge_data.merge([good.mobs, other.mobs, none.mobs], 1000)
        self.assertEqual((merged[3812]["t"], merged[3812]["tp"]), (30 + 1000, 2))
        self.assertAlmostEqual(merged[3812]["s"], 1500 + 30000)
        # The add-on's community data carries a pace only with enough timed kills from enough players.
        alone = merge_data.merge([good.mobs, none.mobs], 1000)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Data_Community.lua"
            lines = []
            for data in (merged, alone):
                merge_data.write_lua(data, 5, target, 2, {}, 1000)
                lines.append(next(l for l in target.read_text(encoding="utf-8").splitlines()
                                  if l.startswith("  [3812] =")))
        self.assertIn(", t = 1030, s = 31500, ", lines[0])
        self.assertNotIn(", t = ", lines[1])                           # one player's timing

    def test_hunting_time_kill_times(self):
        # Version 9 times the hunt between kills too: up to 20 minutes a kill (ten, scaled to your level), where
        # older versions stop at 6. Once version 9 alone has enough, a mob's pace comes from it.
        mob = "6560^60^0^60^61^1449^0.6300^0.4700^60^Stone Guardian^12809:26:26^"
        export = "GoldScout-export %d^%s^3\n" + mob + "\n@t^6560^%s\n"
        self.assertEqual(submission.parse(export % (9, "abcdefghijkl", "30:36000")).errors, [])
        self.assertTrue(submission.parse(export % (9, "abcdefghijkl", "30:36001")).errors)
        self.assertTrue(submission.parse(export % (8, "abcdefghijkl", "30:18000")).errors)
        old = [submission.parse(export % (8, install, "40:4800")) for install in ("aaaaaaaaaaaa", "bbbbbbbbbbbb")]
        new = [submission.parse(export % (9, install, "15:3600")) for install in ("cccccccccccc", "dddddddddddd")]
        self.assertTrue(all(r.ok for r in old + new))
        self.assertEqual([r.mobs[0].hunt for r in old + new], [False, False, True, True])
        merged = merge_data.merge([r.mobs for r in old + new], 1000)[6560]
        self.assertEqual((merged["t"], merged["s"], merged["tp"]), (30, 7200, 2))   # version 9 alone: 15 an hour
        self.assertNotIn("ht", merged)
        # One version 9 player isn't enough yet: everyone's times, old and new, until there are.
        merged = merge_data.merge([r.mobs for r in old + new[:1]], 1000)[6560]
        self.assertEqual((merged["t"], merged["s"], merged["tp"]), (95, 13200, 3))

    def test_dungeon_zones_without_a_position(self):
        # Inside a dungeon the game gives no position, only the zone: version 6 can say that, older versions can't.
        dungeon = "3812^40^0^19^20^291^0.0000^0.0000^0^Defias Miner^3010:7:7^"
        self.assertEqual(submission.parse("GoldScout-export 6^abcdefghijkl^3\n" + dungeon + "\n").errors, [])
        self.assertTrue(submission.parse("GoldScout-export 5^abcdefghijkl^3\n" + dungeon + "\n").errors)
        # A zone with a stray position count, or a position, still has to be whole.
        self.assertTrue(submission.parse("GoldScout-export 6^abcdefghijkl^3\n"
                                         + dungeon.replace("^0.0000^0.0000^0^", "^0.5000^0.5000^0^") + "\n").errors)
        # The merge keeps the zone players reported most, without a spot; a real position still wins.
        zoned = submission.parse("GoldScout-export 6^abcdefghijkl^3\n" + dungeon + "\n")
        other = submission.parse("GoldScout-export 6^zzzzzzzzzzzz^3\n" + dungeon.replace("^291^", "^292^")
                                 .replace("3812^40^", "3812^10^") + "\n")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Data_Community.lua"
            merge_data.write_lua(merge_data.merge([zoned.mobs, other.mobs], 1000), 5, target, 2,
                                 merge_data.sources_of([zoned, other]), 1000)
            line = next(l for l in target.read_text(encoding="utf-8").splitlines() if l.startswith("  [3812] ="))
        self.assertIn("m = 291", line)
        self.assertNotIn(", x = ", line)                               # no spot (not lmax)
        merged = merge_data.merge([zoned.mobs, submission.parse(GOOD).mobs], 1000)
        self.assertEqual(dict(merged[3812]["zones"]), {291: 40})
        self.assertIn(1440, merged[3812]["maps"])                      # the outdoor player's spot

    def test_generated_lua_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "Data_Community.lua"
            names = GOOD.replace("Spined Crawler", "Gath'Ilzogg")
            results = [submission.parse(names)]
            kept = merge_data.write_lua(merge_data.merge([r.mobs for r in results], 1000), 5, target, 1,
                                        merge_data.sources_of(results), 1000)
            self.assertEqual(kept, 2)
            text = target.read_text(encoding="utf-8")
            self.assertIn("GoldScout Data License", text)
            self.assertIn('["abcdefghijkl"] = 3', text)
            self.assertIn("ns.COMMUNITY_CAP = 1000", text)
            check = subprocess.run([sys.executable, str(ROOT / "tools" / "luacheck_lite.py"), str(target)],
                                   capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)


if __name__ == "__main__":
    unittest.main()
