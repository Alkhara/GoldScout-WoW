// Loot pages: what one player has shared, on the website's /player page, for
// players who chose to appear on the leaderboard (src/leaderboard.js). Their
// accepted export is already public in the repository under their install
// ID; this shows it under their leaderboard name instead.
//
//   GET /v1/players/<page>   public: the player's leaderboard name, rank and
//                            kills, and their accepted export's mobs, items,
//                            zones and fishing.
//
// <page> is pageId(): a hash of the install ID, so the ID itself never leaves
// the server, and a player who leaves the leaderboard and comes back keeps
// the same link. Only players with a leaderboard_names row have a page.
// The export comes from main's data/submissions/c-<install ID>.txt (what the
// data merge accepted, not the latest upload, which may be waiting for
// review). Where and when the player looted (@a areas, @t kill times) stays
// out of the page.

export const PAGE = /^[0-9a-f]{12}$/;
const SUBMISSIONS = "https://raw.githubusercontent.com/Alkhara/GoldScout-WoW/main/data/submissions/";
const CACHE_SECONDS = 600;        // accepted data changes at most hourly
const HEADER = /^GoldScout-export ([2-9]|[1-9][0-9])\^[a-z0-9]{12}\^([1-9][0-9]{0,8})$/;
const ID = /^[1-9][0-9]{0,8}$/;
// As tools/submission.py reads exports, so the page counts what the community data counts: items that come only
// from picking pockets leave kill loot (PICKPOCKET_ONLY), and from an export older than FRESH_ROGUE_DUNGEONS of an
// account that pickpockets, dungeon kills (no position) are left out (fresh_rogue_dungeons()). Files stored before
// those rules still have them until the player shares again. Mobs a player puts down with an item (PLAYER_DEPLOYED,
// Engineering's target dummies) are left out.
const PLAYER_DEPLOYED = new Set([2673, 2674, 12426]);
const PICKPOCKET_ONLY = new Set([16882, 16883, 16884, 16885, 5373, 5374, 5379, 5430, 5428, 5432, 10457, 17124]);
const FRESH_ROGUE_DUNGEONS = 8;

export async function pageId(installId, sha256) {
  return (await sha256("player:" + installId)).slice(0, 12);
}

// Handles /v1/players/<page>; returns null for anything else.
export async function handlePlayers(request, env, url, h) {
  const match = /^\/v1\/players\/([^/]+)$/.exec(url.pathname);
  if (!match || request.method !== "GET") {
    return null;
  }
  if (!PAGE.test(match[1])) {
    return h.publicJson(JSON.stringify({ error: "No such player page.", reason: "unknown" }), 404);
  }
  const cache = typeof caches !== "undefined" ? caches.default : null;
  const key = new Request(url.origin + url.pathname);
  const cached = cache ? await cache.match(key).catch(() => null) : null;
  if (cached) {
    return cached;
  }
  const answer = await page(env, match[1], h);
  if (cache && answer.status === 200) {
    const copy = answer.clone();
    copy.headers.set("Cache-Control", "public, max-age=" + CACHE_SECONDS);
    await cache.put(key, copy).catch(() => {});
  }
  return answer;
}

async function page(env, wanted, h) {
  const { results } = await env.DB.prepare(
    "SELECT n.install_id, n.alias, n.name, n.approved, s.kills, s.mobs, s.updated_at, " +
    "(SELECT COUNT(*) FROM leaderboard_scores o WHERE o.kills > s.kills) + 1 AS rank " +
    "FROM leaderboard_names n LEFT JOIN leaderboard_scores s USING (install_id)",
  ).all();
  let row = null;
  for (const candidate of results) {
    if (await pageId(candidate.install_id, h.sha256) === wanted) {
      row = candidate;
      break;
    }
  }
  if (!row) {
    return h.publicJson(JSON.stringify({ error: "No such player page.", reason: "unknown" }), 404);
  }
  const base = env.SUBMISSIONS_URL || SUBMISSIONS;
  let text = null;
  try {
    const response = await fetch(base + "c-" + row.install_id + ".txt",
      { cf: { cacheTtl: CACHE_SECONDS, cacheEverything: true } });
    text = response.ok ? await response.text() : null;
  } catch {
    text = null;
  }
  const loot = text === null ? null : parseExport(text);
  if (!loot) {
    return h.publicJson(JSON.stringify({ error: "This player's data isn't in the community data yet.",
      reason: "not-yet" }), 404);
  }
  const player = {
    name: row.name && row.approved ? row.name : row.alias,
    rank: row.kills ? row.rank : null,
    kills: row.kills || 0,
    updated: row.updated_at || null,
  };
  return h.publicJson(JSON.stringify({ player, ...loot }));
}

// "itemID:times:quantity,..." -> [[item, times, quantity], ...], or null if malformed.
function loot(field) {
  if (field === "") {
    return [];
  }
  const items = [];
  for (const part of field.split(",")) {
    const numbers = part.split(":");
    if (numbers.length !== 3 || !numbers.every((n) => /^[0-9]{1,9}$/.test(n))) {
      return null;
    }
    items.push(numbers.map(Number));
  }
  return items;
}

// An accepted export (tools/submission.py) as {snapshot, mobs, items, maps, fishing}, or null. Mobs are
// [npc, name, kills, picks, minLevel, maxLevel, uiMapID, drops, pickDrops]; fishing [uiMapID, spot, catches,
// items]. The data merge has validated it already; lines that don't parse are skipped, not trusted.
export function parseExport(text) {
  const lines = text.split("\n");
  const header = HEADER.exec((lines[0] || "").trim());
  if (!header) {
    return null;
  }
  const mobs = [];
  const items = {};
  const maps = {};
  const fishing = [];
  const positions = new Map();   // npc -> how many kills had a map position
  let pocketLoot = false;
  for (const raw of lines.slice(1)) {
    const line = raw.replace(/\r$/, "");
    if (!line) {
      continue;
    }
    const f = line.split("^");
    if (f[0] === "@i" && f.length === 3 && ID.test(f[1])) {
      items[f[1]] = f[2];
    } else if (f[0] === "@m" && f.length === 3 && ID.test(f[1])) {
      maps[f[1]] = f[2];
    } else if (f[0] === "@f" && f.length === 7 && ID.test(f[1])) {
      const caught = loot(f[5]);
      if (caught) {
        fishing.push([Number(f[1]), Number(f[2]), Number(f[3]), caught]);
      }
    } else if (!line.startsWith("@") && f.length === 12 && ID.test(f[0]) && !PLAYER_DEPLOYED.has(Number(f[0]))) {
      let drops = loot(f[10]);
      const picks = loot(f[11]);
      const numbers = [f[1], f[2], f[3], f[4], f[5], f[8]].map(Number);
      if (drops && picks && numbers.every((n) => Number.isInteger(n) && n >= 0)) {
        const kept = drops.filter(([item]) => !PICKPOCKET_ONLY.has(item));
        pocketLoot = pocketLoot || kept.length < drops.length;
        drops = kept;
        positions.set(Number(f[0]), numbers.pop());
        mobs.push([Number(f[0]), f[9], ...numbers, drops, picks]);
      }
    }
  }
  const version = Number(header[1]);
  const shown = version < FRESH_ROGUE_DUNGEONS && (pocketLoot || mobs.some((mob) => mob[3] > 0))
    ? mobs.filter((mob) => positions.get(mob[0]) > 0 || mob[2] === 0) : mobs;
  return { snapshot: Number(header[2]), mobs: shown, items, maps, fishing };
}
