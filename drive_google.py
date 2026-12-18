"""Google Drive backend for drive_server.py (Drive API v3 over HTTPS).

Same three methods as the other backends:
    list_files(folder), read_file(path), upload_file(path, content, overwrite)

Safety:
- It works inside ONE folder of My Drive (GOOGLE_DRIVE_FOLDER). Drive finds files by id, not by
  path, so every path is walked down from that folder's id and can never leave it.
- GOOGLE_ACCESS="app" (default) uses the drive.file permission: the app can only see files and
  folders it created itself. GOOGLE_ACCESS="full" uses the full drive permission (broad: use only
  with a test account and made-up files).
- Only small text files can be read or written. Google Docs are exported as plain text and
  Google Sheets as CSV when read.
"""

import json
import uuid
from pathlib import Path

import httpx

from drive_backends import (
    MAX_READ_BYTES, DriveError, check_upload, clean_path, decode_text, require_text_name, save_private,
)

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
EXPORTS = {  # Google-native files have no bytes of their own; they must be exported
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
}
GOOGLE_SCOPES = {
    "app": ["https://www.googleapis.com/auth/drive.file"],
    "full": ["https://www.googleapis.com/auth/drive"],
}
FIELDS = "id,name,mimeType,size,modifiedTime"


def project_path(value: str, here: Path) -> Path:
    """A path from .env: '~' works, and a relative path is relative to the project folder."""
    p = Path(value).expanduser()
    return p if p.is_absolute() else here / p


def _q(name: str) -> str:
    """Escape a name for a Drive query string."""
    return name.replace("\\", "\\\\").replace("'", "\\'")


