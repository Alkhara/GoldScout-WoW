-- GoldScout core: namespace, saved variables, event wiring and shared helpers.
local ADDON_NAME, ns = ...
local L = ns.L

ns.ADDON_NAME = ADDON_NAME
ns.AH_CUT = 0.95 -- you keep 95% of a sale after the auction house cut

-- Forever runs on the modern client, where item lookups live in C_Item.
local RawGetItemInfo = (C_Item and C_Item.GetItemInfo) or GetItemInfo

-- What the game said about each item, kept for the session. The client's own item cache is small and drops
-- items again while GoldScout looks at thousands (the Farm list does), so names flickered back to "Item 1234"
-- and, once an item's few re-requests (ns.RequestItem) were spent, stayed that way. An item's name,
-- quality, vendor price and so on don't change during a session.
local itemInfo = {}

local function Pack(...)
  return { n = select("#", ...), ... }
end

function ns.GetItemInfo(item)
  local known = itemInfo[item]
  if known then
    return unpack(known, 1, known.n)
  end
  local info = Pack(RawGetItemInfo(item))
  if info[1] ~= nil then
    itemInfo[item] = info
  end
  return unpack(info, 1, info.n)
end
ns.GetItemInfoInstant = (C_Item and C_Item.GetItemInfoInstant) or GetItemInfoInstant

local DEFAULT_SETTINGS
-- The settings' defaults; the Farm tab uses players' measured kill pace only while yours is the default.
function ns.DefaultSetting(key)
  return DEFAULT_SETTINGS[key]
end
DEFAULT_SETTINGS = {
  autoScan = false,       -- scan automatically when the auction house opens (off: press Scan AH)
  autoScanMinutes = 10,   -- minimum minutes between automatic scans
  openWithAH = true,      -- show the GoldScout window next to the auction house
  tooltip = true,         -- add GoldScout prices to item tooltips
  blackwaterTooltip = true, -- add the Blackwater (goblin) auction house price as a second tooltip line
  killsPerHour = 70,      -- kills per hour on mobs of your own level
  nodesPerHour = 25,      -- herb or ore nodes per hour
  picksPerHour = 110,     -- pickpockets per hour
  catchesPerHour = 200,   -- fishing catches per hour in open water (pools count half)
  showTrivial = false,    -- include gray recipes that no longer give skill-ups
  showBound = false,      -- include recipes whose product can't be sold
  showAllLevels = false,  -- ignore your level when listing farms
  showOtherProfs = false, -- include gathering professions you don't have
  xpOnly = false,         -- hide farms whose mobs give you no experience
  knownRatesOnly = false, -- hide AH items that have no drop rate yet
  showRareDrops = false,  -- show BoE gear, recipes and gems (rare world drops)
  showCloth = false,      -- show rough per-kill cloth rows for humanoids
  allLoot = true,         -- By mob: add a mob's other loot (vendor trash too) to its gold per hour
  farmView = "item",      -- Farm tab: "item" (one row per item), "mob" (one row per mob) or "wanted" (mobs that need kills)
  huntWaypoint = true,    -- hunts place Blizzard's map waypoint at the farm
  huntMarkers = true,     -- hunts put an icon over matching mobs' nameplates
  huntMap = true,         -- hunts shade where players loot them on the world map
  learnDrops = true,      -- learn drop rates from what you loot
  unitTooltips = true,    -- add farm info to mob tooltips
  minimap = true,         -- show the minimap button
  showDungeons = false,   -- Farm list: include mobs inside dungeons and raids (Engine.InDungeon)
  showRareSpawns = false, -- Farm list: include rare spawns (Learn.IsRare)
  flipLongShots = false,  -- Flip tab: also list flips priced far above the item's regional estimate
  bagCoins = true,        -- a coin on bag items worth listing on the auction house (Bags.lua)
  minimapAngle = 200,     -- where the minimap button sits around the minimap, in degrees
  companionHint = true,   -- Farm tab companion tip: true until shared, "always", or false once hidden
}

-- securecallfunction reports an error without stopping the other handlers.
local SafeCall = securecallfunction or function(fn, ...) return fn(...) end

