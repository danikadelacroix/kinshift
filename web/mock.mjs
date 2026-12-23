// Screenshots of the static direction mockups in ../.review/directions:
//   node mock.mjs 1-landing            (takes desktop 1440 and phone 390)
//   node mock.mjs 1-console desktop    (one size, the window only)
import { chromium } from "@playwright/test";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const SIZES = { desktop: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
const [name, onlySize] = process.argv.slice(2);
const dir = resolve("../.review/directions");
for (const [size, viewport] of Object.entries(SIZES)) {
  if (onlySize && size !== onlySize) continue;
  const browser = await chromium.launch({ channel: "chrome" });
  const page = await browser.newPage({ viewport, deviceScaleFactor: size === "phone" ? 2 : 1 });
  await page.goto(pathToFileURL(`${dir}/${name}.html`).href);
  await page.screenshot({ path: `${dir}/${name}-${size}.png`, fullPage: !name.includes("console") });
  await browser.close();
  console.log(`${name}-${size}.png`);
}
