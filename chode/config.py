"""Providers, pricing, defaults, and config load/save.

Config precedence (last wins):  defaults → ~/.chode/config.json → ./.chode/config.json
Project files that also merge in: ./.chode/mcp.json (MCP servers) and
./.chode/permissions.json ({"allow": [...], "deny": [...]} bash prefixes).
"""
import copy
import json
import os
from pathlib import Path

from .paths import CONFIG_DIR, CONFIG_FILE, PROJECT_DIRNAME
from .security import secure_file
from .ui import yellow

# name: (api_style, default_base_url, api_key_env, default_model)
PROVIDERS = {
    "anthropic":  ("anthropic", "https://api.anthropic.com",     "ANTHROPIC_API_KEY",  "claude-sonnet-5-5"),
    "openai":     ("openai",    "https://api.openai.com/v1",     "OPENAI_API_KEY",     "gpt-5"),
    "xai":        ("openai",    "https://api.x.ai/v1",           "XAI_API_KEY",        "grok-4"),
    "openrouter": ("openai",    "https://openrouter.ai/api/v1",  "OPENROUTER_API_KEY", "qwen/qwen3-coder:free"),
    "gemini":     ("openai",    "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-2.5-flash"),
    "groq":       ("openai",    "https://api.groq.com/openai/v1", "GROQ_API_KEY",      "llama-3.3-70b-versatile"),
    "mistral":    ("openai",    "https://api.mistral.ai/v1",     "MISTRAL_API_KEY",    "devstral-medium-latest"),
    "deepseek":   ("openai",    "https://api.deepseek.com/v1",   "DEEPSEEK_API_KEY",   "deepseek-chat"),
    "together":   ("openai",    "https://api.together.xyz/v1",   "TOGETHER_API_KEY",   "meta-llama/Llama-3.3-70B-Instruct-Turbo"),
    "cerebras":   ("openai",    "https://api.cerebras.ai/v1",    "CEREBRAS_API_KEY",   "llama-3.3-70b"),
    "moonshot":   ("openai",    "https://api.moonshot.ai/v1",    "MOONSHOT_API_KEY",   "kimi-k2-0905-preview"),
    "perplexity": ("openai",    "https://api.perplexity.ai",     "PERPLEXITY_API_KEY", "sonar"),
    "azure":      ("azure",     "",                              "AZURE_OPENAI_API_KEY", ""),
    "huggingface": ("openai",   "https://router.huggingface.co/v1", "HF_TOKEN",        "Qwen/Qwen2.5-Coder-32B-Instruct"),
    "ollama":     ("openai",    "http://localhost:11434/v1",     "",                   "qwen3-coder"),
    "lmstudio":   ("openai",    "http://localhost:1234/v1",      "",                   ""),
    "local":      ("openai",    "http://localhost:8080/v1",      "",                   ""),
    # ---- keyless, free, community-run — the last rung of the lifeline ladder ----
    "pollinations": ("openai",  "https://text.pollinations.ai/openai", "",             "openai"),
    # ---- Plan Bridge: ride the subscription you already pay for (no API key) ----
    "claude-plan": ("plan", "", "", "sonnet"),
    "codex-plan":  ("plan", "", "", ""),
    "gemini-plan": ("plan", "", "", ""),
    "custom-plan": ("plan", "", "", ""),
}