---------------------------------------------------------------------------
-- Game events
---------------------------------------------------------------------------
local eventFrame = CreateFrame("Frame")
local eventHandlers = {}

-- Registers a handler for a game event. Returns false if this client does
-- not have the event, so optional events never break loading.
function ns.On(event, handler)
  local list = eventHandlers[event]
  if not list then
    if not pcall(eventFrame.RegisterEvent, eventFrame, event) then
      return false
    end
    list = {}
    eventHandlers[event] = list
  end
  list[#list + 1] = handler
  return true
end

eventFrame:SetScript("OnEvent", function(_, event, ...)
  local list = eventHandlers[event]
  if list then
    for i = 1, #list do
      SafeCall(list[i], ...)
    end
  end
end)

---------------------------------------------------------------------------
-- Internal messages between modules
---------------------------------------------------------------------------
local listeners = {}

function ns.Listen(message, handler)
  local list = listeners[message]
  if not list then
    list = {}
    listeners[message] = list
  end
  list[#list + 1] = handler
end

function ns.Fire(message, ...)
  local list = listeners[message]
  if list then
    for i = 1, #list do
      SafeCall(list[i], ...)
    end
  end
end

-- Runs fn once after `delay` seconds, however many times it is requested.
local pendingTimers = {}
function ns.Debounce(key, delay, fn)
  if pendingTimers[key] then
    return
  end
  pendingTimers[key] = true
  C_Timer.After(delay, function()
    pendingTimers[key] = nil
    fn()
  end)
end

-- fn, except that a call made while it is already running returns at once. For hooks that change what they
-- hook: another addon redrawing a tooltip from inside GoldScout's lines would otherwise call GoldScout again,
-- and so on until the game's stack ran out ("C stack overflow"). An error in fn goes to the error handler
-- as usual and doesn't leave fn stuck as running. Whatever fn returns is dropped.
function ns.NotReentrant(fn)
  local running = false
  return function(...)
    if running then
      return
    end
    running = true
    local args, count = { ... }, select("#", ...)
    xpcall(function()
      fn(unpack(args, 1, count))
    end, geterrorhandler and geterrorhandler() or print)
    running = false
  end
end

---------------------------------------------------------------------------
-- Formatting
---------------------------------------------------------------------------
function ns.Print(...)
  print("|cffffd200GoldScout|r:", ...)
end

---------------------------------------------------------------------------
-- Updates that add a file
---------------------------------------------------------------------------
-- What each code file after this one leaves on ns. The game reads the add-on's file list only when it starts, so
-- updating with the game open and typing /reload runs the new code without any file the update added. When
-- Theme.lua was new, that left half a window that failed on every refresh. A new file adds its table here
-- (tests/test_theme_lua.py checks).
ns.PARTS = { "Theme", "Community", "Prices", "Scanner", "Professions", "Learn", "Engine", "Hunt", "UI", "MobDrops",
  "Bags", "Options" }

-- Whether a file didn't load, saying so in chat. Everything that opens a window asks first.
function ns.NeedsRestart()
  for _, part in ipairs(ns.PARTS) do
    if ns[part] == nil then
      ns.Print(L["GoldScout was updated with new files, and the game only loads those when it starts. "
        .. "Close the game completely and open it again: /reload isn't enough."])
      return true
    end
  end
  return false
end

local GOLD = "|cffffd700g|r"
local SILVER = "|cffc7c7cfs|r"
local COPPER = "|cffeda55fc|r"

-- Formats copper as "12g 34s", "5s 20c" or "80c". Negative values get a red minus.
function ns.Money(copper)
  if copper == nil then
    return "|cff7f7f7f-|r"
  end
  local negative = copper < 0
  copper = math.floor(math.abs(copper) + 0.5)
  local gold = math.floor(copper / 10000)
  local silver = math.floor((copper % 10000) / 100)
  local rest = copper % 100
  local text
  if gold > 0 then
    text = gold .. GOLD
    if silver > 0 then
      text = text .. " " .. silver .. SILVER
    end
  elseif silver > 0 then
    text = silver .. SILVER
    if rest > 0 then
      text = text .. " " .. rest .. COPPER
    end
  else
    text = rest .. COPPER
  end
  if negative then
    text = "|cffff4040-|r" .. text
  end
  return text
end

-- A fraction as a whole percent: 0.384 is "38%", or "+38%" and "-12%" when signed. Shown up to 9999%: past that
-- (a Blackwater listing at thousands of gold against a few copper here) it's ">9999%", since the game's "%d"
-- can't format a number over about 2.1 billion ("integer overflow attempting to store 10000000000").
ns.PERCENT_SHOWN_MAX = 9999
function ns.Percent(fraction, signed)
  local whole = math.floor(fraction * 100 + 0.5)
  local sign = (signed and whole >= 0) and "+" or ""
  if whole > ns.PERCENT_SHOWN_MAX then
    return (">%s%d%%"):format(sign, ns.PERCENT_SHOWN_MAX)
  elseif whole < -ns.PERCENT_SHOWN_MAX then
    return ("<-%d%%"):format(ns.PERCENT_SHOWN_MAX)
  end
  return ("%s%d%%"):format(sign, whole)
end

function ns.Age(seconds)
  if not seconds then
    return L["never"]
  end
  if seconds < 90 then
    return L["just now"]
  end
  if seconds < 3600 then
    return L["%dm ago"]:format(math.floor(seconds / 60))
  end
  if seconds < 172800 then
    return L["%dh ago"]:format(math.floor(seconds / 3600))
  end
  return L["%dd ago"]:format(math.floor(seconds / 86400))
end

-- Midnight-era clients can hand addons "secret" values; treat them as unknown.
function ns.Plain(value)
  if issecretvalue and issecretvalue(value) then
    return nil
  end
  return value
end

---------------------------------------------------------------------------
-- Item helpers
---------------------------------------------------------------------------
local requestedItems = {}
local missingItems = {} -- IDs the server says don't exist; never ask again
-- Times each item has been requested this session. The client can drop items
-- from its cache again, and re-asking forever would refresh the UI in a loop.
local requestCounts = {}
local MAX_REQUESTS = 3

local function OnItemLoaded(itemID, success)
  if not itemID or not requestedItems[itemID] then
    return
  end
  requestedItems[itemID] = nil
  if success == false then
    missingItems[itemID] = true
    return
  end
  ns.Debounce("itemsLoaded", 0.5, function()
    ns.Fire("ITEMS_LOADED")
  end)
end
ns.On("ITEM_DATA_LOAD_RESULT", OnItemLoaded)
ns.On("GET_ITEM_INFO_RECEIVED", OnItemLoaded)

-- Asks the server for item data we have not seen yet.
function ns.RequestItem(itemID)
  if requestedItems[itemID] or missingItems[itemID] then
    return
  end
  local count = (requestCounts[itemID] or 0) + 1
  if count > MAX_REQUESTS then
    return
  end
  requestCounts[itemID] = count
  requestedItems[itemID] = true
  if C_Item and C_Item.RequestLoadItemDataByID then
    C_Item.RequestLoadItemDataByID(itemID)
  end
end

-- A mob's name in the game's current language: the game's own name for that
-- creature ID (the same lookup a creature link's tooltip uses), else the name
-- the player recorded (in whatever language their game was then), else the
-- name other players shared, which is English and so only shown on English
-- clients; else "Mob #id". The game may need a moment to load a creature it
-- hasn't seen: GoldScout then asks again shortly after (MOB_NAMES_LOADED).
local mobNames = {}
local ENGLISH_CLIENT = (ns.LOCALE or "enUS"):sub(1, 2) == "en"
local asked = {}   -- lookups tried, so a creature the game never names isn't asked forever

function ns.MobName(npcID, recorded, shared)
  if npcID and mobNames[npcID] == nil and (asked[npcID] or 0) < 3 and C_TooltipInfo and C_TooltipInfo.GetHyperlink then
    asked[npcID] = (asked[npcID] or 0) + 1
    local ok, data = pcall(C_TooltipInfo.GetHyperlink, ("unit:Creature-0-0-0-0-%d-0000000000"):format(npcID))
    local line = ok and type(data) == "table" and data.lines and data.lines[1]
    local name = line and ns.Plain(line.leftText)
    if type(name) == "string" and name ~= "" then
      mobNames[npcID] = name
    elseif ns.Debounce and ns.Fire then
      ns.Debounce("mobnames", 2, function()
        ns.Fire("MOB_NAMES_LOADED")
      end)
    end
  end
  if npcID and mobNames[npcID] then
    return mobNames[npcID]
  end
  if type(recorded) == "string" and recorded ~= "" then
    return recorded
  end
  if ENGLISH_CLIENT and type(shared) == "string" and shared ~= "" then
    return shared
  end
  return L["Mob #%d"]:format(npcID or 0)
end

function ns.ItemName(itemID)
  local name = ns.GetItemInfo(itemID)
  if name then
    return name
  end
  ns.RequestItem(itemID)
  local quickName = C_Item and C_Item.GetItemNameByID and C_Item.GetItemNameByID(itemID)
  return quickName or ("Item " .. itemID)
end

function ns.ItemIcon(itemID)
  local _, _, _, _, icon = ns.GetItemInfoInstant(itemID)
  return icon or 134400 -- question mark
end

function ns.ItemLink(itemID)
  local _, link = ns.GetItemInfo(itemID)
  return link
end

function ns.ItemColor(itemID)
  local quality = select(3, ns.GetItemInfo(itemID))
  local color = quality and ITEM_QUALITY_COLORS and ITEM_QUALITY_COLORS[quality]
  return (color and color.hex) or "|cffffffff"
end

-- Item quality (0 = poor/gray, 1 = common/white, ...), or nil until the item
-- has loaded.
ns.QUALITY_POOR = (Enum and Enum.ItemQuality and Enum.ItemQuality.Poor) or 0

function ns.ItemQuality(itemID)
  local quality = select(3, ns.GetItemInfo(itemID))
  if quality == nil and C_Item and C_Item.GetItemQualityByID then
    quality = C_Item.GetItemQualityByID(itemID)
  end
  if quality == nil then
    ns.RequestItem(itemID)
  end
  return quality
end

-- Gray items are vendor trash: nothing uses them, so an auction house price
-- for one says nothing about its value.
function ns.IsPoorQuality(itemID)
  return ns.ItemQuality(itemID) == ns.QUALITY_POOR
end

-- This WoW account's place on the contributor leaderboard, which GoldScout
-- Companion writes into GoldScout_Prices: { rank, of, kills }, or nil.
function ns.ContributorRank()
  local data = GoldScoutPricesData
  local id = ns.db and ns.db.installID
  local ranks = type(data) == "table" and type(data.contributors) == "table" and data.contributors
  local entry = ranks and id and ranks[id]
  if type(entry) == "table" and tonumber(entry.rank) then
    return entry
  end
end

function ns.ItemSellPrice(itemID)
  local sellPrice = select(11, ns.GetItemInfo(itemID))
  return sellPrice
end

-- What a looted item is worth to you: its auction price after the cut, or its
-- vendor price when that's more. Gray items are worth their vendor price,
-- whatever someone lists them for. Junkboxes count as zero because their
-- contents are counted when you open them. With `capped`, an auction price
-- over OTHER_LOOT_PRICE_CAP times the regional estimate counts as that much
-- (second return true): estimates of a mob's other loot use it, so an item
-- nobody buys but someone lists high on your auction house can't carry them.
ns.OTHER_LOOT_PRICE_CAP = 3

local function LootValueNow(itemID, capped)
  if ns.JUNKBOXES and ns.JUNKBOXES[itemID] then
    return 0
  end
  local sell = ns.ItemSellPrice(itemID) or 0
  local price = ns.Prices and ns.Prices:Get(itemID)
  if price and not ns.IsPoorQuality(itemID) then
    local wasCapped = false
    local regional = capped and ns.Prices.Bundled and ns.Prices:Bundled()
    local estimate = regional and regional.price[itemID]
    if estimate and price > estimate * ns.OTHER_LOOT_PRICE_CAP then
      price, wasCapped = estimate * ns.OTHER_LOOT_PRICE_CAP, true
    end
    local value = math.max(price * ns.AH_CUT, sell)
    return value, wasCapped and value > sell
  end
  return sell
end

-- Building the Farm list values the same items thousands of times (every mob's other loot), so while it runs
-- each item is valued once: ns.CacheLootValues(true) before, (false) after. The cache also ends with the
-- frame it started in, so an error mid-build can't leave stale values behind.
local lootValues, lootValuesTime, marketKey

-- across: the build runs over several frames (Engine:FarmsInSteps), so the cache lasts until it's turned off.
function ns.CacheLootValues(on, across)
  lootValues, lootValuesTime, marketKey = on and {} or nil, on and (across and true or GetTime()) or nil, nil
end

local function CacheCurrent()
  return lootValues ~= nil and (lootValuesTime == true or lootValuesTime == GetTime())
end

-- While a Farm list build runs: a table other modules can keep answers in for the rest of the build (string
-- keys; item values use the number keys). nil otherwise.
function ns.BuildCache()
  if CacheCurrent() then
    return lootValues
  end
end

function ns.LootValue(itemID, capped)
  if CacheCurrent() then
    local key = capped and -itemID or itemID
    local hit = lootValues[key]
    if not hit then
      hit = { LootValueNow(itemID, capped) }
      lootValues[key] = hit
    end
    return hit[1], hit[2]
  end
  return LootValueNow(itemID, capped)
end

-- Times an item must have dropped from a mob (yours plus the community's)
-- before it counts toward that mob's loot value. A single lucky drop of a
-- recipe or green over a few dozen kills would otherwise carry the average.
ns.OTHER_LOOT_MIN_DROPS = 3

-- What a kill's loot is worth on average, from one or more drop records for
-- the same mob (your own, the community's; either may be nil), leaving out
-- skipItem (an item ID, or a set of them) and items seen fewer than
-- OTHER_LOOT_MIN_DROPS times, with prices capped (ns.LootValue). Coin isn't
-- recorded, so it isn't included. Returns value per kill, the kills behind
-- it, and what makes it up: { { item, value (per kill), drops, capped } },
-- most valuable first.
function ns.KillLootValue(skipItem, ...)
  local skip = type(skipItem) == "table" and skipItem or { [skipItem or false] = true }
  local kills, drops, quantity = 0, {}, {}
  for i = 1, select("#", ...) do
    local entry = select(i, ...)
    if entry and (entry.k or 0) > 0 then
      kills = kills + entry.k
      for itemID, stat in pairs(entry.i or {}) do
        if not skip[itemID] then
          drops[itemID] = (drops[itemID] or 0) + (stat.d or 0)
          quantity[itemID] = (quantity[itemID] or 0) + (stat.q or 0)
        end
      end
    end
  end
  local total, parts = 0, {}
  for itemID, count in pairs(quantity) do
    if drops[itemID] >= ns.OTHER_LOOT_MIN_DROPS and kills > 0 then
      local value, capped = ns.LootValue(itemID, true)
      if value > 0 then
        total = total + value * count
        parts[#parts + 1] = { item = itemID, value = value * count / kills, drops = drops[itemID], capped = capped }
      end
    end
  end
  table.sort(parts, function(a, b)
    if a.value ~= b.value then
      return a.value > b.value
    end
    return a.item < b.item
  end)
  return (kills > 0) and total / kills or 0, kills, parts
end

-- 1 = binds when picked up, 4 = quest item. Both can't go on the auction house.
function ns.ItemBindType(itemID)
  local bindType = select(14, ns.GetItemInfo(itemID))
  return bindType
end

-- Each realm and faction has its own auction house, so prices are stored per market.
function ns.MarketKey()
  if marketKey and CacheCurrent() then
    return marketKey   -- every price lookup asks; during a Farm list build it can't change
  end
  local realm = (GetNormalizedRealmName and GetNormalizedRealmName()) or GetRealmName() or "Unknown"
  local faction = UnitFactionGroup("player") or "Neutral"
  local key = realm .. "-" .. faction
  if lootValues then
    marketKey = key
  end
  return key
end

-- WoW Forever realm names say their ruleset at the end ("CAMWOWUS2Realm2PvP"),
-- and every realm with the same ruleset shares one auction house per faction.
-- Longest suffix first: "RPPvP" also ends in "PvP".
local RULESET_SUFFIXES = {
  { "RPPvP", "Roleplay PvP" },
  { "PvP", "PvP" },
  { "PvE", "Normal" },
  { "RP", "Roleplay" },
}

-- A market as players would say it: "PvP Horde", "Normal Alliance",
-- "PvP Blackwater". Other realm names are shown as the game shows them.
function ns.MarketLabel(key)
  key = key or ns.MarketKey()
  local realm, faction = key:match("^(.*)%-([^-]*)$")
  if not realm then
    return key
  end
  -- Shown to players, so translated (ns.L may be missing when tests load this alone).
  local T = ns.L or {}
  local side = faction == "Neutral" and "Blackwater" or faction
  side = T[side] or side
  for _, suffix in ipairs(RULESET_SUFFIXES) do
    if #realm > #suffix[1] and realm:sub(-#suffix[1]) == suffix[1] then
      return (T["%s %s"] or "%s %s"):format(T[suffix[2]] or suffix[2], side)
    end
  end
  if GetNormalizedRealmName and realm == GetNormalizedRealmName() and GetRealmName then
    realm = GetRealmName() or realm
  end
  return realm .. " " .. side
end

-- Fits a row of labelled controls into `room` pixels. `widths` are the
-- labels' natural widths and `fixed` the rest of each control (the box).
-- Gaps shrink from `gap` down to `minGap` first; if that's still too wide,
-- the longest labels are cut to a common cap (nil when nothing is cut).
function ns.FitRow(widths, fixed, room, gap, minGap)
  local count, total = #widths, 0
  for _, width in ipairs(widths) do
    total = total + width
  end
  if count < 2 then
    gap = 0
  else
    local spare = room - count * fixed - total
    gap = math.max(minGap, math.min(gap, math.floor(spare / (count - 1))))
  end
  local labelRoom = room - count * fixed - gap * math.max(0, count - 1)
  if total <= labelRoom then
    return gap, nil
  end
  -- Lower the cap one label at a time, longest first, until the rest fit.
  local sorted = {}
  for i, width in ipairs(widths) do
    sorted[i] = width
  end
  table.sort(sorted)
  local below = 0
  for i, width in ipairs(sorted) do
    local cap = math.floor((labelRoom - below) / (count - i + 1))
    if cap <= width then
      return gap, math.max(0, cap)
    end
    below = below + width
  end
  return gap, nil
end

---------------------------------------------------------------------------
-- Error log: GoldScout's own Lua errors and blocked actions are kept in its
-- saved data (newest 25, repeats counted) so they can be read after the fact
-- with /gscout errors or tools/errors.py, instead of needing a screenshot.
---------------------------------------------------------------------------
local MAX_ERRORS = 25

function ns.RecordError(message, stack)
  message = tostring(message or "?"):sub(1, 400)
  stack = tostring(stack or ""):sub(1, 1500)
  local db = ns.db
  if not db or not db.errors then
    ns.pendingErrors = ns.pendingErrors or {}
    if #ns.pendingErrors < MAX_ERRORS then
      ns.pendingErrors[#ns.pendingErrors + 1] = { message, stack }
    end
    return
  end
  local now = time and time() or 0
  for _, entry in ipairs(db.errors) do
    if entry.m == message then
      entry.n = (entry.n or 1) + 1
      entry.t = now
      return
    end
  end
  local version = C_AddOns and C_AddOns.GetAddOnMetadata and C_AddOns.GetAddOnMetadata(ADDON_NAME, "Version")
  table.insert(db.errors, { m = message, s = stack, n = 1, t = now, v = version })
  while #db.errors > MAX_ERRORS do
    table.remove(db.errors, 1)
  end
end

local function MentionsGoldScout(text)
  return type(text) == "string" and text:find("AddOns[/\\]" .. ADDON_NAME .. "[/\\]") ~= nil
end

-- A stack overflow whose only GoldScout frame is the event dispatcher (the
-- OnEvent function above, called by the game): another addon's or the game's
-- own handlers kept firing events inside each other until the C stack ran out,
-- and the event that tipped it over was one GoldScout listens to. None of
-- GoldScout's code was running; a loop through a GoldScout handler would put
-- that handler on the stack too.
local function OnlyDispatching(message, stack)
  if not tostring(message):find("stack overflow", 1, true) then
    return false
  end
  local frames = 0
  for line in stack:gmatch("[^\n]+") do
    if MentionsGoldScout(line) then
      frames = frames + 1
      -- "Core.lua:95: in function <Core.lua:91>", or with each path as [string "@...Core.lua"]
      if frames > 1 or not line:find('Core%.lua["%]]*:%d+:?%s*in function <[^>]*Core%.lua["%]]*:%d+>') then
        return false
      end
    end
  end
  return frames == 1
end

-- An error in another addon's file with the game's own code ([C]) between it
-- and GoldScout: GoldScout called a game function (GameTooltip:Show()) and
-- another addon's hook on it failed (Auctioneer's LibExtraTip, seen in a
-- player's report). A GoldScout call straight into another addon's code has no
-- [C] frame in between and is still recorded. Errors in Blizzard's own files
-- are still recorded too.
local function InAnotherAddOnsHook(message, stack)
  local file = tostring(message):match("^(.-%.lua)[\"%]]*:%d+:")
  if not file or file:find("GoldScout", 1, true)
      or file:find("Blizzard_", 1, true) or file:find("FrameXML", 1, true) or file:find("SharedXML", 1, true) then
    return false
  end
  for line in stack:gmatch("[^\n]+") do
    if MentionsGoldScout(line) then
      return false
    end
    if line:find("^%[C%]") then
      return true
    end
  end
  return false
end

-- Pass every error on to whatever handler was there (the default popup,
-- BugSack...), but keep a copy of the ones that come from GoldScout.
if geterrorhandler and seterrorhandler then
  local previous = geterrorhandler()
  seterrorhandler(function(message, ...)
    pcall(function()
      -- Level 4 is the code that failed: 1 is this function, 2 pcall, 3 this
      -- handler. Starting any higher puts the handler itself in every stack,
      -- so every addon's errors looked like GoldScout's.
      local stack = debugstack and debugstack(4, 12, 0) or ""
      if MentionsGoldScout(tostring(message))
          or (MentionsGoldScout(stack) and not OnlyDispatching(message, stack)
            and not InAnotherAddOnsHook(message, stack)) then
        ns.RecordError(message, stack)
      end
    end)
    if previous then
      return previous(message, ...)
    end
  end)
end

-- The protected or restricted functions GoldScout calls itself. The game
-- reports a blocked call against the add-on whose taint it finds in the path,
-- often not the one that caused it (Blizzard's own guild window:
-- IsUserOAuthed(), GetGuildLinkStatus()), and the event comes after the fact,
-- so its stack is only our event dispatcher. Only blocks of these are ours to fix.
local OWN_ACTIONS = { "SendBrowseQuery", "RequestMoreBrowseResults", "ReplicateItems", "SetUserWaypoint",
  "ClearUserWaypoint", "SetSuperTrackedUserWaypoint", "OpenToCategory" }

local function IsOwnAction(action)
  action = tostring(action or "")
  for _, name in ipairs(OWN_ACTIONS) do
    if action:find(name, 1, true) then
      return true
    end
  end
  return false
end

-- The game refused something GoldScout tried (for example a protected call
-- in combat): that's not a Lua error, so it has to be caught separately.
local function OnBlocked(addon, action)
  if addon == ADDON_NAME and IsOwnAction(action) then
    ns.RecordError("Blocked action: " .. tostring(action), debugstack and debugstack(3, 12, 0) or "")
  end
end

---------------------------------------------------------------------------
-- Saved variables
---------------------------------------------------------------------------
ns.On("ADDON_ACTION_BLOCKED", OnBlocked)
ns.On("ADDON_ACTION_FORBIDDEN", OnBlocked)

-- Saved data versions. GoldScoutDB.schema (and each character's
-- GoldScoutCharDB.schema) says which shape the saved data is in. At login,
-- each step below upgrades it by one version, in order, once. Rules:
--   * add a step, never edit or remove an old one;
--   * a step must be safe to run twice (a step that errors stops the upgrade,
--     the error is logged, and the same step runs again at the next login);
--   * new saved data starts at the current version and runs no steps;
--   * data from a newer GoldScout (the addon was downgraded) is left alone.
-- Tests: tests/test_engine_lua.py SavedDataTests.
ns.SCHEMA = 4
ns.UPGRADES = {
  [2] = function(db)
    db.settings = db.settings or {}
    db.settings.autoScan = false -- scans became manual: opening the AH to buy something shouldn't start one
  end,
  [3] = function(db)
    db.seenIntro = true -- the first-run welcome is for new players, not everyone updating
  end,
  [4] = function(db)
    -- Count all loot now only changes the By mob view (an item row counts only its item), so it's on for
    -- everyone: off was the old default, saved for every player whether they chose it or not.
    db.settings = db.settings or {}
    db.settings.allLoot = true
  end,
}
ns.CHAR_SCHEMA = 1
ns.CHAR_UPGRADES = {}

-- Brings one saved table up to `current` with `upgrades`. Returns "fresh",
-- "current", "upgraded", "newer" (left alone) or "failed" (stopped at a step).
function ns.UpgradeSavedData(store, current, upgrades, fresh)
  -- Before schema existed, GoldScoutDB.settingsVersion played its part (1 or 2).
  local version = store.schema or store.settingsVersion or 1
  store.settingsVersion = nil
  if fresh then
    store.schema = current
    return "fresh"
  end
  if version > current then
    store.schema = version
    return "newer"
  end
  local result = version == current and "current" or "upgraded"
  for step = version + 1, current do
    local ok, problem = pcall(upgrades[step] or function() end, store)
    if not ok then
      store.schema = step - 1
      ns.RecordError(("Saved data upgrade to version %d failed: %s"):format(step, tostring(problem)), "")
      return "failed"
    end
    store.schema = step
  end
  store.schema = current
  return result
end

ns.On("ADDON_LOADED", function(name)
  if name ~= ADDON_NAME then
    return
  end
  local freshDB, freshCharDB = GoldScoutDB == nil, GoldScoutCharDB == nil
  GoldScoutDB = GoldScoutDB or {}
  GoldScoutCharDB = GoldScoutCharDB or {}
  local db, cdb = GoldScoutDB, GoldScoutCharDB

  db.markets = db.markets or {}
  db.vendor = db.vendor or {}
  db.drops = db.drops or {} -- loot you've seen, per creature ID (all characters)
  db.hunts = db.hunts or {} -- recent hunt summaries
  db.crafted = db.crafted or {} -- every recipe output seen in a profession window (all characters)
  db.names = db.names or {} -- item and zone names seen, for shared exports
  db.names.items = db.names.items or {}
  db.names.maps = db.names.maps or {}
  db.names.meta = db.names.meta or {}
  db.errors = db.errors or {} -- GoldScout's own errors and blocked actions, for /gscout errors
  db.settings = db.settings or {}
  for key, value in pairs(DEFAULT_SETTINGS) do
    if db.settings[key] == nil then
      db.settings[key] = value
    end
  end
  ns.savedData = ns.UpgradeSavedData(db, ns.SCHEMA, ns.UPGRADES, freshDB)

  cdb.recipes = cdb.recipes or {}
  cdb.skills = cdb.skills or {}
  local charResult = ns.UpgradeSavedData(cdb, ns.CHAR_SCHEMA, ns.CHAR_UPGRADES, freshCharDB)
  if charResult == "newer" or charResult == "failed" then
    ns.savedData = charResult
  end

  ns.db, ns.cdb = db, cdb
  -- Errors from before the saved data was ready (loading, an upgrade step).
  local pending = ns.pendingErrors or {}
  ns.pendingErrors = nil
  for _, entry in ipairs(pending) do
    ns.RecordError(entry[1], entry[2])
  end
  ns.Fire("DB_READY")
end)

ns.On("PLAYER_LOGIN", function()
  if ns.savedData == "newer" then
    ns.Print(L["Your saved GoldScout data is from a newer version of GoldScout. Update GoldScout so nothing is lost."])
  elseif ns.savedData == "failed" then
    ns.Print(L["Couldn't finish updating your saved GoldScout data; it will try again next login. /gscout errors shows why."])
  end
  ns.NeedsRestart()
  ns.Fire("LOGIN")
end)
