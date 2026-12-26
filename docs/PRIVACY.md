# GoldScout Privacy Policy

*Last updated: December 26, 2026*

This policy covers the GoldScout addon and the drop data players share with it.
GoldScout is maintained by GitHub user Alkhara ("we" below).

## The addon

The GoldScout addon doesn't send anything anywhere. It doesn't connect to the
internet (WoW addons can't), doesn't use addon chat messages, and doesn't share
data with other players. Everything it records stays in your own WoW folder, in
`WTF\Account\<account>\SavedVariables\GoldScout.lua` and the per-character
files next to it:

- auction house prices from your scans, per realm and faction
- which realms and factions you've played, when, and in which region (US, EU,
  KR or TW), so GoldScout Companion knows which auction houses' prices to save
  for you
- vendor prices you've seen
- your characters' profession skills and known recipes
- what you've looted from creatures, how often, at what level and where, and how
  long your solo kills take
- your settings and recent Hunt mode sessions
- a short log of GoldScout's own errors (never shared; it's there for bug reports)

## GoldScout Companion

The companion app for Windows and macOS reads GoldScout's saved data file
(`GoldScout.lua` in each account's SavedVariables folder). Its only notification
says a new version is out, and only while World of Warcraft isn't running. The
only thing it changes in your WoW folder is the `GoldScout_Prices` addon folder
described below.

When you first open it, it asks you to agree to the
[Contributor Terms](CONTRIBUTOR_TERMS.md). If you agree, it shares
automatically: whenever GoldScout saves a new export (when you log out or
/reload), the companion uploads it to the GoldScout upload service. If you
choose "Not now", nothing is uploaded; you can still share by hand through the
GitHub form. You can pause automatic sharing, or stop the companion starting
when you log in, at any time from its tray icon (on macOS, from Settings in its
window). On macOS, starting at login is a file in
`~/Library/LaunchAgents/com.wowgoldscout.companion.plist`, removed when you turn
it off.

To offer updates, the companion asks GitHub for the latest GoldScout release
shortly after it starts, every few hours and when it's about to update (the
request carries only the companion's version). It downloads an update only when
you click Update, or by itself if you turn on **Update automatically** (off
unless you do), and uses it only if the file matches the release's published hash and is code-signed
by GoldScout's publisher (on macOS: signed with GoldScout's Apple Developer ID
and notarized by Apple). GitHub sees your IP address for these requests, as
described in its [privacy statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).

**Auction prices.** About once an hour the companion downloads current auction
house prices from the GoldScout server for the realms and factions you've played
in the last 30 days, and saves them in `Interface\AddOns\GoldScout_Prices`, so
GoldScout can show them in game. These downloads work whether or not you share
drop data, and send nothing about you: the request names only an auction house
number. Your realm names stay on your PC. To find your auction house when the
server doesn't know your realm yet, the companion compares your own recent
GoldScout scan with each auction house, on your PC. The prices come from
Blizzard's Game Data API, and the companion removes them once they're more than
30 days old. You can turn this off from the tray icon (on macOS, from Settings),
which also removes the folder.

**Error reports (on for sharers; you can turn them off).** When you've agreed
to share, "Send error reports" in the companion (the tray menu, or Settings on
macOS) is on unless you turn it off; if you chose "Not now", it's off unless you
turn it on. While it's on, the companion sends GoldScout's own errors from its
saved data to the GoldScout server, at most every 30 minutes: each error's message, how many times it happened, the
GoldScout version, and only the stack lines from GoldScout's own files. Folder
paths are removed on your computer first. A report carries a random ID the
companion makes for this (not your install ID), so we can count how many
players hit an error without knowing who they are. The server keeps an error
for 90 days after it was last reported. Turning the setting off stops reports.

On your computer it stores, in `%APPDATA%\GoldScout Companion\config.json`
(on macOS, `~/Library/Application Support/GoldScout Companion/config.json`): your WoW
folder location, whether you agreed to the terms and when, your settings, for
each install the upload token and the last snapshot it uploaded, for auction
prices which auction house matches each of your realms and when it last saved
them, and, if you turned on error reports, their random ID and which errors it
has sent.

## The upload service

