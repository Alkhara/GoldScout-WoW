-- GoldScout hunt mode: a waypoint to the farm, icons over the mobs you're
-- after, and a live tracker of what the hunt is earning.
--
-- Staying within the rules: this is all information. It uses Blizzard's own map
-- waypoint, draws icons only you can see, and never moves, targets, attacks,
-- loots or sets raid markers for you. Values the game hides from addons are
-- skipped rather than worked around.
local _, ns = ...
local L = ns.L

local Hunt = {}
ns.Hunt = Hunt

local ARRIVE_YARDS = 80          -- close enough to call it "arrived"
local ARRIVE_MAP_PERCENT = 2.5   -- same, when only map coordinates are available
local HISTORY_LIMIT = 20

local session -- the hunt in progress, or nil

function Hunt:Active()
  return session
end

---------------------------------------------------------------------------
-- Positions and the waypoint
---------------------------------------------------------------------------

-- Your current zone map and position on it, in map percent.
local function PlayerPosition()
  if not C_Map or not C_Map.GetBestMapForUnit then
    return nil
  end
  local map = ns.Plain(C_Map.GetBestMapForUnit("player"))
  if type(map) ~= "number" then
    return nil
  end
  local position = C_Map.GetPlayerMapPosition and C_Map.GetPlayerMapPosition(map, "player")
  if not position then
    return map
  end
  local x, y = position:GetXY()
  x, y = ns.Plain(x), ns.Plain(y)
  if type(x) ~= "number" or type(y) ~= "number" then
    return map
  end
  return map, x * 100, y * 100
end

-- The hotspot nearest to you on your current map, otherwise the biggest one.
local function ChooseSpot(spots)
  if not spots or #spots == 0 then
    return nil
  end
  local map, x, y = PlayerPosition()
  local best, bestDistance
  if x then
    for _, spot in ipairs(spots) do
      if spot[1] == map then
        local distance = math.sqrt((spot[2] - x) ^ 2 + (spot[3] - y) ^ 2)
        if not bestDistance or distance < bestDistance then
          best, bestDistance = spot, distance
        end
      end
    end
  end
  return best or spots[1]
end

local function SetWaypoint(spot)
  if not spot or not (C_Map and C_Map.SetUserWaypoint and UiMapPoint and UiMapPoint.CreateFromCoordinates) then
    return false
  end
  local map, x, y = spot[1], spot[2] / 100, spot[3] / 100
  if C_Map.CanSetUserWaypointOnMap and not C_Map.CanSetUserWaypointOnMap(map) then
    return false
  end
  C_Map.SetUserWaypoint(UiMapPoint.CreateFromCoordinates(map, x, y))
  if C_SuperTrack and C_SuperTrack.SetSuperTrackedUserWaypoint then
    C_SuperTrack.SetSuperTrackedUserWaypoint(true)
  end
  session.waypoint = { map = map, x = x, y = y }
  session.arrived = false
  return true
end

-- Removes the waypoint, but only if it is still the one GoldScout placed.
local function ClearWaypoint()
  local ours = session and session.waypoint
  if not ours then
    return
  end
  session.waypoint = nil
  if not (C_Map and C_Map.HasUserWaypoint and C_Map.HasUserWaypoint()) then
    return
  end
  local point = C_Map.GetUserWaypoint()
  local position = point and point.position
  if position and point.uiMapID == ours.map
      and math.abs(position.x - ours.x) < 0.001 and math.abs(position.y - ours.y) < 0.001 then
    C_Map.ClearUserWaypoint()
  end
end

-- Distance to the waypoint: yards when the game reports it, else map percent.
local function DistanceToWaypoint()
  local waypoint = session and session.waypoint
  if not waypoint then
    return nil
  end
  if C_Navigation and C_Navigation.GetDistance and C_SuperTrack and C_SuperTrack.IsSuperTrackingUserWaypoint
      and C_SuperTrack.IsSuperTrackingUserWaypoint() then
    local yards = ns.Plain(C_Navigation.GetDistance())
    if type(yards) == "number" and yards > 0 then
      return yards, "yd"
    end
  end
  local map, x, y = PlayerPosition()
  if x and map == waypoint.map then
    return math.sqrt((waypoint.x * 100 - x) ^ 2 + (waypoint.y * 100 - y) ^ 2), "%"
  end
  return nil
