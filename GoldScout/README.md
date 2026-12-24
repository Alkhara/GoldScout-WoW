# GoldScout

Website: https://wowgoldscout.com

A World of Warcraft: Forever addon that scans the auction house when you visit an
auctioneer and ranks what is most profitable for your character to farm or craft,
based on your level, class, faction and professions.

## What it does

- **Scans the auction house** when you press **Scan AH** (never on its own, so
  you can open the auction house to buy something without waiting). It reads the lowest price per unit and
  the quantity listed for every item, in a few seconds, using the same summary
  scan Auctionator uses on the Forever client.
- **Farm tab** ranks farms you can do by estimated gold per hour, including lower-level ones that still pay well:
  - mobs that drop valuable crafting reagents, with rates from your own loot and other players'.
    In the **By item** view a row counts only its item, so the list ranks items by what they earn
    themselves. In the **By mob** view, **Count all loot in gold per hour** (on unless you turn it
    off in Settings, or `/gscout set allloot off`) adds everything else the mob drops, vendor trash
    too, once players have looted it 15 times, counting only items that dropped at least 3 times, so
    one lucky drop doesn't inflate it, and pricing an item at no more than 3 times its regional price;
    the tooltip lists what the other loot is (coin isn't recorded, so it isn't counted)
  - cloth from humanoids up to your level (off by default; `/gscout set cloth on`)
  - herbs, ore and leather you can gather with your Herbalism, Mining or Skinning skill, plus a row
    for each mob players have skinned something rarer from (Warbear Leather, Devilsaur Leather,
    scales), at its chance per skin
  - fishing: one row per zone for open water and for each kind of fishing pool, valued from what
    players have actually fished up there (the tooltip lists the catch); pools count half your time,
    since you have to find the next one
  - **Market** rows: crafting reagents (items the game marks "Crafting Reagent") selling on your auction house up to a few levels above yours
    that no farm covers yet, ranked by price per item. Gray (vendor trash), crafted and vendor-sold
    items are left out unless players have looted them from a mob. Their drop rate is learned
    as you loot them. Tick **Known rates** to hide them.

  Two views, switched with the **By item** and **By mob** buttons: one row per item from its best source
  (click **+** for its other sources), or one row per mob adding up everything worth farming that it drops
  (click **+** for each drop). Farms without a mob, like gathering and fishing, keep their own rows.

  **Data wanted** lists the mobs near your level that still need kills before their drop rates are solid
  (50 kills, counting other players' and yours), the ones in your zone first. Hunt one and share your loot
  with GoldScout Companion, and everyone's rates get better.
- **Dungeon farms** (mobs inside dungeons and raids) are left out of the Farm list
  unless you turn on **Show dungeon drops** (Settings › Farm list, or
  `/gscout set dungeons on`): you run those with a group and a lockout.
- **Rare spawns and one-off mobs** are left out of the Farm list and Data wanted,
  however good their drops look: mobs the game marks rare (like 7:XT or The Husk),
  and named quest targets and single spawns players kill once rather than farm
  (like Deepmoss Matriarch). Turn on **Show rare spawns** (Settings, or
  `/gscout set rarespawns on`) to list them anyway; their tooltips say so.
- **Craft tab** ranks every recipe you know by profit per craft: auction house
  price after the 5% cut, minus the cheapest cost of the materials (vendor price
  when they are sold by vendors, otherwise the auction house price).
- **Flip tab** lists items that are cheap on your realm's Blackwater (goblin)
  auction house and sell for more on your faction's: buy there, list here. It
  shows the profit per item after the 5% cut and the margin, and how many are
  listed on each side. Only flips worth at least 1 silver and 15%, from prices
  of the last 12 hours (GoldScout Companion's hourly snapshots, or your scans
  at both). A flip selling for over 3 times the item's regional price is a
  **long shot**: often one listing nobody buys, sometimes a real gap between
  the factions. Tick **Long shots** to list them after the others, marked with
  an orange **!** (the tooltip shows the usual price). Only the cheapest
  auctions are at the price shown. The website lists them too, for every realm type:
  [wowgoldscout.com/flips](https://wowgoldscout.com/flips).
- **Item tooltips** show the last auction house price, how many were listed,
  the average daily low, and the vendor price when known.
- **Prices without scanning:** with GoldScout Companion running (Windows or Mac),
  GoldScout also gets Blizzard's hourly auction house snapshot for your realm
  (as of your last login or `/reload`) and uses whichever is newer for each
  item, that or your own scan. When newer prices are waiting, the window offers
  **Load newer prices**.
- **Blackwater (goblin) auction houses** in Booty Bay, Gadgetzan and Everlook
  are kept apart from your faction's auction house: scanning there never
  replaces your own prices, which stay the ones GoldScout ranks with. Item
  tooltips add a "GoldScout Blackwater" line with that price and how it
  compares (from your scan there, or from GoldScout Companion).
- **Experience check**: on the Farm tab the **Lvl** column is green when every
  mob in that farm gives you experience, yellow when only some do, and gray when
  they're all gray to you. Tick **Gives XP** to hide the no-experience farms.
  (Uses the classic gray-level rule; hidden at level 60.)
- **Hunt mode**: click a Farm row, then press **Hunt** (see below).
- **Learns from your loot**: every corpse you loot and pocket you pick, on any
  character, updates drop rates for that mob, combined with the community data
  players have shared. Mobs appear on the Farm tab as **Learned** from the first
  drop. The **Chance** column's color shows how many kills back the rate up:
  orange under 5, yellow 5-14, light green 15-49, green 50 or more. Until a mob
  has 15 kills, gold per hour uses a cautious rate so one lucky drop doesn't top
  the list. BoE gear, recipes and gems are rare world drops from many mobs, so
  they're hidden unless you tick **Rare drops**. Items with a "Use:" effect
  (crates, food, scrolls) are never treated as reagents. Skinning, mining or
  herb-gathering a corpse never counts as a kill, and when you're solo, a mob you killed whose corpse has no
  loot still counts as a kill, so drop rates aren't inflated.

## Hunt mode

Select a farm on the Farm tab and press **Hunt**:

1. **Waypoint.** GoldScout places Blizzard's own map waypoint at the nearest
   spawn hotspot and tracks it, so you get the standard on-screen arrow and
   distance. When you arrive it clears the waypoint (only if it is still the one
   GoldScout placed).
2. **Mob icons.** Mobs you're hunting get a small icon above their nameplate.
   Turn on enemy nameplates (default key V) to see them.
3. **Hunting area.** The world map shades where you and other players have
   looted those mobs (or caught that fish) in green, stronger where it happens
   most, so you can see how far the farm spreads. Squares are 5% of the zone
   map; ones with only a stray loot or two are left out.
4. **Mob tooltips.** Mousing over a listed mob shows its valuable drop and
   chance, plus what you've looted from it yourself, how many other players
   have looted, and what its loot is worth per kill on average at your prices
   (coin isn't counted).
5. **Hunt panel.** A small movable panel shows time, kills or pickpockets, how
   many of the item you've gained, your drop rate against the expected rate,
   loot value, coin, and gold per hour. **Stop** ends the hunt and prints a
   summary; `/gscout hunt history` lists recent hunts.

Gathering, cloth and skinning rows have no single spot, so their hunts just
track loot. A fishing hunt points the waypoint at where players catch the most
there, and counts your catches.

## Staying within the rules

GoldScout only shows you information. It never moves your character, targets,
attacks, casts, loots, clicks, or sets raid markers for you; you do all of
that yourself. The waypoint is Blizzard's own, the same one you get by
ctrl-clicking the map. The nameplate icons and tooltip lines are visible only
to you. If the game hides a value from addons (Forever keeps Midnight's addon
restrictions), GoldScout skips it instead of working around it. It doesn't use
the combat log, send addon messages, or share data with anyone; everything
stays in your own SavedVariables.

## Install

1. Copy the whole `GoldScout` folder into your Forever addons folder:
   `World of Warcraft\_forever_\Interface\AddOns\` (on Windows usually under
   `C:\Program Files (x86)\`)
   (the result should be `...\AddOns\GoldScout\GoldScout.toc`).
2. If the game is running, exit it completely and start it again. WoW only
   finds new addon folders at startup; after that, `/reload` picks up changes, unless an update added a
   file: GoldScout then asks you to restart the game.
3. Make sure GoldScout is enabled in the AddOns list on the character screen.

## First run

Type `/gscout`. The Farm list works straight away with regional price
estimates that ship with GoldScout, and a short checklist shows what's left to
set up, ticking itself off as you go (`/gscout welcome` shows it again):

1. Prices for your own auction house: GoldScout Companion brings them in every
   hour, or visit an auctioneer and press **Scan AH**. Either replaces the
   estimates.
2. If you craft, open each of your profession windows once (including Cooking
   and First Aid), so GoldScout learns your recipes.
3. Visit vendors that sell crafting supplies (thread, vials, spices, flux) so
   GoldScout learns their exact prices.

## Commands

| Command | What it does |
|---|---|
| `/gscout` | Show or hide the window |
| `/gscout farm`, `/gscout craft`, `/gscout flip` | Open a tab |
| `/gscout wanted` | Open the Farm tab's Data wanted list |
| `/gscout scan` | Scan prices (the auction house must be open) |
| `/gscout hunt` | Show the hunt panel (or open the Farm tab to start one) |
| `/gscout hunt stop` | End the current hunt and print a summary |
| `/gscout hunt history` | List your last five hunts |
| `/gscout export` | Copy your learned drop data to share |
| `/gscout skills` | Show the skills and recipes GoldScout has read |
| `/gscout errors` | List GoldScout's recent errors (handy for bug reports); `/gscout errors clear` resets |
| `/gscout set kills 80` | Your kills per hour on same-level mobs (default 70) |
| `/gscout set nodes 25` | Herb or ore nodes per hour (default 25) |
| `/gscout set picks 110` | Pickpockets per hour (default 110) |
| `/gscout set catches 200` | Fishing catches per hour in open water (default 200; pools count half) |
| `/gscout set autoscan on` | Scan automatically when you open the auction house (at most every 10 minutes) |
| `/gscout set window off` | Stop opening beside the auction house |
| `/gscout set tooltip off` | Remove prices from item tooltips |
| `/gscout set blackwater off` | Remove the Blackwater (goblin) auction house line from item tooltips |
| `/gscout set waypoint off` | Hunts stop placing the map waypoint |
| `/gscout set markers off` | Hunts stop putting icons on nameplates |
| `/gscout set map off` | Hunts stop shading the hunting area on the world map |
| `/gscout set mobtips off` | Remove GoldScout lines from mob tooltips |
| `/gscout set minimap off` | Hide the minimap button (click it for the Farm tab, right-click for Craft, drag to move) |
| `/gscout set companionhint on` | Bring back the Farm tab line about GoldScout Companion (its Hide button turns it off) |
| `/gscout set learn off` | Stop learning drop rates from your loot |
| `/gscout set raredrops on` | Show BoE gear, recipes and gems (same as the **Rare drops** switch) |
| `/gscout set cloth on` | Show rough per-kill cloth rows for humanoids |
| `/gscout set allloot on` | By mob: a mob's gold per hour also counts its other loot, vendor trash too (not coin). On by default |
| `/gscout reset prices` | Forget this faction's saved prices |
| `/gscout reset drops` | Forget the drop rates learned from your loot |

`/goldscout` works as well as `/gscout`.

## How the numbers work

- **Prices** are the lowest buyout per unit at your last scan, or in Blizzard's
  hourly snapshot from GoldScout Companion when that's newer (tooltips say
  "Blizzard data"). Auction data from the Blizzard Entertainment Game Data API;
  GoldScout is not affiliated with or endorsed by Blizzard. One cheap listing
  can make an item look cheaper than it really is; the **Listed** column shows
  how deep the market is, and rows with few listings warn you in the tooltip.
- **Per kill** is what one kill is worth on average: the item's price after the
  5% auction house cut times its drop chance, not the item's own price (that's
  in the row's tooltip). On gathering, fishing and pickpocket rows it's per
  node, skin, catch or pickpocket, times the yield.
- **Est. /hour** multiplies that by your rate. Kills per hour go up for mobs
  well below your level and down for mobs above it. Where GoldScout players
  have timed enough kills of a mob, it goes at their pace instead (the row's
  tooltip says so), unless you've set your own kills per hour. Tune the rates
  with `/gscout set` so they match how you play.
- **Mob drop rates and spawn spots** come only from players: your own loot,
  plus community data that players share with `/gscout export` and that ships
  with each release. Mobs show up on the Farm tab as **Learned** from their
  first drop, colored by confidence, and their hunts get a waypoint to where
  players find them.

## Sharing your data

`/gscout export` opens a window with your learned drop data: drops, kill
counts, mob levels and loot locations, with no character names. Copy it and
paste it on the share page, https://wowgoldscout.com/share, or into the
**Share drop data** form on GitHub:
https://github.com/Alkhara/GoldScout-WoW/issues/new?template=data-submission.yml

Your own client knows which of your exports the community data includes, so
your loot is never counted twice. Everyone who shares is ranked on the
[contributor leaderboard](https://wowgoldscout.com/leaderboard), anonymously
unless you choose a name in GoldScout Companion (**Leaderboard...**); with the
companion, your rank also shows on the minimap button's tooltip. By sharing it you agree to the [Contributor Terms](https://github.com/Alkhara/GoldScout-WoW/blob/main/docs/CONTRIBUTOR_TERMS.md).
Every shared export makes the rankings better for everyone.
- **Gathering zones** are the classic spawn zones. Forever expanded several
  zones, so treat them as a starting point.
- **Yields** (herbs per node, ore per node, leather per skin, cloth per kill)
  are rough averages.

## Languages

GoldScout follows your game's language: English, German, French, Korean and
Traditional Chinese. Item, zone and profession names come from the game itself.
The translations are new drafts, so if a word reads wrong, open an issue on
GitHub or edit `Locale_<language>.lua` (each line is `["English"] = "yours"`).
Mobs you haven't met yourself show the name other players shared, which may be
in English.

## Limitations

- It can't tell how quickly something sells, only how many are listed.
- Pickpocket values count the junkbox contents, not the coin you also get.
- Enchants have no item to sell, so enchanting recipes are not ranked.
- Prices are per realm and faction; Alliance and Horde characters each need
  their own scan, unless GoldScout Companion brings them in.
- Companion prices update only at login or `/reload`: the game can't load new
  files while you play.

## Troubleshooting

- If nothing happens, type `/console scriptErrors 1` and `/reload` to see Lua
  errors, or install BugSack. Please send any error text along when reporting.
- A scan that gets no reply for 20 seconds stops and keeps what it received.
- Avoid searching the auction house yourself while a scan is running; the two
  searches share the same results list.

## Help

Common questions are answered in the [FAQ](https://wowgoldscout.com/faq). Ask
anything on the [GoldScout Discord](https://discord.gg/rJdZcuepzN), report bugs in
[Issues](https://github.com/Alkhara/GoldScout-WoW/issues/new/choose), and send
private requests (like deleting your shared data) to admin@wowgoldscout.com.
