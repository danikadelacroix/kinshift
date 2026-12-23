# Design rules: read before any UI work

Status: **approved 19 Dec 2026.** Where this file pins a decision, it
wins over any tool's or skill's defaults.

## Brief

- **Users.** A recruiter or engineer who opens the link once, on a laptop or a
  phone, for about a minute. Later, an agency owner who keeps it open all day.
- **Feeling.** A duty desk at night: calm, exact, a little dense. Operational
  over promotional, quiet over playful, plain over clever.
- **Never.** A generic SaaS landing page, a slide deck, or a chatbot demo.
- **Priority per screen.** Landing: get the visitor into the chat thread,
  answering as a caregiver. Sandbox: make
  it obvious what just happened to the shift, and why. Console: show what is
  waiting for the owner, and let them settle the first thing in one press.
  Enquiries: show where each new family stands and what the front desk has
  learned, so the owner can pick up the callback without reading the chat.
- **References.** `references/*.png` (not in git). Take layout, spacing and
  type discipline; never copy identity, copy or logos.

## Five decisions (made; do not re-decide per component)

1. **Type.** The device's system font for everything (the owner's choice:
   San Francisco on Apple devices, the native face elsewhere), tuned, not
   default: headings weight 600 with letter-spacing -0.02em, body 400 at 0.
   System mono for clock times, phone numbers and ids. `tabular-nums` wherever
   digits line up or change. No web fonts are loaded.
   `--font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
   `--font-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace`
2. **Colour.** Neutrals tinted slightly toward lime, plus one flat accent:
   Lime, the brand colour already chosen. No gradients anywhere, including the
   logo mark, which is a flat lime square with two dark rings.

   | Token | Light | Dark | Used for |
   |---|---|---|---|
   | `--background` | `#F7F8F3` | `#121310` | the page |
   | `--surface` | `#FFFFFF` | `#1C1E18` | panels, inputs |
   | `--foreground` | `#1A1C16` | `#ECEDE6` | text |
   | `--muted-foreground` | `#5B5F52` | `#A3A796` | reasons, times, hints |
   | `--border` | `#E3E5DB` | `#2E3127` | hairlines |
   | `--accent` | `#C8EE3A` | `#C8EE3A` | the primary button, the selected row |
   | `--accent-foreground` | `#1A1C16` | `#1A1C16` | text on the accent |
   | `--accent-text` | `#4F6B00` | `#C8EE3A` | links, focus ring |
   | `--success` | `#1E7A3C` | `#4BD98F` | confirmed, checked in |
   | `--danger` | `#B42318` | `#FF6B5E` | escalated, errors |
   | `--warning` | `#8A5A00` | `#FFB340` | searching, waiting |
| `--scrim` | `#1A1C16` | `#000000` | behind a dialog, at half strength |

   Lime is a fill, never text on a light background (it fails contrast);
   `--accent-text` is the readable form. Accent covers at most a tenth of any
   screen: one primary button, the selected item, focus, and the visitor's own
   chat bubbles. Text contrast at
   least 4.5:1, checked with a script, not by eye. State is never shown by
   colour alone: a status is a word, with a small square marker beside it.
3. **Layout.** Left-aligned on a grid. Landing container 1200px, sandbox
   and console 1440px. Gutters 16 / 24 / 32px (phone / tablet / desktop). Section padding
   64px desktop, 48px phone. Phone first: styles without a prefix are the
   phone; checked at 390, 1280 and 1440. A component that sits beside others
   takes its shape from its own width (a container query), not the window's:
   on a 1280 laptop a panel in a three-column page is narrower than the same
   panel alone on a tablet. (Added 22 Dec 2026: the shift board cut names to
   one letter at 1200 to 1400 wide, on the live site.)
4. **Density.** Landing: comfortable. Sandbox and console: compact (rows 40px,
   body 14px).
   Never mixed on one screen.
5. **Words.** Plain sentences, sentence case. A headline says what it is and
   who it is for in under eight words. A button is a verb naming the result.
   Errors say what happened and what to do. Banned: unlock, supercharge,
   seamless, elevate, empower, effortless, all-in-one, AI-powered, "in
   seconds", "not just X, it's Y". The page never talks about its own stack,
   except one honest line on how a message is read: by keyword matching, or
   by a language model run by another company. No provider and no model is
   ever named.

