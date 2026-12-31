// Uses the running app as a listener would, and photographs each step for the evidence page.
// node evidence/screens.mjs ../reports/evidence/screens
// It checks what it sees as it goes, so it is also the test of the whole system together.
// Add a step here with each new screen.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";

const SIZES = [
  // Each size is its own person, so their copies do not mix.
  {
    name: "phone",
    who: "ana",
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  },
  { name: "desktop", who: "ben", viewport: { width: 1280, height: 900 } },
];
const EPISODE = process.env.EPISODE ?? "RBC's Q4 2026 strategy";
// The longest one, because long text is what breaks a small screen.
const QUESTION = "Why do two slides disagree on adjusted net income?";
const OUTSIDE = "Will AI replace jobs at RBC?";

const folder = process.argv[2];
const address = process.env.APP_ADDRESS ?? "http://localhost:3000";
const password = process.env.TEST_USER_PASSWORD ?? "citecast";
await mkdir(folder, { recursive: true });
const browser = await chromium.launch({
  args: ["--autoplay-policy=no-user-gesture-required"],
  ...(process.env.BROWSER_FILE
    ? { executablePath: process.env.BROWSER_FILE }
    : { channel: "chrome" }),
});
const problems = [];
let number = 0;

for (const { name, who, ...size } of SIZES) {
  const context = await browser.newContext({ ...size, deviceScaleFactor: 2 });
  const page = await context.newPage();
  page.setDefaultTimeout(60_000);
  page.on("pageerror", (e) => problems.push(`${name}: ${e.message}`));
  page.on("console", (message) => {
    // Being told to sign in is how the app finds out that nobody is signed in.
    const expected = message.location().url.endsWith("/api/me");
    if (message.type() === "error" && !expected)
      problems.push(`${name}: ${message.text()} ${message.location().url}`);
  });
  const button = (label, exact = true) =>
    page.getByRole("button", { name: label, exact });
  const tab = (label) => page.getByRole("tab", { name: label }).click();
  /** The spoken word can be seen, and nothing is wider than the screen. */
  const inView = async (label) => {
    await page
      .waitForFunction(
        () => {
          const box = (name) =>
            document.querySelector(name)?.getBoundingClientRect();
          const word = box(".turn.now .w.on");
          return (
            document.documentElement.scrollWidth <= window.innerWidth &&
            (!word ||
              (word.top >= box(".deck").bottom &&
                word.bottom <= box(".ask").top))
          );
        },
        undefined,
        { timeout: 5000 },
      )
      .catch(() =>
        problems.push(
          `${name}: ${label}: the spoken word is hidden, or the page is too wide`,
        ),
      );
  };
  const picture = async (label) => {
    await inView(label);
    number += 1;
    const file = `${String(number).padStart(2, "0")} ${label}, ${name}.png`;
    await page.screenshot({ path: `${folder}/${file}` });
    console.log(`${name}: ${label}`);
  };
  const sentences = () =>
    page
      .locator(".said")
      .evaluateAll((all) => all.map((one) => one.textContent.trim()));
  /** From the list of ideas, or typed if this question was asked before. */
  const ask = async (question) => {
    if (await button(question).isVisible()) return button(question).click();
    await page.getByRole("textbox", { name: "Your question" }).fill(question);
    await page.locator(".ask .primary").click();
  };
  const total = () => page.locator(".controls .right > span").innerText();

  await page.goto(`${address}/controls`);
  await page.getByRole("heading", { name: "Shared controls" }).waitFor();
  await picture("Shared controls");
  await page.goto(address);
  await page.getByLabel("Name").fill(who);
  await page.getByLabel("Password").fill(password);
  await picture("Sign in");
  await button("Sign in").click();
  await page.getByRole("heading", { name: "Your episodes" }).waitFor();
  await page.getByRole("heading", { name: EPISODE }).waitFor();
  await picture("Your episodes");

  await page.getByRole("link", { name: EPISODE }).click();
  await page.locator(".turn").first().waitFor();
  // Left over if an earlier run was stopped partway.
  while (await button("Remove from my copy").count()) {
    const left = await button("Remove from my copy").count();
    await button("Remove from my copy").first().click();
    await page.waitForFunction(
      (n) => document.querySelectorAll(".answer").length < n,
      left,
    );
  }
  await tab("Chapters");
  await picture("Chapters");
  await button("Play chapter 1").click();
  await tab("Transcript");
  await page.locator(".turn.now .w.on").waitFor();
  await page.locator(".turn.now .cite").first().waitFor();
  await picture("Listening, with the spoken word marked");
  const script = await sentences();
  const length = await total();

  await button("Talk").click();
  await page.getByText("Audio paused").waitFor();
  await picture("Talk pauses, and the question box stays in reach");
  await button("Cancel").click();
  await page.getByRole("button", { name: "Pause" }).waitFor();

  // The same person, with the episode open somewhere else.
  const other = await context.newPage();
  await other.goto(page.url());
  await other.locator(".turn").first().waitFor();
  await page.bringToFront();

  await ask(QUESTION);
  await page.getByText("Your question is next").waitFor();
  const asked = await page.locator(".turn.now .said").innerText();
  await picture("Asked, and the host finishes the sentence");
  await page.locator(".answer .turn.now").waitFor();
  await page
    .locator(".answer .turn.now", { hasText: "They do disagree" })
    .waitFor();
  await page.locator(".answer .turn.now .cite").first().waitFor();
  await picture("The answer, added where it was asked");
  assert.notEqual(await total(), length, "The added time is counted");
  await page.locator(".answer .cite").first().click();
  await page.getByText("Source you chose").waitFor();
  assert.ok(await button("Pause").isVisible(), "It plays on");
  await picture("The slide behind a line");
  await button("Close").click();

  await other.locator(".answer").waitFor();
  console.log(`${name}: the answer reached the other window by itself`);
  await other.close();

  // The script goes on with the next sentence, by itself.
  await page.locator(".answer .turn.now").waitFor({ state: "detached" });
  await inView("After the answer");
  const goesOn = await page.locator(".turn.now .said").innerText();
  const all = await sentences();
  const at = (text) => all.findIndex((one) => one.startsWith(text.trim()));
  assert.ok(at(goesOn) > at(asked), `"${goesOn}" follows "${asked}"`);
  console.log(`${name}: after the answer, the script went on: ${goesOn}`);
  await button("Pause").click();

  await page.reload();
  await page.locator(".answer").waitFor();
  const place = await page.locator(".turn.now .said").innerText();
  assert.equal(place, goesOn, "A refresh keeps the place and the answer");
  await ask(OUTSIDE);
  await page.getByText("Not in the documents").waitFor();
  await picture("A question the slides do not cover");
  await button("Close").click();
  await tab("My questions");
  await picture("My questions");
  await tab("Transcript");

  await button("Remove from my copy").first().click();
  await page.locator(".answer").waitFor({ state: "detached" });
  assert.equal(await total(), length, "The length is as it was");
  assert.equal(
    (await sentences()).join(" "),
    script.join(" "),
    "Removing it puts the script back",
  );
  console.log(`${name}: removed, and the episode is as it was`);

  // M6.9: every canned case on the first sample episode.
  await page.goto(address);
  await page.getByRole("heading", { name: "Your episodes" }).waitFor();
  await page
    .getByRole("link", { name: "Your first change, from spec to pull request" })
    .click();
  await page.locator(".turn").first().waitFor();
  while (await button("Remove from my copy").count()) {
    const left = await button("Remove from my copy").count();
    await button("Remove from my copy").first().click();
    await page.waitForFunction(
      (n) => document.querySelectorAll(".answer").length < n,
      left,
    );
  }
  await button("Play").click();

  const replyDone = async () => {
    await page.locator(".notice").waitFor({ state: "detached" });
    await page.getByRole("button", { name: "Pause" }).waitFor();
    // The hosts may still be saying a reply that is not in the copy.
    await page.waitForTimeout(2500);
  };

  await ask("Who writes the spec, and who approves it?");
  await page.getByText("Part covered").waitFor();
  await picture("Part covered");
  await button("Close").click();
  await page.locator(".answer").waitFor();
  await page.locator(".answer .turn.now").waitFor();
  await page.locator(".answer .turn.now").waitFor({ state: "detached" });

  await ask("Who keeps the pre-approved list?");
  await page.getByText("Not in the documents").waitFor();
  await picture("Not covered");
  await button("Close").click();
  await replyDone();

  await ask("How long do I watch a release?");
  await page.getByText("Answer ready, audio failed").waitFor();
  await picture("Text only");
  await button("Close").click();
  await replyDone();

  await ask("What happens when everything breaks?");
  await page.getByText("Your question could not be answered").waitFor();
  await picture("Failed");
  await button("Close").click();
  await replyDone();

  await ask("Who has to review my change?");
  await ask("What counts as a standard change?");
  await page.getByText("One question at a time").waitFor();
  await picture("Second question waiting");
  await page.getByText("Your answer is ready").waitFor({ timeout: 30_000 });
  await picture("Late answer offered");
  const beforeLate = await page.locator(".turn.now .said").innerText();
  await button("Play it").click();
  await page.locator(".answer .turn.now").waitFor();
  await picture("Late answer playing");
  await page.locator(".answer .turn.now").waitFor({ state: "detached" });
  const afterLate = await page.locator(".turn.now .said").innerText();
  assert.equal(
    afterLate,
    beforeLate,
    "After a late answer, the saved word returns",
  );

  await context.close();
}
await browser.close();
for (const problem of problems) console.error(problem);
process.exit(problems.length ? 1 : 0);
