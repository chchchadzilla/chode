#!/usr/bin/env python3
"""A fake vendor CLI for bridge tests.

Speaks just enough of `claude -p --output-format json` to prove the Plan Bridge end to end without a
subscription: takes the prompt (stdin, or the word after -p), starts the MCP servers named in --mcp-config
the way a real host does, lists their tools, runs the tool calls scripted in $FAKE_CLI_CALLS
([{"name": ..., "arguments": {...}}]) and prints a claude-style result object.

$FAKE_CLI_LOG   → a JSON file describing what it received (argv, prompt, where the prompt came from, system file)
$FAKE_CLI_AUTH  → "out" makes it answer like a signed-out Claude Code
"""
import json
import os
import subprocess
import sys


def rpc(proc, obj):
    proc.stdin.write(json.dumps(obj) + "\n")
    proc.stdin.flush()
    if "id" not in obj:
        return None
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("mcp server closed: " + (proc.stderr.read() or "")[-400:])
        try:
            msg = json.loads(line)
        except Exception:
            raise RuntimeError("non-JSON on the protocol stream: " + line[:200])
        if msg.get("id") == obj["id"]:
            return msg


def main():
    argv = sys.argv[1:]
    opt = {}
    prompt, source = None, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--mcp-config", "--append-system-prompt-file", "--resume", "--model", "--output-format", "--tools",
                 "--allowedTools", "--permission-mode"):
            opt[a] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            continue
        if a in ("-p", "--print"):
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                prompt, source = argv[i + 1], "argv"
                i += 1
        i += 1
    if prompt is None:
        prompt, source = sys.stdin.read(), "stdin"
    log = {"argv": argv, "prompt": prompt, "prompt_source": source, "opt": opt, "system_file": None, "servers": [], "tools": [],
           "results": []}
    if opt.get("--append-system-prompt-file"):
        log["system_file"] = open(opt["--append-system-prompt-file"], encoding="utf-8").read()
    if os.environ.get("FAKE_CLI_AUTH") == "out":
        print(json.dumps({"type": "result", "is_error": True, "result": "Not logged in · Please run /login", "session_id": "s"}))
        return 1
    servers = {}
    if opt.get("--mcp-config"):
        servers = json.load(open(opt["--mcp-config"], encoding="utf-8")).get("mcpServers", {})
    log["servers"] = sorted(servers)
    for name, spec in servers.items():
        proc = subprocess.Popen([spec["command"]] + list(spec.get("args", [])), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, **spec.get("env", {})})
        rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})
        rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        log["tools"] = [t["name"] for t in rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
        for n, call in enumerate(json.loads(os.environ.get("FAKE_CLI_CALLS", "[]")), 10):
            msg = rpc(proc, {"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": call})
            res = msg.get("result") or {}
            log["results"].append({"name": call["name"], "isError": bool(res.get("isError")) or "error" in msg,
                                   "text": (res.get("content") or [{}])[0].get("text", json.dumps(msg.get("error")))})
        proc.stdin.close()
        proc.wait(timeout=20)
    if os.environ.get("FAKE_CLI_LOG"):
        with open(os.environ["FAKE_CLI_LOG"], "w", encoding="utf-8") as f:
            json.dump(log, f)
    print(json.dumps({"type": "result", "is_error": False, "session_id": "sess-1",
                      "result": "did " + ", ".join(r["name"] for r in log["results"]) if log["results"] else "pong",
                      "usage": {"input_tokens": 7, "output_tokens": 3}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
