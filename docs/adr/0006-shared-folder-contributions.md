# ADR 0006 · Tester recordings through a shared cloud folder

**Status:** accepted by the owner (transport chosen 21 December 2026: shared cloud folder; a dedicated storage account, not an organisation drive) · **Date:** 21 December 2026 · **Base:** `d26ed86` · **Related:** [ADR 0001](0001-unified-world-session.md), [ADR 0005](0005-incomplete-host-reads.md), [world-session.md](../world-session.md), [roadmap R5](../roadmap.md)

## Context

The tester preview needs the owner to receive tester recordings without asking each tester to send files by hand. The project uses no paid service and runs no server. Recordings are private by default and never leave the computer today.

A tester already runs a cloud client that syncs a local folder (Google Drive for desktop, OneDrive or Dropbox). If the owner shares one folder with each tester, a file written in that local folder reaches the owner without any GWWB network code.

## Decision

1. **Off by default, on by an explicit choice.**
   - In **Details → Share recordings**, the tester pastes the path of the synced folder the owner shared with them, then presses **Check folder**.
   - GWWB writes and deletes a probe file there. A missing, unwritable or linked folder, or one inside the GWWB data folder, is refused with a fixed message.
   - The widget then lists what a recording contains. Sharing starts only when the tester presses **I agree: share new recordings**.
   - The choice is stored in `%LOCALAPPDATA%/GWWB/share.json`: folder, a random contributor id, the consent text version and the recordings that existed at that moment.
   - When a shared recording starts to hold more, the consent version rises. Version 2 adds the quest log and mission progress ([ADR 0007](0007-quest-and-story-progress.md)). An older agreement stops sharing until the tester reads the new list and agrees again; recordings saved in between stay private.
2. **New recordings only.** Recordings saved before the agreement are never sent. Every complete or partial recording sealed after it is copied once, with its decor snapshots and span clocks.
3. **Layout and copy rules.**
   - Files go to `<folder>/gwwb-share-v1/<contributor>/` with `sessions/`, `maps/` and `clock/`. They keep their content-hash names and bytes. A manifest and its segments share one folder, as on the tester's computer.
   - The contributor id is 16 random hex digits made on the computer. It is not derived from the account, character, machine or user name.
   - Each file is written under a temporary name, flushed, renamed, then read back and compared with its hash. A file is marked sent only after that check.
   - Copies run on a background thread: at widget start, after each save, and every 5 minutes while files wait. A failure keeps the files waiting. Recording never waits for sharing.
4. **Never shared:** `owner.key`, `settings.json`, `recorder.json`, `share.json`, the journal, the map-layer cache, reports, the legacy visit notebook and the Wintersday archive.
5. **Pause and withdraw.**
   - **Pause sharing** stops new copies. Nothing already sent is touched.
   - **Withdraw shared recordings** deletes, from the shared folder, only the files this computer wrote there and recorded as sent. It reports how many it removed. It cannot remove copies the owner has already collected: the widget says so and asks the tester to contact the owner.
6. **Owner side.** `tools/py4gw/collect_shared.py --from <shared root>` reads every contributor folder as untrusted input:
   - It copies candidate files, size-limited and never links, into a local staging folder and validates them there with the existing readers: content hash, seal and segments for sessions, format for decor and clock files, and that each decor or clock file names an accepted session.
   - Accepted files go to `%LOCALAPPDATA%/GWWB/contributions/<contributor>/py4gw-reforged/{saved,partial,maps,clock}`, read-only. Existing identical files are skipped. A different file under an existing name is a conflict and is never overwritten.
   - It prints counts only and writes nothing to the shared folder.

## What a shared recording contains

Told to the tester before agreeing, and in the tester guide:

- Positions, map ids and instance uptimes of the tester's character, party, NPCs, enemies, summons and objects, sampled every 500 ms.
- Model ids, professions and levels as the game reports them, the tester's own skill bar, attributes and target, and combat events.
- The UTC minute when each part of the recording started, and map decor snapshots.
- No character, account or guild name, no chat and no other player. The legacy notebook's local names are not part of world recordings.

## Alternatives

| Option | For | Against | Verdict |
| --- | --- | --- | --- |
| A. Shared cloud folder (chosen) | Automatic, free, no server or GWWB network code. Per-tester folders keep testers apart | Depends on the tester's sync client. The folder owner's address is visible to testers | Accepted |
| B. One-click export the tester sends | Simplest, nothing automatic | Manual step per recording, easy to forget | Kept as a fallback: the folder copy can be zipped by hand |
| C. Owner-hosted upload server | Fully automatic, central validation | Hosting, security, abuse limits and maintenance. Not free in time | Rejected for the preview |
| D. GitHub issues or releases | Free | Public by design | Rejected |

## Consequences

- The tester's sync client, not GWWB, sends the data. Its account and the folder owner's sharing settings apply.
- A dedicated storage account for the owner keeps the testers' and owner's addresses out of any organisation directory, and one subfolder per tester keeps testers from reading or deleting each other's files.
- A tester can stop at any time. Withdrawal is best effort once the owner has collected.
- Contributions are kept apart from the owner's own recordings. The coverage, population and audit tools read them only when pointed at that folder.

## Tests

SYN-SHARE-01 (`test_world_share.py`) and SYN-COLLECT-01 (`test_collect_shared.py`), on invented sessions in temporary folders: consent gate, pre-consent recordings left out, copy verification, retry after a failure, pause, withdrawal limited to sent files, untrusted input (wrong hash, unknown file, link, oversize, orphan decor, conflict), and output holding counts only.

## Privacy review checklist

- [x] Nothing leaves the computer before an explicit agreement, and only to the folder the tester chose.
- [x] The contributor id is random and local.
- [x] No path, name or session id is printed by the collector. The widget shows the chosen folder only in its own input field.
- [x] Withdrawal deletes only files this computer wrote and recorded.
- [x] The collector never writes to the shared folder and never follows links.
