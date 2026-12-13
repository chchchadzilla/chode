# Commands

## Input shortcuts

| type | effect |
|---|---|
| `@path/to/file` | attach the file's contents to your message (`@dir/` attaches a listing). Tab completes. |
| `!command` | run a shell command yourself; its output becomes context for your next message |
| `#some note` | append a note to `./CHODE.md` (and to episodic memory) |
| line ending in `\` | continue on the next line |
| `/name args` | slash command (tab completes) |

## Slash commands

### Modes & brains
| command | |
|---|---|
| `/mode [plan\|ask\|edits\|yolo]` | show/set permission mode |
| `/model [name]` | show/set model. The name is normalized (`anthropic/opus-5.5` → `claude-opus-5-5`) and checked against the provider's live list; typos resolve to the closest real id, out loud. Aliases `opus`/`sonnet`/`haiku`/`fable` |
| `/models` | list the provider's models |
| `/provider [name] [model]` | switch provider (and optionally model — verified the same way) |
| `/sampling [edit]` | what's sent to this model (temperature · top_p · top_k) and why; `edit` opens the submenu. `/sampling <param> <value\|default> [global\|provider\|model\|<key>]`, `/sampling reset [scope]`, `/sampling forget [model]` — see [sampling.md](sampling.md) |
| `/plans` | detect installed plan CLIs; offer to switch |
| `/ride claude\|codex\|gemini [args]` | open the vendor TUI with CHODE's memory/search/ORDER/ship tools mounted; quit it to come back. Args reach the CLI untouched |

### Race, Side and runs
| command | |
|---|---|
| `/race [-n N] [--with a,b] [--check "cmd"] <task>` | several brains on the same task, each in its own private copy; watch the board; keep one. Options come first; everything after them is the task |
| `/side [--with a] <task>` | one runner in the background while you keep working |
| `/runs` | what is running, what is waiting for you, what each changed |
| `/runs board` (or `/board`) · `/runs diff <n>` · `/runs keep <n>` · `/runs undo` · `/runs tell <n> <message>` · `/runs stop [n]` · `/runs drop <n>\|all` · `/runs clean` · `/runs trash` | see [fleet.md](fleet.md) |
| `/privacy` | every address CHODE can contact with your settings, and what it keeps on this computer |

### Lifeline
| command | |
|---|---|
| `/fix` | run the connection doctor: finds a model that answers, fixes provider/model, explains |
| `/why` | the full walkthrough for the last connection failure (failures themselves print four lines) |
| `/login [claude\|codex\|gemini]` | sign a subscription CLI in |
| `/lifeline` (alias `/fallbacks`) | what can answer on this machine and the fallback order |
| `/provider keep` | make the current session fallback your saved default |

### Cans
| command | |
|---|---|
| `/cans` | your stack of tuna cans. `/ship` stacks one, `/release` a six-pack; the ORDER score reads in cans (five is a full shelf) |

### Memory & mindfulness
| command | |
|---|---|
| `/remember <text> [--global] [--kind fact\|preference\|decision\|lesson\|todo]` | save a memory |
| `/memories` | list memories (newest last) |
| `/forget <id>` | delete one |
| `/memory` | show the instruction files currently loaded |
| `/init` | have the model write a `CHODE.md` for this repo |
| `/conscience` | print CONSCIENCE.md |
| `/ledger [n]` | last n risky events |

### ORDER
| command | |
|---|---|
| `/status` | ORDER score + checks |
| `/order` | scaffold the essentials, then hand README/ABOUT/tests to the model |
| `/about` | write/improve ABOUT.md |
| `/tidy` | stray-file report |
| `/backup [note]` · `/backup list` · `/backup restore N` | snapshots (restore goes to a sibling folder, never your tree) |

### Publish
| command | |
|---|---|
| `/ship [message] [--no-push] [--force]` | stage, secret-scan, commit, push (creates the GitHub repo if needed) |
| `/release vX.Y.Z [--draft]` | bump, changelog, tag, push, GitHub release |
| `/banner [name]` | banner.svg/.png + icon.svg into ./assets |

### Brain & gear
| command | |
|---|---|
| `/index [--full]` | (re)build the local codebase index |
| `/search <query>` | query it |
| `/skills [add <dir\|git-url> [name]]` | list / install skills |
| `/agents` | list sub-agent personas |
| `/mcp [reload]` | MCP server status |
| `/hooks` | list hooks |
| `/permissions` | mode, session always-list, allow/deny lists |
| `/commands` | list custom commands |
| `/import [folder…] [--drives]` | the gulp; `--drives` also searches other mounted drives, folders can be a skill, a skills folder, a copied `~/.claude` or a project |

### Session
| command | |
|---|---|
| `/undo` | revert CHODE's last file change (repeat to go further back) |
| `/diff` | `git diff --stat` + files touched this session |
| `/git` | `git status -sb` |
| `/cost` | tokens, est. cost, context % |
| `/compact` | summarize history |
| `/clear` | wipe history |
| `/resume [words]` (alias `/sessions`) | pick a previous session in this directory; with words, the sessions that mention them all, in what was said or in what the tools did (a file name, a command) |
| `/export [file]` | transcript → markdown |
| `/config [key value]` | view/set config (dotted keys, JSON values ok) |
| `/theme [color]` | cycle/set accent |
| `/gui` | open the Deck for this session |
| `/doctor` | environment audit |
| `/intro` | replay the collision |
| `/exit` | quit (also Ctrl-D) |

### Custom commands
Any `*.md` in `~/.chode/commands/`, `./.chode/commands/` or `./.claude/commands/` is `/<stem>`.
Optional frontmatter `description:`. `$ARGUMENTS` is replaced by what you typed after the command.
Subfolders become `/<folder>:<name>`.

## CLI

```
chode [command] [args] [-p PROMPT] [-c] [--provider P] [--model M] [--mode MODE] [--yolo]
      [--no-mcp] [--no-intro] [--cwd DIR] [--port N] [--version]
