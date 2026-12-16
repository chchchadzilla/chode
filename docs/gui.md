# The Deck (GUI)

```
chode gui            # standalone
/gui                 # from a running session (same history, same brain; q returns to the terminal)
chode gui --port 9000
```

## The window you started it from

The Deck is a page in your browser, and the terminal window you started it from is its engine. That window
prints the link, says it is running, and then stays busy for as long as the Deck is open: it takes no commands
and prints nothing more. That is how it is meant to look. It is not frozen.

- **o** opens the Deck in the browser again (if you closed the tab, or it never opened).
- **q** stops the Deck and gives you the window back. Ctrl-C does the same. So does closing the window.
  On Windows, started from `chode-start.bat`, prefer **q**: after Ctrl-C the command prompt asks
  "Terminate batch job (Y/N)?", which is Windows asking, not CHODE.

The link always opens the Deck that printed it. If the usual port (7331) is busy, because another Deck is
still open or one has only just closed, the Deck says so and uses the next port; each Deck has its own link,
and an old link opened in a browser says to use the new one.

The link is on screen at once. Checking your model and starting MCP servers happens behind the page; the page
says "Warming up" if that takes more than a moment, and a message you type meanwhile is sent when it is done.

## What it is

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
  permission card waits for you: for a whole day, after which it counts as a no.
- **The wall.** Open a run to see all its runners side by side: state, time, files changed, the check result,
  and what it wants if it needs you, with **Allow** and **Deny** right on the card.
- **A runner.** Its whole transcript, live. The message box now talks to that runner ("Tell").
- **Changes.** A runner's diff as a table. Click a line number, write a note, add as many as you like, then
  send them all back. Each note carries the line of code it points at, so the runner knows what you mean even
  after the file has moved on. **Keep**, **Drop** and **Stop** are here too.
- **Composer.** **Send** talks to this session. **Race** gives the same text to several brains
  ([fleet.md](fleet.md)); **Side** sends one runner off in the background. **Stop** ends this session's turn
  within about half a second while the model is thinking or writing, while a command runs, and during a web
  fetch. A call to a tool server you added (MCP) finishes that one call first. Drop a file on the box, or use
  the paperclip, to attach it.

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

- Bound to `127.0.0.1`. Every route carries a random per-launch key; without it the server answers 404. The
  bare address (`http://127.0.0.1:7331/`) does not lead to the keyed one, so another program on your computer
  can't get the key by asking: open the Deck with the link CHODE printed.
- A request is refused unless it names the Deck's own address and comes from the Deck's own page. That stops a
  web page on another site from reaching it, including one that points its own name at your computer.
- The page sends `Referrer-Policy: no-referrer`, so the key never rides along when you click a link.
- Commands that ask questions you answer by typing (`/plans`, `/login`, `/import`) say so and send you to the
  terminal instead of waiting for a keyboard the page doesn't have.
- Settings the page can change are a short allow-list (mode, appearance, how many runners, the check command,
  notifications). It cannot read or set API keys.
- Attached files are saved under `./.chode/uploads/` with their names flattened; 8 MB at most.
- Resuming a past session saves the one you were in to its own file first; from then on the resumed one is
  the one that is written.
- Late joiners get the session's transcript replayed from memory. Nothing is stored by the page itself except
  your light/dark choice.

Browser tests for the page live in `tests/e2e/` (Node + Playwright; run by hand, see the top of
`tests/e2e/run.py`).