PROVIDER_NOTES = {
    "anthropic":  "Claude models · ANTHROPIC_API_KEY",
    "openai":     "GPT models · OPENAI_API_KEY",
    "xai":        "Grok models · XAI_API_KEY",
    "openrouter": "hundreds of models incl. FREE ones · OPENROUTER_API_KEY",
    "gemini":     "Google Gemini · GEMINI_API_KEY",
    "groq":       "ultra-fast open models · GROQ_API_KEY",
    "mistral":    "Mistral / Devstral · MISTRAL_API_KEY",
    "deepseek":   "DeepSeek V3/R1, very cheap · DEEPSEEK_API_KEY",
    "together":   "big open-model catalog · TOGETHER_API_KEY",
    "cerebras":   "fastest inference on earth · CEREBRAS_API_KEY",
    "moonshot":   "Kimi K2 · MOONSHOT_API_KEY",
    "perplexity": "Sonar (search-grounded) · PERPLEXITY_API_KEY",
    "azure":      "Azure OpenAI · AZURE_OPENAI_API_KEY + deployment URL",
    "huggingface": "Hugging Face Inference (free tier) · HF_TOKEN",
    "ollama":     "local, no key, FREE — ollama serve on :11434",
    "lmstudio":   "local, no key, FREE — LM Studio server on :1234",
    "local":      "any OpenAI-compatible server (llama.cpp, vLLM, LiteLLM, Jan, Kobold…)",
    "pollinations": "FREE, no key, no signup — community-run, rate-limited, best effort",
    "claude-plan": "your Claude Pro/Max plan via the `claude` CLI — no API key",
    "codex-plan":  "your ChatGPT Plus/Pro plan via the `codex` CLI — no API key",
    "gemini-plan": "your Google AI Pro/Ultra plan via the `gemini` CLI — no API key",
    "custom-plan": "any other agent CLI (configure a command template)",
}

# Aliases accepted by /model for the anthropic provider. When the API can list models, the alias
# resolves to the NEWEST matching id at runtime (see lifeline.resolve_alias); these are the fallbacks.
MODEL_ALIASES = {
    "anthropic": {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
                  "haiku": "claude-haiku-5-5", "fable": "claude-fable-5-1"},
}

# If the configured model 404s, these are tried in order before giving up on the provider.
MODEL_FALLBACKS = {
    "anthropic": ["claude-sonnet-5-5", "claude-sonnet-4-5", "claude-sonnet-4-5-20250929", "claude-sonnet-4-20250514",
                  "claude-3-5-sonnet-latest"],
    "openai": ["gpt-5", "gpt-5-mini", "gpt-4.1", "gpt-4o"],
    "gemini": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
    "xai": ["grok-4", "grok-3", "grok-3-mini"],
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen/qwen3-32b"],
    "openrouter": ["qwen/qwen3-coder:free", "meta-llama/llama-3.3-70b-instruct:free", "openrouter/auto"],
    "mistral": ["devstral-medium-latest", "mistral-small-latest", "mistral-large-latest"],
    "deepseek": ["deepseek-chat", "deepseek-reasoner"],
    "cerebras": ["llama-3.3-70b", "qwen-3-32b"],
    "ollama": ["qwen3-coder", "qwen2.5-coder:7b", "qwen3:8b", "qwen3:4b", "llama3.2:3b"],
    "pollinations": ["openai", "openai-large", "mistral"],
}

# Free tiers you can sign up for in about two minutes, no card. (Limits change; links are the source of truth.)
FREE_TIERS = {
    "gemini":     {"signup": "https://aistudio.google.com/apikey", "model": "gemini-2.5-flash",
                   "note": "generous free tier, strong tool calling"},
    "groq":       {"signup": "https://console.groq.com/keys", "model": "llama-3.3-70b-versatile",
                   "note": "very fast, free tier with daily limits"},
    "openrouter": {"signup": "https://openrouter.ai/keys", "model": "qwen/qwen3-coder:free",
                   "note": "many ':free' models, some with tool calling"},
    "mistral":    {"signup": "https://console.mistral.ai/api-keys", "model": "mistral-small-latest",
                   "note": "free 'experiment' tier"},
    "cerebras":   {"signup": "https://cloud.cerebras.ai", "model": "llama-3.3-70b",
                   "note": "fastest inference, free tier"},
    "huggingface": {"signup": "https://huggingface.co/settings/tokens", "model": "Qwen/Qwen2.5-Coder-32B-Instruct",
                    "note": "free monthly credits"},
}
KEYLESS = ("ollama", "lmstudio", "local", "pollinations")

MODES = ("plan", "ask", "edits", "yolo")
MODE_ICONS = {"plan": "🔍", "ask": "🛡", "edits": "✏️", "yolo": "🔥"}
MODE_NOTES = {"plan": "read-only — CHODE can look but not touch",
              "ask": "prompt before every write/command (recommended)",
              "edits": "auto-approve file edits, still ask for shell",
              "yolo": "auto-approve everything except dangerous commands"}

