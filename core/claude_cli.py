"""Claude backend that uses the Claude Code CLI (`claude -p`) instead of the
Anthropic API, so no ANTHROPIC_API_KEY is needed: it uses your Claude Code login.

It has the same interface as core.claude.Claude, so core/chat.py and
core/tools.py work unchanged. Claude Code's own tools and MCP servers are turned
off: when Claude wants a tool, it replies with a JSON tool request, which this
class turns into a `tool_use` block. The chat loop then runs the tool through
YOUR MCPClient, exactly as it does with the API.
"""

import json
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field


@dataclass
class TextBlock:
    text: str
    type: str = "text"


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict
    type: str = "tool_use"


@dataclass
class CLIMessage:
    content: list = field(default_factory=list)
    stop_reason: str = "end_turn"


# Passed on the command line, which goes through cmd.exe on Windows:
# keep it short and free of & | < > ^ % and quotes.
SYSTEM_PROMPT = (
    "You are the language model behind a chat app. "
    "Follow the instructions in the user message exactly."
)

TOOL_INSTRUCTIONS = """You can use these tools. The app runs them for you and shows you the results.

<tools>
{tools}
</tools>

To use tools, you may write one short sentence for the user first, then end your reply with
exactly this block (a JSON list), and nothing after it:
<tool_calls>
[{{"name": "<tool name>", "input": {{<arguments matching the tool's input_schema>}}}}]
</tool_calls>

The app answers in the next USER turn with a <tool_results> block. Use the results to answer.
When you have what you need, reply to the user in plain text, with no <tool_calls> block.
Never write <tool_results> yourself, and never use any other tool-call format."""


def _get(block, key, default=None):
    if isinstance(block, dict):
        return block.get(key, default)
    return getattr(block, key, default)


