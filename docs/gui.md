# The Deck (GUI)

```
chode gui            # standalone
/gui                 # from a running session (same history, same brain; Ctrl-C returns to the terminal)
chode gui --port 9000
```

One page, served by Python's `http.server` on your own computer. No framework, no build step, and nothing
loaded from the internet: a Content-Security-Policy header enforces that.

## What is on it

- **Header.** Four counts you can click: *Needs you*, *Working*, *Done*, *Failed*. The number that needs you is
  also in the tab title and on the tab's icon, so you can see it from another tab. **Search** (Ctrl K) jumps to
  any runner or past session and runs any command. The gear opens one short settings sheet.
- **Left rail.** This session, every run of the project with its runners (the ones that need you first), and
  **History**: your past sessions, with a search box that looks through what was said *and* what the tools did.
  Click one to resume it.
- **This session.** Your messages, the answer as it streams, tool work folded behind "Worked · 3 steps",
  permission cards with the diff, errors that stay on screen with a Copy button until you dismiss them. A
  permission card waits for you; it is never denied on a timer.
- **The wall.** Open a run to see all its runners side by side: state, time, files changed, the check result,
  and what it wants if it needs you, with **Allow** and **Deny** right on the card.
- **A runner.** Its whole transcript, live. The message box now talks to that runner ("Tell").
- **Changes.** A runner's diff as a table. Click a line number, write a note, add as many as you like, then
  send them all back. Each note carries the line of code it points at, so the runner knows what you mean even
  after the file has moved on. **Keep**, **Drop** and **Stop** are here too.
- **Composer.** **Send** talks to this session. **Race** gives the same text to several brains
  ([fleet.md](fleet.md)); **Side** sends one runner off in the background. **Stop** ends this session's turn
  within about half a second, even in the middle of a command. Drop a file on the box, or use the paperclip,
  to attach it.

| key | does |
|---|---|
| Enter | send (Shift Enter for a new line) |
| Ctrl Enter | race the text in the box |
| Ctrl K | search: runners, sessions, commands |
| Ctrl . | stop this session's turn |
| Esc | back to this session |
| ? | help |

Notifications (when the tab is in the background) fire for two things only: a runner or the session needs you,
and a run finished. The page asks for permission the first time you start a run, not when it loads.

It works on a phone-sized screen (the rail folds behind the ☰ button), in dark and light, with reduced motion,
and with a keyboard alone.

## Security

- Bound to `127.0.0.1`. Every route carries a random per-launch token; without it the server answers 404.
- The page sends `Referrer-Policy: no-referrer`, so the token never rides along when you click a link.
- Settings the page can change are a short allow-list (mode, appearance, how many runners, the check command,
  notifications). It cannot read or set API keys.
- Attached files are saved under `./.chode/uploads/` with their names flattened; 8 MB at most.
- Late joiners get the session's transcript replayed from memory. Nothing is stored by the page itself except
  your light/dark choice.

Browser tests for the page live in `tests/e2e/` (Node + Playwright; run by hand, see the top of
`tests/e2e/run.py`).
