# GoldScout Companion

A small app for Windows and Mac that shares the drop rates GoldScout learns
from your loot, automatically, from the system tray (the Dock on a Mac), and
brings current auction house prices into GoldScout without scanning. More at
https://wowgoldscout.com.

1. Download `GoldScoutCompanion.exe` from the latest
   [release](https://github.com/Alkhara/GoldScout-WoW/releases/latest) and run
   it. There's nothing to install. On a Mac, see [On a Mac](#on-a-mac).
2. The first time, it explains what it shares and asks you to agree to the
   [Contributor Terms](../docs/CONTRIBUTOR_TERMS.md). Choose **I agree, share
   automatically**. Starting with Windows is on by default; untick it if you
   prefer.
3. That's it. It finds your WoW Forever folder by itself and sits in the tray.
   Whenever GoldScout saves new data (when you log out or type `/reload`), the
   companion checks it with the same rules the GoldScout data bot uses and
   uploads it.

Nothing pops up over your game. Its one notification says a new version is out,
once per version, and it waits until World of Warcraft is closed. Click the tray
icon to open the window, which shows what GoldScout has learned and when it
last shared. **Quit** in the window (or the tray menu) stops the companion until
you start it again. The tray menu can pause automatic sharing, turn auction prices off,
turn off starting with Windows, check for updates, turn on automatic updates, or quit. Closing the window keeps the companion running in the tray.

**Updates are one click.** When a new version is out, the window and the tray
menu show **Update**. The companion looks for the latest version, downloads it,
checks it's the genuine signed release, replaces itself in place and restarts,
keeping your settings. If the new version doesn't start, it puts the old one back.
(Versions before 0.6.2 can't update themselves: download the new exe once and
replace the old one.)

**Or let it update itself:** tick **Update automatically** in the window or the tray
menu (it's off until you do). New versions then install the same way, with the same
checks, while the companion's window and World of Warcraft are closed, and the
companion goes straight back to the tray. A version that didn't start, or that
your antivirus blocked, is never retried on its own. This updates the companion,
not the GoldScout addon.

**The companion has its own version.** GoldScout releases new data most days, but the
companion only changes when its code does, so its version can be lower than the
latest release's.

**If your antivirus blocks an update,** nothing is installed and the version you have
keeps working. Antivirus programs can mistake a new version for something harmful because
they haven't seen it before. Don't turn yours off: skip that version and
[tell us](https://github.com/Alkhara/GoldScout-WoW/issues), with the name of the
warning, so we can check it and report it to the antivirus maker.

If you choose **Not now**, nothing is uploaded. **Share now** then opens the
Share drop data form on GitHub with your export filled in instead.

## Auction prices in GoldScout

About once an hour the companion saves the latest auction house prices for your
realms (from Blizzard's hourly snapshot) in a small `GoldScout_Prices` addon.
GoldScout uses them for every item you haven't scanned more recently yourself,
so your own scan still wins when it's newer. It also saves your realm's
Blackwater (goblin) auction house prices, which GoldScout shows as an extra
tooltip line without ever using them in place of your faction's. This works whether or not you share
drop data.

The game only reads addon files when you log in or `/reload`, so GoldScout has
the prices from your last login. When newer ones are waiting, GoldScout's window
shows **Load newer prices**, which reloads the interface for you.

Prices come for US, EU, Korean and Taiwanese realms. GoldScout works out which
auction house is yours from your realm's ruleset. If it can't, or to make sure,
scan the auction house once in GoldScout, then log out or `/reload`: the
companion compares your scan with your region's auction houses and uses the one
that clearly matches, within the hour (on your PC; nothing is uploaded).
Turn auction prices off from the tray menu; that also removes the
`GoldScout_Prices` folder.

## Error reports

**Send error reports** in the tray menu (Settings on a Mac) is on if you agreed
to share, and off if you chose **Not now**; change it any time. While it's on,
the companion sends GoldScout's own errors, which GoldScout already keeps in
its saved data, so bugs get fixed without anyone having to describe them. Only
the error messages and GoldScout's own stack lines are sent, with folder paths
removed, under a random ID that isn't your install ID.

## What it does and doesn't do

- It reads only GoldScout's saved data
  (`_forever_\WTF\Account\<account>\SavedVariables\GoldScout.lua`). The
  only thing it writes in the WoW folder is the `GoldScout_Prices` addon, and it
  never touches the game while it's running.
- It uploads only GoldScout's drop data exports: creature and item IDs, kill and
  drop counts, levels and loot locations, plus a random ID for your GoldScout
  data. Never character, account or realm names.
- It keeps its settings in `%APPDATA%\GoldScout Companion\config.json`.

The exe is code-signed, so Windows shows the publisher. See the
[Privacy Policy](../docs/PRIVACY.md).

## On a Mac

The companion runs on Macs with Apple silicon or Intel. Download
[`GoldScoutCompanion-macOS.zip`](https://github.com/Alkhara/GoldScout-WoW/releases/latest/download/GoldScoutCompanion-macOS.zip) from the latest release, open it, and drag
GoldScout Companion into Applications. It's signed and checked by Apple, so it
opens like any other app. On a Mac:

- There's no tray icon. Closing the window keeps the companion running in the
  Dock; click its Dock icon to open the window again. **Settings** in the
  window holds what the tray menu has on Windows: automatic sharing, auction
  prices, **Open at login**, and **Update automatically**.
- It looks for WoW in `/Applications/World of Warcraft` and
  `~/Applications/World of Warcraft`; elsewhere, click **Change...**.
- It keeps its settings in `~/Library/Application Support/GoldScout Companion`.
  **Open at login** (in the app only) adds
  `~/Library/LaunchAgents/com.wowgoldscout.companion.plist`, and macOS may say
  a login item was added.
- The update notification is a macOS notification, still only while World of
  Warcraft is closed. **Update** checks the new version is signed by GoldScout
  and checked by Apple before replacing the app.

## Running from source

With Python 3.10 or later:

- Windows: `pip install -r companion/requirements.txt`, then `python companion/app.py`.
- macOS: Python from [python.org](https://www.python.org/downloads/macos/)
  (it includes Tk), then `pip3 install -r companion/requirements-mac.txt` (the
  certificates it checks HTTPS against) and `python3 companion/app.py`.

Both lists include certifi, Mozilla's list of trusted certificates, which the
companion trusts alongside the system's own: Windows can lack a root a site
uses until something asks Windows for it, and that broke the update check.

Add `--tray` to start with the window hidden. Running from source never updates
itself or starts at login.

To build the app: `pip install -r companion/requirements-build.txt` (on a Mac, add
`-r companion/requirements-mac.txt`), then
`python companion/build.py`. On Windows that makes `GoldScoutCompanion.exe` (also
`pip install -r companion/requirements.txt`); on a Mac, `GoldScout Companion.app` (add `--universal2` with
python.org's Python for one app that runs on Apple silicon and Intel). A local
Mac build is unsigned: the first time, Control-click it and choose **Open**.
On a Mac, build with Python from python.org: Apple's own `/usr/bin/python3` has
an old Tk that draws blank windows, so the build refuses it.
