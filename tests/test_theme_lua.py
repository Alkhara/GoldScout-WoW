"""The gold theme (GoldScout/Theme.lua): opens GoldScout's window against a stand-in client whose widgets know
only real widget methods, and checks the textures the theme names are there and in a form the game can load.

Skipped when lupa isn't installed:  pip install lupa
"""
import re
import struct
import unittest

import test_engine_lua as engine

ADDON = engine.ROOT / "GoldScout"

WIDGETS = r"""
local known = {}
for name in ([[RegisterEvent UnregisterEvent RegisterForDrag RegisterForClicks SetFrameStrata SetClampedToScreen
SetMovable EnableMouse EnableMouseWheel StartMoving StopMovingOrSizing SetAutoFocus SetNumeric SetMaxLetters
SetMultiLine SetCursorPosition HighlightText SetFocus ClearFocus SetScrollChild SetSpacing SetPushedTextOffset
SetTextInsets SetHighlightTexture SetHighlightFontObject SetDisabledFontObject SetBackdropBorderColor SetSize SetWidth SetHeight SetPoint
ClearAllPoints SetAllPoints SetTexture SetColorTexture SetVertexColor SetTexCoord SetDrawLayer SetTextColor
SetWordWrap SetJustifyH SetFontObject CopyFontObject SetPushedTexture SetBackdrop]]):gmatch("%S+") do
  known[name] = function() end
end
local function Widget(kind, parent)
  return setmetatable({ kind = kind, parent = parent, scripts = {}, level = parent and parent.level + 1 or 0, shown = true },
    { __index = function(_, key)
      if known[key] then return known[key] end
      if type(key) == "string" and key:match("^[SG]et%u") then error("no such widget method: " .. key, 2) end
    end })
end
function known:SetScript(name, fn) self.scripts[name] = fn end
function known:GetParent() return self.parent end
function known:SetFrameLevel(level) self.level = level end
function known:GetFrameLevel() return self.level end
function known:GetWidth() return 0 end
function known:Show() self.shown = true end
function known:Hide() self.shown = false end
function known:SetShown(shown) self.shown = shown and true or false end
function known:IsShown() return self.shown end
function known:IsEnabled() return not self.off end
function known:Enable() if self.off then self.off = nil; self.scripts.OnEnable(self) end end
function known:Disable() if not self.off then self.off = true; self.scripts.OnDisable(self) end end
function known:SetBackdropColor(red) self.fill = red end
function known:CreateTexture() return Widget("Texture", self) end
function known:CreateFontString() return Widget("FontString", self) end
function known:SetNormalFontObject(font) self.font = font end
function known:SetNormalTexture(file) self.normal = self.normal or Widget("Texture", self); self.normal.file = file end
function known:GetNormalTexture() return self.normal end
function known:SetCheckedTexture(file) self.on = self.on or Widget("Texture", self); self.on.file = file end
function known:GetCheckedTexture() return self.on end
function known:SetChecked(checked) self.checked = checked end
function known:GetChecked() return self.checked end
function known:SetText(text) self.text = text end
function known:GetText() return self.text end
function known:GetStringWidth() return 6 * #(self.text or "") end
known.GetUnboundedStringWidth = known.GetStringWidth
function known:GetStringHeight() return 12 end
UIParent = Widget("Frame")
CreateFrame = function(kind, _, parent) return Widget(kind, parent) end
CreateFont = function() return Widget("Font") end
GameFontNormal, ChatFontNormal, UISpecialFrames, SlashCmdList = Widget("Font"), Widget("Font"), {}, {}
"""


@unittest.skipIf(engine.lua51 is None, "lupa is not installed")
class ThemeTests(engine.FarmRulesTests):
    def setUp(self):
        super().setUp()
        self.run_lua(WIDGETS)
        for name in ("Theme.lua", "Hunt.lua", "UI.lua"):
            self.run_file(name)
        self.ui = self.ns.UI
        self.settings.farmView = "item"
        self.window = self.ui.Create(self.ui)

    def test_the_tab_and_view_shown_are_lit(self):
        tabs = {"farm": self.window.farmTab, "craft": self.window.craftTab, "flip": self.window.flipTab}
        self.window.Hide(self.window)      # choosing a tab then doesn't rebuild its list
        for chosen in tabs:
            self.ui.SetTab(self.ui, chosen)
            self.assertEqual({name for name, button in tabs.items() if button.chosen}, {chosen})
            others = {button.fill for name, button in tabs.items() if name != chosen}
            self.assertEqual(len(others), 1)
            self.assertGreater(tabs[chosen].fill, max(others))
        self.assertTrue(self.window.itemView.chosen)
        self.assertFalse(self.window.mobView.chosen)

    def test_a_button_that_does_nothing_is_dimmed(self):
        button = self.ns.Theme.Button(self.window)
        lit = button.fill if button.fill else 0
        button.Disable(button)
        self.assertLess(button.fill, lit)
        button.Enable(button)
        self.assertEqual(button.fill, lit)

    def test_a_switch_changes_its_setting(self):
        self.window.Hide(self.window)
        self.ui.SetTab(self.ui, "farm")
        switch = self.window.checks[1]
        self.assertEqual(switch.setting, "showAllLevels")
        self.assertNotEqual(switch.normal.file, switch.on.file)
        for on in (True, False):
            switch.SetChecked(switch, on)
            switch.scripts.OnClick(switch)
            self.assertEqual(self.settings.showAllLevels, on)

    def test_the_close_button_hides_the_window(self):
        parent = self.lua.eval("CreateFrame('Frame', nil, UIParent)")
        close = self.ns.Theme.CloseButton(parent)
        close.scripts.OnClick(close)
        self.assertFalse(parent.IsShown(parent))

    def test_a_list_sits_above_its_box(self):
        parent = self.lua.eval("CreateFrame('Frame', nil, UIParent)")
        child = self.lua.globals().CreateFrame("Frame", None, parent)
        box = self.ns.Theme.ListBox(child)
        self.assertGreater(box.level, parent.level)
        self.assertGreater(child.level, box.level)


# Only the tests above, not the farm rules' again.
for name in dir(engine.FarmRulesTests):
    if name.startswith("test_"):
        setattr(ThemeTests, name, None)


class TextureTests(unittest.TestCase):
    def test_every_texture_is_there_and_loadable(self):
        source = (ADDON / "Theme.lua").read_text(encoding="utf-8")
        named = set(re.findall(r'TEXTURES \.\. "(\w+)"', source)) | set(re.findall(r'IconButton\(\w+, "(\w+)"\)', source))
        files = {path.stem: path.read_bytes() for path in (ADDON / "Textures").iterdir()}
        self.assertEqual(named, set(files))
        for name, data in files.items():
            width, height, depth = struct.unpack_from("<HHB", data, 12)
            self.assertEqual((data[2], depth), (2, 32), name + ": must be an uncompressed 32-bit TGA")
            self.assertEqual([side & (side - 1) for side in (width, height)], [0, 0], name + ": sides must be powers of two")
            self.assertGreaterEqual(len(data), 18 + width * height * 4, name)

    def test_the_theme_loads_before_the_windows_that_use_it(self):
        toc = (ADDON / "GoldScout.toc").read_text(encoding="utf-8").split()
        for path in ADDON.glob("*.lua"):
            if path.name != "Theme.lua" and re.search(r"ns\.Theme\b", path.read_text(encoding="utf-8")):
                self.assertLess(toc.index("Theme.lua"), toc.index(path.name), path.name)


if __name__ == "__main__":
    unittest.main()
