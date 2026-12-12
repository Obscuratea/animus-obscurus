# Animus Obscurus

A personal anime and manga tracker that runs on your own computer. No account, no cloud: your list is one file on your own PC.

- **Track episodes on any streaming site.** Paste one episode link per season and the ▶ button opens the next episode.
- **Progress per season**, with **Undo** for every change.
- **Airing tab, covers, ratings and genres** from AniList (saved on disk, so it asks again only when something changes).
- **Discover** what's airing this season (or any past or upcoming one), a weekly **Calendar**, and **Stats**.
- **Share recommendations with friends** with a short code (no accounts, nothing but your 👍 picks is shared), or as a small file. Compare lists with a friend.
- **A manga tracker too.** Its own list (chapters, covers, ratings), plus manga Discover and Stats.
- **Import your MyAnimeList or Anime-Planet** export file, and save your list as a spreadsheet.
- **Themes from any show's cover**, backups, and **one-click updates** from GitHub Releases.

## Latest release features

![Animus Obscurus 1.6.0, before 2.0: the manga tracker with its own list, Discover and Stats](docs/latest-release.png)

*Screenshot from 1.6.0. The 2.0 cards look different.*

**v2.0.0** is a rebuild: progress per season, Undo, new cards you can open to see every season, and your list in its own data folder. A 1.x list comes over by itself on the first start. **[Get the latest release](../../releases/latest)**. The full list of changes is in [CHANGELOG.md](CHANGELOG.md), and in the app under the gear menu → What's new.

## Run it

Python 3.9+ and nothing else (standard library only):

```
python3 server.py 8765
```

Then open <http://127.0.0.1:8765>. On Linux, `./run.sh` does both. On Windows, download the full zip from the [Releases](../../releases) page (it bundles Python), unzip it, and double-click **Start Animus Obscurus.bat**.

## Where your list is kept

Your list, covers and settings are in one data folder, never part of an update. The first match wins:

1. `--data DIR` on the command line (`python3 server.py 8765 --data ~/my-list`)
2. the `ANIMUS_DATA` environment variable
3. the app's own `data/` folder, if an empty file named `portable` sits next to `server.py`
4. otherwise the usual place for app data: `%APPDATA%\Animus Obscurus` on Windows, `~/.local/share/animus-obscurus` on Linux, `~/Library/Application Support/Animus Obscurus` on macOS

The bottom of the gear menu shows the folder in use. Optional mascot art goes in `assets/` next to the app (any image there becomes a mascot).

Coming from 1.x? The first start of 2.0 brings your list over from the old `data/` folder by itself and renames the old sheet to `Anime Watch List (before 2.0).xlsx`. Nothing else there is changed, so going back to 1.x still works.

## Updating

When a new release is out, the gear icon gets a red dot and its menu shows **Update to vX.Y.Z**. One click downloads it, verifies its SHA-256 checksum, replaces the app files (keeping the old ones so you can go back) and restarts. You can turn the daily check off in the same menu.

## Building it yourself

Want to build the Windows zip or make your own fork's release? See [docs/BUILDING.md](docs/BUILDING.md).

## Support development

Animus Obscurus is free. If it's useful to you and you'd like to help fund more work on it:

- Ko-fi: https://ko-fi.com/obscuratea
- Patreon: https://patreon.com/Obscuratea
- Discord: https://discord.gg/uqV26sCQFq
