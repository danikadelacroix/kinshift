// The inbox when its list cannot be loaded. Seen in the review screenshots: it
// said "try again" twice and offered no way to, and the list under it looked
// as if it were still loading.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { aCase } from "@/lib/fixtures";
import { CaseList } from "./CaseList";

const draw = (extra: Partial<Parameters<typeof CaseList>[0]>) =>
  renderToStaticMarkup(
    <CaseList title="Waiting for you" cases={null} now={null} selected={null} onPick={() => {}} empty={<p>Nothing is waiting.</p>} {...extra} />,
  );

describe("a list that could not be loaded", () => {
  test("says what happened and offers to try again", () => {
    const markup = draw({ problem: "Something went wrong on our side. Try again.", onRetry: () => {} });
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("Something went wrong on our side. Try again.");
    expect(markup).toMatch(/<button[^>]*>.*Try again.*<\/button>/);
    expect(markup).not.toContain("bg-bubble"); // not the grey loading rows
  });

  test("keeps the rows it already had", () => {
    const markup = draw({ problem: "Something went wrong on our side. Try again.", onRetry: () => {}, cases: [aCase("chat")] });
    expect(markup).toContain("Sunita G.");
    expect(markup).toContain("Try again");
  });

  test("a list that loaded offers nothing to retry", () => {
    expect(draw({ cases: [] })).not.toContain("Try again");
    expect(draw({ cases: [] })).toContain("Nothing is waiting.");
  });
});