The upload service runs on Cloudflare. For each install it keeps only the
newest export (the same content described below), the Contributor Terms version
you agreed to, a hash of the install's upload token, when it was uploaded, how
many times, and which companion version uploaded it last, on which system
(Windows or macOS), and in which region your realms are (US, EU, KR or TW).
The token stops anyone else replacing your install's data. Like any website,
Cloudflare sees your IP address when the companion connects; we don't store it.
To limit abuse, the service keeps a salted, one-way hash of the address for two
days when a new install registers, or when a copy of the companion sends its
first error report, then deletes it. To turn away floods of requests, Cloudflare
also counts each network's requests for a minute at a time; the counts aren't
kept. Cloudflare processes data
as described in its own [privacy policy](https://www.cloudflare.com/privacypolicy/).

Accepted uploads are added to the public repository like form submissions, in
`data/submissions/` under a file named after the install ID. Uploads from the
companion aren't linked to any GitHub account.

## Sharing on the website

The share page (wowgoldscout.com/share) sends the export you paste to the same
upload service, the same way the companion does, and the service keeps the same
things (recording "web" in place of a companion version). Your browser keeps
the upload token for your install in its local storage on your computer, so it
can send newer exports of the same data later; nothing else is stored in your
browser, and the page sets no cookies. Clearing your browser's site data
removes the token; your data stays shared, and the companion or the GitHub form
can still share newer exports.

## The contributor leaderboard

Every install whose data is in the community data is ranked by its kills that
count there (each mob's kills capped at 1,000, as in the data itself). The
service keeps each install's kill and mob count for this, worked out every hour
from the accepted submissions. The public leaderboard on wowgoldscout.com shows
the top 100: rank, kills, mobs and a name. It also keeps each zone's top 10
installs by their kills of the mobs in that zone (a mob belongs to the zone
players see it in most), and each zone's page on the website lists the top 3
as zone champions: rank, kills there and a name. Install IDs are never shown,
and everyone is "Anonymous contributor" unless they choose otherwise.

**Showing a name (off unless you turn it on).** In the companion, **Leaderboard...**
lets you appear by name; so does **Your leaderboard entry** on the website's share
page, in the browser you shared from. The service then keeps a name it makes up for you
(like "Patient Boar") and, if you enter one, a name of your own, which is shown
only after we approve it; until then, and if we don't, your made-up name shows.
A name you choose is public, so don't use your character or account name if you
want to stay anonymous. Only your copy of the companion, or the browser you
shared from, can change your entry: it proves which install it speaks for with
the install's upload token. Turning
**Show me on the public leaderboard, zone pages and a loot page** off deletes both names
right away, from the leaderboard, the zone pages and your loot page. The companion keeps your
latest rank in its settings file and, if auction prices are on, in the
GoldScout_Prices addon, so GoldScout can show it.

**Your loot page (with your name on the leaderboard).** While you're shown by
name, the website also has a page for you, linked from your name: under that
name, your rank and the loot from your export that's in the community data:
each mob with its level range, zone, kill and pickpocket counts and what it
dropped, and what you fished up in each zone. This is the same data that's
already public in the repository under your install ID; the page shows it under
your leaderboard name instead. It leaves out where in a zone you looted and how
long your kills took, and never shows your install ID. The page's address is
worked out from your install ID, so it stays the same if you turn the setting
off and on again. Turning the setting off takes
the page down; copies the website's server keeps for faster loading go within
10 minutes.

## Sharing drop data

Nothing leaves your computer unless you choose to share it. `/gscout export`
shows only your loot records: creature IDs, names and levels, kill and
pickpocket counts, item drops, the average map position where you looted
each creature, how many of your solo kills of it were timed and how many seconds
they took in all (a total per creature, never when you played), what you
fished up in each zone, how many creatures you skinned and what came off them,
which creatures the game showed you as rare spawns,
the names of those items and zones as your game shows them, and
the IDs of items your characters' professions can make. It doesn't include
character names, account names, realm names, prices, skill levels or settings.

Each export also starts with an install ID: 12 random letters and digits that
GoldScout generates once per WoW account, plus a snapshot number. The ID isn't
derived from your account, character or computer. It's published in the
community data file so your own GoldScout can recognize the snapshot you shared
and avoid counting your loot twice.

When you submit an export through the "Share drop data" issue form on GitHub:

- **It's public.** The issue, including the export and your GitHub username, is
  visible to anyone, under GitHub's own [privacy statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).
- **We store it in the repository.** Accepted exports are saved in
  `data/submissions/`, in a file named after your numeric GitHub user ID, so a
  newer export from you replaces your older one.
- **We combine it.** Your data is merged with other players' into GoldScout's
  community data and may be used as described in the
  [Contributor Terms](CONTRIBUTOR_TERMS.md), including in paid products.

Loot positions and kill counts could in principle hint at when and where you
played. If that matters to you, don't share.

## What we don't do

We don't collect email addresses, payment details or analytics through the
addon, the companion or the submission process, we don't store IP addresses
(beyond the short-lived hash above), and we don't sell personal information.
GitHub, which hosts the repository and issues, processes data as described in
its own privacy statement.

## Removal

To have your submission file removed from the repository, your submission
issue deleted, or your uploads and leaderboard entry deleted from the upload
service (tell us your install ID, shown in your exports), email admin@wowgoldscout.com. You can also open an
issue, but issues are public; email keeps the request private. Pausing
automatic sharing in the companion stops new uploads. Data already combined into a release
can't be separated from other players' data.

## The website

wowgoldscout.com has no accounts, cookies or ads. To see how many people use
it, it uses Cloudflare Web Analytics: Cloudflare counts page views without
cookies or fingerprinting and doesn't keep your IP address, and we only see
totals, such as visits per day, the pages opened, the sites that linked to
them, and visitors' countries and device types (desktop, mobile or tablet).
Its farm, mob,
reagent and zone pages load current auction house prices from the GoldScout
server (api.wowgoldscout.com), as the companion does. Like any
website, Cloudflare sees your IP address for those requests; we don't store it. The realm type
and faction you pick for prices is remembered in your own browser (local
storage); it only decides which auction house's prices your browser downloads.

The prices are public auction house listings from Blizzard's Game Data API,
reduced to the lowest buyout and quantity per item. They contain no player
names or other player data, and we keep each auction house's newest snapshot
for at most 30 days.

## Future services

If we launch anything else that collects data differently, this policy will be
updated before it does.

## Contact

For privacy questions and data requests, including anything you'd rather not
post publicly, email admin@wowgoldscout.com. If you email us, we use your address only
to reply to you. For everything else, ask on the GoldScout Discord
(https://discord.gg/rJdZcuepzN) or open an issue at
https://github.com/Alkhara/GoldScout-WoW/issues.