DEFAULT_CONFIG = {
    "provider": "anthropic",
    "model": "",
    "max_tokens": 8192,
    "temperature": 0.2,             # legacy alias for sampling.temperature
    # Sampling is sent by default; a model that rejects a param gets it dropped and remembered (param_quirks).
    # Per-provider / per-model overrides: "overrides": {"openrouter": {"temperature": 0.7}, "ollama/qwen3:8b": {"top_k": 40}}
    # null = let the provider decide. Edit interactively with /sampling.
    "sampling": {"temperature": 0.2, "top_p": None, "top_k": None, "overrides": {}},
    "stream": True,
    "base_urls": {},
    "api_keys": {},
    "mode": "ask",                  # plan | ask | edits | yolo
    "bash_allow": ["git status", "git diff", "git log", "git branch", "ls", "pwd", "cat",
                   "echo", "which", "python --version", "python3 --version", "node --version"],
    "bash_deny": [],                # prefixes that are ALWAYS refused (project permissions.json adds more)
    "redact_secrets": True,         # scrub API-key-looking strings from tool output
    "allow_outside_cwd": False,     # writes outside the working dir always prompt
    "allow_private_urls": True,     # web_fetch may hit localhost / LAN (cloud metadata is always blocked)
    "auto_compact_tokens": 120000,  # auto-summarize history past this context size (0 = off)
    "mcp_servers": {},
    "hooks": {},                    # {"pre_tool": [{"match": "bash", "command": "..."}], ...}
    "name": "",
    "theme": "magenta",
    "shell": "auto",                # windows: auto|powershell|cmd
    "azure_api_version": "2024-06-01",
    "intro": True,
    "skip_menu": False,
    "memory": {"auto_reflect": True, "inject": 12, "max_entries": 2000},
    "conscience": {"reflect": True},
    "order": {"auto_check": True, "auto_backup_hours": 24, "backup_keep": 10, "backup_max_mb": 200,
              "auto_backup_max_files": 20000,
              "auto_about": True},
    "rag": {"auto_index": True, "embeddings": False, "embedding_model": "", "max_files": 4000},
    "publish": {"autocommit": "off", "remote": "origin", "huggingface_repo": "", "sign_off": ""},
    "plans": {
        # {model}, {mcp_config}, {system_file}, {resume} are filled in by chode. {resume} expands to the resume
        # flag + id when a session id is known (see plans.py). A template WITHOUT {prompt} gets the prompt on
        # stdin (no quoting problems, no Windows command-line length limit); with {prompt} it goes on argv.
        "claude": {"command": "claude -p --output-format json --tools \"\" --strict-mcp-config --mcp-config {mcp_config} "
                              "--allowedTools mcp__chode --append-system-prompt-file {system_file} {model} {resume}",
                   "model_flag": "--model {model}", "resume_flag": "--resume {id}"},
        "codex":  {"command": "codex exec --json --skip-git-repo-check {model} -",
                   "model_flag": "-m {model}", "resume_flag": ""},
        "gemini": {"command": "gemini -p \"Do what the message above asks.\" --output-format json --skip-trust "
                              "--allowed-mcp-server-names chode {model}",
                   "model_flag": "-m {model}", "resume_flag": ""},
        "custom": {"command": "", "model_flag": "", "resume_flag": ""},
    },
    "gui": {"port": 7331, "open_browser": True},
    "banner": {"image_provider": "auto"},
    "agents": {"subagent_model": "", "max_depth": 2},
    # ---- lifeline: never die on a connection error ----
    "plan_fallback": True,          # the auto ladder may use a subscription CLI that is installed and signed in
    # the fleet: `chode race` / `chode side` (several runners at once, each in its own private copy of the project)
    "fleet": {"runners": 3, "max_runners": 6, "check": "", "setup": "", "copy": [".env", ".env.local", ".chode"],
              "notify": True},
    "fallbacks": "auto",            # "auto" = any provider with a key → local servers → keyless free; a list of
                                    # "provider" or "provider:model" strings to control the order; false = off
    "retries": 3,                   # network / 429 / 5xx retries per request (exponential backoff)
    "last_known_good": {},          # {"provider": ..., "model": ...} — remembered automatically
    "param_quirks": {},             # {model: ["temperature", ...]} — request params a model rejected; learned automatically
}

