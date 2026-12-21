# GWWB — World Recorder · tester preview 1

**For 3 to 5 invited testers.** Read the [tester guide](../tester-guide.md) first, including the account notice.

## Package

| | |
| --- | --- |
| File | `GWWB-Reforged-1b08ba2874e6.zip` |
| SHA-256 | `1b08ba2874e61e1b97c3e7528c66d1fa5f02736b74a08649622a13696187625a` |
| Widget build shown in **Details** | `567bb914514b` |
| Tested with | Py4GW Reforged as of 9 December 2026, Windows 11, one computer |
| License | [MIT](../../LICENSE), see [NOTICE.md](../../NOTICE.md) |

The owner sends the zip directly. Check its SHA-256 before installing. The package contains only the widget's Python files, its license and notices: no Py4GW library, game file, key or recording.

## What is in this preview

- **One recording for everything around you:** your character, party, NPCs, enemies, summons, objects and combat events every 500 ms, across map changes and loading screens.
- **Recovery:** an interrupted recording is recovered at the next start.
- **Coverage Map** and a mission map layer showing where you have recorded.
- **Festival context:** festival versions of towns are kept apart from the regular population.
- **Incomplete host reads are skipped**, so tracks no longer split after a map load.
- **Widget build line** in **Details**, with a warning when the files on disk changed since loading.
- **Start-up check:** a Py4GW that lacks what GWWB needs says so; missing optional features are listed in **Details** and recorded as unknown.
- **Opt-in sharing** of new recordings with the owner through a synced cloud folder, with pause and withdrawal ([ADR 0006](../adr/0006-shared-folder-contributions.md)).

## Known limits

- Tried on one computer and one Py4GW version only. Sharing has been tested with local folders, not yet through a real cloud sync.
- Equipment, the skill being cast, dialogues and quests are not recorded.
- Track counts are not NPC counts: an NPC that disappears briefly can return under a new track id.
- Long sessions, disk use and drawing cost of the map layer are still being measured.

## What testers are asked to check

1. Install, then confirm the build id in **Details**.
2. Record at least once across a map change, then **Stop & Save**.
3. Set up sharing and confirm **Recordings shared 1** after a save.
4. Report what happened with the **Tester feedback** issue form, without recordings.
