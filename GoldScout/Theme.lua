-- GoldScout's look: dark windows with thin gold borders, bronze buttons and
-- pill switches. Every GoldScout window is built from these pieces; the
-- settings page keeps the game's own look, since it sits in the game's window.
local _, ns = ...

local Theme = {}
ns.Theme = Theme

local TEXTURES = "Interface\\AddOns\\GoldScout\\Textures\\"   -- drawn by tools/make_textures.py
local FLAT = "Interface\\Buttons\\WHITE8X8"

Theme.WINDOW = { 0.067, 0.059, 0.047 }
Theme.LIST = { 0.043, 0.043, 0.055 }
Theme.STRIPE = { 0.094, 0.094, 0.102 }
Theme.HOVER = { 1, 0.78, 0.3, 0.12 }
Theme.SELECTED = { 0.85, 0.6, 0.2, 0.3 }
-- Text.
Theme.TEXT = { 0.93, 0.9, 0.83 }
Theme.MUTED = { 0.72, 0.69, 0.63 }
Theme.HEADING = { 0.87, 0.69, 0.36 }

local WINDOW_EDGE = { 0.72, 0.54, 0.27 }
local LIST_EDGE = { 0.46, 0.4, 0.3 }
local BUTTON_EDGE, BUTTON_EDGE_OFF = { 0.93, 0.74, 0.33 }, { 0.5, 0.4, 0.2 }
local FILL, FILL_CHOSEN, FILL_OFF = { 0.35, 0.247, 0.086 }, { 0.66, 0.47, 0.17 }, { 0.24, 0.18, 0.08 }
local ICON, ICON_OFF, ICON_FILL = { 1, 0.72, 0.25 }, { 0.42, 0.38, 0.3 }, { 0.1, 0.105, 0.125 }

local function Backdrop(frame, fill, edge, alpha, background)
  frame:SetBackdrop({
    bgFile = background or FLAT,
    edgeFile = TEXTURES .. "Border",
    edgeSize = 8,
    insets = { left = 1, right = 1, top = 1, bottom = 1 },
  })
  frame:SetBackdropColor(fill[1], fill[2], fill[3], alpha or 1)
  frame:SetBackdropBorderColor(edge[1], edge[2], edge[3], 1)
end

-- Gives a BackdropTemplate frame the window look.
function Theme.Window(frame, alpha)
  Backdrop(frame, Theme.WINDOW, WINDOW_EDGE, alpha or 0.97)
end

-- The dark, bordered box behind a list; the list keeps its own place and size, one level above the box.
-- Call it before giving the list its rows. room is the space between the two (1 for just the border).
function Theme.ListBox(list, room)
  local box = CreateFrame("Frame", nil, list:GetParent(), "BackdropTemplate")
  room = room or 1
  box:SetPoint("TOPLEFT", list, "TOPLEFT", -room, room)
  box:SetPoint("BOTTOMRIGHT", list, "BOTTOMRIGHT", room, -room)
  list:SetFrameLevel(box:GetFrameLevel() + 1)
  Backdrop(box, Theme.LIST, LIST_EDGE)
  return box
end

-- The button fonts, made when first needed so they start from the fonts the player's game uses by then.
local fonts
local function Fonts()
  if not fonts then
    local function Font(name, color)
      local font = CreateFont(name)
      font:CopyFontObject(GameFontNormal)
      font:SetTextColor(color[1], color[2], color[3])
      return font
    end
    fonts = {
      normal = Font("GoldScoutButtonFont", { 0.95, 0.8, 0.47 }),
      bright = Font("GoldScoutButtonFontBright", { 1, 0.96, 0.82 }),
      off = Font("GoldScoutButtonFontOff", { 0.55, 0.51, 0.43 }),
    }
  end
  return fonts
end

local function Tint(texture, color)
  texture:SetVertexColor(color[1], color[2], color[3])
end

local function PaintButton(button)
  local on = button:IsEnabled()
  local fill = (not on and FILL_OFF) or (button.chosen and FILL_CHOSEN) or FILL
  local edge = on and BUTTON_EDGE or BUTTON_EDGE_OFF
  button:SetBackdropColor(fill[1], fill[2], fill[3], 1)
  button:SetBackdropBorderColor(edge[1], edge[2], edge[3], 1)
  button:SetNormalFontObject(button.chosen and Fonts().bright or Fonts().normal)