_NESTED = ("memory", "conscience", "order", "rag", "publish", "plans", "gui", "banner", "agents", "last_known_good",
           "param_quirks", "sampling", "fleet")


# Plan command templates shipped as defaults by 1.0.x (whitespace-normalized).
_OLD_PLAN_COMMANDS = {
    "claude": ('claude -p {prompt} --output-format json --tools "" --strict-mcp-config --mcp-config {mcp_config} '
               '--allowedTools mcp__chode__* {model} {resume}',),
    "codex": ("codex exec --json --skip-git-repo-check {model} {prompt}",),
    "gemini": ("gemini -p {prompt} --output-format json {model} {resume}",),
}
_SAME = object()


def _strip_defaults(value, default):
    """What differs from the defaults (recursively for dicts); _SAME when nothing does."""
    if isinstance(value, dict) and isinstance(default, dict):
        out = {}
        for k, v in value.items():
            sub = _strip_defaults(v, default[k]) if k in default else v
            if sub is not _SAME:
                out[k] = sub
        return out if out else _SAME
    return _SAME if value == default else value


def _deep_merge(base, override):
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except Exception as e:
        print(yellow(f"warning: could not parse {path}: {e}"))
        return None


def load_config(cwd=None):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    user = _read_json(CONFIG_FILE)
    if user:
        _deep_merge(cfg, user)
    cwd = Path(cwd or Path.cwd())
    proj_dir = cwd / PROJECT_DIRNAME
    cfg["_project_keys"] = []
    proj = _read_json(proj_dir / "config.json")
    if proj:
        cfg["_project_keys"] = list(proj.keys())
        _deep_merge(cfg, proj)
    # project-level MCP: .chode/mcp.json merges in (project wins)
    proj_mcp = _read_json(proj_dir / "mcp.json")
    if isinstance(proj_mcp, dict):
        servers = proj_mcp.get("mcpServers", proj_mcp)
        cfg["_project_mcp"] = [k for k in servers if k not in cfg.get("mcp_servers", {})]
        cfg["mcp_servers"] = {**cfg.get("mcp_servers", {}), **servers}
    # project permissions
    perms = _read_json(proj_dir / "permissions.json")
    if isinstance(perms, dict):
        cfg["_project_allow"] = list(perms.get("allow", []))
        cfg["_project_deny"] = list(perms.get("deny", []))
        cfg["bash_allow"] = list(dict.fromkeys(cfg.get("bash_allow", []) + cfg["_project_allow"]))
        cfg["bash_deny"] = list(dict.fromkeys(cfg.get("bash_deny", []) + cfg["_project_deny"]))
    if cfg.get("mode") not in MODES:
        cfg["mode"] = "ask"
    if cfg.get("provider") not in PROVIDERS:
        print(yellow(f"warning: unknown provider '{cfg.get('provider')}' — falling back to anthropic"))
        cfg["provider"] = "anthropic"
    # 1.x wrote its default command templates into every config file; a saved copy of an old default is not a
    # choice the user made, so it follows the current default (which fixes them)
    for key, olds in _OLD_PLAN_COMMANDS.items():
        tpl = cfg.get("plans", {}).get(key)
        if isinstance(tpl, dict) and " ".join(str(tpl.get("command", "")).split()) in olds:
            tpl["command"] = DEFAULT_CONFIG["plans"][key]["command"]
    # legacy top-level temperature (pre-1.0.2 configs) feeds sampling.temperature
    if user and "temperature" in user and "sampling" not in user:
        cfg["sampling"]["temperature"] = user["temperature"]
    # normalize a human-typed model name ("anthropic/opus-5.5" → "claude-opus-5-5")
    if cfg.get("model"):
        cfg["model"] = normalize_model(cfg["provider"], cfg["model"])
    return cfg


