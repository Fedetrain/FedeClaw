<div align="center">
  <img src="fedeclaw_logo.png" alt="FedeClaw" width="200" />
  <h1>FedeClaw</h1>
  <p><strong>A personal AI agent that lives on your machine and answers on Telegram.</strong></p>

  <p>
    <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/framework-Agno-6f42c1" alt="Agno" />
    <img src="https://img.shields.io/badge/LLM-Ollama%20%7C%20OpenRouter-0aa" alt="Ollama or OpenRouter" />
    <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT" />
  </p>
</div>

---

FedeClaw is a single-user agent runtime. It runs as a long-lived Python process
on your own machine, takes instructions from a Telegram chat, and has real
access to that machine: a shell, a Python sandbox, a Playwright browser, a
scheduler and the local filesystem. It remembers conversations across restarts
through a persistent SQLite session store.

It is not a chatbot wrapper. The interesting part is that the entire tool
surface is declared in a JSON file and instantiated by reflection at startup —
adding a capability means adding four lines of configuration, not writing a
plugin.

## What it does

Everything below is a real interaction with the running bot:

| You send | What happens |
| --- | --- |
| *"Search what's new in the Agno 2.x release and summarise it in 10 lines"* | `WebSearchTools` → `TrafilaturaTools` extract the pages → the model summarises |
| *"In 30 minutes, open this link and stay for an hour"* | The agent reads the clock with `system_tool`, writes a Playwright script and hands it to `scheduler_tool` |
| *"Plot last quarter's revenue as a bar chart and send it to me"* | `VisualizationTools` renders the chart, `telegram_file_tools` uploads the PNG back to the chat |
| A PDF with the caption *"summarise this"* | The file is downloaded to `incoming_media/`, `DoclingTools` converts it to markdown, the model summarises |
| *"Write a Python script that renames every file in this folder by date, then run it"* | `python_experiment_tools` writes it to the sandbox, auto-installs missing imports, executes it and returns stdout |
| *"Check if the dev server is up, and start it if it isn't"* | `shell_tool` runs the check, then `run_shell_background` starts the process |

Replies longer than Telegram's 4096-character limit are split automatically;
photos and documents are downloaded and passed to the agent as attachment
context.

## Architecture

```
        Telegram                    ┌──────────────────────────────┐
           │                        │  bot_config.json             │
   long-polling (PTB 21.6)          │  declarative tool manifest   │
           │                        └──────────────┬───────────────┘
           ▼                                       │ import "module:Class"
┌────────────────────────┐                         ▼
│  telegram_ingress.py   │              ┌────────────────────────┐
│  • chat_id whitelist   │              │   AgentToolsFactory    │
│  • media download      │              │   reflection + ${VAR}  │
│  • 4096-char splitting │              └───────────┬────────────┘
└───────────┬────────────┘                          │
            │ IncomingMessage                       │ [Toolkit, ...]
            ▼                                       ▼
┌───────────────────────┐   input   ┌───────────────────────────────┐
│   token_budget.py     │──────────▶│         Agno Agent            │
│ estimate + head/tail  │           │  model: Ollama | OpenRouter   │
│     truncation        │           │  instructions: AGENT_INSTR.md │
└───────────────────────┘           └───────┬───────────────┬───────┘
                                            │               │
                                    tool calls        history +
                                            │        session summaries
                                            ▼               ▼
                          ┌──────────────────────┐  ┌────────────────┐
                          │ shell · python · web │  │   SqliteDb     │
                          │ browser · scheduler  │  │ agent_memory.db│
                          │ files · skills       │  └────────────────┘
                          └──────────────────────┘
```

Entry point: `main.py` → `bot_service/runner.py:run_service()`.
`config.py` merges `.env` secrets with `bot_config.json` into a frozen
`Settings` dataclass; every path is resolved against the project root and
constrained to stay inside it.

## The interesting bit: declarative tool loading

