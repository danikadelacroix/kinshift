// Check 27 of spec 003: colours and sizes come from the tokens, and every
// text colour can be read on every background it is used on.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";

const SRC = join(__dirname, "..");
const TOKEN_FILE = join(SRC, "app/globals.css");

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.(tsx?|css)$/.test(entry.name) && !/\.test\.ts$/.test(entry.name) ? [path] : [];
  });
}
const files = sources(SRC).filter((path) => path !== TOKEN_FILE);

describe("values come from the tokens", () => {
  test("the search really covers the pages and components", () => {
    expect(files.length).toBeGreaterThan(10);
  });

  test.each(files)("%s has no raw colour", (path) => {
    const text = readFileSync(path, "utf8");
    expect(text.match(/#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl|oklch)a?\(/g) ?? []).toEqual([]);
  });

  // Tailwind's square-bracket values bypass the scales. Each one allowed here
  // is a decision in DESIGN.md; a new one has to be added on purpose.
  const ALLOWED = [
    /^max-w-\[(1200|1440)px\]$/, // the two page widths
    /^max-w-\[(\d+)ch\]$/, // line length, checked below
    /^max-w-\[80%\]$/, // a chat bubble's widest
    /^max-h-\[32rem\]$/, // a sandbox panel on a phone, and a dialog's tallest
    /^leading-\[1\.(05|1)\]$/, // headline line-height
    /^scale-\[0\.98\]$/, // button press
    /^grid-(cols|rows)-\[[\d.a-z_(),]+\]$/, // column and row templates in fr and rem
  ];

  test.each(files)("%s has no off-scale value", (path) => {
    const text = readFileSync(path, "utf8");
    const found = [...text.matchAll(/[\w:-]+-\[[^\]\s]+\]/g)].map((m) => m[0].replace(/^.*:/, ""));
    for (const value of found) {
      expect(ALLOWED.some((rule) => rule.test(value)), `${value} is not an allowed value`).toBe(true);
      const measure = /^max-w-\[(\d+)ch\]$/.exec(value);
      if (measure) expect(Number(measure[1])).toBeLessThanOrEqual(65);
    }
  });
});

// Seen in the console: a long chat made the whole page scroll. A visually
// hidden label (`sr-only`) is taken out of the flow, and it is only held inside
// a scrolling box if that box is positioned. Otherwise it sits where it would
// have been in the unscrolled list, far below the panel, and stretches the page.
describe("a scrolling box keeps what is inside it", () => {
  const scrollers = files.flatMap((path) =>
    [...readFileSync(path, "utf8").matchAll(/className="([^"]*\boverflow-(?:y-)?(?:auto|scroll)\b[^"]*)"/g)]
      .map((m) => ({ path, classes: m[1].split(/\s+/) })));

  test("the search finds the scrolling boxes", () => {
    expect(scrollers.length).toBeGreaterThanOrEqual(5);
  });

  test.each(scrollers)("$path: a scrolling box is positioned", ({ classes }) => {
    expect(classes).toContain("relative");
  });
});

function tokens(theme: "light" | "dark"): Record<string, string> {
  const css = readFileSync(TOKEN_FILE, "utf8");
  const dark = css.indexOf("prefers-color-scheme: dark");
  const block = theme === "light" ? css.slice(0, dark) : css.slice(dark, css.indexOf("@theme"));
  return Object.fromEntries([...block.matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]]));
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

// Every pairing of text on a background that the pages use.
const PAIRS: [text: string, background: string][] = [
  ...["foreground", "muted-foreground", "accent-text", "success", "danger", "warning"].flatMap(
    (text) => [[text, "background"], [text, "surface"]] as [string, string][],
  ),
  ["foreground", "bubble"],
  ["accent-foreground", "accent"],
];

describe.each(["light", "dark"] as const)("text can be read in %s", (theme) => {
  const colours = tokens(theme);
  test("the tokens were found", () => {
    expect(Object.keys(colours).length).toBeGreaterThanOrEqual(13);
  });
  test.each(PAIRS)("%s on %s is at least 4.5 to 1", (text, background) => {
    expect(contrast(colours[text], colours[background])).toBeGreaterThanOrEqual(4.5);
  });
  test("the phone's body stands apart from the page", () => {
    expect(contrast(colours.device, colours.background)).toBeGreaterThanOrEqual(1.3);
  });
});
