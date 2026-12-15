# MCP Chat

MCP Chat is a command-line interface application that enables interactive chat capabilities with AI models through the Anthropic API. The application supports document retrieval, command-based prompts, and extensible tool integrations via the MCP (Model Context Protocol) architecture.

## Prerequisites

- Python 3.10 to 3.13
- Anthropic API Key

## Setup

### Step 1: Configure the environment variables

1. Create or edit the `.env` file in the project root and verify that the following variables are set correctly:

```
ANTHROPIC_API_KEY=""  # Enter your Anthropic API secret key
```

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

4. Run the project

```bash
uv run main.py
```

#### Option 2: Setup without uv

1. Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

2. Install dependencies, and set `USE_UV=0` in the `.env` file:

```bash
pip install "anthropic<1" python-dotenv prompt-toolkit "mcp[cli]>=1.8.0,<2" "certifi==2026.10.18"
```

3. Run the project

```bash
python main.py
```

## Usage

### Basic Interaction

Simply type your message and press Enter to chat with the model.

### Document Retrieval

Use the @ symbol followed by a document ID to include document content in your query:

```
> Tell me about @deposition.md
```

### Commands

Use the / prefix to execute commands defined in the MCP server:

```
> /format deposition.md
```

Commands will auto-complete when you press Tab.

## Development

### Adding New Documents

Edit the `mcp_server.py` file to add new documents to the `docs` dictionary.

### Implementing MCP Features

To fully implement the MCP features:

1. Complete the TODOs in `mcp_server.py`
2. Implement the missing functionality in `mcp_client.py`

### Linting and Typing Check

There are no lint or type checks implemented.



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
