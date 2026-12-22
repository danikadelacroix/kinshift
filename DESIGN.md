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
  it obvious what just happened to the shift, and why.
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

   Lime is a fill, never text on a light background (it fails contrast);
   `--accent-text` is the readable form. Accent covers at most a tenth of any
   screen: one primary button, the selected item, focus, and the visitor's own
   chat bubbles. Text contrast at
   least 4.5:1, checked with a script, not by eye. State is never shown by
   colour alone: a status is a word, with a small square marker beside it.
3. **Layout.** Left-aligned on a grid. Landing container 1200px, sandbox
   1440px. Gutters 16 / 24 / 32px (phone / tablet / desktop). Section padding
   64px desktop, 48px phone. Phone first: styles without a prefix are the
   phone; checked at 390, 1280 and 1440. A component that sits beside others
   takes its shape from its own width (a container query), not the window's:
   on a 1280 laptop a panel in a three-column page is narrower than the same
   panel alone on a tablet. (Added 22 Dec 2026: the shift board cut names to
   one letter at 1200 to 1400 wide, on the live site.)
4. **Density.** Landing: comfortable. Sandbox: compact (rows 40px, body 14px).
   Never mixed on one screen.
5. **Words.** Plain sentences, sentence case. A headline says what it is and
   who it is for in under eight words. A button is a verb naming the result.
   Errors say what happened and what to do. Banned: unlock, supercharge,
   seamless, elevate, empower, effortless, all-in-one, AI-powered, "in
   seconds", "not just X, it's Y". The page never talks about its own stack,
   except the one honest line that messages are read by keyword matching.

## Scales (pick only from these)

- **Spacing:** 4, 8, 12, 16, 24, 32, 48, 64, 96px. The gap between groups is
  always larger than the gap inside a group.
- **Type:** 12, 14, 16, 18, 20, 24, 30, 36, 48, 60px, set in rem. Body 16px
  (14px in the sandbox), line-height 1.5; headings 1.1 to 1.3. Landing headline
  60px desktop, 36px phone. Weights 400, 500, 600 only. Three text colours:
  foreground, muted, accent-text. Line length at most 65ch. Inputs 16px.
- **Radius:** 6px for buttons and inputs, 10px for panels. Nothing else.
- **Shadow:** none in week 4. Separation is whitespace first, then a
  background shift, then a hairline. Never two of these for one edge.
- **Motion:** one moment per screen: a new timeline row fades in over 200ms
  (opacity and 4px of travel, ease-out). Button press 120ms. Nothing else
  moves. With `prefers-reduced-motion`, nothing moves at all.

## Components and states

- Components live in `web/src/components`. Week 4 needs only a button, a text
  input, a native select, a panel and a status label; all are native elements
  styled with the tokens. A component library (shadcn/ui on Radix) comes in
  when the first menu or dialog is needed, which is the owner's console. Menus,
  dialogs and custom selects are never hand-built.
- One filled (accent) button per screen. Secondary buttons are outlined,
  tertiary are text. Heights 36 and 44px. While waiting, a button keeps its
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
- The product never links to its source code or names its stack.
- No icons in week 4 apart from the logo mark. No emoji as icons, ever.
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
  minute. Messages are read by keyword matching for now; a language model
  comes later.
- **Thread before the first message arrives:** Asking the caregivers who are
  free…
- **Sandbox empty timeline:** Nothing has happened yet. Cancel a shift, or
  write to someone as a caregiver.
- **Expired sandbox:** This sandbox has ended. They last two hours. Start a
  new one to carry on.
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
