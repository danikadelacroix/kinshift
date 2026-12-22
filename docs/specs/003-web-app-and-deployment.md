# 003: The web app and the first public link

Status: **approved 19 Dec 2026**, with the chat-thread landing page added the same day at the owner's request.

## 1. What it does

A stranger opens one web address, presses one button, and watches a cancelled
shift get refilled, with the reason shown for every step. Nothing to install
and no sign-up. The page says plainly that the agency is made up.

This spec covers the two screens, the changes the API needs before it can face
the public, and how the whole thing is packaged and put online.

## 2. Rules it must never break

Rules R1 to R10 still apply. In addition:

- R11. A visitor sees only their own sandbox. The browser never holds a tenant
  id it could change; the sandbox is found from an http-only cookie, as now.
- R12. The page never claims more than is true. It says the people are
  invented, that time runs fast, and that messages are read by keyword matching
  until a model is switched on.
- R13. No stranger can make the service do unbounded work: new sandboxes are
  limited per visitor address and in total.
- R14. The front end decides nothing. It shows what the API returns and sends
  what the visitor typed or pressed.

## 3. Behaviour

### 3.1 Landing page (`/`)

The landing page is the product in use, not a description of it. The visitor
plays a caregiver and is asked to cover a shift, in a chat thread that looks
like the messaging app on a phone.

- On the left: a headline, two sentences, and the statements from R12. The
  exact words are in `DESIGN.md`. There is no link to the source code.
