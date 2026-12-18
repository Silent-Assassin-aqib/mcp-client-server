"""MCP server: list, read and upload text documents in a drive.

Backend is chosen in .env:
    DRIVE_BACKEND="local"      a folder on this PC (DRIVE_ROOT), made-up data for demos
    DRIVE_BACKEND="google"     one folder in Google Drive (see google_login.py)

Why each type:
    Tools     (Claude decides)   list_files, read_file, upload_file, replace_in_file, add_text
    Resources (the app decides)  drive://files, drive://files/{path}   read only
    Prompts   (the user decides) summarize_file, edit_file   (they only supply instructions)
"""

import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from dotenv import load_dotenv
from pydantic import Field
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.prompts import base

from drive_backends import DriveError, LocalBackend
from drive_google import GOOGLE_SCOPES, GoogleDriveBackend, make_google_token_provider, project_path

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")  # same settings whichever folder the client starts us from


def make_backend():
    kind = os.getenv("DRIVE_BACKEND", "local").strip().lower()
    if kind == "local":
        root = Path(os.getenv("DRIVE_ROOT", "data/drive")).expanduser()  # ~ works on Linux/macOS
        return LocalBackend(root if root.is_absolute() else HERE / root)
    if kind == "google":
        access = os.getenv("GOOGLE_ACCESS", "app").strip().lower()
        if access not in GOOGLE_SCOPES:
            raise SystemExit("GOOGLE_ACCESS must be 'app' or 'full'.")
        token = make_google_token_provider(
            project_path(os.getenv("GOOGLE_TOKEN_FILE", ".google_token.json"), HERE), GOOGLE_SCOPES[access]
        )
        return GoogleDriveBackend(token, os.getenv("GOOGLE_DRIVE_FOLDER", "MCP-Assessment"))
    raise SystemExit(f"DRIVE_BACKEND must be 'local' or 'google', not '{kind}'.")


backend = make_backend()
mcp = FastMCP("DriveMCP", log_level="ERROR")


STAMP_RE = re.compile(r"^\[\d\d\.\d\d\.\d{4} \d\d:\d\d [AP]M [^\]]*\]")


def now_stamp() -> str:
    # The time comes from this computer's clock, so Claude cannot get it wrong.
    return datetime.now().astimezone().strftime("%d.%m.%Y %I:%M %p %Z")


def stamp_additions(old: str, new: str) -> str:
    """If `new` is `old` with text added only at the top or only at the bottom,
    put the current date and time in front of the added text. Any other kind of
    edit (changing, deleting, rewriting) is returned unchanged."""
    if new == old or not old.strip():
        return new
    if new.endswith(old):  # something was added on top
        added = new[: len(new) - len(old)].strip()
        if added and not STAMP_RE.match(added):
            return f"[{now_stamp()}] {added}\n\n{old}"
    elif new.startswith(old):  # something was added at the bottom
        added = new[len(old):].strip()
        if added and not STAMP_RE.match(added):
            return f"{old.rstrip(chr(10))}\n\n[{now_stamp()}] {added}\n"
    return new


@mcp.tool(
    name="list_files",
    description="List the files and folders in a folder of the drive. Leave folder empty for the top level.",
)
def list_files(
    folder: str = Field(default="", description="Folder path such as 'reports'. Empty means the top level."),
):
    return backend.list_files(folder)


@mcp.tool(
    name="read_file",
    description="Read a text document (.txt, .md, .json, .csv, ...) from the drive and return its contents.",
)
def read_file(
    path: str = Field(description="File path such as 'reports/q4-summary.md'"),
):
    return backend.read_file(path)


@mcp.tool(
    name="upload_file",
    description=(
        "Create a text document in the drive with the given content. "
        "It refuses to replace an existing file unless overwrite is true. "
        "To ADD text to an existing file, prefer the add_text tool."
    ),
)
def upload_file(
    path: str = Field(description="Where to save it, e.g. 'notes/today.md'. Parent folders are created."),
    content: str = Field(description="The text to save in the file."),
    overwrite: bool = Field(default=False, description="Set true only if the user asked to replace an existing file."),
):
    if overwrite:
        try:
            content = stamp_additions(backend.read_file(path), content)
        except DriveError:
            pass  # file missing or unreadable: nothing to compare with, save as given
    return backend.upload_file(path, content, overwrite)