No tool is imported by `runner.py`. `AgentToolsFactory` reads a manifest, splits
each `"module:Class"` string, imports the module, resolves placeholders in the
`kwargs`, and instantiates the class. A tool that fails to import logs a warning
and is skipped — the agent starts anyway with the rest.

```jsonc
// bot_config.json (excerpt)
"tools": {
  "tools_base_dir": ".",
  "temp_files_dir": "./temp_files",

  "agno_tools": [
    {
      "import": "agno.tools.python:PythonTools",
      "kwargs": {
        "base_dir": "${TOOLS_BASE_DIR}",
        "restrict_to_base_dir": true,
        "include_tools": ["run_python_code", "pip_install_package"]
      }
    }
  ],

  "custom_tools": [
    {
      "import": "bot_service.telegram_file_tools:TelegramFileTools",
      "kwargs": {
        "bot_token": "${ENV:TELEGRAM_BOT_TOKEN}",
        "default_chat_id": 123456789,
        "max_file_size_mb": 45
      }
    },
    {
      "import": "bot_service.browser_tool:BrowserTool",
      "kwargs": { "temp_dir": "${TEMP_FILES_DIR}" },
      "enabled": false
    }
  ]
}
```

Three placeholders are expanded at load time:

| Placeholder | Resolves to |
| --- | --- |
| `${TOOLS_BASE_DIR}` | the project root, as a `Path` |
| `${TEMP_FILES_DIR}` | the configured sandbox directory, as a `Path` |
| `${ENV:NAME}` | the value of the `NAME` environment variable |

Any entry accepts `"enabled": false` to switch a capability off without deleting
it, and duplicate imports are de-duplicated. The same mechanism loads the seven
built-in Agno toolkits (web search, Crawl4AI, Trafilatura, Docling,
visualisation, Python, files) and the custom ones below.

## Custom tools

| Tool | Module | What it gives the agent |
| --- | --- | --- |
| `python_experiment_tools` | `python_experiment_tools.py` | Runs generated Python in a sandbox directory, with an AST preflight check and automatic `pip install` of missing imports |
| `shell_tool` | `shell_tool.py` | Foreground and background shell commands with a destructive-pattern blocklist and a timeout ceiling |
| `browser_tool` | `browser_tool.py` | Generates and executes Playwright scripts — open a URL, log in, fill a form, scrape, sit in a meeting room |
| `scheduler_tool` | `scheduler_tool.py` | Schedules Python scripts at an absolute time or after N minutes, as asyncio tasks; lists and cancels them |
| `system_tool` | `system_tool.py` | Local date/time (with timezone), OS and hardware info, virtualenv and interpreter paths |
| `telegram_file_tools` | `telegram_file_tools.py` | Uploads any local file back to the chat via `sendDocument`, multipart built by hand on `urllib`, off-loop |
| `skill_tools` | `skill_tools.py` | Claude-Skills-style progressive disclosure: list skills, read `SKILL.md`, then pull deeper reference files on demand |
| `token_budget` | `token_budget.py` | Not a tool but the input gate: estimates tokens and truncates head+tail so a long attachment never blows the context window |

Local skills live in `skills/<name>/SKILL.md` with optional
`references/*.md`. Two are bundled (`pdf`, `pptx`) as working examples.

## Quick start

```bash
git clone https://github.com/<you>/fedeclaw.git
cd fedeclaw

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
playwright install chromium

# secrets
cp .env.example .env          # then set TELEGRAM_BOT_TOKEN

# configuration
cp bot_config.example.json bot_config.json
# edit bot_config.json:
#   telegram.allowed_chat_ids  -> your own numeric chat id
#   custom_tools[TelegramFileTools].kwargs.default_chat_id -> same id
#   agent.model_provider / model_id -> your backend

python main.py
```

