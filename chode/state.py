"""Shared runtime state (one App per process) so tool executors, the agent loop,
the REPL and the GUI all see the same checkpoints, skills, todos, MCP and UI."""
import threading


class App:
    def __init__(self, cfg, ui=None):
        from .session import Checkpoints
        from .skills import discover_skills, ensure_builtin_skills
        self.cfg = cfg
        self.checkpoints = Checkpoints()
        ensure_builtin_skills()
        self.skills = discover_skills()
        self.todos = []               # [{"text": str, "status": "pending|in_progress|done"}]
        self.mcp = None               # McpManager
        self.ui = ui                  # TerminalUI / WebUI
        self.pending_context = []     # extra context prepended to the next user message
        self.touched_files = []       # files modified this session (for /diff, autocommit)
        self.session_events = []      # ledger events this session (for conscience reflection)
        self.client = None            # LLMClient (set by the REPL/GUI)
        self.perms = None             # Permissions
        self.history = None           # live conversation (list) — GUI/subagents peek at it
        self.oneshot = False
        self.memory_hits = 0
        self.memory = None            # memory.MemoryStore (lazy)
        self.index = None             # rag.Index (lazy)
        self.hooks = None             # hooks.HookRunner
        self.agent_depth = 0          # spawn_agent nesting
        self.cancel = threading.Event()   # the Deck's stop button: the running turn unwinds like a Ctrl-C
        self.stoppable = False            # True where `cancel` is how a turn is stopped (the Deck's worker thread)
        self.session_id = self.checkpoints.session_id

    def memory_store(self):
        if self.memory is None:
            from .memory import MemoryStore
            self.memory = MemoryStore(self.cfg)
        return self.memory

    def rag_index(self):
        if self.index is None:
            from .rag import Index
            self.index = Index(cfg=self.cfg)
            self.index.load()
        return self.index

    def touch(self, path):
        p = str(path)
        if p not in self.touched_files:
            self.touched_files.append(p)


APP = None


def app():
    return APP


def set_app(a):
    global APP
    APP = a
    return a


def interruptible(fn):
    """Run a call that can sit waiting on the network (a request to the model, a web fetch) so that Stop is
    noticed within a fraction of a second instead of when the other side finally answers. The call runs in a
    helper thread while this one watches the stop flag; an abandoned call's result is closed and thrown away.
    In a terminal nothing changes: Ctrl-C already interrupts a waiting call there."""
    a = APP
    if a is None or not a.stoppable:
        return fn()
    box, dropped = {}, threading.Event()

    def run():
        try:
            box["value"] = fn()
        except BaseException as e:
            box["error"] = e
        if dropped.is_set() and hasattr(box.get("value"), "close"):
            try:
                box["value"].close()        # a response nobody will read: stop the server generating it
            except Exception:
                pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        t.join(0.1)
        if a.cancel.is_set() and t.is_alive():
            dropped.set()
            raise KeyboardInterrupt
    if "error" in box:
        raise box["error"]
    return box["value"]


def pause(seconds):
    """time.sleep that a stop request cuts short."""
    import time
    end = time.time() + seconds
    while True:
        check_cancel()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.1, left))


def check_cancel():
    """Called wherever a turn waits (the model's stream, a shell command, a vendor CLI): if someone pressed
    stop, leave the same way a Ctrl-C would."""
    a = APP
    if a is not None and a.cancel.is_set():
        raise KeyboardInterrupt