## Scales (pick only from these)

- **Spacing:** 4, 8, 12, 16, 24, 32, 48, 64, 96px. The gap between groups is
  always larger than the gap inside a group.
- **Type:** 12, 14, 16, 18, 20, 24, 30, 36, 48, 60px, set in rem. Body 16px
  (14px in the sandbox), line-height 1.5; headings 1.1 to 1.3. Landing headline
  60px desktop, 36px phone. Weights 400, 500, 600 only. Three text colours:
  foreground, muted, accent-text. Line length at most 65ch. Inputs 16px.
- **Radius:** 6px for buttons and inputs, 10px for panels. Nothing else.
- **Shadow:** none. Separation is whitespace first, then a background shift,
  then a hairline. Never two of these for one edge. A dialog is lifted by the
  scrim behind it, not by a shadow.
- **Motion:** one moment per screen: a new timeline row fades in over 200ms
  (opacity and 4px of travel, ease-out). Button press 120ms. Nothing else
  moves. With `prefers-reduced-motion`, nothing moves at all.

## Components and states

- Components live in `web/src/components`. Week 4 needs only a button, a text
  input, a native select, a panel and a status label; all are native elements
  styled with the tokens. A component library (shadcn/ui on Radix) comes in
  when the first menu or dialog is needed, which is the owner's console. Menus,
  dialogs and custom selects are never hand-built.
- **Dialogs (added with the console, 22 Dec 2026).** `Dialog.tsx` is the Radix
  dialog primitive (the `radix-ui` package) wrapped the way shadcn/ui wraps it,
  and styled only with this file's tokens. shadcn's own installer is not run:
  it writes its own palette and radii into `globals.css`, which this file
  forbids. Radix supplies what must not be hand-built: the focus trap, Escape
  and the page behind made inert. Focus returning to the button that opened
  the dialog is done in `Dialog.tsx`: Radix returns it to its own trigger
  part, and these dialogs are opened by the case's action buttons instead. A dialog is a `--surface` panel with the 10px radius and a hairline,
  at most 48ch wide, over `--scrim` at half strength. It has a title that says
  what will happen, one sentence on the consequence, then the action that does
  it and a way out, left-aligned in that order. A dialog is used only when an
  action needs a choice (who to assign) or cannot be taken back (closing a
  shift unfilled). Everything else acts on one press.
- One filled (accent) button per screen. A dialog counts as its own screen: it
  has its one filled button, and the page's is behind the scrim. On the
  console the filled button is the first action the API allows for the
  selected case; with nothing selected it is the demo button. Secondary
  buttons are outlined, tertiary are text. Heights 36 and 44px. While waiting, a button keeps its
  width, says what it is doing ("Starting…") and sets `aria-busy`.
- Every control has default, hover, focus-visible (2px ring in `--accent-text`,
  2px offset), active and disabled. Touch targets at least 44px on the phone.
- Labels sit above inputs and stay visible. No placeholder used as a label.
- **Chat thread, inside a phone.** On the landing page the thread sits in a
  drawn phone, so it reads as a text conversation at a glance (owner's request,
  19 Dec 2026: the bordered box read as a presentation). The phone is a
  `--device` body 360px wide and 640px tall on screen, with a `--surface`
  screen: a contact header (logo mark and "Kinshift"), the thread, and a
  composer (pill field and a round send button). The phone's size and its 44px
  and 34px corners are the one place off the spacing and radius scales; they
  live in `.device` in `globals.css` and nowhere else. No fake status bar: no
  invented time, signal or battery.
- **Bubbles.** The other side's on the left filled with `--bubble`, the
  visitor's own on the right filled with `--accent`. 18px rounded with one 6px
  corner toward the sender, at most 80% of the thread's width, 16px text. One
  centred muted line at the top gives the sandbox day and time. One-tap replies
  are outlined pills above the composer. The newest message is kept in view.
  The thread is a real conversation: it never shows a message the system did
  not send or receive.
- **The one primary button stays outside the phone**, under the headline. On a
  narrow screen pressing it scrolls the phone into view.