end

-- The hover glow is a texture the game shows by itself, so callers can set
-- their own OnEnter and OnLeave scripts.
local function AddHover(button)
  local glow = button:CreateTexture(nil, "HIGHLIGHT")
  glow:SetPoint("TOPLEFT", 1, -1)
  glow:SetPoint("BOTTOMRIGHT", -1, 1)
  glow:SetColorTexture(unpack(Theme.HOVER))
end

-- A bronze button; use it like one made from UIPanelButtonTemplate.
function Theme.Button(parent)
  local button = CreateFrame("Button", nil, parent, "BackdropTemplate")
  Backdrop(button, FILL, BUTTON_EDGE, 1, TEXTURES .. "Button")
  button:SetNormalFontObject(Fonts().normal)
  button:SetHighlightFontObject(Fonts().bright)
  button:SetDisabledFontObject(Fonts().off)
  button:SetPushedTextOffset(1, -1)
  AddHover(button)
  button:SetScript("OnEnable", PaintButton)
  button:SetScript("OnDisable", PaintButton)
  return button
end

-- Lights up the chosen one of a group of buttons.
function Theme.Choose(button, chosen)
  button.chosen = chosen and true or false
  PaintButton(button)
end

local function PaintIcon(button)
  local on = button:IsEnabled()
  local edge = on and WINDOW_EDGE or LIST_EDGE
  button:SetBackdropBorderColor(edge[1], edge[2], edge[3], 1)
  Tint(button.icon, on and ICON or ICON_OFF)
end

local function IconButton(parent, file)
  local button = CreateFrame("Button", nil, parent, "BackdropTemplate")
  Backdrop(button, ICON_FILL, WINDOW_EDGE)
  button.icon = button:CreateTexture(nil, "ARTWORK")
  button.icon:SetTexture(TEXTURES .. file)
  button.icon:SetSize(16, 16)
  button.icon:SetPoint("CENTER")
  Tint(button.icon, ICON)
  AddHover(button)
  button:SetScript("OnEnable", PaintIcon)
  button:SetScript("OnDisable", PaintIcon)
  return button
end

-- The X in a window's top-right corner. It hides the window directly: the
-- game's own close button goes through Blizzard's panel manager, which is
-- blocked for addons in combat ("Interface action failed").
function Theme.CloseButton(window)
  local button = IconButton(window, "Close")
  button:SetSize(22, 20)
  button:SetPoint("TOPRIGHT", -9, -9)
  button:SetScript("OnClick", function()
    window:Hide()
  end)
  return button
end

-- A page button: direction is "Up" or "Down".
function Theme.ArrowButton(parent, direction)
  local button = IconButton(parent, "Arrow")
  button:SetSize(24, 22)
  if direction == "Down" then
    button.icon:SetTexCoord(0, 1, 1, 0)
  end
  return button
end

-- A pill switch. It's a CheckButton, so GetChecked, SetChecked and OnClick
-- work as usual, and the game shows the "on" picture over the "off" one.
function Theme.Switch(parent)
  local check = CreateFrame("CheckButton", nil, parent)
  check:SetSize(22, 24)
  check:SetNormalTexture(TEXTURES .. "SwitchOff")
  check:SetCheckedTexture(TEXTURES .. "SwitchOn")
  for _, texture in ipairs({ check:GetNormalTexture(), check:GetCheckedTexture() }) do
    texture:ClearAllPoints()
    texture:SetPoint("CENTER")
    texture:SetSize(22, 11)
  end
  check:GetCheckedTexture():SetDrawLayer("OVERLAY")
  return check
end

-- A one-line text box.
function Theme.EditBox(parent)
  local box = CreateFrame("EditBox", nil, parent, "BackdropTemplate")
  Backdrop(box, Theme.LIST, LIST_EDGE)
  box:SetTextInsets(6, 6, 0, 0)
  return box
end

-- One list row's background: every other row a shade lighter, and a glow under the mouse.
function Theme.Row(row, index)
  if index % 2 == 0 then
    local stripe = row:CreateTexture(nil, "BACKGROUND")
    stripe:SetAllPoints()
    stripe:SetColorTexture(unpack(Theme.STRIPE))
  end
  local glow = row:CreateTexture(nil, "HIGHLIGHT")
  glow:SetAllPoints()
  glow:SetColorTexture(unpack(Theme.HOVER))
end
