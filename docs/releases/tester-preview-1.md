# GWWB — World Recorder · tester preview 1

**For 3 to 5 invited testers.** Read the [tester guide](../tester-guide.md) first, including the account notice.

## Package

| | |
| --- | --- |
| File | `GWWB-Reforged-5857f20398b9.zip` |
| SHA-256 | `5857f20398b964652f9ac91d258a4ab2995ab9ea6dc07dc0a3fe8d45a22cac1e` |
| Widget build shown in **Details** | `09a695c9391f` |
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
- **Quest log and mission progress** beside each part of a recording, as numbers, to learn which quests change a map ([ADR 0007](../adr/0007-quest-and-story-progress.md)).
- **Simpler window:** status, one button and the counts around you; diagnostics moved to **Details → Technical details**.
- **Opt-in sharing** of new recordings with the owner through a synced cloud folder, with pause and withdrawal ([ADR 0006](../adr/0006-shared-folder-contributions.md)).

## Known limits

- Tried on one computer and one Py4GW version only. Sharing has been tested with local folders, not yet through a real cloud sync.
- Equipment, the skill being cast and dialogues are not recorded. Quest effects on maps are recorded but not analysed yet.
- Track counts are not NPC counts: an NPC that disappears briefly can return under a new track id.
- Long sessions, disk use and drawing cost of the map layer are still being measured.

## What testers are asked to check

1. Install, then confirm the build id in **Details**.
2. Record at least once across a map change, then **Stop & Save**.
3. Set up sharing and confirm **Recordings shared 1** after a save.
4. Report what happened with the **Tester feedback** issue form, without recordings.