def normalize_model(provider, name):
    """Turn what a human typed into what the provider's API expects. Pure, no network:
    'anthropic/opus-5.5' → 'claude-opus-5-5' · 'Opus 5.5' → 'claude-opus-5-5' · 'gpt 5 mini' → 'gpt-5-mini'
    OpenRouter keeps 'vendor/model' ids (that IS its format)."""
    import re
    n = (name or "").strip()
    if not n:
        return n
    style = PROVIDERS.get(provider, ("openai",))[0]
    if style == "plan":
        return n.lower().replace(" ", "")
    low = n.lower().strip()
    if provider != "openrouter" and "/" in low:
        vendor, _, rest = low.partition("/")
        if vendor in ("anthropic", "openai", "google", "x-ai", "xai", "meta-llama", "mistralai", "deepseek", "qwen", "groq"):
            low = rest
    low = re.sub(r"\s+", "-", low)
    if provider == "anthropic":
        low = low.replace(".", "-").replace("_", "-")
        low = re.sub(r"^(claude-)?(opus|sonnet|haiku|fable|mythos)[- ]?(\d)", r"claude-\2-\3", low)
        low = re.sub(r"^claude-(\d)", r"claude-\1", low)
        # "claude-3.5-sonnet" style → keep as typed (3-5-sonnet is the real id shape for 3.x)
        return low
    if provider == "openai":
        low = re.sub(r"^gpt-?(\d)", r"gpt-\1", low).replace(" ", "-")
        return low
    if provider == "gemini":
        low = re.sub(r"^(google-|models/)", "", low)
        low = re.sub(r"^gemini-?(\d)", r"gemini-\1", low)
        return low
    if provider == "xai":
        low = re.sub(r"^grok-?(\d)", r"grok-\1", low)
        return low
    return n if provider == "openrouter" else low


_runner_start = None        # inside a fleet runner: its settings as they were when it started (see mark_runner)


def mark_runner(cfg):
    """A fleet runner works on doctored settings (one fixed brain, no fallbacks, no backups, no auto-commit). From
    this call on, saving writes only what changed AFTER it — an "always allow" the human answered — on top of
    what is on disk, so a runner's private switches never become the user's settings."""
    global _runner_start
    _runner_start = copy.deepcopy({k: v for k, v in cfg.items() if not k.startswith("_")})


def _runner_delta(dst, before, after):
    for k, v in after.items():
        if k.startswith("_"):
            continue
        b = before.get(k)
        if isinstance(v, dict) and isinstance(b, dict):
            if not isinstance(dst.get(k), dict):
                dst[k] = {}
            _runner_delta(dst[k], b, v)
        elif isinstance(v, list) and isinstance(b, list):
            if v != b:
                cur = dst.get(k) if isinstance(dst.get(k), list) else []
                dst[k] = [x for x in cur if x in v or x not in b] + [x for x in v if x not in b and x not in cur]
        elif v != b:
            dst[k] = copy.deepcopy(v)


def save_config(cfg):
    """Persist the user-level config: only what differs from the defaults, so a default that improves in a
    later release reaches everyone who never changed it. Project-only overlays are stripped back out."""
    if _runner_start is not None:
        fresh = load_config()
        _runner_delta(fresh, _runner_start, cfg)
        cfg = fresh
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    persisted = {k: v for k, v in cfg.items() if k in DEFAULT_CONFIG}
    if cfg.get("_fallback_from"):
        # a session-only fallback must never silently become the default (see lifeline.py / `/provider keep`)
        persisted["provider"] = cfg["_fallback_from"]
        persisted["model"] = cfg.get("_fallback_model", "")
    proj_only = set(cfg.get("_project_mcp", []))
    if proj_only:
        persisted["mcp_servers"] = {k: v for k, v in persisted.get("mcp_servers", {}).items()
                                    if k not in proj_only}
    for key, proj_key in (("bash_allow", "_project_allow"), ("bash_deny", "_project_deny")):
        extra = set(cfg.get(proj_key, []))
        if extra:
            persisted[key] = [x for x in persisted.get(key, []) if x not in extra]
    user_file = _user_saved()
    for k in cfg.get("_project_keys", []):
        # a value that came from ./.chode/config.json belongs to the project, not to the user file
        if k in persisted and not isinstance(DEFAULT_CONFIG.get(k), dict):
            if k in user_file:
                persisted[k] = user_file[k]
            else:
                persisted.pop(k)
    slim = _strip_defaults(persisted, DEFAULT_CONFIG)
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text(json.dumps({} if slim is _SAME else slim, indent=2), encoding="utf-8")
    secure_file(tmp)
    os.replace(tmp, CONFIG_FILE)          # atomic: a crash mid-write can't leave a half-written config
    secure_file(CONFIG_FILE)