- **Console chat.** The owner reads someone else's conversation, so there are
  three writers, told apart by words first: each run of messages is headed by
  who wrote it (the person's name, "Kinshift", or "You"). The person is on the
  left in `--bubble`. The agency's side is on the right: Kinshift's messages
  in `--bubble`, the owner's own in `--accent`. A message that arrived while
  the owner holds the chat says "Waiting for you" under it, until the owner
  writes after it; once the chat is handed back it says "Kinshift did not
  answer this". Only the last of a run says it.
- **Case rows.** A case in the inbox is one button the full width of its
  panel: what kind it is (a word with a small square marker), who or which
  shift, the reason, and how long ago on the agency's clock. The selected row
  is filled with `--accent` and all of its text is `--accent-foreground`
  (muted text on lime fails contrast in the dark theme).
- **Screen links.** The sandbox, the console and the enquiries screen name
  each other in the page header, in that order. The screen you are on is foreground text at weight 500 with a 2px
  `--accent` line under it; the other is a muted link that turns foreground
  on hover, with a transparent line so nothing moves. A line under a name
  always means "you are here". (Added 22 Dec 2026: an underlined accent link
  beside a plain current name read as the current tab.)
- **Enquiry rows.** An enquiry in a list is one button the full width of its
  panel, built like a case row: its stage (a word with a small square marker),
  how long ago, the family, and what is known so far in one line. A closed
  one shows how it ended instead of its stage. The selected row is filled
  with `--accent`.
- **An enquiry on screen.** The stage, then the facts as a two-column list in
  the order the front desk asks for them (care, area, starts, for, caregiver),
  then the price and the callback. A detail not yet known says "Not known
  yet" in muted text, so the list never changes length while an enquiry
  fills in. The price is shown as the rate card's own line, with the words
  "from the rate card" after it: the screen never formats a price itself.
  When the owner has it, the first row is "Reason" with the API's reason.
- **"Yet" is a promise.** Say "not known yet" only while something may
  still arrive. Once a thing is closed, drop the word: "Not known". (Added
  23 Dec 2026: a closed enquiry said "Not booked yet".)
- **An error sits beside the control that caused it.** A panel with two
  controls far apart (the sandbox chat: adding a family at the top, sending
  a message at the bottom) keeps one error line under each, not one for the
  panel. (Added 23 Dec 2026: on a phone the refusal to add a sixth family
  appeared a full screen below the button that was pressed.)
- **The filled button on the enquiries screen** is the first action the API
  lists for the selected enquiry; with none selected, or once it is closed,
  it is the demo button. Closing cannot be taken back, so both closing
  actions ask first, in a dialog.
- **A scrolling box is positioned** (`relative`). A visually hidden label
  inside it (`sr-only`) is taken out of the flow, and only a positioned box
  holds it; otherwise it sits far below the panel and the whole page scrolls.
  (Added 22 Dec 2026: a long chat in the console made the page scroll by the
  length of the chat. A test in `tokens.test.ts` checks every scrolling box.)
- **A caution sits beside the field it is about, in foreground text.** Muted
  text is for reasons, times and hints. A line that asks the visitor not to
  type something is none of those: it is foreground, and it is next to the
  field, not in a footer. (Added 23 Dec 2026, with the model reader.)
- **A draft that was not sent never looks like a message.** On the timeline
  it is muted and begins "Not sent:". Only what was said is shown as a plain
  quote. (Added 23 Dec 2026.)
- The product never links to its source code or names its stack.
- No icons apart from the logo mark. No emoji as icons, ever.
- Every list ships four states: empty (a sentence saying why, and what fills
  it), loading (grey rows of the real height, so nothing jumps), error (what
  happened, what to do, typed text kept), and long content (a long name, a
  long Hindi message, forty timeline rows).

## Real words (written before layout)

- **Headline:** Cancelled shifts, refilled over chat.
- **Under it:** Kinshift messages the caregivers who are free and suitable, a
  few at a time, confirms exactly one, and tells the family who is coming.
  Try it on a made-up agency.
- **Primary button:** Cancel the next shift
- **In the thread, before it starts:** A caregiver is booked for the next
  shift. Cancel for them, then answer as the person Kinshift asks to step in.
  (Not "tonight": the next shift is whatever comes next on the sandbox clock.)
- **In the thread, once started:** You are {name}, a caregiver. Kinshift has
  just asked you to cover a shift.
- **After a confirmation:** The family was told: "{the real message}".
  See every step
- **Beside the thread:** Everyone here is invented. An hour passes in a
  minute. Then how a message is read, which the server says (`/api/reading`),
  never the page. With keywords, in the same muted line: Messages are read
  by keyword matching for now; a language model comes later. With a model,
  as its own line in foreground text: What you type is read by a language
  model run by another company. Do not type real names, phone numbers or
  addresses. Until the server has answered, neither.
- **Sandbox, how a message is read:** with keywords, the footer line as
  before: Everyone here is invented, and so are the prices. Messages are read
  by keyword matching for now; a language model comes later. With a model
  the footer keeps its first sentence, and the line about the model sits
  under the message field in the chat panel, in foreground text.
- **Timeline, a reply a model worded (titles; the reason under each is the
  API's own sentence):** Reply worded by a model. Model’s draft refused.
  Reply not worded by a model. Model calls used up. Under a refused draft,
  in muted text: Not sent: “{the draft}”.
- **Thread before the first message arrives:** Asking the caregivers who are
  free…
- **Sandbox empty timeline:** Nothing has happened yet. Cancel a shift, or
  write to someone as a caregiver.
- **Expired sandbox:** This sandbox has ended. They last two hours. Start a
  new one to carry on.
- **Console, panel titles:** Waiting for you. Case. Chat. Settled.
- **Console, kinds of case:** Shift not filled. Yes, with a condition. Chat
  needs you.
- **Console, case headlines:** Nobody has taken {client}'s shift. {name} said
  yes, with a condition. {name}'s chat needs you.
- **Console, actions (each names its result):** Assign someone. Search again.
  Close without a caregiver. Accept the condition. Turn it down. Take over
  the chat. Write to {name}. Hand back to Kinshift (while the owner holds the
  chat) or Mark as done (otherwise).
- **Console, under the actions (one sentence on what the first one does):**
  an uncovered shift: Assigning books them at once: they are told, and so is
  the family. A condition: Accepting confirms {name} for the shift as it
  stands. The times do not change, so settle the condition with them in the
  chat. A chat: While you hold a chat, Kinshift does not answer {name}.
- **Console, empty inbox:** Nothing is waiting. A case arrives when a shift
  cannot be filled, when a caregiver says yes with a condition, or when a
  message cannot be understood.
- **Console, demo button:** Cancel a hard-to-fill shift. Under it: The first
  caregiver asked will say yes with a condition and the rest will say no, so
  both kinds of case arrive here.
- **Console, no case selected:** Pick a case from the list to see what
  happened and what you can do.
- **Console, nothing settled:** Nothing settled yet. A case moves here when
  you act on it or it is no longer needed.
- **Console, assign dialog:** Assign a caregiver to this shift. They are
  booked at once and told by message; the family is told who is coming.
  Button: Assign {name}. Way out: Cancel.
- **Console, close dialog:** Close this shift without a caregiver? The family
  is told that nobody could be arranged. This cannot be taken back here.
  Button: Close without a caregiver. Way out: Keep it open.
- **Console, chat state:** Kinshift is answering {name}. / You hold this chat.
  Kinshift is not answering {name}.
- **Console, a refused action:** the API's own sentence, then: The case has
  been reloaded.
- **Console, the lists could not be loaded:** the API's own sentence, and a
  button: Try again. In the list under it: This list was not loaded.
- **Sandbox chat, new families:** the "Write as" list has a third group, New
  families. Button: Write as a new family (while waiting: Adding…). With a
  new family chosen and no messages: No messages with {name} yet. Write as
  them below, for example “Papa ke liye raat ki care chahiye, Sector 45
  mein”. Under the list, while a new family is chosen: New families are
  answered by the front desk. Its prices are invented: {the rate card's
  lines}. Callbacks are booked in office hours, {office hours}. A refusal
  to add one (the API's own sentence) is shown under the button.
- **Enquiries, panel titles:** Open. Enquiry. Chat. Closed.
- **Enquiries, stages:** Asking for details. Offered callback times. Callback
  booked. With you. Closed.
- **Enquiries, how one ended:** Closed as won. Closed as lost. Area not
  served.
- **Enquiries, headings:** {name}’s enquiry. Once closed, how it ended.
- **Enquiries, the facts:** Care: Day, 12 hours / Night, 12 hours / 24 hours.
  Area. Starts: {weekday, day and month}. For: Their father / Their mother /
  Their husband or wife / Themselves / Their child / Someone else.
  Caregiver: No preference / A woman / A man. Price told: {the rate card's
  line}, from the rate card, or: Not told yet. Callback: {weekday and
  time}; while two are on offer: Offered {time} or {time}; otherwise: Not
  booked yet. A detail nobody has given: Not known yet. Once closed, the
  same three without "yet": Not known. Not told. Not booked. Area, when the
  enquiry ended as not served: Outside the areas served. Opened and Closed:
  how long ago. Once closed, a first row: Was: {name}’s enquiry.
- **Enquiries, one line of what is known (a row):** the known facts joined by
  commas, for example: Night, 12 hours, Sector 21, from Tue 6 Jan, for their
  father. With nothing known: Nothing known yet.
- **Enquiries, actions:** Close as won. Close as lost. While waiting:
  Closing…
- **Enquiries, under the actions (one sentence per stage):** asking: Kinshift
  is still asking {name} for details. Offered: Kinshift has offered {name}
  two callback times and is waiting for one to be picked. Booked: Call {name}
  at {time}, then close the enquiry with how it went. With you: Kinshift has
  stopped asking {name} questions. Read the chat and take it over to reply.
- **Enquiries, why it is with the owner:** a row in the facts, Reason: {the
  API's reason}.
- **Enquiries, closing dialogs:** Close this enquiry as won? / Close this
  enquiry as lost? It moves to Closed and its callback time is freed.
  {name} is not told. This cannot be taken back here. With no callback time
  held or on offer: It moves to Closed. {name} is not told. This cannot be
  taken back here. Button: Close as won / Close as lost. Way out: Keep it
  open.
- **Enquiries, empty list:** No enquiries yet. One opens when someone who is
  not a client writes in.
- **Enquiries, demo button:** A new family writes in. Under it: A simulated
  family writes in and answers each question, so you can watch an enquiry
  reach a booked callback. Once pressed: {name} is writing in. Their enquiry
  appears here in a few seconds.
- **Enquiries, none selected:** Pick an enquiry from the list to see what is
  known and what was said.
- **Enquiries, nothing closed:** Nothing closed yet. An enquiry moves here
  when you close it, or when the family lives where the agency does not work.
- **Enquiries, a refused action:** the API's own sentence, then: The enquiry
  has been reloaded.
- **Enquiries, the lists could not be loaded:** as on the console: the
  API's own sentence, and a button: Try again. In the list under it: This
  list was not loaded.
- **Enquiries, under the page:** Everyone here is invented, and so are the
  prices. In a sandbox you are the owner, so there is no sign-in.
- No statistics, testimonials or logos appear anywhere. The simulation
  numbers stay in the repository until there is a results page.

## Ban list

Gradients of any kind, gradient text, glow blobs, glass effects, centred
everything, the stock section order (hero, logos, features, testimonials,
pricing, call to action), rows of identical icon cards, icons in tinted
circles, cards inside cards, a card around everything, emoji icons, small
uppercase labels above headings, pulsing "live" badges, pill badges, the same
radius and shadow on everything, fade-up on every section, hover lift on
cards, counting-up numbers, lorem ipsum, invented metrics, raw hex values in
components, off-scale spacing or sizes, Tailwind's built-in colour classes.

## Verification (every screen, before it is called done)

1. Screenshot 390x844, 1280x800 and 1440x900, light and dark, into `.review/` (not in
   git), and read the images.
2. Three critique passes, each written down before any file changes:
   structure and hierarchy; type and spacing against the scales; the ban list.
   Then fix, in small changes, and screenshot again.
3. Search `web/src` for raw hex values and arbitrary Tailwind values: none
   outside the token file.
4. Keyboard only: every control reachable, focus visible.
5. Contrast script passes for every text token on every background token.
6. No sideways scroll at 390px; browser console clean.
7. Real, empty, error and long-content states all seen in a screenshot.
