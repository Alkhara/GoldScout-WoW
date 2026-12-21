-- GoldScout community data helpers. These are plain functions with no game
-- API calls, so the tests can run them outside the game.
--
-- Each export starts with "GoldScout-export 2^<install ID>^<snapshot>". The
-- install ID is random and identifies one WoW account's GoldScout data, not a
-- person. Data_Community.lua lists which snapshot of each install it includes
-- (ns.COMMUNITY_SOURCES), so your own client can take your shared loot back
-- out of the community numbers instead of counting it twice.
local _, ns = ...

local Community = {}
ns.Community = Community

-- Versions 2 and later; ParseExport turns down version 1, which had no install ID.
Community.HEADER_PATTERN = "^GoldScout%-export (%d+)%^(%w+)%^(%d+)$"
Community.DEFAULT_CAP = 1000

local function Round(value)
  return math.floor(value + 0.5)
end

local function Split(line)
  local fields, start = {}, 1
  while true do
    local found = line:find("^", start, true)
    if not found then
      fields[#fields + 1] = line:sub(start)
      return fields
    end
    fields[#fields + 1] = line:sub(start, found - 1)
    start = found + 1
  end
end

local function Items(text)
  local items = {}
  for itemID, drops, quantity in (text or ""):gmatch("(%d+):(%d+):(%d+)") do
    items[tonumber(itemID)] = { d = tonumber(drops), q = tonumber(quantity) }
  end
  return items
end

local function Cells(text)
  local cells = {}
  for cell, count in (text or ""):gmatch("(%d+):(%d+)") do
    cells[tonumber(cell)] = tonumber(count)
  end
  return cells
end

-- Export text -> install ID, snapshot number, { [npcID] = mob }, what was
-- fished up: { [uiMapID] = { [spot] = { n, s, i, a } } } from its @f lines,
-- and what was skinned: { [npcID] = { n, i } } from its @s lines.
-- Returns nil for anything that isn't a version 2 or later export.
function Community.ParseExport(text)
  local lines = {}
  for line in tostring(text or ""):gmatch("[^\r\n]+") do
    lines[#lines + 1] = line
  end
  local version, install, seq = (lines[1] or ""):match(Community.HEADER_PATTERN)
  if not install or tonumber(version) < 2 then
    return nil
  end
  local mobs, fishing, skins = {}, {}, {}
  for i = 2, #lines do
    local f = Split(lines[i])
    local npcID = tonumber(f[1])
    if #f == 7 and f[1] == "@f" and tonumber(f[2]) and tonumber(f[3]) then
      local map, spot = tonumber(f[2]), tonumber(f[3])
      fishing[map] = fishing[map] or {}
      fishing[map][spot] = { n = tonumber(f[4]) or 0, s = tonumber(f[5]) or 0, i = Items(f[6]), a = Cells(f[7]) }
    elseif #f == 4 and f[1] == "@s" and tonumber(f[2]) then
      skins[tonumber(f[2])] = { n = tonumber(f[3]) or 0, i = Items(f[4]) }
    elseif #f == 12 and npcID then
      mobs[npcID] = {
        k = tonumber(f[2]) or 0, p = tonumber(f[3]) or 0, m = tonumber(f[6]) or 0,
        x = tonumber(f[7]) or 0, y = tonumber(f[8]) or 0, c = tonumber(f[9]) or 0,
        i = Items(f[11]), pi = Items(f[12]),
      }
    end
  end
  return install, tonumber(seq), mobs, fishing, skins
end

-- What one player's mob counts add to the community data, after the same
-- per-player cap tools/merge_data.py applies (drops scale down with kills).
local function Scaled(items, factor)
  local scaled = {}
  for itemID, stat in pairs(items or {}) do
    if factor >= 1 then
      scaled[itemID] = { d = stat.d, q = stat.q }
    else
      local drops = Round(stat.d * factor)
      if drops > 0 then
        scaled[itemID] = { d = drops, q = math.max(drops, Round(stat.q * factor)) }
      end
    end
  end
  return scaled
end

function Community.Contribution(mob, cap)
  local kills, picks = mob.k or 0, mob.p or 0
  return {
    k = math.min(kills, cap), p = math.min(picks, cap), c = math.min(mob.c or 0, cap),
    m = mob.m, x = mob.x, y = mob.y,
    i = Scaled(mob.i, kills > 0 and math.min(1, cap / kills) or 1),
    pi = Scaled(mob.pi, picks > 0 and math.min(1, cap / picks) or 1),
  }
end

local function SubtractItems(items, own)
  for itemID, stat in pairs(own) do
    local entry = items and items[itemID]
    if entry then
      entry.d = math.max(0, (entry.d or 0) - stat.d)
      entry.q = math.max(0, (entry.q or 0) - stat.q)
      if entry.d == 0 then
        items[itemID] = nil
      end
    end
  end
end

-- Takes one player's mobs back out of the community table, in place.
function Community.Subtract(community, mobs, cap)
  cap = cap or Community.DEFAULT_CAP
  for npcID, mob in pairs(mobs) do
    local entry = community[npcID]
    if entry then
      local own = Community.Contribution(mob, cap)
      entry.k = math.max(0, (entry.k or 0) - own.k)
      entry.p = math.max(0, (entry.p or 0) - own.p)
      SubtractItems(entry.i, own.i)
      SubtractItems(entry.pi, own.pi)
      if entry.m and entry.m == own.m and own.c > 0 and (entry.c or 0) > 0 then
        local rest = entry.c - own.c
        if rest > 0 then
          entry.x = math.max(0, math.min(1, (entry.x * entry.c - own.x * own.c) / rest))
          entry.y = math.max(0, math.min(1, (entry.y * entry.c - own.y * own.c) / rest))
          entry.c = rest
        else
          entry.m, entry.x, entry.y, entry.c = nil, nil, nil, nil
        end
      end
      if entry.k + entry.p == 0 then
        community[npcID] = nil
      end
    end
  end
end

-- Takes one player's fishing back out of ns.COMMUNITY_FISH, in place, after
-- the same per-player cap tools/merge_data.py applies.
function Community.SubtractFish(community, fishing, cap)
  cap = cap or Community.DEFAULT_CAP
  for map, spots in pairs(fishing or {}) do
    for spot, own in pairs(spots) do
      local entry = community and community[map] and community[map][spot]
      if entry and (own.n or 0) > 0 then
        entry.n = math.max(0, (entry.n or 0) - math.min(own.n, cap))
        SubtractItems(entry.i, Scaled(own.i, math.min(1, cap / own.n)))
        local placed = 0
        for _, count in pairs(own.a or {}) do
          placed = placed + count
        end
        local factor = placed > 0 and math.min(1, cap / placed) or 1
        for cell, count in pairs(own.a or {}) do
          if entry.a and entry.a[cell] then
            entry.a[cell] = entry.a[cell] - Round(count * factor)
            if entry.a[cell] <= 0 then
              entry.a[cell] = nil
            end
          end
        end
        if entry.n == 0 then
          community[map][spot] = nil
        end
      end
    end
  end
end

-- Takes one player's skinning back out of ns.COMMUNITY_SKIN, in place, after
-- the same per-player cap tools/merge_data.py applies. A mob whose record holds
-- anything but skins isn't in the community data, so there's nothing to take out.
function Community.SubtractSkins(community, skins, cap)
  cap = cap or Community.DEFAULT_CAP
  for npcID, own in pairs(skins or {}) do
    local entry = community and community[npcID]
    if entry and (own.n or 0) > 0 and ns.Learn.IsRealSkinning(own) then
      entry.n = math.max(0, (entry.n or 0) - math.min(own.n, cap))
      SubtractItems(entry.i, Scaled(own.i, math.min(1, cap / own.n)))
      if entry.n == 0 then
        community[npcID] = nil
      end
    end
  end
end

-- Every item recorded from one mob, for its drop rates window: one or more
-- drop records for it (your own, the community's; either may be nil), corpse
-- loot or, with pick, pickpocketing. Returns the kills (or picks) behind it and
-- { { item, drops, quantity, rate, stack } }, the most often dropped first.
function Community.DropList(pick, ...)
  local attempts, drops, quantity = 0, {}, {}
  for i = 1, select("#", ...) do
    local entry = select(i, ...)
    if entry then
      local tries, items
      if pick then
        tries, items = entry.p, entry.pi
      else
        tries, items = entry.k, entry.i
      end
      attempts = attempts + (tries or 0)
      for itemID, stat in pairs(items or {}) do
        drops[itemID] = (drops[itemID] or 0) + (stat.d or 0)
        quantity[itemID] = (quantity[itemID] or 0) + (stat.q or 0)
      end
    end
  end
  local list = {}
  if attempts == 0 then
    return 0, list
  end
  for itemID, count in pairs(drops) do
    if count > 0 then
      local total = math.max(count, quantity[itemID])
      list[#list + 1] = { item = itemID, drops = count, quantity = total, rate = math.min(1, count / attempts),
                          stack = total / count }
    end
  end
  table.sort(list, function(a, b)
    if a.drops ~= b.drops then
      return a.drops > b.drops
    end
    return a.item < b.item
  end)
  return attempts, list
end

local function Less(items, base)
  if not base then
    return items or {}
  end
  local left = {}
  for itemID, stat in pairs(items or {}) do
    local was = base[itemID]
    local drops = (stat.d or 0) - (was and was.d or 0)
    if drops > 0 then
      left[itemID] = { d = drops, q = math.max(drops, (stat.q or 0) - (was and was.q or 0)) }
    end
  end
  return left
end

-- What one mob of your saved loot shares: kills, picks, drops and pickpocket drops ({ [itemID] = { d, q } }).
-- That's everything, less the baseline (entry.b) Learn.lua FreshDungeons keeps when it starts a
-- pickpocketer's dungeon mob over.
function Community.SharedCounts(entry)
  local base = entry.b
  if not base then
    return entry.k or 0, entry.p or 0, entry.i or {}, entry.pi or {}
  end
  return math.max(0, (entry.k or 0) - (base.k or 0)), math.max(0, (entry.p or 0) - (base.p or 0)),
    Less(entry.i, base.i), Less(entry.pi, base.pi)
end

-- What your saved loot (GoldScoutDB.drops) shares, in the same shape ParseExport returns.
function Community.MobsFromDrops(drops)
  local mobs = {}
  for npcID, entry in pairs(drops or {}) do
    local count = entry.c or 0
    local kills, picks, items, pickItems = Community.SharedCounts(entry)
    mobs[npcID] = {
      k = kills, p = picks, m = entry.m or 0, c = math.min(count, kills),
      x = count > 0 and entry.sx / count or 0, y = count > 0 and entry.sy / count or 0,
      i = items, pi = pickItems,
    }
  end
  return mobs
end

-- Removes your own shared loot (and fishing) from ns.COMMUNITY and
-- ns.COMMUNITY_FISH. exports is GoldScoutDB.exports; drops and fish are
-- GoldScoutDB.drops and .fish for the fallback, and skinCommunity and skins
-- the same for skinning. Returns "snapshot", "estimate" or nil (nothing of
-- yours is in the community data).
function Community.RemoveOwn(community, sources, cap, install, exports, drops, fishCommunity, fish, skinCommunity, skins)
  local included = install and sources and sources[install]
  if not included then
    return nil
  end
  local text = exports and exports.list and exports.list[included]
  if text then
    local _, _, mobs, fishing, skinned = Community.ParseExport(text)
    if mobs and (tonumber(text:match("^GoldScout%-export (%d+)")) or 0) < 8 then
      -- As tools/submission.py fresh_rogue_dungeons: from an older export of an account that pickpockets, the
      -- community data has no dungeon mobs, so there's nothing of yours to take back out of theirs.
      local pickpockets = false
      for _, mob in pairs(mobs) do
        pickpockets = pickpockets or (mob.p or 0) > 0
      end
      for npcID, mob in pairs(pickpockets and mobs or {}) do
        if (mob.k or 0) > 0 and (mob.c or 0) == 0 then
          mobs[npcID] = nil
        end
      end
    end
    if mobs then
      Community.Subtract(community, mobs, cap)
      Community.SubtractFish(fishCommunity, fishing, cap)
      Community.SubtractSkins(skinCommunity, skinned, cap)
      return "snapshot"
    end
  end
  -- The shared snapshot is gone (pruned, or shared from another PC): take out
  -- everything you've looted, which can only undercount your newest loot.
  Community.Subtract(community, Community.MobsFromDrops(drops), cap)
  Community.SubtractFish(fishCommunity, fish, cap)
  Community.SubtractSkins(skinCommunity, skins, cap)
  return "estimate"
end