def _user_saved():
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        # unreadable (hand-edited into invalid JSON): keep a copy before anything overwrites it — it may hold API keys
        try:
            keep = CONFIG_FILE.with_name(CONFIG_FILE.name + ".broken")
            if not keep.exists():
                keep.write_bytes(CONFIG_FILE.read_bytes())
                secure_file(keep)
        except Exception:
            pass
        return {}


def save_project_config(cwd, data):
    d = Path(cwd) / PROJECT_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    f = d / "config.json"
    existing = _read_json(f) or {}
    _deep_merge(existing, data)
    f.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return f


def set_config_path(cfg, dotted, value):
    keys = dotted.split(".")
    node = cfg
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    leaf = keys[-1]
    if isinstance(value, str):
        v = value.strip()
        if v.lower() in ("true", "false"):
            node[leaf] = v.lower() == "true"
            return
        if v.startswith(("[", "{")):
            try:
                node[leaf] = json.loads(v)
                return
            except Exception:
                pass
        try:
            node[leaf] = int(v)
        except ValueError:
            try:
                node[leaf] = float(v)
            except ValueError:
                node[leaf] = v
    else:
        node[leaf] = value


# USD per million tokens (input, output). Estimates — check your provider's page.
PRICES = {
    "claude-opus-4-5":   (5.0, 25.0),
    "claude-opus-4-1":   (15.0, 75.0),
    "claude-opus-4":     (15.0, 75.0),
    "claude-sonnet-4":   (3.0, 15.0),
    "claude-haiku-4":    (1.0, 5.0),
    "claude-3-5-haiku":  (0.8, 4.0),
    "gpt-5-nano":        (0.05, 0.4),
    "gpt-5-mini":        (0.25, 2.0),
    "gpt-5":             (1.25, 10.0),
    "gpt-4.1-mini":      (0.4, 1.6),
    "gpt-4.1":           (2.0, 8.0),
    "gpt-4o-mini":       (0.15, 0.6),
    "gpt-4o":            (2.5, 10.0),
    "o4-mini":           (1.1, 4.4),
    "o3":                (2.0, 8.0),
    "grok-4-fast":       (0.2, 0.5),
    "grok-4":            (3.0, 15.0),
    "grok-3-mini":       (0.3, 0.5),
    "grok-3":            (3.0, 15.0),
    "grok-code-fast":    (0.2, 1.5),
    "gemini-3-pro":      (2.0, 12.0),
    "gemini-2.5-flash-lite": (0.1, 0.4),
    "gemini-2.5-flash":  (0.3, 2.5),
    "gemini-2.5-pro":    (1.25, 10.0),
    "deepseek-chat":     (0.28, 0.42),
    "deepseek-reasoner": (0.28, 0.42),
    "kimi-k2":           (0.6, 2.5),
    "devstral":          (0.4, 2.0),
    "mistral-large":     (2.0, 6.0),
    "llama-3.3-70b":     (0.59, 0.79),
    "sonar":             (1.0, 1.0),
}


def price_for(model):
    model = (model or "").lower()
    for prefix, p in sorted(PRICES.items(), key=lambda kv: -len(kv[0])):
        if model.startswith(prefix) or ("/" in model and model.split("/", 1)[1].startswith(prefix)):
            return p
    return None


def resolve_model(cfg):
    provider = cfg.get("provider", "anthropic")
    model = cfg.get("model") or PROVIDERS[provider][3]
    model = normalize_model(provider, model) if cfg.get("model") else model
    return MODEL_ALIASES.get(provider, {}).get(model, model)


def api_key_for(cfg, provider=None):
    import os
    provider = provider or cfg.get("provider")
    env = PROVIDERS.get(provider, ("", "", "", ""))[2]
    return (os.environ.get(env) if env else "") or cfg.get("api_keys", {}).get(provider, "")
