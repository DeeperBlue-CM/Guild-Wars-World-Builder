# GWWB tester guide

**Preview for invited testers.** GWWB — World Recorder records what Guild Wars shows around you while you play, so maps, NPCs and festival decorations can be studied later. This guide covers installing, recording, sharing your recordings with the GWWB owner, updating, removing and giving feedback.

## Before you start: your account

GWWB runs inside **Py4GW Reforged**, a third-party tool that loads into the Guild Wars client. Third-party programs that interact with the game client may break ArenaNet's rules, and using them can put your account at risk.

- GWWB only **reads** what the game client already shows you. It never moves your character, presses keys, sends packets or changes game files.
- That does not change the risk of running Py4GW itself. Only you can decide to take it. Use GWWB at your own risk ([MIT License](../LICENSE), no warranty).
- GWWB is an independent community project, not affiliated with or endorsed by ArenaNet or NCSOFT.

## What you need

- Windows, Guild Wars, and a working **Py4GW Reforged** install that already loads widgets. GWWB does not install or update Py4GW.
- The GWWB package from the owner: a file named `GWWB-Reforged-<12 characters>.zip`, with its SHA-256 and widget build id in the release notes.
- To share recordings: the sync app of the service the owner uses (Google Drive for desktop, OneDrive or Dropbox), signed in, and a folder the owner shared with you.

## Install

1. **Check the download.** In PowerShell, run `Get-FileHash <path to the zip>`. The hash must equal the SHA-256 in the release notes. If it does not, do not install it and tell the owner.
2. **Close the widget** if an older GWWB is enabled: disable **GWWB | World Recorder** in the Py4GW widget list.
3. **Extract the zip into your Py4GW folder**, the folder that contains `Widgets`. The zip already starts with `Widgets/WorldBuilder/`, so the result is `<Py4GW>/Widgets/WorldBuilder/GWWB.py`. Do not extract it inside `Widgets`, or you get `Widgets/Widgets/…`.
4. In Py4GW, **enable GWWB | World Recorder**. The window **GWWB — World Recorder** opens.
5. Press **Details** and check the line **Widget build … · loaded …**. The build id must match the release notes. If a gold line says the widget files were updated, disable and enable the widget.

If **Details** says **Not available on this Py4GW, recorded as unknown: …**, recording works but those values stay unknown. If the window says **This Py4GW version lacks what GWWB needs to record**, update Py4GW first.

## Record

1. Press **Start Recording**. Nothing is recorded before that.
2. Play normally: walk, travel, take portals, fight. Map changes and loading screens are handled for you: the window shows **Waiting for map**, then continues on the new map.
3. Press **Stop & Save** and wait for **Saved locally**. **Stop & Save** sits exactly where **Start Recording** was: press it only when you want to stop.

Recordings are kept in `%LOCALAPPDATA%\GWWB\sessions\py4gw-reforged\`. Other players are never recorded. See [the user guide](world-recorder-ui.md) for every state and recovery message.

## Share your recordings with the owner

Sharing is **off** until you turn it on. When it is on, each recording you save from then on is copied to the folder the owner shared with you, and your sync app sends it.

**What a shared recording contains:** positions, map ids, model ids, professions and levels of you, your party, NPCs, enemies, summons and objects every 500 ms; your skill bar, attributes and target; combat events; the UTC minute each part of the recording started; map decor snapshots; and your quest log and mission progress as numbers (quest ids, their state and the maps they name), because some quests change which enemies and decorations a map has. **It contains no character, account or guild name, no quest text, no chat and no other player.** Recordings saved before you agree are never sent.

If a new version shares more than you agreed to, sharing stops and **Details** shows the new list: agree again to continue. Recordings saved in between are never sent.

### Set it up once

1. The owner shares a folder with you, usually one folder per tester.
2. Make it appear on your computer:
   - **Google Drive:** open drive.google.com, find the folder under **Shared with me**, then choose **Organize → Add shortcut → My Drive**. With Google Drive for desktop it then appears as, for example, `G:\My Drive\GWWB tester`.
   - **OneDrive:** choose **Add shortcut to My files** on the shared folder.
   - **Dropbox:** accept the shared folder; it appears in your Dropbox folder.
3. Copy the full path of that local folder, for example by clicking the address bar in File Explorer.
4. In GWWB, open **Details → Share recordings**, paste the path in **Shared folder**, and press **Check folder**. GWWB writes and removes a small test file there.
5. Read the list of what is shared, then press **I agree: share new recordings**.

**Details** then shows **On. Recordings shared N · waiting M.** A recording waits when the folder is not reachable, for example while your sync app is closed, and is sent later.

### Pause or withdraw

- **Pause sharing** stops new copies. Recordings you save while paused are never sent, even after **Resume sharing**.
- **Withdraw shared recordings** deletes the files your computer put in the shared folder, after a confirmation. Copies the owner has already collected stay with the owner: ask the owner to delete them.

Your contributor id is 16 random characters made on your computer. It is not your account, character or computer name.

## Update

1. Disable **GWWB | World Recorder** in Py4GW. Finish or stop any recording first.
2. Check and extract the new zip exactly as in **Install**. It replaces the files in `Widgets/WorldBuilder`. Your recordings and settings in `%LOCALAPPDATA%\GWWB` are kept.
3. Enable the widget and check the build id in **Details**.

## Remove

- **The widget:** disable it in Py4GW, then delete `<Py4GW>/Widgets/WorldBuilder`.
- **Your recordings and settings:** delete `%LOCALAPPDATA%\GWWB`. Withdraw shared recordings first if you want them removed from the shared folder too.

## Feedback

Open a **Tester feedback** issue on the project's GitHub page, or send the same information to the owner directly. Include the build id from **Details**, what you did, what you expected and what happened, and the lines **Details** shows.

**Never attach** recordings, `%LOCALAPPDATA%\GWWB` files, screenshots that show your character or account name, or paths that contain your Windows user name. Recordings reach the owner only through sharing.

## Known limits of this preview

- Equipment is not readable with the current Py4GW and stays unknown.
- The skill an agent is casting and dialogues are not recorded yet. Quests are recorded but not analysed yet.
- An NPC that disappears for a moment can come back under a new track id: counts of tracks are not counts of NPCs.
- The coverage map and the mission map layer show your own recordings only.