class GoogleDriveBackend:
    name = "google"

    def __init__(self, get_token, base_folder: str, client: httpx.Client | None = None):
        self.base = clean_path(base_folder)
        if not self.base:
            raise DriveError("GOOGLE_DRIVE_FOLDER must name a folder, so the server cannot reach the whole drive.")
        self.get_token = get_token
        self.http = client or httpx.Client(timeout=30, follow_redirects=True)
        self._base_id: str | None = None

    # ----- HTTP -----

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {self.get_token()}"}
        try:
            r = self.http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as e:
            raise DriveError(f"Could not reach Google Drive ({type(e).__name__}).") from None
        if r.status_code >= 400:
            raise DriveError(self._explain(r))
        return r

    @staticmethod
    def _explain(r: httpx.Response) -> str:
        try:
            reason = r.json()["error"]["errors"][0]["reason"]
        except Exception:
            reason = ""
        if r.status_code == 401:
            return "Google refused the sign-in token. Sign in again with: uv run google_login.py"
        if reason == "accessNotConfigured":
            return "The Google Drive API is not enabled in your Google Cloud project."
        if reason in ("insufficientPermissions", "insufficientScopes", "forbidden"):
            return ("Google says this app lacks permission. Check GOOGLE_ACCESS in .env, "
                    "then sign in again with: uv run google_login.py")
        if reason in ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded") or r.status_code == 429:
            return "Google Drive rate limit reached. Try again in a moment."
        if r.status_code == 404:
            return "Not found on Google Drive."
        return f"Google Drive returned an error (HTTP {r.status_code}{', ' + reason if reason else ''})."

    # ----- finding things by name -----

    def _find(self, name: str, parent_id: str, folders_only: bool = False) -> list[dict]:
        q = f"name = '{_q(name)}' and '{parent_id}' in parents and trashed = false"
        if folders_only:
            q += f" and mimeType = '{FOLDER}'"
        r = self._request("GET", f"{API}/files", params={
            "q": q, "fields": f"files({FIELDS})", "pageSize": "10", "orderBy": "createdTime"})
        return r.json().get("files", [])

    def _make_folder(self, name: str, parent_id: str) -> str:
        r = self._request("POST", f"{API}/files", params={"fields": "id"},
                          json={"name": name, "mimeType": FOLDER, "parents": [parent_id]})
        return r.json()["id"]

    def _walk(self, segments: list[str], start_id: str, create: bool, label: str) -> str:
        current = start_id
        for seg in segments:
            found = self._find(seg, current, folders_only=True)
            if found:
                current = found[0]["id"]
            elif create:
                current = self._make_folder(seg, current)
            else:
                raise DriveError(f"Folder not found: '{label or '/'}'.")
        return current

    def _base_folder_id(self) -> str:
        if self._base_id is None:
            self._base_id = self._walk(self.base.split("/"), "root", create=True, label=self.base)
        return self._base_id

    def _folder_id(self, folder: str, create: bool = False) -> str:
        rel = clean_path(folder)
        return self._walk([s for s in rel.split("/") if s], self._base_folder_id(), create, rel)

    def _file(self, path: str) -> dict:
        rel = clean_path(path)
        if not rel:
            raise DriveError("Give a file path.")
        *parents, name = rel.split("/")
        parent_id = self._walk(parents, self._base_folder_id(), create=False, label="/".join(parents))
        found = self._find(name, parent_id)
        if not found:
            raise DriveError(f"File not found: '{rel}'.")
        if found[0]["mimeType"] == FOLDER:
            raise DriveError(f"'{rel}' is a folder.")
        return found[0]

    # ----- the three operations -----

    def list_files(self, folder: str = "") -> list[dict]:
        folder_id = self._folder_id(folder)
        r = self._request("GET", f"{API}/files", params={
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": f"files({FIELDS})", "pageSize": "200", "orderBy": "folder,name"})
        items = []
        for f in r.json().get("files", []):
            is_folder = f["mimeType"] == FOLDER
            size = f.get("size")
            items.append({
                "name": f["name"],
                "type": "folder" if is_folder else "file",
                "size": None if is_folder or size is None else int(size),
                "modified": f.get("modifiedTime"),
            })
        return items

    def read_file(self, path: str) -> str:
        f = self._file(path)
        if f["mimeType"] in EXPORTS:  # Google Doc / Sheet: no extension needed
            r = self._request("GET", f"{API}/files/{f['id']}/export", params={"mimeType": EXPORTS[f["mimeType"]]})
            return decode_text(r.content)
        require_text_name(f["name"])
        if int(f.get("size") or 0) > MAX_READ_BYTES:
            raise DriveError(f"File is too large to read ({f['size']} bytes, limit {MAX_READ_BYTES}).")
        return decode_text(self._request("GET", f"{API}/files/{f['id']}", params={"alt": "media"}).content)

    def upload_file(self, path: str, content: str, overwrite: bool = False) -> dict:
        rel = check_upload(path, content)
        *parents, name = rel.split("/")
        parent_id = self._walk(parents, self._base_folder_id(), create=True, label="/".join(parents))
        data = content.encode("utf-8")

        existing = [f for f in self._find(name, parent_id)]
        if existing and existing[0]["mimeType"] == FOLDER:
            raise DriveError(f"'{rel}' is a folder.")
        if existing and not overwrite:
            raise DriveError(f"'{rel}' already exists. Set overwrite=true to replace it.")

        fields = "id,name,size,webViewLink"
        if existing:  # replace the content of the same file (keeps its id and link)
            r = self._request("PATCH", f"{UPLOAD}/files/{existing[0]['id']}",
                              params={"uploadType": "media", "fields": fields},
                              content=data, headers={"Content-Type": "text/plain; charset=utf-8"})
        else:
            boundary = "mcpdrive" + uuid.uuid4().hex
            meta = json.dumps({"name": name, "parents": [parent_id]})
            body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                    f"--{boundary}\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n").encode() \
                   + data + f"\r\n--{boundary}--".encode()
            r = self._request("POST", f"{UPLOAD}/files", params={"uploadType": "multipart", "fields": fields},
                              content=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"})
        item = r.json()
        size = item.get("size")
        return {"path": rel, "size": int(size) if size is not None else len(data), "web_url": item.get("webViewLink")}


def make_google_token_provider(token_file: Path, scopes: list[str]):
    """Return get_token(). It reuses and refreshes the sign-in saved by google_login.py.
    It never opens a browser and never sees your Google password."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    def get_token() -> str:
        if not token_file.exists():
            raise DriveError("Not signed in to Google Drive. Run: uv run google_login.py")
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)
        if not creds.valid:
            if not creds.refresh_token:
                raise DriveError("Google sign-in expired. Run: uv run google_login.py")
            try:
                creds.refresh(Request())
            except RefreshError:
                raise DriveError("Google sign-in expired or was revoked. Run: uv run google_login.py") from None
            save_private(token_file, creds.to_json())
        return creds.token

    return get_token