```

| command | |
|---|---|
| *(none)* | menu on a terminal; chat when piped |
| `chat` / `-p "…"` / `chode "…"` | chat / one-shot (stdin is appended when piped) |
| `-c` | continue the last session in this directory |
| `menu` · `setup` · `doctor` · `health` | |
| `import [folder…] [--drives\|--no-drives] [--yes]` (alias `migrate`) | the gulp; `--drives` scans other drives (asked interactively otherwise), `--yes` imports everything new |
| `sampling [edit \| <param> <value> [scope] \| reset \| forget]` (alias `tune`) | temperature · top_p · top_k, per provider / per model |
| `plans` · `ride <cli> [args]` | Plan Bridge |
| `order [fix\|--json]` · `backup [list\|restore N\|note]` | ORDER |
| `index [--full]` · `search <q>` | RAG |
| `banner [name]` · `ship [msg] [--no-push] [--force]` · `release vX.Y.Z [--draft]` | publish |
| `gui [--port N]` | the Deck |
| `race "<task>" [-n N] [--with a,b] [--check "cmd"] [--mode M] [--json] [--no-wait]` | several brains on one task, each in its own private copy; keep the best. `--json` prints the result and answers "no" to any request |
| `side "<task>" [--with a] [--mode M]` | one runner in the background |
| `runs [board \| diff n \| keep n \| undo \| tell n "msg" \| stop [n] \| drop n\|all [--yes] \| clean [--yes] \| trash] [--run ID] [--json]` | everything about this project's runs; see [fleet.md](fleet.md) |
| `sessions [words] [--json]` | this project's saved sessions; with words, the ones that mention them |
| `privacy` | every address CHODE can contact with your settings, and what it keeps on this computer |
| `uninstall [--yes] [--keep-data \| --delete-data]` | remove the CHODE shortcuts the installer made, stop live runners, delete CHODE's own files in `~/.chode` only if you say so (anything else in that folder is left alone), and print the command that removes the program the way it was installed here |
| `mcp-serve [--mode M] [--host claude\|codex\|gemini] [--ask-on-tty]` | run CHODE as an MCP server on stdio (`--host` is what `ride` uses: no prompting, only the tools the vendor lacks) |
| `fix` · `why` · `lifeline` | connection doctor · test the connection and explain a failure in full · fallback ladder |
| `cans` | the stack |
| `skills [add\|remove …]` · `memory [export\|clear\|add …]` · `ledger [n]` · `conscience` · `about` · `version` | |

Exit code of `chode health` is 0 when healthy, 1 otherwise (handy in scripts).
