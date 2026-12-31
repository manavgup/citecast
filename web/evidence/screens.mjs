// Photographs every screen of the running app, for a pull request's evidence page.
// node evidence/screens.mjs ../reports/evidence/screens
// Add a line to SCREENS with each new screen. "shows" is text that must be visible. "open" can sign in or click before the picture.
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";

const SCREENS = [
  { name: "Start page", path: "/", shows: "Nothing to play yet." },
];
const SIZES = [
  { name: "phone", viewport: { width: 390, height: 844 }, isMobile: true },
  { name: "desktop", viewport: { width: 1280, height: 800 } },
];

const folder = process.argv[2];
const address = process.env.APP_ADDRESS ?? "http://localhost:3000";
await mkdir(folder, { recursive: true });
const browser = await chromium.launch(
  process.env.BROWSER_FILE
    ? { executablePath: process.env.BROWSER_FILE }
    : { channel: "chrome" },
);
const problems = [];
let number = 0;
for (const screen of SCREENS) {
  for (const { name, ...size } of SIZES) {
    const page = await browser.newPage({ ...size, deviceScaleFactor: 2 });
    const label = `${screen.name}, ${name}`;
    page.on("pageerror", (error) =>
      problems.push(`${label}: ${error.message}`),
    );
    page.on("console", (message) => {
      // Browsers ask for an icon by themselves.
      const icon = message.location().url.endsWith("/favicon.ico");
      if (message.type() === "error" && !icon)
        problems.push(`${label}: ${message.text()}`);
    });
    const answer = await page.goto(address + screen.path, {
      waitUntil: "networkidle",
    });
    if (!answer?.ok()) problems.push(`${label}: status ${answer?.status()}`);
    await screen.open?.(page);
    const visible = await page.getByText(screen.shows).first().isVisible();
    if (!visible) problems.push(`${label}: "${screen.shows}" is not visible`);
    number += 1;
    const file = `${String(number).padStart(2, "0")} ${label}.png`;
    await page.screenshot({ path: `${folder}/${file}` });
    console.log(`${label}: status ${answer?.status()}, ${page.url()}`);
    await page.close();
  }
}
await browser.close();
for (const problem of problems) console.error(problem);
process.exit(problems.length ? 1 : 0);
