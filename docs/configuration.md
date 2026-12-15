# Configuration

Precedence (later wins): built-in defaults → `~/.chode/config.json` → `./.chode/config.json`.
Also merged from the project: `./.chode/mcp.json` (`{"mcpServers": {...}}` or a bare map),
`./.chode/permissions.json` (`{"allow": [...], "deny": [...]}`), `./.chode/hooks.json`.

Set `CHODE_HOME` to relocate `~/.chode` (tests do this).

`config.json` holds only what you changed. Everything else comes from the built-in defaults at load time, so a
default that improves in a release (a plan command template, a model name) reaches you. The file is written
atomically.

| key | default | meaning |
|---|---|---|
| `provider` | `anthropic` | see README providers table; `*-plan` providers use the vendor CLI |
| `model` | `""` | empty = provider default; Anthropic aliases `opus`/`sonnet`/`haiku`/`fable`. Human spellings are normalized on load and when set (`anthropic/opus-5.5` → `claude-opus-5-5`) and checked against the live model list (see [lifeline.md](lifeline.md)) |
| `max_tokens` | 8192 | longest answer requested |
| `sampling` | `{"temperature": 0.2, "top_p": null, "top_k": null, "overrides": {}}` | `null` = don't send. `overrides` keyed by provider, `provider/model` or model id. `/sampling` edits it. See [sampling.md](sampling.md) |
| `temperature` | 0.2 | legacy; feeds `sampling.temperature` when the config has no `sampling` block |
| `param_quirks` | `{}` | `{"<model>": ["temperature"]}` — settings a model rejected with a 400, learned live and never sent again; `/sampling forget` clears |
| `stream` | true | stream tokens (falls back automatically if a server ignores it) |
| `base_urls.<provider>` | | override endpoint (Azure needs the deployment URL) |
| `api_keys.<provider>` | | keys (env vars take priority); file is chmod 600 |
| `mode` | `ask` | `plan` / `ask` / `edits` / `yolo` |
| `bash_allow` | git status, git diff, ls, … | command prefixes auto-approved (every chained segment must match) |
| `bash_deny` | `[]` | prefixes always refused |
| `redact_secrets` | true | scrub secret-looking strings from tool output |
| `allow_outside_cwd` | false | writes outside the working dir (and temp) prompt |
| `allow_private_urls` | true | `web_fetch` may hit localhost/LAN (cloud metadata always blocked) |
| `auto_compact_tokens` | 120000 | summarize history past this context size (0 = off) |
| `mcp_servers` | `{}` | `{"name": {"transport": "stdio", "command": "…", "args": [], "env": {}}}` or `{"url": "…", "headers": {}}`; `"disabled": true` to keep but skip |
| `hooks` | `{}` | see [extending.md](extending.md) |
| `name` / `theme` / `intro` / `skip_menu` | | personalization |
| `shell` | `auto` | Windows only: which shell the `bash` tool runs. `auto` = Git Bash if Git for Windows is installed, else PowerShell 7, else Windows PowerShell 5.1, else cmd. Pin with `bash` / `powershell` / `cmd` |
| `memory.auto_reflect` | true | ask the model what to remember at session end |
| `memory.inject` | 12 | how many memories to recall into the system prompt |
| `memory.max_entries` | 2000 | per scope |
| `conscience.reflect` | true | amend CONSCIENCE.md after sessions with incidents |
| `order.auto_check` | true | ORDER status at session start + in the system prompt |
| `order.auto_backup_hours` | 24 | 0 = off |
| `order.backup_keep` / `order.backup_max_mb` | 10 / 200 | rotation; skip huge projects |
| `order.auto_backup_max_files` | 20000 | the automatic backup skips a folder (one that is not under git) with more files than this. It never runs in your home folder or at the top of a drive |
| `rag.auto_index` | true | build/refresh the index in the background at session start |
| `rag.embeddings` | false | dense vectors via `/embeddings` (OpenAI-style providers only) |
| `rag.embedding_model` | `""` | default `text-embedding-3-small` (OpenAI) / `nomic-embed-text` (Ollama) |
| `rag.max_files` | 4000 | |
| `publish.autocommit` | `off` | `turn` (local commit after each change) / `session` (on quit) |
| `publish.remote` | `origin` | |
| `publish.huggingface_repo` | `""` | `user/repo` to upload on `/ship` (needs `hf` CLI) |
| `publish.sign_off` | `""` | truthy → `--signoff` |
| `plans.claude|codex|gemini|custom` | templates | `command`, `model_flag`, `resume_flag` with `{model} {resume} {mcp_config} {system_file} {system} {cwd}`. No `{prompt}` in `command` → the prompt is sent on stdin (the default); with `{prompt}` it goes on argv. See [plan-bridge.md](plan-bridge.md) |
| `gui.port` / `gui.open_browser` | 7331 / true | |
| `fleet.runners` / `fleet.max_runners` | 3 / 6 | how many runners `race` starts when you don't say; the most it will ever start |
| `fleet.check` | `""` | a command run in every runner's copy when it finishes (`pytest -q`); its result is on the board |
| `fleet.setup` | `""` | a command run once in each fresh copy before the runner starts (`npm ci`) |
| `fleet.copy` | `[".env", ".env.local", ".chode"]` | ignored files and folders copied into each runner's copy |
| `fleet.notify` | true | ring the bell / notify when a runner needs you or a run finishes |
| `banner.image_provider` | `auto` | `openai` / `gemini` / `xai` / `auto` |
| `agents.subagent_model` / `agents.max_depth` | `""` / 2 | |
| `fallbacks` | `"auto"` | lifeline ladder: `"auto"`, a list of `"provider"` / `"provider:model"`, or `false` (see [lifeline.md](lifeline.md)) |
| `retries` | 3 | per-request retries for network errors / 429 / 5xx (exponential backoff, Retry-After honored) |
| `last_known_good` | `{}` | written automatically when a provider answers; tried first when the default can't |

## Environment variables

`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`,
`GROQ_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`, `TOGETHER_API_KEY`, `CEREBRAS_API_KEY`,
`MOONSHOT_API_KEY`, `PERPLEXITY_API_KEY`, `AZURE_OPENAI_API_KEY`, `GITHUB_TOKEN`/`GH_TOKEN` (repo
creation without `gh`), `CHODE_HOME`, `CHODE_NO_INTRO`, `CHODE_NO_SPLASH`, `CHODE_SPLASH`,
`CHODE_BANNER_FONT`, `NO_COLOR`.
