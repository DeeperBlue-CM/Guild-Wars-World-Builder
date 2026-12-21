# Collecting tester recordings

How the GWWB owner receives tester recordings through shared cloud folders ([ADR 0006](adr/0006-shared-folder-contributions.md)). Testers follow the [tester guide](tester-guide.md).

## Set up the storage once

1. **Use a dedicated account** for GWWB storage, for example a free Google account with a neutral name. Do not use an organisation or work drive: sharing shows the folder owner's address to every tester, and organisation rules, audits and administrators would then cover game data and the testers' addresses.
2. Install the sync app of that account on your computer (Google Drive for desktop, OneDrive or Dropbox).
3. Create one parent folder, for example `GWWB testers`, and **one subfolder per tester** inside it.
4. Share each subfolder **with its tester only**, with edit rights. A tester then sees and can delete only their own recordings.

## Collect

Run from the repository root, with the local path of the parent folder:

```powershell
python -B tools/py4gw/collect_shared.py --from "G:\My Drive\GWWB testers"
```

- It finds every `gwwb-share-v1/<contributor>/` folder up to four levels below the folder given.
- Every file is untrusted. Each one is copied to a local staging folder and checked there: content hash, seal and segments for a recording, format for decor and clock files, which must belong to an accepted recording. Links and junctions are never followed. Oversized files are refused.
- Accepted files go to `%LOCALAPPDATA%\GWWB\contributions\<contributor>\py4gw-reforged\`, read-only, kept apart from your own recordings. Running it again only adds what is new. A different file under a name already collected is reported as a conflict and never replaces it.
- It never writes to, moves or deletes anything in the shared folders. It prints counts only.

Then check quality:

```powershell
python -B tools/py4gw/session_audit.py --contributions
```

## Your duties as the receiver

- Keep the collected recordings private: never in Git, issues, public tests or external services. They stay in `%LOCALAPPDATA%\GWWB\contributions`.
- When a tester asks for deletion, delete their folder under `contributions` and their shared subfolder. Each tester's folder name under `contributions` is the contributor id shown in their shared folder path.
- When a tester leaves, stop sharing their subfolder.

## Map contributor ids to testers

The contributor id is random. To know who is who, note which shared subfolder holds which `gwwb-share-v1/<contributor>` folder, and keep that note private.
