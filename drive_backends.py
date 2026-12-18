"""Shared helpers and the local-folder backend for drive_server.py.

Every backend (this one and drive_google.py) has the same three methods, so the MCP
server does not care where the files live:

    list_files(folder)                       -> list of dicts
    read_file(path)                          -> text
    upload_file(path, content, overwrite)    -> dict

- LocalBackend:       a folder on this PC. Safe for demos and tests (made-up data only).
- GoogleDriveBackend: Google Drive, in drive_google.py. It can only reach ONE folder.

Safety rules that apply to every backend:
- Paths are relative and may not contain "..", so nothing outside the root is reachable.
- Only small text files can be read or written (no .exe, .ps1, binaries, ...).
"""

import os
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

TEXT_EXTENSIONS = {".txt", ".md", ".json", ".csv", ".log", ".yaml", ".yml", ".xml", ".html"}
MAX_READ_BYTES = 200_000
MAX_UPLOAD_BYTES = 1_000_000



class DriveError(Exception):
    """A problem the user (or Claude) can understand. The message is safe to show."""


def clean_path(path: str) -> str:
    """Normalise a relative path to 'a/b/c.txt' and refuse anything that could escape."""
    parts = [p for p in path.replace("\\", "/").split("/") if p.strip() not in ("", ".")]
    if any(p.strip() == ".." for p in parts):
        raise DriveError("A path may not contain '..'.")
    if any(":" in p for p in parts):
        raise DriveError("A path may not contain ':'.")
    return "/".join(p.strip() for p in parts)


def require_text_name(path: str) -> None:
    ext = PurePosixPath(path).suffix.lower()
    if ext not in TEXT_EXTENSIONS:
        allowed = ", ".join(sorted(TEXT_EXTENSIONS))
        raise DriveError(f"Only text files are supported ({allowed}); '{ext or 'no extension'}' is not.")


def decode_text(data: bytes) -> str:
    if len(data) > MAX_READ_BYTES:
        raise DriveError(f"File is too large to read ({len(data)} bytes, limit {MAX_READ_BYTES}).")
    try:
        # utf-8-sig drops the invisible BOM that Notepad and PowerShell add to the start of files
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DriveError("File is not valid UTF-8 text.") from None


def check_upload(path: str, content: str) -> str:
    rel = clean_path(path)
    if not rel:
        raise DriveError("Give a file name, e.g. 'notes/today.md'.")
    require_text_name(rel)
    if len(content.encode("utf-8")) > MAX_UPLOAD_BYTES:
        raise DriveError(f"Content is too large to upload (limit {MAX_UPLOAD_BYTES} bytes).")
    return rel


class LocalBackend:
    name = "local"

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, path: str) -> Path:
        full = (self.root / clean_path(path)).resolve()
        if full != self.root and self.root not in full.parents:
            raise DriveError("That path is outside the drive folder.")
        return full

    def list_files(self, folder: str = "") -> list[dict]:
        directory = self._resolve(folder)
        if not directory.is_dir():
            raise DriveError(f"Folder not found: '{folder or '/'}'.")
        items = []
        for p in sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            st = p.stat()
            items.append({
                "name": p.name,
                "type": "folder" if p.is_dir() else "file",
                "size": None if p.is_dir() else st.st_size,
                "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
            })
        return items

    def read_file(self, path: str) -> str:
        require_text_name(path)
        f = self._resolve(path)
        if not f.is_file():
            raise DriveError(f"File not found: '{path}'.")
        return decode_text(f.read_bytes())

    def upload_file(self, path: str, content: str, overwrite: bool = False) -> dict:
        rel = check_upload(path, content)
        f = self._resolve(rel)
        if f.is_dir():
            raise DriveError(f"'{rel}' is a folder.")
        existed = f.exists()
        if existed and not overwrite:
            raise DriveError(f"'{rel}' already exists. Set overwrite=true to replace it.")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content.encode("utf-8"))
        return {"path": rel, "size": f.stat().st_size, "replaced": existed}


def save_private(path: Path, text: str) -> None:
    """Write a file that only the current user can read (mode 600 on Linux and macOS).
    On Windows the mode is ignored; the file stays in your user profile."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        os.chmod(path, 0o600)  # also fixes the mode of a file that already existed
    except OSError:
        pass
