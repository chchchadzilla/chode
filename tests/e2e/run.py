"""Browser tests for the Deck. Not part of `pytest` (they need Node and Playwright); run them by hand:

    python tests/e2e/run.py tests/e2e/deck-chat.spec.js
    python tests/e2e/run.py tests/e2e/deck-fleet.spec.js

Each run starts a scripted model, a throwaway CHODE home and project, and the real Deck, then drives the page in
headless Chromium and prints PASS/FAIL per check. Screenshots land in a temp folder that is printed at the end.
"""
import json, os, re, shutil, subprocess, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from mock_server import MockLLM
S = tempfile.mkdtemp(prefix="chode-e2e-")
os.makedirs(S + "/shots")
spec = sys.argv[1]; mode = sys.argv[2] if len(sys.argv) > 2 else "ask"
home, proj = f"{S}/home-deck", f"{S}/proj-deck"
for d in (home, proj): shutil.rmtree(d, ignore_errors=True)
os.makedirs(home + "/.chode"); os.makedirs(proj)
env0 = dict(os.environ, HOME=home, GIT_CONFIG_NOSYSTEM="1")
for c in (["git", "init", "-q", "-b", "main"], ["git", "config", "user.name", "T"], ["git", "config", "user.email", "t@e.x"]):
    subprocess.run(c, cwd=proj, env=env0, check=True)
open(proj + "/app.py", "w").write("def greet(name):\n    return 'hello ' + name\n\nprint(greet('world'))\n")
open(proj + "/README.md", "w").write("# demo\n\nA tiny demo project.\n")
subprocess.run(["git", "add", "-A"], cwd=proj, env=env0, check=True); subprocess.run(["git", "commit", "-qm", "init"], cwd=proj, env=env0, check=True)

def reply(body):
    msgs = body.get("messages") or []
    lu = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    said = str(msgs[lu].get("content")) if lu >= 0 else ""
    task = said.split("The task:")[-1]
    step = sum(1 for m in msgs[lu + 1:] if m.get("role") == "assistant")
    if "Review notes" in said:
        return [{"content": "Applying your notes.", "tool_calls": [{"name": "edit_file", "arguments": {"path": "app.py", "old_str": "'hello '", "new_str": "'hey '"}}]},
                "Changed the greeting as your note asked."][step] if step < 2 else "ok"
    if "slow" in task:
        return [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "sleep 20"}}]}, "finished sleeping"][step] if step < 2 else "ok"
    if "command" in task:
        return [{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "echo built > built.txt"}}]}, "Built it: see built.txt."][step] if step < 2 else "ok"
    if "boom" in task:
        return {"content": "", "tool_calls": [{"name": "nope_tool", "arguments": {}}]} if step == 0 else "That tool does not exist."
    return [{"content": "I'll add a farewell function.", "tool_calls": [{"name": "edit_file", "arguments": {"path": "app.py", "old_str": "print(greet('world'))", "new_str": "def bye(name):\n    return 'bye ' + name\n\nprint(greet('world'))\nprint(bye('world'))"}}]},
            "Done. I added `bye()` to **app.py** and call it at the end.\n\n- one new function\n- one new line of output"][step] if step < 2 else "ok"

with MockLLM(script=reply) as m:
    cfg = {"provider": "local", "model": "mock-1", "mode": mode, "base_urls": {"local": m.url}, "fallbacks": False, "retries": 0, "plan_fallback": False,
           "intro": False, "skip_menu": True, "rag": {"auto_index": False}, "order": {"auto_backup_hours": 0, "auto_check": False},
           "memory": {"auto_reflect": False}, "conscience": {"reflect": False}, "gui": {"open_browser": False, "port": 7400}, "fleet": {"runners": 2}}
    json.dump(cfg, open(home + "/.chode/config.json", "w"))
    env = dict(os.environ, HOME=home, CHODE_HOME=home + "/.chode", CHODE_NO_INTRO="1", GIT_CONFIG_NOSYSTEM="1", PYTHONPATH=ROOT, PYTHONUNBUFFERED="1")
    deck = subprocess.Popen([sys.executable, "-m", "chode", "gui"], cwd=proj, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url = None; t0 = time.time(); seen = ""
    while time.time() - t0 < 30 and not url:
        line = deck.stdout.readline(); seen += line
        mm = re.search(r"(http://127\.0\.0\.1:\d+/t/\S+/)", line)
        if mm: url = mm.group(1)
    if not url:
        print("deck did not start:\n" + seen); deck.kill(); sys.exit(1)
    try:
        p = subprocess.run(["node", spec, url, proj, S + "/shots"], capture_output=True, text=True, timeout=240, env=dict(os.environ, NODE_PATH=os.environ.get("NODE_PATH", "")))
        print(p.stdout[-7000:]); print(p.stderr[-3000:])
    finally:
        deck.terminate()
        try: print("--- deck output tail:\n" + (deck.communicate(timeout=10)[0] or "")[-1500:])
        except Exception: deck.kill()
    print("--- project:", sorted(os.listdir(proj)), "| model requests:", len(m.requests), "| screenshots:", S + "/shots")
