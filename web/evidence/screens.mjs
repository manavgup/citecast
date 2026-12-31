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

/**
 * The original and the listener's copy (ES-01 section 6), and what can go wrong (section 9).
 * In a window of its own, because the browser reports each request that is broken here on purpose.
 */
async function originalAndProblems(context, url, script, picture, inView) {
  const page = await context.newPage();
  page.setDefaultTimeout(60_000);
  page.on("pageerror", (e) => problems.push(`Problems: ${e.message}`));
  // A picture halfway through a sliding page shows nothing useful.
  await page.emulateMedia({ reducedMotion: "reduce" });
  const press = async (name) => {
    const button = page.getByRole("button", { name, exact: true });
    await button.focus();
    await page.keyboard.press("Enter");
  };
  const spoken = () => page.locator(".turn.now .said").innerText();
  const word = () => page.locator(".turn.now .w.on").innerText();
  const place = () =>
    page.getByLabel("Place in this chapter").inputValue().then(Number);
  const moves = async () => {
    const from = await place();
    await page.waitForFunction(
      (n) => document.querySelector(".slider input").valueAsNumber > n + 0.5,
      from,
    );
  };
  const open = async () => {
    await page.goto(url);
    await page.locator(".turn").first().waitFor();
  };
  const says = (text) => page.getByText(text, { exact: true }).waitFor();
  const gone = (text) =>
    page.getByText(text, { exact: true }).waitFor({ state: "detached" });
  const files = "**/api/files/**";
  const services = /\/api\/(branches|questions)\//;

  await open();
  const [before, marked] = [await spoken(), await word()];
  await press("Hear the original");
  await page.locator(".answer").waitFor({ state: "detached" });
  const original = await page.locator(".said").allInnerTexts();
  const plain = (all) => all.join(" ").replace(/\s+/g, " ").trim();
  assert.equal(plain(original), plain(script), "The original is the script");
  // Split lines join again, so the paragraph can be longer.
  assert.ok((await spoken()).includes(before), "The original keeps the line");
  assert.equal(await word(), marked, "The original keeps the word");
  await picture("The original, without your questions", page);
  // Paused, so the page stays at the top, where the button is.
  const top = async (label) => {
    await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
    await picture(label, page, false);
  };
  await top("The way back to your copy");
  await press("Back to my copy");
  await page.locator(".answer").waitFor();
  assert.equal(await spoken(), before, "The copy keeps the place");
  await inView("Back to my copy", page);
  await top("Your copy, and the way to the original");

  // The sound comes late, and then it goes on without another press.
  let release = () => {};
  const late = new Promise((resolve) => (release = resolve));
  await page.route(files, async (route) => {
    await late;
    await route.continue().catch(() => {});
  });
  await open();
  await press("Play");
  await says("Waiting for the next part");
  await picture("Waiting for the next part", page);
  release();
  await gone("Waiting for the next part");
  await moves();
  await page.unroute(files);

  // An address that ran out is replaced once. Then the file does not load at all.
  const refuse = (route) => route.fulfill({ status: 403, body: "{}" });
  let refused = 0;
  let loads = 0;
  page.on("request", (one) => (loads += one.url().endsWith("/playlist")));
  await page.route(files, (route) =>
    refused++ ? route.continue() : refuse(route),
  );
  await open();
  await press("Play");
  await moves();
  // Once to open the episode, and once for the new addresses.
  assert.ok(refused > 1 && loads === 2, `Loaded ${loads} times`);
  await page.unroute(files);
  await page.route(files, refuse);
  await open();
  await press("Play");
  await says("This part could not load");
  await picture("A part that does not load", page);
  await page.unroute(files);
  await press("Try again");
  await moves();

  // Without the services, the sound goes on, and the text of a question is kept.
  await page.route(services, (route) => route.abort());
  await page.getByRole("textbox", { name: "Your question" }).fill(OUTSIDE);
  await page.keyboard.press("Enter");
  await says("Your question was not sent");
  await moves();
  await picture("A question that was not sent", page);
  await page.unroute(services);
  // On a desktop the source beside it has a "Close" too.
  await page
    .getByRole("region", { name: "Ask a question" })
    .getByRole("button", { name: "Close", exact: true })
    .press("Enter");

  await page.evaluate(() => {
    HTMLMediaElement.prototype.play = () =>
      Promise.reject(new DOMException("", "NotAllowedError"));
  });
  await press("Pause");
  await press("Play");
  await says("Press Play to start");
  await picture("The browser blocks the sound", page);

  await open();
  await press("Play");
  await moves();
  await page.route(services, (route) =>
    route.fulfill({ status: 404, json: { detail: { code: "not_found" } } }),
  );
  await press(/^Back 15/);
  await says("You no longer have access");
  await page.getByRole("button", { name: "Play", exact: true }).waitFor();
  await picture("Access was removed", page);
  await page.unroute(services);

  await page.route(services, (route) => route.abort());
  await page.goto(url);
  await says("This episode could not open. Your place is saved.");
  await page.unroute(services);
  await press("Try again");
  await page.locator(".turn").first().waitFor();
  console.log("Problems: each one is told, and the player goes on after it");
  await page.close();
}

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
  const closeSource = () =>
    page
      .getByRole("complementary", { name: "Source" })
      .getByRole("button", { name: "Close", exact: true })
      .click();
  const closeNotice = () =>
    page
      .getByRole("region", { name: "Ask a question" })
      .getByRole("button", { name: "Close", exact: true })
      .click();
  /** Without scrolling. "Visible" is not enough: that is also true far above the screen. */
  const onScreen = async (label) => {
    const box = await button(label).boundingBox();
    const inside =
      box && box.y >= 0 && box.y + box.height <= size.viewport.height;
    assert.ok(inside, `"${label}" is on the screen: ${JSON.stringify(box)}`);
  };
  const tab = (label) => page.getByRole("tab", { name: label }).click();
  /** The spoken word can be seen, and nothing is wider than the screen. */
  const inView = async (label, on = page) => {
    await on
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
  const picture = async (label, on = page, checked = true) => {
    if (checked) await inView(label, on);
    number += 1;
    const file = `${String(number).padStart(2, "0")} ${label}, ${name}.png`;
    await on.screenshot({ path: `${folder}/${file}` });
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
  assert.ok(
    (await page.getByText("AI-generated").count()) >= 1,
    "The episode list says AI-generated",
  );
  await picture("Your episodes");

  await page.getByRole("link", { name: EPISODE }).click();
  await page.locator(".turn").first().waitFor();
  assert.ok(
    await page.getByText("AI-generated").first().isVisible(),
    "The player says AI-generated",
  );
  const opening = await page.locator(".said").first().innerText();
  assert.match(
    opening,
    /AI-generated/,
    "The first spoken line says AI-generated",
  );
  await page.getByRole("slider", { name: "Place in this chapter" }).waitFor();
  await page.getByRole("group", { name: "Whole episode" }).waitFor();
  await picture("Timeline, chapter scale and whole episode");
  await picture("Play controls, time and speed");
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
  await page.getByRole("button", { name: /^Play chapter 1,/ }).click();
  await tab("Transcript");
  await page.locator(".turn.now .w.on").waitFor();
  await page.locator(".turn.now .cite").first().waitFor();
  await picture("Listening, with the spoken word marked");
  const later = page.locator(".w").nth(8);
  const chosen = (await later.innerText()).trim();
  await later.click();
  await page.waitForFunction(
    (word) => document.querySelector(".w.on")?.textContent?.trim() === word,
    chosen,
  );
  await picture("A chosen word starts playback");
  await page.mouse.wheel(0, 1200);
  await button("Back to current word").waitFor();
  // The spoken word is meant to be out of view once following has stopped.
  await picture("Following stopped after a scroll", page, false);
  await button("Back to current word").click();
  await button("Back to current word").waitFor({ state: "detached" });
  await inView("Back to the spoken word");
  const script = await sentences();
  const length = await total();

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
  assert.equal(
    await page
      .locator(".answer")
      .getByText("Example answer", { exact: true })
      .count(),
    1,
    "A canned answer says Example answer",
  );
  await picture("The answer, added where it was asked");
  await page.getByRole("button", { name: /Your question at/ }).waitFor();
  await picture("Timeline with the question marked and labelled");
  assert.notEqual(await total(), length, "The added time is counted");
  await page.locator(".answer .cite").first().click();
  await page.getByText("Source you chose").waitFor();
  assert.ok(await button("Pause").isVisible(), "It plays on");
  await picture("The slide behind a line");
  await closeSource();
  await button("Show source").waitFor();
  assert.ok(
    await button("Pause").isVisible(),
    "Hiding the source keeps playing",
  );
  await picture("The source hidden, still playing");
  await button("Show source").click();
  // It follows the voice again.
  await page.getByText("Source for this line").waitFor();
  await closeSource();
  await button("Show source").waitFor();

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
  await page.getByRole("button", { name: "Resume" }).waitFor();
  await onScreen("Resume");
  await page.locator(".answer").waitFor();
  await page.getByRole("button", { name: "Resume", exact: true }).waitFor();
  const place = await page.locator(".turn.now .said").innerText();
  assert.equal(place, goesOn, "A refresh keeps the place and the answer");
  await picture("Resume after a refresh");
  await button("Resume").click();
  await button("Pause").click();
  const here = await page.locator(".turn.now .said").innerText();

  // A second browser is another device. It starts at the latest save, then moves on.
  const elsewhere = await browser.newContext({
    ...size,
    deviceScaleFactor: 2,
  });
  const otherPage = await elsewhere.newPage();
  otherPage.setDefaultTimeout(60_000);
  await otherPage.goto(address);
  await otherPage.getByLabel("Name").fill(who);
  await otherPage.getByLabel("Password").fill(password);
  await otherPage.getByRole("button", { name: "Sign in", exact: true }).click();
  await otherPage.getByRole("link", { name: EPISODE }).click();
  await otherPage.locator(".turn").first().waitFor();
  if (
    await otherPage.getByRole("button", { name: "Resume", exact: true }).count()
  )
    await otherPage
      .getByRole("button", { name: "Resume", exact: true })
      .click();
  await otherPage
    .getByRole("button", { name: "Play", exact: true })
    .click()
    .catch(() => {});
  await otherPage.waitForTimeout(4000);
  await otherPage.getByRole("button", { name: "Pause", exact: true }).click();
  await elsewhere.close();

  await page.reload();
  await page
    .getByRole("button", { name: "Continue from the other device" })
    .waitFor();
  const stayed = await page.locator(".turn.now .said").innerText();
  assert.equal(stayed, here, "The other device does not move this place");
  await onScreen("Continue from the other device");
  await picture("Continue from the other device");
  await page.getByRole("button", { name: "Stay here", exact: true }).click();

  await ask(OUTSIDE);
  await page.getByText("Not in the documents").waitFor();
  await picture("A question the slides do not cover");
  await closeNotice();
  await tab("My questions");
  await picture("My questions");
  await tab("Transcript");
  await originalAndProblems(context, page.url(), script, picture, inView);

  await button("Remove from my copy").first().click();
  await page.locator(".answer").waitFor({ state: "detached" });
  assert.equal(await total(), length, "The length is as it was");
  assert.equal(
    (await sentences()).join(" "),
    script.join(" "),
    "Removing it puts the script back",
  );
  console.log(`${name}: removed, and the episode is as it was`);

  // A voice for each host.
  const panel = page.getByRole("region", { name: "Voices" });
  const pick = (host, label) =>
    name === "phone"
      ? panel
          .getByRole("group", { name: host })
          .getByRole("radio", { name: label })
          .check()
      : panel.getByLabel(`${host} voice`).selectOption({ label });
  const save = async () => {
    await button("Done").click();
    await panel.waitFor({ state: "detached" });
  };
  const allReady = () =>
    page
      .locator(".new-voices")
      .waitFor({ state: "detached", timeout: 600_000 });
  // Each person picks another one, so that both have to wait for new audio.
  const another = name === "phone" ? "Calm, low" : "Clear, brisk";
  await button("Voices").click();
  await button("Done").and(page.locator(":enabled")).waitFor();
  await picture("Voices");
  await pick("Host A", "Bright, curious");
  await page.getByText("Both hosts cannot use the same voice.").waitFor();
  await picture("Two hosts cannot share a voice");
  await pick("Host A", another);
  await button("Close").click();
  await button("Play").click();
  await button("Voices").click();
  await pick("Host A", another);
  const listen = name === "phone" ? "Play" : "Preview";
  await button(`${listen} ${another}, Host A`).click();
  await button("Play").waitFor();
  await picture("A preview, while the podcast waits");
  await button("Pause").waitFor();
  console.log(`${name}: after the preview, the podcast went on by itself`);
  await button("Close").click();
  await button("Pause").click();
  const word = () => page.locator(".turn.now .w.on").innerText();
  const kept = [
    await page.locator(".turn.now .said").innerText(),
    await word(),
  ];
  await button("Voices").click();
  await pick("Host A", another);
  await save();
  if (await page.locator(".new-voices").isVisible())
    await picture("The new voice is being made");
  await allReady();
  assert.deepEqual(
    [await page.locator(".turn.now .said").innerText(), await word()],
    kept,
    "The place is kept in the new voice",
  );
  console.log(`${name}: in the new voice, at the same word: ${kept[1]}`);
  await button("Voices").click();
  await pick("Host A", "Warm, steady");
  await save();
  await allReady();
  await context.close();
}
await browser.close();
for (const problem of problems) console.error(problem);
process.exit(problems.length ? 1 : 0);