- Under those words: one button, "Cancel the next shift".
- On the right: a drawn phone holding a chat thread, empty until the button is
  pressed (changed 19 Dec 2026 at the owner's request, from a plain panel).
- Pressing it creates a sandbox (or reuses the visitor's live one) and calls
  `POST /api/demo/play` (3.3, item 7). The thread then shows who the visitor is
  playing ("You are Sunita, a caregiver") and the real offer message arrives.
- The visitor answers with one tap ("Haan", "Nahi ho payega") or
  types anything. Their message goes through `POST /api/chat/messages` like any
  other, and the system's real reply appears in the thread.
- When the shift is confirmed for them, the message the family received is
  shown under the thread, and a link leads to `/sandbox` to see every step.
- If they answer too late and someone else was confirmed, or say no, the
  thread shows the system's real reply, and the same link.

Every bubble is a message the system really sent or received. Nothing in the
thread is scripted by the page.

### 3.2 Sandbox (`/sandbox`)

| Part | Shows | Comes from |
|---|---|---|
| Header | Agency name, sandbox clock, "time runs 60x" | `GET /api/me` |
| Shift board | Shifts under way and in the next 24 hours, with a status label | `GET /api/shifts`, reloaded on `shift.`, `offer.` and `demo.` events |
| Timeline | Every event, newest first, with its reason. "Reply sent" and "Messages read" rows are left out until the visitor ticks "Show delivery steps" (added 19 Dec 2026: they buried the decisions) | `GET /api/timeline/stream` |
| Chat | Pick any caregiver or family member, read their chat, write as them | `GET /api/people`, `GET` and `POST /api/chat/messages` |
| Demo buttons | "A caregiver cancels" and "A caregiver does not turn up" | `POST /api/demo/cancel`, `POST /api/demo/no-show` |

Cases:

1. **No sandbox, or it has expired** (the API answers 401): the page says so
   and offers "Start a new sandbox". It does not show an error code.
2. **Too many sandboxes** (429): the page shows the API's message.
3. **The live stream drops**: the browser reconnects and asks for events after
   the last one it saw, so nothing is missed or shown twice.
4. **The tab is hidden**: the stream is closed, and reopened when the tab is
   visible again.
5. **A demo button answers 409** (nobody free): the page shows the API's message.
6. **Phone width**: board, timeline and chat stack in one column; nothing
   scrolls sideways.

### 3.3 Changes to the API

1. **Serving the site.** If the built site exists (setting `web_dir`), the API
   serves it: `/` and `/sandbox` return its pages, and its assets are served
   from their own paths. `/api/...` is unchanged. An unknown path returns the
   site's 404 page. The old test page moves to `/test` and is deleted once the
   new screens cover everything it did.
2. **Limit per visitor.** At most 5 new sandboxes per visitor address in any 10
   minutes. The sixth is refused with 429 and "You have started several
   sandboxes in a few minutes. Try again shortly." Behind the host's proxy the
   address is taken from the forwarded header only when `trust_proxy` is set.
3. **Limit in total.** At most 200 live sandboxes. Beyond that, 429 and "The
   demo is busy. Try again in a few minutes."
4. **Reusing a sandbox.** `POST /api/sandbox` with a cookie for a live sandbox
   returns that sandbox and creates nothing.
5. **Health.** `GET /api/health` also says whether the worker has looked for
   work in the last 60 seconds. If not, it answers 503, so the host restarts
   the process.
6. **Stream lifetime.** A stream ends after 10 real minutes. The browser
   reconnects by itself (case 3).

7. **Playing the caregiver.** `POST /api/demo/play` cancels the next scheduled
   shift, exactly as the cancel button does, and marks that shift as the one
   the visitor is answering for. When the first offer for that shift goes out,
   an event `demo.visitor_plays` names the person who received it and gives
   one-tap replies in their language. No simulated reply is sent for that
   person. The other caregivers asked about that shift answer as they
   otherwise would, but 30 sandbox minutes later, so the visitor has about 30
   real seconds before anyone else can take it. The simulator still only sends
   messages (R10).

The limits are kept in memory. That is correct only while there is one
process; the debrief records this as a known limit.

### 3.4 How it is built and shipped

- `web/`: Next.js (App Router), TypeScript, Tailwind, built as a static export.
  Every visual decision (colours, type, spacing, components, banned patterns)
  is in `DESIGN.md` at the top of the repository, and the screens use only its
  tokens.
- The screens are built one slice at a time: the sandbox header and timeline
  first, screenshotted at phone and desktop width and critiqued against
  `DESIGN.md`, before the next part is started.
- One container: stage one builds `web/`, stage two is the Python app with the
  built site copied in. The worker runs inside the API process.
- On each deploy, migrations run as the owner role, then the app starts as the
  app role, so row-level security applies exactly as in tests.
- One always-on machine and one managed Postgres, within about ₹500 a month.
  The host is chosen after reading current prices, and recorded here.
  **Chosen 22 Dec 2026: Azure, on the owner's Azure for Students credit.** A
  small Linux machine in India South Central runs the container behind Caddy
  (HTTPS), and Azure Database for PostgreSQL holds the data, reachable only
  from that machine. (19 Dec's choice, Fly.io with Supabase, was dropped before
  anything was created there.) Since a plain machine has no host watching the
  health check, a job on the machine restarts the app when health fails twice.
- CI publishes the image after the checks pass on `main`; a deploy pulls it.
- CI on every push: ruff, pytest against Postgres, web lint, web tests, web build.

## 4. Acceptance checks

16. With a built site, `/` and `/sandbox` return its pages, an unknown path
    returns its 404 page, and `/api/health` still returns JSON.
17. The sixth new sandbox from one address within 10 minutes is refused with
    429; another address is still served; after 10 minutes the first is too.
18. With the total limit reached, a new sandbox is refused with 429, and an
    expired sandbox does not count towards the limit.
19. Asking for a sandbox while holding a live one returns the same sandbox.
20. Health answers 503 when the worker has not looked for work for 60 seconds,
    and 200 when it has.
21. A stream ends by itself after its lifetime, and a new one asked for
    "after event N" starts at N + 1.
22. (Web, unit) Each event type the shift monitor records turns into a
    timeline line with its reason; an unknown type still shows its reason.
23. (Web, unit) Every shift status has a label, including "reminded, no answer yet".
24. (Browser) On the landing page, one press brings an offer into the thread;
    tapping "yes" brings a confirmation, and the family's message is shown.
25. (Browser) With no sandbox cookie, `/sandbox` offers to start one.
26. (By hand, at the public link) Checks 24 and 25 pass; the no-show button
    finds a replacement; a chat sent as a caregiver gets a reply; the page
    works at phone width; landing page to confirmed replacement is timed
    against the 60-second target.

29. After `POST /api/demo/play`, the first person offered the shift is named
    in a `demo.visitor_plays` event, gets no simulated reply, and is confirmed
    when the visitor says yes as them.
30. In the same demo, nobody else's simulated reply to that shift arrives
    within 30 sandbox minutes of their offer; after that they answer, and a
    visitor who says yes too late is told the shift is filled.
27. (Web, automated) No raw colour value and no off-scale Tailwind value
    appears in `web/src` outside the token file, and every text colour meets
    4.5:1 contrast on every background it is used on, in light and dark.
28. (By hand, from screenshots) Each screen passes the seven verification
    steps in `DESIGN.md`, at 390 and 1440 wide, light and dark, with real,
    empty, error and long content.

## 5. Out of scope

The owner's console, sign-in, the front desk, any live model call, Redis,
Telegram, a custom domain, a results page, and separate API and worker processes.
