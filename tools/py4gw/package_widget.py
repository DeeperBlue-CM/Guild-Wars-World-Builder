"""Build a reproducible local preview without installing or publishing it."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

SOURCE = Path(__file__).resolve().parent / "WorldBuilder"
FILES = (
    ".widget", "GWWB.py", "README.md", "plan.example.json",
    "gwwb_world/__init__.py", "gwwb_world/board.py", "gwwb_world/controller.py",
    "gwwb_world/provider.py", "gwwb_world/view.py", "gwwb_world/visit.py",
    "gwwb_world/rich_source.py", "gwwb_world/rich_validation.py", "gwwb_world/delta.py",
    "gwwb_world/rich_reforged.py", "gwwb_world/reforged_events.py", "gwwb_world/writer.py",
    "gwwb_world/reforged_names.py", "gwwb_world/reforged_equipment.py",
    "gwwb_world/reforged_conditions.py",
    "gwwb_world/profiles.py", "gwwb_world/agent_events.py", "gwwb_world/dialogue_evidence.py",
    "gwwb_world/atlas_ui/rich.js", "gwwb_world/atlas_ui/rich.css",
    "gwwb_world/recovery.py", "gwwb_world/segments.py", "gwwb_world/quality.py", "gwwb_world/coverage.py",
    "gwwb_world/atlas.py", "gwwb_world/analysis.py", "gwwb_world/gwmb.py", "gwwb_world/map_layers.py",
    "gwwb_world/kryta_export.py", "gwwb_world/atlas_ui/atlas.html",
    "gwwb_world/atlas_ui/atlas.css", "gwwb_world/atlas_ui/atlas.js", "gwwb_world/atlas_ui/review.js",
    "gwwb_world/world_schema.py", "gwwb_world/world_delta.py", "gwwb_world/world_store.py",
    "gwwb_world/world_book.py", "gwwb_world/world_recorder.py", "gwwb_world/world_reforged.py",
    "gwwb_world/world_synthetic.py", "gwwb_world/world_app.py", "gwwb_world/world_view.py",
    "gwwb_world/world_context.py", "gwwb_world/world_props.py", "gwwb_world/exploration.py",
    "gwwb_world/world_coverage.py", "gwwb_world/world_clock.py", "gwwb_world/world_overlay.py",
    "gwwb_world/world_overlay_host.py", "gwwb_world/build.py", "gwwb_world/world_share.py",
    "gwwb_world/world_progress.py",
)


# Repository files shipped beside the widget: its license and notices.
ROOT_FILES = ("LICENSE", "NOTICE.md")


def build():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for relative in ROOT_FILES:
            path = SOURCE.parents[2] / relative
            if path.resolve() != path or not path.is_file():
                raise ValueError("Invalid widget input")
            item = ZipInfo("Widgets/WorldBuilder/" + relative)
            archive.writestr(item, path.read_bytes().replace(b"\r\n", b"\n"), compress_type=ZIP_DEFLATED)
        for relative in FILES:
            path = SOURCE / relative
            if path.resolve() != path or not path.is_file():
                raise ValueError("Invalid widget input")
            data = path.read_bytes().replace(b"\r\n", b"\n")
            if relative.endswith(".py"):
                compile(data, relative, "exec")
            item = ZipInfo("Widgets/WorldBuilder/" + relative)
            archive.writestr(item, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()


def build_id(data):
    """The id the widget shows in Details once this package is loaded."""
    sys.path.insert(0, str(SOURCE / "gwwb_world"))
    try:
        from build import fingerprint
    finally:
        sys.path.pop(0)
    prefix = "Widgets/WorldBuilder/gwwb_world/"
    with ZipFile(BytesIO(data)) as archive:
        return fingerprint((name[len(prefix):], archive.read(name)) for name in archive.namelist()
                           if name.startswith(prefix) and name.endswith(".py") and "/" not in name[len(prefix):])


if __name__ == "__main__":
    data = build()
    digest = sha256(data).hexdigest()
    directory = SOURCE.parents[2] / ".local"
    directory.mkdir(exist_ok=True)
    target = directory / f"GWWB-Reforged-{digest[:12]}.zip"
    if not target.exists():
        with target.open("xb") as file:
            file.write(data)
    if target.read_bytes() != data:
        raise SystemExit("Package conflict")
    print(target)
    print("SHA-256", digest)
    print("Widget build", build_id(data))
