# Community drop data

`submissions/` holds accepted `/gscout export` submissions, one file per
GoldScout install:

- `c-<install ID>.txt`: shared by GoldScout Companion or the website's share
  page (nearly all of them).
- `<GitHub user ID>-<install ID>.txt`: shared with the GitHub "Share drop
  data" form.

Each file is rebuilt from validated data by `tools/data_bot.py`, never copied
from the upload or issue text. A newer export from the same install replaces
its file, and a companion upload wins over a form submission from the same
install.

`tools/merge_data.py` combines these files into `GoldScout/Data_Community.lua`.
Contributions are covered by the [Contributor Terms](../docs/CONTRIBUTOR_TERMS.md).
Everything in this folder is covered by the [GoldScout Data License](../DATA_LICENSE.md),
not the MIT License.

## Reading the combined data

The merged data ships in [`GoldScout/Data_Community.lua`](../GoldScout/Data_Community.lua),
rebuilt with each daily data release; its git history keeps every earlier version.
Using it outside GoldScout needs permission under the
[GoldScout Data License](../DATA_LICENSE.md).

It's a Lua file that fills a table the add-on passes in. To load it in plain Lua:

```lua
local ns = {}
loadfile("GoldScout/Data_Community.lua")(nil, ns)
```

Everything is keyed by game IDs (creature, item, uiMapID); names of items and
zones aren't included.

### `ns.COMMUNITY[npcID]`: one entry per mob

| Field | Meaning |
|---|---|
| `k` | Kills recorded |
| `p` | Pickpockets recorded |
| `lmin`, `lmax` | Level range seen |
| `n` | Name (the one reported most) |
| `m` | uiMapID of the zone where it was looted most |
| `x`, `y` | Average loot position on that map, 0 to 1 |
| `c` | Loots with a position behind `x` and `y` |
| `a` | Where on that map it was looted: `{ [cell] = loots }` on a 20x20 grid, `cell = row * 20 + column`, with `column = floor(x * 20)` and `row = floor(y * 20)` |
| `t`, `s` | Kill pace: `t` timed kills took `s` seconds, at the pace on mobs of the player's own level. Kills an hour = `3600 * t / s`. Present only once at least 30 kills from at least 2 players were timed. |
| `i` | Items from kills: `{ [itemID] = { d = loots it was in, q = total quantity } }` |
| `pi` | The same for pickpockets |

Inside a dungeon the game gives no position, so those mobs have `m` alone.

Drop chance per kill is `d / k`, and the average stack is `q / d`. For
pickpockets, use `pi` and `p`. Mobs with very few kills and pickpockets are
left out.

Each player counts for at most `ns.COMMUNITY_CAP` kills (and pickpockets) of
any one mob. A player over that has their item counts scaled down to match, so
`d / k` stays a fair rate.

### `ns.COMMUNITY_FISH[uiMapID][spot]`: fishing

`spot` is 0 for open water, or a fishing pool's object ID. `n` is catches,
`s` the lowest Fishing skill seen, `i` items as above (chance per catch is
`d / n`), and `a` where on the map, on the same grid.

### `ns.COMMUNITY_SKIN[npcID]`: skinning

What players skinned from each mob (export version 10 and later): `n` is
skins, `i` items as above (chance per skin is `d / n`). A mob's skins aren't
its kills: a group's corpses can be skinned too. Each player counts for at
most `ns.COMMUNITY_CAP` skins of one mob. Only what skinning gives counts
(`SKIN_ITEMS` in `tools/merge_data.py`): add-ons from v0.12.96 to v0.12.112 also
took other corpses' loot for skins, so a player's record of a mob with anything
else in it is left out.

### `ns.COMMUNITY_RARE[npcID]`: rare spawns and one-off mobs

Mobs left out of farm rankings, however good their drops look:

- rare spawns: mobs a player's game called rare (export version 11 and later),
  plus a short list players confirmed by hand;
- on the same list, mobs that only give their loot in an event: Stormwind Royal
  Guards, some of whom turn into dragonkin you can skin;
- one-off mobs: named quest targets and single spawns nobody farms. At least 7
  players with 1,000+ kills in all have killed one, most of them only once, and
  nobody more than 6 times (`one_off_mobs` in tools/merge_data.py). Dungeon mobs
  are left alone.

### Other tables

- `ns.COMMUNITY_CRAFTED`: item IDs players' professions can make.
- `ns.COMMUNITY_SOURCES`: which export of each install is included, so the
  add-on can take a player's own shared loot back out. Not useful for analysis.