class ClaudeCLI:
    def __init__(self, model: str = "", timeout: int = 300):
        self.exe = shutil.which("claude")
        if not self.exe:
            raise RuntimeError(
                "The 'claude' command was not found. Install Claude Code and sign in "
                "(run 'claude' once), or set CLAUDE_BACKEND=api in .env."
            )
        self.model = model
        self.timeout = timeout

    # ----- same interface as core.claude.Claude -----

    def add_user_message(self, messages: list, message):
        messages.append({"role": "user", "content": self._to_params(message)})

    def add_assistant_message(self, messages: list, message):
        messages.append({"role": "assistant", "content": self._to_params(message)})

    def text_from_message(self, message: CLIMessage):
        return "\n".join(b.text for b in message.content if b.type == "text")

    def chat(
        self,
        messages,
        system=None,
        temperature=1.0,
        stop_sequences=[],
        tools=None,
        thinking=False,
        thinking_budget=1024,
    ) -> CLIMessage:
        # temperature, stop_sequences and thinking aren't available through the CLI.
        prompt = self._build_prompt(messages, system, tools)
        reply = self._run_cli(prompt)
        return self._parse_reply(reply, tools)

    # ----- helpers -----

    def _to_params(self, message):
        """Turn a CLIMessage into plain dicts, the way the API's messages look."""
        if not isinstance(message, CLIMessage):
            return message
        params = []
        for b in message.content:
            if b.type == "text":
                params.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                params.append(
                    {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
                )
        return params

    def _render_content(self, content) -> str:
        """Render one message the same way Claude is told to write tool calls,
        so earlier turns show it the right format to copy."""
        if isinstance(content, str):
            return content
        texts, calls, results = [], [], []
        for block in content or []:
            kind = _get(block, "type")
            if kind == "text" and _get(block, "text"):
                texts.append(_get(block, "text"))
            elif kind == "tool_use":
                calls.append({"name": _get(block, "name"), "input": _get(block, "input", {})})
            elif kind == "tool_result":
                results.append(
                    {
                        "error": bool(_get(block, "is_error")),
                        "content": _get(block, "content", ""),
                    }
                )
        parts = texts
        if calls:
            parts.append(f"<tool_calls>\n{json.dumps(calls)}\n</tool_calls>")
        if results:
            parts.append(f"<tool_results>\n{json.dumps(results)}\n</tool_results>")
        return "\n".join(parts)

    def _build_prompt(self, messages, system, tools) -> str:
        sections = []
        if system:
            sections.append(f"<instructions>\n{system}\n</instructions>")
        if tools:
            catalogue = json.dumps(tools, indent=2)
            sections.append(TOOL_INSTRUCTIONS.format(tools=catalogue))

        turns = []
        for m in messages:
            role = "USER" if m["role"] == "user" else "ASSISTANT"
            turns.append(f"{role}:\n{self._render_content(m['content'])}")
        sections.append("<conversation>\n" + "\n\n".join(turns) + "\n</conversation>")
        sections.append("Write the next ASSISTANT turn.")
        return "\n\n".join(sections)

    def _run_cli(self, prompt: str) -> str:
        cmd = [
            self.exe,
            "-p",
            "--output-format", "json",
            "--tools", "",              # no built-in tools (Bash, Edit, ...)
            "--strict-mcp-config",      # no MCP servers: the app runs the tools itself
            "--no-session-persistence",
            "--disable-slash-commands",
            "--system-prompt", SYSTEM_PROMPT,
        ]
        if self.model:
            cmd += ["--model", self.model]

        # The prompt goes in through stdin, so its length isn't limited
        # by the Windows command line.
        try:
            proc = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return f"[Claude CLI error] No reply within {self.timeout} seconds."

        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            detail = (proc.stderr or proc.stdout).strip()[:500]
            return f"[Claude CLI error] exit code {proc.returncode}: {detail}"

        if data.get("is_error") or proc.returncode != 0:
            return f"[Claude CLI error] {data.get('result') or data}"
        return data.get("result", "")

    def _parse_reply(self, reply: str, tools) -> CLIMessage:
        # Claude sometimes keeps writing the transcript and invents the next
        # "USER:" turn (and a fake tool result). Cut the reply before that.
        reply = re.split(r"\n\s*(?:USER|ASSISTANT|A):\s*\n", reply, maxsplit=1)[0]
        if tools:
            tool_names = {t["name"] for t in tools}
            calls, text_before = self._find_tool_calls(reply, tool_names)
            if calls:
                content = []
                if text_before:
                    content.append(TextBlock(text_before))
                for call in calls:
                    content.append(
                        ToolUseBlock(
                            id=f"toolu_{uuid.uuid4().hex[:24]}",
                            name=str(call.get("name", "")),
                            input=call.get("input") or {},
                        )
                    )
                return CLIMessage(content=content, stop_reason="tool_use")
        return CLIMessage(content=[TextBlock(reply.strip())], stop_reason="end_turn")

    def _find_tool_calls(self, reply: str, tool_names: set):
        """Find the first tool request in the reply. Accepts the asked-for
        <tool_calls>[...]</tool_calls> block and the variants Claude sometimes
        writes instead: a bare [...] list, {"tool_calls": [...]}, or one
        {"name": ..., "input": ...} object. Returns (calls, text before it)."""
        decoder = json.JSONDecoder()
        pos = 0
        while True:
            starts = [i for i in (reply.find("[", pos), reply.find("{", pos)) if i != -1]
            if not starts:
                return [], ""
            start = min(starts)
            try:
                obj, _ = decoder.raw_decode(reply, start)
            except json.JSONDecodeError:
                pos = start + 1
                continue

            if isinstance(obj, dict) and isinstance(obj.get("tool_calls"), list):
                obj = obj["tool_calls"]
            elif isinstance(obj, dict):
                obj = [obj]
            calls = [
                c for c in obj
                if isinstance(c, dict) and c.get("name") in tool_names
            ] if isinstance(obj, list) else []

            if calls:
                return calls, self._clean_text(reply[:start])
            pos = start + 1

    @staticmethod
    def _clean_text(text: str) -> str:
        """Remove tags and code fences left around a tool request."""
        text = re.sub(r"</?[a-z_:]+[^<>]*>", "", text, flags=re.IGNORECASE)
        text = text.replace("```json", "").replace("```", "")
        return text.strip()
