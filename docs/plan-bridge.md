# Plan Bridge

Ride the AI subscription you already pay for. No API key. No second bill.

## How it works

1. You pick `claude-plan`, `codex-plan` or `gemini-plan` (`chode setup` → "Subscription I already
   pay for", or `/provider claude-plan`).
2. Each turn, CHODE runs the vendor CLI in non-interactive mode from the template in
   `config.json → plans.<name>.command`. Defaults:

   ```
   claude -p --output-format json --tools "" --strict-mcp-config --mcp-config {mcp_config} --allowedTools mcp__chode --append-system-prompt-file {system_file} {model} {resume}
   codex exec --json --skip-git-repo-check {model} -                (+ -c mcp_servers.chode.… TOML overrides, + a sandbox flag)
   gemini -p "Do what the message above asks." --output-format json --skip-trust --allowed-mcp-server-names chode {model}
   ```
   **The prompt goes in on stdin** (a template without `{prompt}` gets it there) and the system prompt in a
   temp file, so nothing you type meets a shell, a quoting rule, or Windows' 32,767-character command-line
   limit. A template that still contains `{prompt}` puts it on argv, token-wise, and is length-checked.
3. The vendor CLI is told to start **CHODE itself** as an MCP server (`python -m chode mcp-serve`, with
   `PYTHONPATH` set so it starts from any folder, pip-installed or run from a checkout). Claude gets it from
   `{mcp_config}`, Codex from `-c` overrides, Gemini from a private settings file under `~/.chode/bridge/`
   (via `GEMINI_CLI_SYSTEM_SETTINGS_PATH`; nothing is written into your project).
4. **The link.** That MCP server is a thin proxy. Every tool call travels back over a localhost socket
   (random port, per-turn token) to the CHODE session you're looking at and runs there, through the same
   pipeline as any API provider: hooks → the permission prompt in CHODE's own UI (terminal or Deck) with the
   diff and "always" → checkpoint → tool → secret redaction → tool card. So on a plan you get `/undo`,
   skills, todos, your own MCP servers' tools, and the ledger, exactly as on an API key.
5. CHODE parses the JSON result and resumes the Claude session next turn (`--resume <id>`); Codex and
   Gemini get a compact transcript packed into the prompt instead. An error from the CLI (signed out, usage
   limit, unknown model) is raised as a classified error, never shown as the model's answer. An unknown
   model falls back to the plan's default.

| CHODE mode | Claude | Codex's own shell | Gemini |
|---|---|---|---|
| `plan` | built-ins off; CHODE refuses writes | `-s read-only` | `--approval-mode plan` |
| `ask` | built-ins off; CHODE asks you | `-s read-only` (changes go through CHODE's tools) | default |
| `edits` | built-ins off; CHODE auto-approves file edits | `-s workspace-write` | default |
| `yolo` | `--permission-mode bypassPermissions` | `--dangerously-bypass-approvals-and-sandbox` | `--approval-mode yolo` |

Cost shows as "covered by your subscription". Each run is logged to the ledger as `plan_bridge`.
Commit messages, summaries and other tool-free calls mount nothing.

Verified end to end against Claude Code 2.1. Codex (0.177) and Gemini CLI flags are checked against their
current `--help`; their headless runs need a login to exercise fully.

## `chode ride`

The reverse direction: the vendor's own TUI, with CHODE mounted.

```
chode ride claude [args…]     # claude --mcp-config <chode> --append-system-prompt-file <memory + conscience> args…
chode ride codex  [args…]     # codex -c mcp_servers.chode.… args…
chode ride gemini [args…]     # gemini args…   (CHODE mounted through the private settings file)
```

- Before launching, CHODE starts its own tool server the way the vendor will and shakes hands. If that
  fails you get the reason, not a mystery inside someone else's TUI.
- Only the tools the vendor lacks are mounted: `search_codebase`, `remember`, `recall`, `order_status`,
  `backup`, `ship`, `generate_image` (`ship` only where the host asks before each MCP call, or in `yolo`;
  `generate_image` only makes new image files inside the project).
- The vendor TUI owns the terminal and asks you itself; CHODE never prompts on top of it.
- Nothing is written into your project. Quit the TUI and you're back in CHODE.
- Arguments after the CLI name reach it untouched, in order.

## Is it healthy?

`chode doctor` proves the chain for every plan CLI it finds: found (and what will really be launched behind
an npm shim) → runs → signed in → CHODE's tool server starts from any folder. `/login claude|codex|gemini`
signs in; a signed-out CLI also opens its sign-in by itself the first time you use it.

Not found, but you just installed it? Terminals opened before the install have a stale PATH. CHODE also
looks in `%APPDATA%\npm`, `~/.local/bin`, `~/.claude/local` and friends; otherwise open a new terminal.

## CHODE as an MCP server (for anything else)

```json
{"mcpServers": {"chode": {"command": "python", "args": ["-m", "chode", "mcp-serve", "--mode", "edits"]}}}
```

Drop that into Cursor, VS Code, Claude Desktop, Zed… Set `CHODE_MCP_CWD` to pin the working directory.
Standalone, permissions come from the mode only: what a mode would have to ask about is refused (the host
can't see a prompt), dangerous commands always are. `--ask-on-tty` prompts on the controlling terminal for
hosts that don't draw on it. stdout carries JSON-RPC and nothing else.

## Custom CLIs

```json
"plans": {"custom": {"command": "mycli --json", "model_flag": "--model {model}", "resume_flag": ""}}
```
Then `/provider custom-plan`. No `{prompt}` → the prompt arrives on stdin; `{prompt}`, `{system}`,
`{system_file}`, `{mcp_config}`, `{cwd}` are available. Output is parsed as JSON when possible, else used
verbatim.

CHODE saves only the settings you changed, so a default template that improves in a release reaches you.
A template you edited is yours and is left alone.

## Installing the CLIs

- Claude Code: `npm i -g @anthropic-ai/claude-code` → `claude` → log in with your Pro/Max account
- Codex: `npm i -g @openai/codex` → `codex login`
- Gemini CLI: `npm i -g @google/gemini-cli` → `gemini` → sign in with Google
- Grok: no agent CLI with subscription login exists yet; use the `xai` provider with an API key.

No npm? `winget install OpenJS.NodeJS.LTS` (Windows) or https://nodejs.org, then a new terminal.
