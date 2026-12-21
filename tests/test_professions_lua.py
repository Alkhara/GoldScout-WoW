"""GoldScout/Professions.lua: the Craft tab lists only the recipes of professions you still have."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_engine_lua as engine  # noqa: E402  (importing its class by name would run its tests here too)

BLACKSMITHING, COOKING, POISONS, DEFENSE = 164, 185, 40, 95


@unittest.skipIf(engine.lua51 is None, "lupa is not installed")
class UnlearnedProfessionTests(unittest.TestCase):
    run_lua, run_file, item = (
        engine.FarmRulesTests.run_lua, engine.FarmRulesTests.run_file, engine.FarmRulesTests.item)

    def setUp(self):
        engine.FarmRulesTests.setUp(self)
        self.lua.execute("""SKILLS = {}
            C_SkillInfo = { GetSkillLineInfoByID = function(id)
              return SKILLS[id] and { rank = SKILLS[id], maxRank = 300 }
            end }""")
        self.run_file("Professions.lua")
        for number, profession in enumerate((BLACKSMITHING, COOKING, POISONS)):
            self.item(100 + number)
            self.ns.cdb.recipes[profession] = self.lua.eval(
                "{ name = 'P', list = { [%d] = { name = 'R', out = %d, reagents = {} } } }" % (number, 100 + number))

    def skills(self, **ranks):
        self.lua.globals().SKILLS = self.lua.table_from({int(k[1:]): v for k, v in ranks.items()})
        self.ns.Professions.ReadSkills(self.ns.Professions)

    def listed(self):
        return sorted(self.ns.Professions.Recipes(self.ns.Professions).keys())

    def crafted(self):
        return sorted(row.item for row in self.ns.Engine.Crafts(self.ns.Engine).values())

    def test_an_unlearned_professions_recipes_go(self):
        self.skills(_164=150, _185=80, _95=100)
        self.assertEqual(self.crafted(), [100, 101, 102])
        self.skills(_185=80, _95=100)
        self.assertEqual(self.listed(), [POISONS, COOKING])       # Poisons isn't a skill GoldScout reads
        self.assertEqual(self.crafted(), [101, 102])
        self.assertIsNotNone(self.ns.cdb.recipes[BLACKSMITHING])  # kept, in case the skills were read wrong
        self.skills(_164=1, _185=80, _95=100)
        self.assertEqual(self.listed(), [POISONS, BLACKSMITHING, COOKING])

    def test_a_skill_at_rank_zero_is_unlearned(self):
        self.skills(_164=0, _185=80)
        self.assertEqual(self.listed(), [POISONS, COOKING])

    def test_unlearning_your_last_profession(self):
        self.skills(_164=150, _95=100)
        self.skills(_95=100)
        self.assertEqual(list(self.ns.cdb.skills.keys()), [])
        self.assertEqual(self.listed(), [POISONS])
        self.ns.cdb.recipes[POISONS] = None
        self.assertFalse(self.ns.Engine.HasRecipes(self.ns.Engine))

    def test_skills_not_loaded_yet_hide_nothing(self):
        self.assertEqual(self.listed(), [POISONS, BLACKSMITHING, COOKING])   # before the first read
        self.skills()
        self.assertEqual(self.listed(), [POISONS, BLACKSMITHING, COOKING])
        self.skills(_164=150, _185=80)
        self.skills()                                                        # a later empty read
        self.assertEqual(sorted(self.ns.cdb.skills.keys()), [BLACKSMITHING, COOKING])
        self.assertEqual(self.listed(), [POISONS, BLACKSMITHING, COOKING])


if __name__ == "__main__":
    unittest.main()
