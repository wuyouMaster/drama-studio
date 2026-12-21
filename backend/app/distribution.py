"""Shared packaging for downloadable Drama Studio tools, separate from user media."""

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import HTTPException

LICENSE = Path(__file__).resolve().parents[1] / "LICENSE"


def license_notice() -> bytes:
    if LICENSE.is_symlink() or not LICENSE.is_file():
        raise HTTPException(503, "Distribution license unavailable")
    return LICENSE.read_bytes()


def archive(contents: dict[str, bytes]) -> bytes:
    # Fixed timestamps, order and permissions keep downloads reproducible.
    output = BytesIO()
    with ZipFile(output, "w") as z:
        for filename, data in sorted(contents.items()):
            info = ZipInfo(filename)
            info.create_system = 3
            info.external_attr = (0o100755 if filename.endswith(".command") else 0o100644) << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()
