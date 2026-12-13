"""Reproducible, inert GWWB pilot kit. Never install or activate the widget."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import package_widget


def build():
    here = Path(__file__).resolve().parent
    output = BytesIO()
    with ZipFile(BytesIO(package_widget.build())) as widget, ZipFile(output, "w") as archive:
        for name in widget.namelist():
            archive.writestr(ZipInfo(name), widget.read(name), compress_type=ZIP_DEFLATED)
        for name in ("pilot.py", "check_reforged.py", "PILOTE.md"):
            path = here / name
            if path.resolve() != path or not path.is_file():
                raise ValueError("Invalid pilot input")
            data = path.read_bytes().replace(b"\r\n", b"\n")
            if name.endswith(".py"):
                compile(data, name, "exec")
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return output.getvalue()


if __name__ == "__main__":
    data = build()
    digest = sha256(data).hexdigest()
    directory = Path(__file__).resolve().parents[2] / ".local"
    directory.mkdir(exist_ok=True)
    target = directory / f"GWWB-Pilote-{digest[:12]}.zip"
    if not target.exists():
        with target.open("xb") as file:
            file.write(data)
    if target.read_bytes() != data:
        raise SystemExit("Package conflict")
    print(target)
    print("SHA-256", digest)