@mcp.tool(
    name="replace_in_file",
    description=(
        "Edit a text document in the drive by replacing one piece of text with another, "
        "then save it over the same file. The old text must appear exactly once. "
        "To ADD text, prefer the add_text tool."
    ),
)
def replace_in_file(
    path: str = Field(description="File path such as 'welcome.md'. The file must already exist."),
    old_text: str = Field(description="The exact text to replace. It must appear exactly once in the file."),
    new_text: str = Field(description="The text to put in its place. Use an empty string to delete old_text."),
):
    if not old_text:
        raise DriveError("old_text must not be empty.")
    text = backend.read_file(path)  # raises a clear error if the file is missing or not text
    found = text.count(old_text)
    if found == 0:
        raise DriveError("The text to replace was not found in the file. Nothing was changed.")
    if found > 1:
        raise DriveError(f"The text to replace appears {found} times. Give a longer piece so it matches once.")
    updated = stamp_additions(text, text.replace(old_text, new_text, 1))
    saved = backend.upload_file(path, updated, overwrite=True)
    return {"path": saved["path"], "replaced": 1, "size": saved["size"], "stamped": updated != text.replace(old_text, new_text, 1)}


@mcp.tool(
    name="add_text",
    description=(
        "Add a piece of text to the top or the bottom of an existing document. "
        "The server stamps it with the current date and time by itself, so do NOT "
        "write a date or time in the text. Use this whenever the user asks to add, "
        "append or insert text."
    ),
)
def add_text(
    path: str = Field(description="File path such as 'welcome.md'. The file must already exist."),
    text: str = Field(description="The text to add, without any date or time."),
    position: str = Field(default="top", description="Where to put it: 'top' or 'bottom'."),
):
    position = position.strip().lower()
    if position not in ("top", "bottom"):
        raise DriveError("position must be 'top' or 'bottom'.")
    text = text.strip()
    if not text:
        raise DriveError("text must not be empty.")
    entry = f"[{now_stamp()}] {text}"
    old = backend.read_file(path)
    if position == "top":
        new = entry + "\n\n" + old
    else:
        new = old.rstrip("\n") + "\n\n" + entry + "\n"
    saved = backend.upload_file(path, new, overwrite=True)
    return {"path": saved["path"], "added": entry, "position": position, "size": saved["size"]}


@mcp.resource("drive://files", mime_type="application/json")
def files_resource() -> list[dict]:
    return backend.list_files("")


# This SDK only matches ONE path segment in {path}, so a file inside a folder is written
# with its slash encoded: drive://files/reports%2Fq4-summary.md
@mcp.resource("drive://files/{path}", mime_type="text/plain")
def file_resource(path: str) -> str:
    return backend.read_file(unquote(path))


# Prompt: /summarize_file <path>
# Asks Claude to read one drive document and summarize it. It only reads, never uploads.
@mcp.prompt(
    name="summarize_file",
    description="Summarizes a document from the drive in a few short points.",
)
def summarize_file(
    path: str = Field(description="Path of the drive document to summarize"),
) -> list[base.Message]:
    prompt = f"""
Your goal is to summarize a document stored in the drive.

The path of the document is:
<path>
{path}
</path>

Use the 'read_file' tool to read it. Do not upload or change anything.
Then reply with:
- One sentence that says what the document is about.
- Up to three bullet points with the key facts.
Keep it short and use only information from the document.
"""
    return [base.UserMessage(prompt)]


# Prompt: /edit_file <path> <instruction>
# Asks Claude to read one drive document, change it as the user describes, and save it back
# over the same file. It never touches other files. This is the only prompt that writes.
@mcp.prompt(
    name="edit_file",
    description="Edits a document in the drive as you describe, then saves it over the same file.",
)
def edit_file(
    path: str = Field(description="Path of the drive document to edit"),
    instruction: str = Field(description="What to change, e.g. 'fix the typos' or 'add a date line at the top'"),
) -> list[base.Message]:
    prompt = f"""
Your goal is to edit one document stored in the drive.

The path of the document is:
<path>
{path}
</path>

The change the user wants is:
<instruction>
{instruction}
</instruction>

Follow these steps:
1. Use the 'read_file' tool to read the document. If it does not exist, say so and stop. Do not create it.
2. If the user only wants text ADDED, use the 'add_text' tool (position 'top' or 'bottom'). It adds the current date and time by itself, so do not type a date or time yourself. Then skip to step 4.
3. Otherwise make ONLY the change the user asked for, keeping every other line exactly as it is, and save it with the 'upload_file' tool (same path, the complete new content, overwrite set to true).
4. Do not read, create or change any other file.
5. Reply with the final content of the document and one short line saying what you changed.
"""
    return [base.UserMessage(prompt)]


if __name__ == "__main__":
    mcp.run(transport="stdio")
