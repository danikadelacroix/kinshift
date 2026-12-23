// Spec 006, check 127: the pages say how a message is read, and the server
// decides which sentence. Until it has answered, they say neither.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Steps } from "./Timeline";
import { Caution, HowItIsRead } from "./ReadingNote";

const KEYWORDS = "Messages are read by keyword matching for now; a language model comes later.";
const MODEL =
  "What you type is read by a language model run by another company. Do not type real names, phone numbers or addresses.";

const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

test("with keywords, the keyword sentence is shown and the model one is not", () => {
  const note = text(renderToStaticMarkup(<HowItIsRead reader="keywords" />));
  expect(note).toContain(KEYWORDS);
  expect(note).not.toContain("language model run by another company");
  expect(renderToStaticMarkup(<Caution reader="keywords" />)).toBe("");
});

test("with a model, the sentence about another company's model is shown and the keyword one is not", () => {
  const caution = renderToStaticMarkup(<Caution reader="model" />);
  expect(text(caution)).toBe(MODEL);
  expect(text(renderToStaticMarkup(<HowItIsRead reader="model" />))).toBe("");
  expect(caution).not.toContain("keyword");
});

test("a caution is foreground text: muted is for hints", () => {
  const caution = renderToStaticMarkup(<Caution reader="model" />);
  expect(caution).toContain("text-foreground");
  expect(caution).not.toContain("text-muted");
});

test("until the server has answered, neither sentence is shown", () => {
  expect(renderToStaticMarkup(<HowItIsRead reader={undefined} />)).toBe("");
  expect(renderToStaticMarkup(<Caution reader={undefined} />)).toBe("");
});

test("no page says how messages are read in words of its own", () => {
  for (const file of ["components/Hero.tsx", "app/sandbox/page.tsx", "components/Chat.tsx"]) {
    const source = readFileSync(join(__dirname, "..", file), "utf8");
    expect(source, file).not.toMatch(/keyword matching|language model/);
    expect(source, file).toMatch(/<(HowItIsRead|Caution)\b/);
  }
});

test("the pages name no provider and no model", () => {
  const sources = ["components/ReadingNote.tsx", "components/Hero.tsx", "lib/timeline.ts"]
    .map((file) => readFileSync(join(__dirname, "..", file), "utf8"))
    .join("\n");
  expect(sources).not.toMatch(/openai|groq|anthropic|claude|gemini|gpt|llama|mistral/i);
});

test("a refused draft is shown as not sent, in muted text, never as a quote", () => {
  const refused = {
    id: 7, type: "message.draft_refused", subject_type: "message", subject_id: "9",
    reason: "The model's draft was not sent: it held a number it was not given: 3. The fixed sentence went.",
    data: { draft: "Pehle 3 din alag rate hai.", rule: "numbers" }, at: "2026-01-05T14:30:00+00:00",
  };
  const markup = renderToStaticMarkup(<Steps events={[refused]} />);
  expect(text(markup)).toContain("Model’s draft refused");
  expect(text(markup)).toContain("it held a number it was not given: 3");
  expect(text(markup)).toContain("Not sent: “Pehle 3 din alag rate hai.”");
  const unsent = /<p[^>]*><span[^>]*>Not sent:/.exec(markup)?.[0] ?? "";
  expect(unsent).toContain("text-muted");
});
