"""Private object storage; SQL publication is the only visibility boundary."""

import base64
import io
import zipfile
from pathlib import Path

from .config import Settings

PARTS = ("source.zip", "preview.html", "history.bundle")


def draft(config, key, files, html):
    folder = config.data_dir / key
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "preview.html").write_text(html, encoding="utf8")
    (folder / "history.bundle").write_bytes(b"")
    with zipfile.ZipFile(folder / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path, body in files.items():
            archive.writestr(path, body)
    return pack(folder)


def pack(folder: Path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as out:
        for name in PARTS:
            out.write(folder / name, name)
    return base64.b64encode(stream.getvalue()).decode("ascii")


def unpack(payload: str):
    raw = base64.b64decode(payload, validate=True)
    if len(raw) > 2760000:
        raise ValueError("Artifact exceeds transport limit")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if (
            sorted(z.namelist()) != sorted(PARTS)
            or sum(e.file_size for e in z.infolist()) > 6500000
        ):
            raise ValueError("Invalid artifact")
        return {n: z.read(n) for n in PARTS}


def store(config: Settings, key: str, payload: str):
    if not config.hosted:
        return
    from vercel.api import session
    from vercel.blob.sync import put_blob

    with session():
        put_blob(
            "versions/" + key + ".zip",
            base64.b64decode(payload, validate=True),
            access="private",
            content_type="application/zip",
        )


def load(config: Settings, key: str):
    if not config.hosted:
        return pack(config.data_dir / key)
    from vercel.api import session
    from vercel.blob.sync import get_blob

    with session():
        return base64.b64encode(get_blob("versions/" + key + ".zip", access="private").body).decode(
            "ascii"
        )


def sources(parts):
    with zipfile.ZipFile(io.BytesIO(parts["source.zip"])) as z:
        return {n: z.read(n).decode("utf8") for n in z.namelist()}


def restore_cache(config, key, payload):
    folder = config.data_dir / key
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in unpack(payload).items():
        (folder / name).write_bytes(body)
    return folder