end

---------------------------------------------------------------------------
-- Nameplate icons (only you see them; nothing is targeted or marked)
---------------------------------------------------------------------------
local markers, spareMarkers = {}, {}

local function GetMarker()
  local marker = table.remove(spareMarkers)
  if not marker then
    marker = CreateFrame("Frame", nil, UIParent)
    marker:SetSize(20, 20)
    marker.icon = marker:CreateTexture(nil, "ARTWORK")
    marker.icon:SetAllPoints()
    marker.glow = marker:CreateTexture(nil, "OVERLAY")
    marker.glow:SetPoint("CENTER")
    marker.glow:SetSize(36, 36)
    marker.glow:SetTexture("Interface\\Buttons\\UI-ActionButton-Border")
    marker.glow:SetBlendMode("ADD")
    marker.glow:SetVertexColor(0.3, 1, 0.3)
  end
  return marker
end

local function Unmark(unit)
  local marker = markers[unit]
  if marker then
    marker:Hide()
    marker:ClearAllPoints()
    markers[unit] = nil
    spareMarkers[#spareMarkers + 1] = marker
  end
end

local function IsHuntTarget(unit)
  if not session or not next(session.target.npcs) then
    return false
  end
  if not UnitExists(unit) or ns.Plain(UnitIsDead(unit)) ~= false then
    return false
  end
  local _, npcID = ns.ParseGUID(UnitGUID(unit))
  return npcID ~= nil and session.target.npcs[npcID] == true
end

local function Mark(unit)
  Unmark(unit)
  if not ns.db.settings.huntMarkers or not IsHuntTarget(unit) then
    return
  end
  local plate = C_NamePlate and C_NamePlate.GetNamePlateForUnit and C_NamePlate.GetNamePlateForUnit(unit)
  if not plate or (plate.IsForbidden and plate:IsForbidden()) then
    return
  end
  local marker = GetMarker()
  marker.icon:SetTexture(ns.ItemIcon(session.target.item))
  -- If the game won't let addons anchor to this nameplate, skip the icon.
  if not pcall(marker.SetPoint, marker, "BOTTOM", plate, "TOP", 0, 2) then
    spareMarkers[#spareMarkers + 1] = marker
    return
  end
  marker:Show()
  markers[unit] = marker
end

local function RefreshMarkers()
  for unit in pairs(markers) do
    Unmark(unit)
  end
  if not session then
    return
  end
  for i = 1, 40 do
    local unit = "nameplate" .. i
    if UnitExists(unit) then
      Mark(unit)
    end
  end
end

ns.On("NAME_PLATE_UNIT_ADDED", function(unit)
  if session then
    Mark(unit)
  end
end)
ns.On("NAME_PLATE_UNIT_REMOVED", Unmark)

---------------------------------------------------------------------------
-- The hunting area on the world map (only you see it)
---------------------------------------------------------------------------

-- While a hunt runs, the squares where its mobs are looted (Engine.HuntArea)
-- are shaded green on their zone's world map, stronger where players loot
-- more, with a bright outline around the area so it stands out on any map.
-- They're plain textures on the map: they take no clicks.
local AREA_GRID = 20   -- Learn.lua's grid
local AREA_ALPHA_MIN, AREA_ALPHA_RANGE = 0.25, 0.3
local AREA_FILL = { 0.2, 1, 0.2 }
local AREA_EDGE = { 0.4, 1, 0.4, 0.95 }
local AREA_EDGE_WIDTH = 1 / 350   -- of the map's width; about 2 pixels on a full-size map

local area          -- Engine.HuntArea of the hunt in progress
local areaFrame     -- on the world map's canvas, made the first time it's needed
local areaSquares, areaEdges = {}, {}

-- Where each square of an area goes, as fractions of the map, and which of
-- its sides are on the area's outline (no square of the area beyond them).
function Hunt.AreaSquares(cells)
  cells = cells or {}
  local squares = {}
  for cell, weight in pairs(cells) do
    local column, row = cell % AREA_GRID, math.floor(cell / AREA_GRID)
    squares[#squares + 1] = {
      left = column / AREA_GRID,
      top = row / AREA_GRID,
      size = 1 / AREA_GRID,
      alpha = AREA_ALPHA_MIN + AREA_ALPHA_RANGE * weight,
      edges = {
        top = row == 0 or not cells[cell - AREA_GRID],
        bottom = row == AREA_GRID - 1 or not cells[cell + AREA_GRID],
        left = column == 0 or not cells[cell - 1],
        right = column == AREA_GRID - 1 or not cells[cell + 1],
      },
    }
  end
  return squares
end

local function Texture(pool, i, layer, color)
  local texture = pool[i]
  if not texture then
    texture = areaFrame:CreateTexture(nil, layer)
    texture:SetColorTexture(color[1], color[2], color[3], color[4] or 1)
    pool[i] = texture
  end
  texture:ClearAllPoints()
  texture:Show()
  return texture
end

-- OpenMap (a popular map addon) can show one seamless map of every zone over
-- Blizzard's: its art then covers the canvas up to OpenMapAPI.ArtTopLevel(),
-- and the canvas's own map is just the one under the view, with its
-- neighbours drawn around it. So while it's stitched, the area goes above the
-- art (OpenMap lifts other addons' pins to +2 and up, so they stay over it)
-- and each zone's squares are placed through OpenMap's API, wherever that
-- zone sits on the canvas. Without OpenMap, or on Blizzard's map, nothing changes.
local function OpenMapStitched()
  local api = OpenMapAPI
  if type(api) ~= "table" or type(api.IsStitched) ~= "function" then
    return nil
  end
  local ok, stitched = pcall(api.IsStitched)
  return ok and stitched and api or nil
end

local baseLevel     -- the area's frame level on Blizzard's own map
local drawnMap      -- the canvas's map at the last draw (OpenMap's view can change it)

local function SetAreaLevel(openMap)
  local level = baseLevel
  if openMap and type(openMap.ArtTopLevel) == "function" then
    local ok, top = pcall(openMap.ArtTopLevel)
    if ok and type(top) == "number" then
      level = math.max(level, top + 1)
    end
  end
  if areaFrame:GetFrameLevel() ~= level then
    areaFrame:SetFrameLevel(level)
  end
end

-- Where a square of zone `zone` (fractions of that zone) sits on the canvas, whose map is `map`: left, top,
-- right, bottom as fractions of the canvas (past 0..1 for a zone beside it). nil if OpenMap can't place it.
function Hunt.PlaceSquare(openMap, zone, map, left, top, size)
  if zone == map then
    return left, top, left + size, top + size
  end
  if not openMap then
    return nil
  end
  local ok, u1, v1 = pcall(openMap.WorldFromMap, zone, left, top)
  local ok2, u2, v2 = pcall(openMap.WorldFromMap, zone, left + size, top + size)
  if not (ok and ok2 and u1 and u2) then
    return nil
  end
  local ok3, x1, y1 = pcall(openMap.MapFromWorld, map, u1, v1)
  local ok4, x2, y2 = pcall(openMap.MapFromWorld, map, u2, v2)
  if not (ok3 and ok4 and x1 and x2) then
    return nil
  end
  return x1, y1, x2, y2
end

local function DrawArea()
  if not areaFrame then
    return
  end
  for _, pool in ipairs({ areaSquares, areaEdges }) do
    for _, texture in ipairs(pool) do
      texture:Hide()
    end
  end
  local ok, map = pcall(WorldMapFrame.GetMapID, WorldMapFrame)
  map = ok and ns.Plain(map) or nil
  drawnMap = map
  local openMap = OpenMapStitched()
  SetAreaLevel(openMap)
  if not (area and map and ns.db and ns.db.settings.huntMap) then
    areaFrame:Hide()
    return
  end
  local width, height = areaFrame:GetWidth(), areaFrame:GetHeight()
  local line = math.max(1, width * AREA_EDGE_WIDTH)
  local squares, edges = 0, 0
  -- Blizzard's map shows one zone; OpenMap's, every zone of the area on its stitched world.
  local zones = openMap and area or { [map] = area[map] }
  for zone, cells in pairs(zones) do
    for _, spot in ipairs(Hunt.AreaSquares(cells)) do
      local left, top, right, bottom = Hunt.PlaceSquare(openMap, zone, map, spot.left, spot.top, spot.size)
      if left then
        local x, y = left * width, -top * height
        local w, h = (right - left) * width, (bottom - top) * height
        squares = squares + 1
        local square = Texture(areaSquares, squares, "ARTWORK", AREA_FILL)
        square:SetPoint("TOPLEFT", areaFrame, "TOPLEFT", x, y)
        square:SetSize(w, h)
        square:SetAlpha(spot.alpha)
        -- side = { x, y, width, height } of its outline piece
        local sides = {
          top = { x, y, w, line },
          bottom = { x, y - h + line, w, line },
          left = { x, y, line, h },
          right = { x + w - line, y, line, h },
        }
        for side, rect in pairs(sides) do
          if spot.edges[side] then
            edges = edges + 1
            local edge = Texture(areaEdges, edges, "OVERLAY", AREA_EDGE)
            edge:SetPoint("TOPLEFT", areaFrame, "TOPLEFT", rect[1], rect[2])
            edge:SetSize(rect[3], rect[4])
          end
        end
      end
    end
  end
  if squares > 0 then
    areaFrame:Show()
  else
    areaFrame:Hide()
  end
end

-- OpenMap tells other addons when its map comes or goes, and when its view moves (which can change the
-- canvas's map); only a new map needs a redraw.
local function WatchOpenMap()
  local api = OpenMapAPI
  if type(api) ~= "table" or type(api.RegisterCallback) ~= "function" then
    return
  end
  pcall(api.RegisterCallback, "GoldScoutHuntArea", "OpenMap_StitchedChanged", function()
    DrawArea()
  end)
  pcall(api.RegisterCallback, "GoldScoutHuntArea", "OpenMap_ViewChanged", function()
    local ok, map = pcall(WorldMapFrame.GetMapID, WorldMapFrame)
    if area and ok and ns.Plain(map) ~= drawnMap then
      DrawArea()
    end
  end)
end

local function MakeAreaFrame()
  local canvas = WorldMapFrame and WorldMapFrame.ScrollContainer and WorldMapFrame.ScrollContainer.Child
  if areaFrame or not canvas or not WorldMapFrame.GetMapID then
    return
  end
  areaFrame = CreateFrame("Frame", nil, canvas)
  areaFrame:SetAllPoints(canvas)
  -- Over the map and its explored areas, under its pins and labels.
  local level = canvas:GetFrameLevel() + 1
  local levels = WorldMapFrame.GetPinFrameLevelsManager and WorldMapFrame:GetPinFrameLevelsManager()
  if levels and levels.GetValidFrameLevel then
    local found, explored = pcall(levels.GetValidFrameLevel, levels, "PIN_FRAME_LEVEL_MAP_EXPLORATION")
    if found and type(explored) == "number" then
      level = math.max(level, explored)
    end
  end
  baseLevel = level
  areaFrame:SetFrameLevel(level)
  areaFrame:SetScript("OnSizeChanged", DrawArea)
  if WorldMapFrame.OnMapChanged then
    hooksecurefunc(WorldMapFrame, "OnMapChanged", DrawArea)
  end
  WorldMapFrame:HookScript("OnShow", DrawArea)
  WatchOpenMap()
end

-- Works out the area for the hunt in progress (none without one) and redraws it.
function Hunt:RefreshArea()
  area = session and ns.Engine.HuntArea(session.target) or nil
  if area then
    MakeAreaFrame()
  end
  DrawArea()
end

---------------------------------------------------------------------------
-- Session tracking
---------------------------------------------------------------------------

local ItemValue = ns.LootValue   -- Core.lua

local ACTION_FIELD = { kill = "kills", pick = "picks", node = "nodes", catch = "catches", skin = "skins" }

ns.Listen("LOOT_ACTION", function(role)
  local field = ACTION_FIELD[role]
  if session and field then
    session[field] = (session[field] or 0) + 1
    Hunt:UpdatePanel()
  end
end)

ns.Listen("LOOT_GAINED", function(itemID, quantity)
  if session then
    session.gained[itemID] = (session.gained[itemID] or 0) + quantity
    Hunt:UpdatePanel()
  end
end)

-- Counts how many of your kills (picks, or catches) dropped the item you're hunting.
ns.Listen("LOOT_DROP", function(role, npcID, itemID)
  if not session or itemID ~= session.target.item or role ~= session.target.per then
    return
  end
  local npcs = session.target.npcs
  if not next(npcs) or npcs[npcID] then
    session.hits = session.hits + 1
  end
end)

-- A hunt's takings, split so a player after one item sees what that item earned, apart from everything
-- else they looted (vendor trash, other drops) and coin: targetValue + otherValue = value (all loot);
-- value + coin = total. perHour is the total's rate, targetPerHour the hunted item's alone.
function Hunt.Summarize(s)
  local duration = math.max(1, time() - s.started)
  local value = 0
  for itemID, quantity in pairs(s.gained) do
    value = value + ItemValue(itemID) * quantity
  end
  local count = s.gained[s.target.item] or 0
  local targetValue = count > 0 and ItemValue(s.target.item) * count or 0
  local coin = math.max(0, GetMoney() - s.startMoney)
  return {
    item = s.target.item,
    label = s.target.label,
    zone = s.target.zone,
    started = s.started,
    duration = duration,
    kills = s.kills,
    picks = s.picks,
    nodes = s.nodes,
    catches = s.catches,
    hits = s.hits,
    count = count,
    value = value,
    targetValue = targetValue,
    otherValue = value - targetValue,
    coin = coin,
    total = value + coin,
    targetPerHour = targetValue * 3600 / duration,
    perHour = (value + coin) * 3600 / duration,
  }
end
local Summarize = Hunt.Summarize

local function Clock(seconds)
  seconds = math.floor(seconds)
  local hours = math.floor(seconds / 3600)
  local minutes = math.floor((seconds % 3600) / 60)
  if hours > 0 then
    return ("%d:%02d:%02d"):format(hours, minutes, seconds % 60)
  end
  return ("%d:%02d"):format(minutes, seconds % 60)
end

function Hunt:Start(target)
  if not target or not ns.db then
    return
  end
  if session then
    self:Stop(true)
  end
  session = {
    target = target,
    started = time(),
    startMoney = GetMoney(),
    kills = 0, picks = 0, nodes = 0, catches = 0, skins = 0, hits = 0,
    gained = {},
  }
  local placed = false
  if ns.db.settings.huntWaypoint then
    placed = SetWaypoint(ChooseSpot(target.spots))
  end
  session.ticker = C_Timer.NewTicker(1, function()
    Hunt:Tick()
  end)
  RefreshMarkers()
  self:RefreshArea()
  self:ShowPanel()

  local itemName = ns.ItemName(target.item)
  if placed then
    ns.Print((L["Hunting %s. Follow the waypoint arrow to %s."]):format(itemName, target.zone or L["the spot"]))
  elseif target.spots and ns.db.settings.huntWaypoint then
    ns.Print((L["Hunting %s. Couldn't place a waypoint on that map; head to %s."]):format(itemName, target.zone or L["the zone"]))
  else
    ns.Print((L["Hunting %s in %s. Tracking your loot; no waypoint for this one."]):format(itemName, target.zone or L["the area"]))
  end
  if next(target.npcs) and ns.db.settings.huntMarkers then
    ns.Print(L["Mobs you're hunting get an icon over their nameplate (turn on enemy nameplates with V)."])
  end
  if area and ns.db.settings.huntMap then
    ns.Print(L["Green squares on the world map show where players find it; the stronger the green, the more often."])
  end
  ns.Fire("HUNT_CHANGED")
end

function Hunt:Stop(silent)
  if not session then
    return
  end
  local finished = session
  if finished.ticker then
    finished.ticker:Cancel()
  end
  ClearWaypoint()
  session = nil
  RefreshMarkers()
  self:RefreshArea()
  self:HidePanel()

  local summary = Summarize(finished)
  if summary.duration >= 60 then
    local history = ns.db.hunts
    table.insert(history, 1, summary)
    while #history > HISTORY_LIMIT do
      table.remove(history)
    end
  end
  if not silent then
    ns.Print((L["Hunt over after %s: %d %s worth %s, %s in other loot and %s in coin; %s in all, about %s an hour."]):format(
      Clock(summary.duration), summary.count, ns.ItemName(summary.item), ns.Money(summary.targetValue),
      ns.Money(summary.otherValue), ns.Money(summary.coin), ns.Money(summary.total), ns.Money(summary.perHour)))
  end
  ns.Fire("HUNT_CHANGED")
end

-- Points the waypoint at the nearest hotspot again.
function Hunt:Retarget()
  if not session then
    return
  end
  if not session.target.spots then
    ns.Print(L["No spawn coordinates for this hunt yet."])
    return
  end
  ClearWaypoint()
  if SetWaypoint(ChooseSpot(session.target.spots)) then
    ns.Print(L["Waypoint set to the nearest spot."])
  else
    ns.Print(L["Couldn't place a waypoint on that map."])
  end
  self:UpdatePanel()
end

function Hunt:Tick()
  if not session then
    return
  end
  if session.waypoint and not session.arrived then
    local distance, unit = DistanceToWaypoint()
    session.distance, session.distanceUnit = distance, unit
    local close = distance and ((unit == "yd" and distance <= ARRIVE_YARDS) or (unit == "%" and distance <= ARRIVE_MAP_PERCENT))
    if close then
      session.arrived = true
      ClearWaypoint()
      ns.Print((L["You've reached the %s spot."]):format(ns.ItemName(session.target.item)))
      RefreshMarkers()
    end
  end
  self:UpdatePanel()
end

---------------------------------------------------------------------------
-- Hunt panel
---------------------------------------------------------------------------
local panel

local function CreatePanel()
  panel = CreateFrame("Frame", "GoldScoutHuntPanel", UIParent, "BackdropTemplate")
  panel:SetSize(270, 140)
  local saved = ns.db.settings.huntPanelPos
  if saved then
    panel:SetPoint(saved[1], UIParent, saved[2], saved[3], saved[4])
  else
    panel:SetPoint("TOP", UIParent, "TOP", 0, -150)
  end
  panel:SetClampedToScreen(true)
  panel:SetMovable(true)
  panel:EnableMouse(true)
  panel:RegisterForDrag("LeftButton")
  panel:SetScript("OnDragStart", panel.StartMoving)
  panel:SetScript("OnDragStop", function(self)
    self:StopMovingOrSizing()
    local point, _, relativePoint, x, y = self:GetPoint()
    ns.db.settings.huntPanelPos = { point, relativePoint, x, y }
  end)
  panel:SetBackdrop({
    bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
    edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border",
    tile = true,
    tileSize = 16,
    edgeSize = 16,
    insets = { left = 4, right = 4, top = 4, bottom = 4 },
  })
  panel:SetBackdropColor(0, 0, 0, 0.85)

  panel.icon = panel:CreateTexture(nil, "ARTWORK")
  panel.icon:SetSize(30, 30)
  panel.icon:SetPoint("TOPLEFT", 10, -10)

  panel.title = panel:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  panel.title:SetPoint("TOPLEFT", panel.icon, "TOPRIGHT", 7, -1)
  panel.title:SetPoint("RIGHT", panel, "RIGHT", -10, 0)
  panel.title:SetJustifyH("LEFT")
  panel.title:SetWordWrap(false)

  panel.subtitle = panel:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  panel.subtitle:SetPoint("TOPLEFT", panel.title, "BOTTOMLEFT", 0, -3)
  panel.subtitle:SetPoint("RIGHT", panel, "RIGHT", -10, 0)
  panel.subtitle:SetJustifyH("LEFT")
  panel.subtitle:SetWordWrap(false)

  panel.body = panel:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  panel.body:SetPoint("TOPLEFT", panel.icon, "BOTTOMLEFT", 0, -8)
  panel.body:SetPoint("RIGHT", panel, "RIGHT", -10, 0)
  panel.body:SetJustifyH("LEFT")
  panel.body:SetSpacing(3)

  panel.stop = CreateFrame("Button", nil, panel, "UIPanelButtonTemplate")
  panel.stop:SetSize(70, 20)
  panel.stop:SetPoint("BOTTOMRIGHT", -8, 8)
  panel.stop:SetText(L["Stop"])
  panel.stop:SetScript("OnClick", function()
    Hunt:Stop()
  end)

  panel.retarget = CreateFrame("Button", nil, panel, "UIPanelButtonTemplate")
  panel.retarget:SetSize(84, 20)
  panel.retarget:SetPoint("RIGHT", panel.stop, "LEFT", -4, 0)
  panel.retarget:SetText(L["Waypoint"])
  panel.retarget:SetScript("OnClick", function()
    Hunt:Retarget()
  end)

  panel:Hide()
end

local function TravelLine(s)
  if s.arrived then
    return L["|cff40ff40On site.|r"]
  end
  if s.waypoint then
    if s.distance and s.distanceUnit == "yd" then
      return (L["Travel: %d yards to go."]):format(math.floor(s.distance))
    end
    return L["Travel: follow the waypoint arrow."]
  end
  if not s.target.spots then
    return L["|cff9d9d9dNo spawn coordinates for this one.|r"]
  end
  return L["|cff9d9d9dWaypoint cleared.|r"]
end

function Hunt:UpdatePanel()
  if not panel or not session or not panel:IsShown() then
    return
  end
  local s, target = session, session.target
  local summary = Summarize(s)
  panel.icon:SetTexture(ns.ItemIcon(target.item))
  panel.title:SetText(L["Hunting %s"]:format(ns.ItemName(target.item)))
  panel.subtitle:SetText(((target.label and target.label ~= "") and (target.label .. ", ") or "") .. (target.zone or ""))

  local actions, noun = s.kills, L["Kills"]
  if target.per == "pick" then
    actions, noun = s.picks, L["Pickpockets"]
  elseif target.per == "node" then
    actions, noun = s.nodes, L["Nodes"]
  elseif target.per == "catch" then
    actions, noun = s.catches, L["Catches"]
  elseif target.per == "skin" then
    actions, noun = s.skins or 0, L["Skins"]
  end

  local lines = {
    TravelLine(s),
    (L["Time %s   ·   %s %d"]):format(Clock(summary.duration), noun, actions),
  }
  local targetLine = ("%s: %d"):format(ns.ItemName(target.item), summary.count)
  if target.chance and actions > 0
      and (target.per == "kill" or target.per == "pick" or target.per == "catch" or target.per == "skin") then
    targetLine = targetLine .. (L["   ·   %d%% per %s (expected %d%%)"]):format(
      math.floor(s.hits / actions * 100 + 0.5), target.per, math.floor(target.chance * 100 + 0.5))
  end
  lines[#lines + 1] = targetLine
  -- The hunted item on its own, then everything else, then the whole picture.
  lines[#lines + 1] = (L["%s worth %s   ·   about %s an hour"]):format(ns.ItemName(target.item),
    ns.Money(summary.targetValue), ns.Money(summary.targetPerHour))
  lines[#lines + 1] = (L["Other loot %s   ·   Coin %s"]):format(ns.Money(summary.otherValue), ns.Money(summary.coin))
  lines[#lines + 1] = (L["Total %s   ·   about %s an hour"]):format(ns.Money(summary.total), ns.Money(summary.perHour))
  panel.body:SetText(table.concat(lines, "\n"))
  panel:SetHeight(10 + 30 + 8 + panel.body:GetStringHeight() + 36)
end

function Hunt:ShowPanel()
  if not panel then
    CreatePanel()
  end
  panel:Show()
  self:UpdatePanel()
end

function Hunt:HidePanel()
  if panel then
    panel:Hide()
  end
end

function Hunt:History()
  return (ns.db and ns.db.hunts) or {}
end

---------------------------------------------------------------------------
-- Mob tooltips
---------------------------------------------------------------------------
local function Percent(value)
  return math.floor(value * 100 + 0.5) .. "%"
end

-- Lines GoldScout adds when you mouse over a mob.
function Hunt:UnitLines(npcID)
  local lines = {}
  if session and session.target.npcs[npcID] then
    lines[#lines + 1] = L["|cff40ff40You're hunting this mob.|r"]
  end
  if ns.Learn.IsRare(npcID) then
    lines[#lines + 1] = L["Rare or one-off mob: left out of the Farm tab"]
  end
  local _, class = UnitClass("player")
  for _, farm in ipairs(ns.FARMS_BY_NPC[npcID] or {}) do
    local entry = farm.entry
    if farm.kind == "Drop" then
      local price = ns.Prices:Get(entry.item)
      local text = (L["%s: %s per kill"]):format(ns.ItemName(entry.item), Percent(entry.chance))
      if price then
        text = text .. " (" .. ns.Money(price) .. " each)"
      end
      lines[#lines + 1] = text
    elseif farm.kind == "Pickpocket" and class == "ROGUE" then
      lines[#lines + 1] = (L["Pickpocket: junkbox on %s of picks"]):format(Percent(entry.chance))
    end
  end
  local learned = ns.Learn:Entry(npcID)
  if learned and (learned.k or 0) > 0 then
    local bestItem, bestValue, bestRate
    for itemID, stat in pairs(learned.i or {}) do
      local price = ns.Prices:Get(itemID)
      if price and not ns.IsPoorQuality(itemID) then
        local value = price * stat.q / learned.k
        if not bestValue or value > bestValue then
          bestItem, bestValue, bestRate = itemID, value, stat.d / learned.k
        end
      end
    end
    local text = (L["You've looted %d of these"]):format(learned.k)
    if bestItem then
      text = text .. (L["; best drop %s at %s"]):format(ns.ItemName(bestItem), Percent(bestRate))
    end
    lines[#lines + 1] = text .. "."
  end
  -- Shared data from other players (your own is already taken out of it),
  -- with what an average kill's loot is worth at your prices.
  local shared = ns.COMMUNITY[npcID]
  if shared and (shared.k or 0) > 0 then
    local text = (L["Other players have looted %d of these"]):format(shared.k)
    local value = ns.KillLootValue(nil, shared)
    if value > 0 then
      text = text .. (L["; loot averages %s per kill"]):format(ns.Money(value))
    end
    lines[#lines + 1] = text .. "."
  end
  return lines
end

if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum.TooltipDataType and Enum.TooltipDataType.Unit then
  TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Unit, function(tooltip, data)
    if tooltip ~= GameTooltip or (tooltip.IsForbidden and tooltip:IsForbidden()) then
      return
    end
    if not ns.db then
      return
    end
    local kind, npcID = ns.ParseGUID(data and data.guid)
    if not npcID then
      return
    end
    local _, unit = tooltip:GetUnit()
    unit = ns.Plain(unit)
    if kind == "Creature" and type(unit) == "string" then
      ns.Learn:NoteRank(npcID, unit)       -- even with GoldScout's tooltip lines off
    end
    if not ns.db.settings.unitTooltips then
      return
    end
    if type(unit) == "string" then
      ns.Learn:NoteUnit(npcID, UnitName(unit), UnitLevel(unit))
    end
    for _, line in ipairs(Hunt:UnitLines(npcID)) do
      tooltip:AddLine("GoldScout: " .. line, 1, 0.82, 0, true)
    end
  end)
end