Get a bot token from [@BotFather](https://core.telegram.org/bots#6-botfather)
and your numeric chat id from any "what's my Telegram id" bot. Until your id is
in `allowed_chat_ids`, the bot replies `Chat non autorizzata` to everyone.

**Model backends.** With `"model_provider": "ollama"` the agent talks to a local
or cloud [Ollama](https://ollama.com) endpoint and needs no API key. With
`"model_provider": "openrouter"` set `OPENROUTER_API_KEY` in `.env`. The model
must support tool calling — a model without function calling will run, but it
will never use any of the tools above.

## Configuration

`.env` holds secrets, `bot_config.json` holds behaviour. `bot_config.json` is
git-ignored; `bot_config.example.json` is the template.

| Key | Default | Purpose |
| --- | --- | --- |
| `telegram.allowed_chat_ids` | `[123456789]` | Whitelist of chat ids. An empty list allows **everyone** — do not ship it empty |
| `telegram.incoming_media_dir` | `./incoming_media` | Where photos and documents from the chat are stored |
| `agent.model_provider` | `ollama` | `ollama` or `openrouter` |
| `agent.model_id` | `qwen3-coder-next:cloud` | Model identifier for the chosen provider |
| `agent.instructions_md_path` | `./AGENT_INSTRUCTIONS.md` | The agent's system prompt, as editable markdown |
| `agent.single_user_mode` | `true` | Pin every run to one session id, so memory is continuous across chats |
| `agent.ai_timeout_seconds` | `600` | Ceiling for a full turn, tool calls included |
| `agent.max_input_tokens` | `24000` | Input budget enforced by `token_budget.py` |
| `agent.max_output_tokens` | `1800` | Passed to the model when it accepts `max_tokens` |
| `agent.db_file` | `agent_memory.db` | SQLite store for history and session summaries, resolved from the project root |
| `tools.tools_base_dir` | `.` | Root that file and Python tools are confined to |
| `tools.temp_files_dir` | `./temp_files` | Sandbox for generated scripts and artefacts |
| `skills.enable_local_skills` | `true` | Load `skills/*/SKILL.md` |

`.env`:

| Variable | Required | Purpose |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | yes | BotFather token |
| `OPENROUTER_API_KEY` | only for OpenRouter | API key |
| `AGENT_MODEL_BASE_URL` | no | Override the model endpoint |

## ⚠️ Security

Read this before running it.

**This agent executes arbitrary shell commands and arbitrary Python on the host
machine, as your user, by design.** That is the point of the project, and it is
also its entire threat model.

- `shell_tool`'s blocklist (`rm -rf`, `format`, `shutdown`, ...) is a **guard
  rail against accidents, not a security boundary.** It is a substring match on
  the command line and is trivially bypassed — by an encoded command, a shell
  variable, a `python -c`, or simply by a phrasing the list does not contain.
  Treat it as a typo filter.
- `python_experiment_tools` runs generated code in a subprocess with no
  isolation and will `pip install` packages the model asks for. `restrict_to_base_dir`
  constrains the *file* tools, not what executed code can reach.
- `browser_tool` drives a real browser with your profile-less but network-capable
  Chromium; anything it can reach, the agent can reach.
- Everything the model is told ends up in a local SQLite database in plaintext,
  and files sent to the chat are written to `incoming_media/` on disk.

The only real access control is the `allowed_chat_ids` whitelist. If that list
is empty, **anyone who finds your bot gets a shell on your machine.**

FedeClaw is built for a single trusted user running it on their own machine.
It is **not** hardened for multi-user deployment, not sandboxed, not
rate-limited, and it should not be exposed to untrusted input. If you want to
run something like this for other people, put the tools behind a container with
a dropped-privileges user and a per-command allowlist first.

Prompt injection is a live risk: the web-search, crawling and document tools
feed untrusted text straight into a model that can call `shell_tool`. A crafted
page or PDF is an instruction channel. Disable the shell and Python tools
(`"enabled": false`) if you plan to point the agent at content you do not
control.

## License

MIT — see [LICENSE](LICENSE).
