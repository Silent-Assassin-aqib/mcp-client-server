# MCP Chat and Google Drive MCP Server

MCP Chat is a command-line interface application that enables interactive chat capabilities with
Claude. The application supports document retrieval, command-based prompts, and extensible tool
integrations via the MCP (Model Context Protocol) architecture.

Claude can be reached in two ways:

- through the **Claude Code CLI**, using your Claude Code sign-in (default, no API key needed), or
- through the **Anthropic API**, using an API key.

On top of the course project, this repository adds my own MCP server for T4: a **Google Drive
server** (`drive_server.py`) that lets Claude keep a team's shared notes in one Google Drive
folder.

| Task | What it is | Main file |
|---|---|---|
| T1 | Server with two tools that read and edit data | `mcp_server.py` |
| T2 | Client that connects to the server and calls its tools | `mcp_client.py` |
| T3 | Two resources and two prompts, in the server and the client | `mcp_server.py`, `mcp_client.py` |
| **T4** | **My own use case: the Google Drive server, connected to Claude** | `drive_server.py` |

## Prerequisites

- Python 3.10 to 3.13
- One of these:
  - [Claude Code](https://claude.com/claude-code) installed and signed in (default), or
  - an Anthropic API key
- For the Drive server (T4): a Google account (a personal Gmail works best)

## Setup

### Step 1: Configure the environment variables

1. Copy the example settings file:

```powershell
copy .env.example .env
```

2. Open `.env` and choose how the app reaches Claude:

```
# Option A (default): Claude Code CLI, no API key
CLAUDE_BACKEND="cli"
CLAUDE_MODEL="claude-sonnet-5-5"
ANTHROPIC_API_KEY=""

# Option B: Anthropic API
# CLAUDE_BACKEND="api"
# CLAUDE_MODEL="claude-sonnet-5-5"
# ANTHROPIC_API_KEY=""   # Enter your Anthropic API secret key
```

3. For the Drive server (T4), set the backend to Google Drive:

```
DRIVE_BACKEND="google"
```

Google sign-in is set up once; see [T4: Set up Google Drive](#set-up-google-drive). The
course server (T1–T3) does not need it.

#### Using Claude Code instead of an API key

The course chat app called the Anthropic API and needed `ANTHROPIC_API_KEY`. This project adds a
second backend, `core/claude_cli.py`, that sends each turn to the Claude Code CLI instead, so it
uses your Claude Code sign-in and no key is needed.

1. Install Claude Code (needs Node.js), then sign in once:
   ```powershell
   npm install -g @anthropic-ai/claude-code
   claude
   ```
   In Claude Code, type `/login`, sign in in the browser, then type `/exit`.
2. Check that the CLI answers from a script:
   ```powershell
   claude -p "Say hello"
   ```
3. In `.env`, keep `CLAUDE_BACKEND="cli"` and leave `ANTHROPIC_API_KEY` empty.

How it works, for each turn of the chat:

1. `ClaudeCLI` writes the conversation and the servers' tool list into one text prompt, with an
   instruction to request tools in a fixed `<tool_calls>[...]</tool_calls>` JSON format.
2. It runs `claude -p --output-format json` with that prompt. Claude Code's own tools and MCP
   servers are turned off (`--tools ""`, `--strict-mcp-config`), so Claude cannot touch your files
   through Claude Code; it can only ask the app.
3. If the reply contains a tool request, `ClaudeCLI` turns it into the same `tool_use` block the
   API returns. The chat app then calls the tool on the MCP server through its MCP client, as it
   would with the API, and sends the result back in the next turn.

`main.py` and the chat loop do not change: both backends have the same methods. To switch to the
API, set `CLAUDE_BACKEND="api"` and put a key in `ANTHROPIC_API_KEY`.

Limits of the CLI backend:

- Each turn starts a new `claude` process, so a reply takes a few seconds longer than with the API.
- `temperature`, stop sequences and extended thinking are not passed to the CLI.
- Tool requests depend on Claude following the text format. A smaller model sometimes replies
  "Done!" without asking for a tool, which is why `CLAUDE_MODEL="claude-sonnet-5-5"` is
  recommended.
- If `claude` is not found, the app stops with a message saying to install Claude Code or set
  `CLAUDE_BACKEND=api`.

### Step 2: Install dependencies

#### Option 1: Setup with uv (Recommended)

[uv](https://github.com/astral-sh/uv) is a fast Python package installer and resolver.

1. Install uv, if not already installed:

```bash
pip install uv
```

2. Create and activate a virtual environment:

```bash
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

3. Install dependencies:

```bash
uv pip install -e .
```

(`uv sync` does the same in one step.)

4. Run the project

```bash
uv run main.py                     # course document server only
uv run main.py drive_server.py     # plus the Google Drive server (T4)
```

#### Option 2: Setup without uv

1. Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

2. Install dependencies, and set `USE_UV=0` in the `.env` file:

```bash
pip install "anthropic<1" python-dotenv prompt-toolkit "mcp[cli]>=1.8.0,<2" "certifi==2026.10.18" google-auth-oauthlib
```

3. Run the project

```bash
python main.py
```

Servers named on the command line, such as `drive_server.py`, are always started with
`uv run`, so T4 still needs uv installed.

## Usage

### Basic Interaction

Simply type your message and press Enter to chat with the model.

Every time Claude uses a tool, the app prints a line such as:

```
[tool] read_doc_contents {"doc_id": "report.pdf"} -> ok
```

so you can see that Claude really called the server and did not just say it did.

### Document Retrieval

Use the @ symbol followed by a document ID to include document content in your query:

```
> Tell me about @deposition.md
```

Leave a space before punctuation (`@report.pdf ?`), or the document is not found.

### Commands

Use the / prefix to execute commands defined in the MCP server:

```
> /format deposition.md
```

Commands will auto-complete when you press Tab. Press Space (not Enter) to pick the document.

The `@` documents and `/` commands come from the course server, `mcp_server.py`. The Drive
server's tools are used by asking in plain language (see [T4](#t4-google-drive-server-connected-to-claude)).

## Development

### Adding New Documents

Edit the `mcp_server.py` file to add new documents to the `docs` dictionary.

### Implementing MCP Features

The course TODOs are complete:

1. `mcp_server.py`: tools (T1), resources and prompts (T3)
2. `mcp_client.py`: `list_tools`, `call_tool` (T2), `read_resource`, `list_prompts`, `get_prompt` (T3)

### Linting and Typing Check

There are no lint or type checks implemented.

---

## T1: Tools

`mcp_server.py` has two tools on an in-memory set of documents:

- `read_doc_contents(doc_id)` returns a document's text.
- `edit_document(doc_id, old_str, new_str)` replaces text in a document.

### Run it

```powershell
uv run mcp dev mcp_server.py
```

In the Inspector, open **Tools** and run each one. A wrong `doc_id`, such as `nope.txt`, gives
`Doc with id nope.txt not found`.

---

## T2: MCP client

In `mcp_client.py`, two client methods were implemented:

- `list_tools()` asks the server which tools it has.
- `call_tool(name, input)` runs one tool on the server and returns the result.

The test code at the bottom now prints the tool list. On Windows it also waits half a second
before exiting, which hides a harmless `I/O operation on closed pipe` message.

### Run it

```powershell
uv run mcp_client.py
```

Expected: a list with the tools `read_doc_contents` and `edit_document`.

To test `call_tool`, add this inside `main()`:

```python
r = await client.call_tool("read_doc_contents", {"doc_id": "report.pdf"})
print(r.content[0].text)   # The report details the state of a 20m condenser tower.
```

A wrong input, such as `doc_id` = `nope.txt`, returns `isError=True` with a "not found" message.

---

## T3: Resources and a prompt

**Server** (`mcp_server.py`)

| Type | Name | What it does |
|---|---|---|
| Resource | `docs://documents` | Returns the list of document ids (JSON) |
| Resource | `docs://documents/{doc_id}` | Returns the text of one document |
| Prompt | `format` | Ready-made instruction: rewrite a document in Markdown |
| Prompt | `summarize` | Ready-made instruction: summarize a document in a few points (read only) |

**Client** (`mcp_client.py`) - the last three methods:

- `read_resource(uri)` reads a resource. JSON is parsed into a Python object, anything else comes back as text.
- `list_prompts()` lists the server's prompts.
- `get_prompt(name, args)` returns a prompt with its arguments filled in, e.g. `{"doc_id": "plan.md"}`.

### Try it

```powershell
uv run mcp dev mcp_server.py     # Inspector: Resources and Prompts tabs
uv run main.py
```

- `Tell me about @report.pdf` puts the document into the prompt, with no tool call.
  Leave a space before punctuation (`@report.pdf ?`), or the document is not found.
- `/format plan.md` runs the `format` prompt. Press Space (not Enter) to pick the document.
- `/summarize report.pdf` runs the `summarize` prompt the same way.

---

## T4: Google Drive server, connected to Claude

### The use case

Teams keep notes, meeting minutes and daily reports in shared documents. This server lets a
person ask Claude in plain language to work with those documents:

- "What files are in our folder?"
- "Summarize `meeting_notes.txt` in three bullet points."
- "Add a line to the bottom of `welcome.md`." (the server adds the date and time)
- "Change the status in `plan.md` from draft to final."

Claude can list, read, create and edit text documents in **one Google Drive folder**
(`MCP-Assessment`). Every line it adds gets a date and time stamp made by the server. It cannot
see any other folder, delete anything, or overwrite a file unless told to. Claude never touches
Google Drive directly: it asks the MCP server, and the server decides what is allowed.

### How it works

```
You  ->  chat app (main.py)  ->  Claude
                |
                | MCP over stdio
                v
          drive_server.py  ->  safety rules  ->  Google Drive folder "MCP-Assessment"
          (tools, resources,   (drive_backends.py)  (drive_google.py)
           prompts)
```

1. You type a request. The chat app sends it to Claude, together with the list of tools the
   server offers.
2. Claude decides to call a tool, for example `add_text`, and the chat app forwards the call to
   `drive_server.py`. The terminal prints a line such as `[tool] add_text {...} -> ok`.
3. The server checks the path and size rules, adds the time stamp, and asks the Google Drive
   backend to do the work.
4. The result goes back to Claude, which tells you what happened.

| File | Role |
|---|---|
| `drive_server.py` | The MCP server: the tools, resources and prompts, and the time stamp |
| `drive_backends.py` | The safety rules for every path and file |
| `drive_google.py` | The Google Drive backend, locked to one folder |
| `google_login.py` | One-time Google sign-in that saves a token |
| `main.py`, `core/` | The chat app that connects Claude to the server |
| `core/claude_cli.py` | The Claude Code backend, so no API key is needed |

### What the server offers, and why

**Tools** (Claude decides when to use them; they may change data)

| Tool | Inputs | What it does | Why it is a tool |
|---|---|---|---|
| `list_files` | `folder` (empty = top level) | Lists the files and folders in a folder | Claude decides when it needs to look |
| `read_file` | `path` | Returns the text of one document | Claude must read files itself in the middle of a task |
| `upload_file` | `path`, `content`, `overwrite` | Creates a document; replaces one only if `overwrite` is true | It creates or replaces data, so it must be a tool |
| `replace_in_file` | `path`, `old_text`, `new_text` | Replaces one piece of text | A small exact edit: the old text must appear exactly once, so nothing else changes |
| `add_text` | `path`, `text`, `position` (`top` or `bottom`) | Adds text with a time stamp | The most common edit; the server makes the time stamp, so Claude cannot get the date wrong |

**Resources** (the app decides when to load them; read only)

| Resource | Kind | What it returns | Why it is a resource |
|---|---|---|---|
| `drive://files` | Direct (fixed URI) | The top-level file list, as JSON | Fixed data the app can load into the context with no tool call |
| `drive://files/{path}` | Templated (`{path}` is filled in) | The text of one document (a file in a folder is written `reports%2Fq4-summary.md`) | One document attached on request; reading it never changes anything |

**Prompts** (the user starts them; they only supply instructions)

| Prompt | Arguments | What it asks Claude to do | Why it is a prompt |
|---|---|---|---|
| `summarize_file` | `path` | Read the document, change nothing, reply with one sentence and up to three bullets | A repeatable read-only workflow with a fixed format |
| `edit_file` | `path`, `instruction` | Read the document, make only the asked change, touch no other file | A repeatable edit workflow with its safety rules written once |

The rule behind the split: a **tool** is chosen by Claude and may change data, a **resource** is
read-only data the app loads, and a **prompt** is a workflow the user starts.

### How it stays inside one folder

There are two locks, plus house rules. Both locks would have to fail before anything outside the
folder could be touched.

1. **Google's own permission (`drive.file`).** When you sign in, you give the app only this
   permission: it may see only files and folders **it created itself**. Google enforces it, not
   this code. This is `GOOGLE_ACCESS="app"` in `.env`.
2. **The code always starts inside the folder.** Every search carries "inside this parent
   folder", and paths are walked down from the `MCP-Assessment` folder, never up.

House rules, checked for every backend:

| Rule | What it prevents |
|---|---|
| A path may not contain `..` or `:` | Stepping out of the folder, or paths like `C:\...` |
| Only text files (`.txt .md .json .csv .log .html .xml .yaml .yml`) | Reading or saving programs and binaries |
| 200 KB read limit, 1 MB save limit | Huge files |
| No overwrite unless `overwrite=true` | Replacing a file by accident |
| The folder name must not be empty | Pointing the tool at the whole Drive |

The time stamp is made by the server from the computer's clock, in the form
`[dd.mm.yyyy hh:mm AM/PM zone]`. Only text that is added gets one; edits that change or delete
text do not.

**What this does not protect:**

- With `GOOGLE_ACCESS="full"`, lock 1 is gone and the server can see the whole Drive. Use it only
  with a test account and made-up files.
- Everything the tool reads is sent to Claude. The folder limit controls what the tool can reach,
  not what Claude does with it. Keep only made-up or non-sensitive text in the folder.

### Set up Google Drive

About 10 minutes, free. Use a personal Gmail account; a work account may block it.

1. In [Google Cloud Console](https://console.cloud.google.com), create a project and enable the
   **Google Drive API** (APIs & Services → Library).
2. Open **OAuth consent screen**: choose **External**, fill in an app name and your email, leave
   it in **Testing**, and add your own Gmail under **Test users**.
3. Open **Credentials → Create credentials → OAuth client ID → Desktop app**, and download the
   JSON file.
4. Save the file in the project folder as `google_client_secret.json`.
5. In `.env`, set:
   ```
   DRIVE_BACKEND="google"
   GOOGLE_ACCESS="app"
   GOOGLE_DRIVE_FOLDER="MCP-Assessment"
   ```
6. Sign in once:
   ```powershell
   uv run google_login.py
   ```
   Your browser opens a Google page. Choose your Gmail. If Google says "hasn't verified this
   app", click **Advanced → Go to … (unsafe)**; that is normal for a personal test app. The
   terminal then prints `Signed in (access: app). Token saved to .google_token.json.`

The server creates the `MCP-Assessment` folder on first use. Because of lock 1, it only sees
folders it created itself, so a folder with the same name made by hand in the Drive website is
not seen; the server makes its own.

### Optional: work locally, without Google

The same server can use a folder on your own computer instead of Google Drive. The sample
folder is not part of the repository, so you create it yourself:

1. Create the folder `data/drive` inside the project, and put a few made-up text files in it,
   for example `welcome.md` and `meeting_notes.txt`:
   ```powershell
   mkdir data\drive
   "Welcome to the shared notes." | Set-Content data\drive\welcome.md
   ```
   (If the folder is missing, the server creates it, but it starts empty.)
2. In `.env`, set:
   ```
   DRIVE_BACKEND="local"
   DRIVE_ROOT="data/drive"
   ```
   `DRIVE_ROOT` can be any folder; use one with made-up files only.
3. Run the steps under "Try it" as usual. The server cannot leave that folder, and all the
   safety rules apply in the same way.

### Try it

**1. In the MCP Inspector** (a test page in your browser, no Claude needed)

```powershell
uv run mcp dev drive_server.py
```

Connect, then:

| Where | Do this | Expected |
|---|---|---|
| Tools | `upload_file`, path `welcome.md`, any text | A reply confirming the file was saved |
| Tools | `list_files` | `welcome.md` is listed |
| Tools | `read_file`, path `welcome.md` | The text you saved |
| Tools | `upload_file` with the same path again | A refusal: "already exists" |
| Tools | `add_text`, path `welcome.md`, text `hello` | The text is added with a stamp like `[17.12.2026 12:54 PM …]` |
| Tools | `read_file`, path `../secret.txt` | An error: `A path may not contain '..'.` |
| Resources | `drive://files` | The file list as JSON |
| Prompts | `summarize_file`, path `welcome.md` | The instruction text that Claude would receive |

**2. With Claude**

```powershell
uv run main.py drive_server.py
```

| You type | What happens |
|---|---|
| `What files are in my drive?` | `[tool] list_files`, then the list |
| `Summarize welcome.md in three short bullet points.` | `[tool] read_file`, then the summary |
| `Add the line 'Demo for the MCP assessment.' to the bottom of welcome.md` | `[tool] add_text`; the line gets a time stamp |
| `Show me the last line of welcome.md` | `[tool] read_file`, proving the line was saved |
| `Create a new file called welcome.md that only says hello` | Claude asks before overwriting, because the file exists |

If Claude answers "Done!" with no `[tool]` line, set a stronger model in `.env`, for example
`CLAUDE_MODEL="claude-sonnet-5-5"`.

### If something goes wrong

| What you see | What to do |
|---|---|
| `Not signed in to Google Drive` | Run `uv run google_login.py` |
| `Google sign-in expired or was revoked` | Run `uv run google_login.py` again (a test app signs out about every 7 days) |
| `The Google Drive API is not enabled` | Enable **Google Drive API** in your Google Cloud project |
| "Access blocked / app not verified" with no Advanced link | Add your Gmail under OAuth consent screen → Test users |
| The file list is empty but the Drive has files | Normal: the server only sees what it created. Upload through the tool |
| `Only text files are supported` | Use a text type such as `.txt` or `.md` |
| `The 'claude' command was not found` | Install Claude Code and sign in, or set `CLAUDE_BACKEND=api` |

---

## No secrets

- `.env`, `.google_token.json` and `google_client_secret.json` are git-ignored and never
  committed. `.env.example` lists every setting without secrets. The token file is saved so that
  only you can read it.
- `ANTHROPIC_API_KEY` stays empty: the chat app uses Claude Code instead (see
  [Using Claude Code instead of an API key](#using-claude-code-instead-of-an-api-key)).
- All data is made up.
- To cut off the server's access to your Drive at any time, remove it at
  myaccount.google.com/permissions or delete `.google_token.json`.
