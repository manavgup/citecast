// Asks a podcast that was made from an invented document, typed and spoken, on a phone and a
// desktop, and photographs each kind of answer for the evidence page.
// node evidence/questions.mjs ../reports/evidence/screens
// It needs the test model and the test transcriber (MODEL_PROVIDER=fake, ALLOW_TEST_MODEL=yes and
// TRANSCRIBER=fake), which "make evidence" sets. Their replies are canned: this shows that the
// parts work together, and nothing about how good real answers are.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright-core";

const SIZES = [
  {
    name: "phone",
    who: "ana",
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  },
  { name: "desktop", who: "ben", viewport: { width: 1280, height: 900 } },
];
const folder = process.argv[2];
const address = process.env.APP_ADDRESS ?? "http://localhost:3000";
const password = process.env.TEST_USER_PASSWORD ?? "citecast";
await mkdir(folder, { recursive: true });

const ANSWERED = "How many lanterns must the night team keep ready?";
const FOLLOWUP = "What does that mean?";
const PARTLY = `${ANSWERED.slice(0, -1)}, and who paints the ceiling?`;
const LATER = "Where must visitors wear a helmet?";
const OUTSIDE = "Who won the chess cup last winter?";
const LABEL = "Checked against sources by AI. Not expert-reviewed.";

/** An invented harbour manual, with one rule near its end. */
function manual() {
  const who = ["morning crew", "harbour office", "crane desk", "repair shop"];
  const does = ["records", "inspects", "cleans", "measures", "labels"];
  const what = ["ropes", "winches", "buoys", "ladders", "gauges", "pumps"];
  const where = ["pier", "warehouse", "slipway", "workshop", "quay"];
  const lines = Array.from(
    { length: 150 },
    (_, n) =>
      `The ${who[n % 4]} ${does[n % 5]} the ${what[n % 6]} at the ${where[Math.floor(n / 5) % 5]} in week ${n + 1}, so that the next shift can start its work without a delay.`,
  );
  const parts = [];
  for (let n = 0; n < lines.length; n += 10)
    parts.push(`## Weeks from ${n + 1}\n\n${lines.slice(n, n + 10).join(" ")}`);
  return [
    "# Example harbour manual",
    "## Lights\n\nThe night team must keep 40 lanterns ready in the tower. The harbour pilot studies tide tables before sunrise.",
    ...parts,
    "## Visitors\n\nVisitors must wear a helmet except in the canteen.",
  ].join("\n\n");
}

/** What the fake microphone hears: a tone that the test transcriber is not sure about. */
function tone(pitch) {
  const rate = 48_000;
  const sound = Buffer.alloc(rate * 2 * 5);
  for (let n = 0; n < rate * 5; n++)
    sound.writeInt16LE(
      Math.round(9000 * Math.sin((2 * Math.PI * pitch * n) / rate)),
      n * 2,
    );
  const head = Buffer.alloc(44);
  head.write("RIFF");
  head.writeUInt32LE(36 + sound.length, 4);
  head.write("WAVEfmt ", 8);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28);
  head.writeUInt16LE(2, 32);
  head.writeUInt16LE(16, 34);
  head.write("data", 36);
  head.writeUInt32LE(sound.length, 40);
  return Buffer.concat([head, sound]);
}
const microphone = join(tmpdir(), "citecast-question.wav");
await writeFile(microphone, tone(800));

const browser = await chromium.launch({
  args: [
    "--autoplay-policy=no-user-gesture-required",
    "--use-fake-device-for-media-stream",
    `--use-file-for-fake-audio-capture=${microphone}`,
  ],
  ...(process.env.BROWSER_FILE
    ? { executablePath: process.env.BROWSER_FILE }
    : { channel: "chrome" }),
});
const problems = [];
// After those of screens.mjs.
let number = 60;

/** From an upload to a published podcast, with the calls that Studio makes. */
async function publish(request) {
  const call = async (method, path, options = {}) => {
    const answer = await request.fetch(`${address}/api${path}`, {
      method,
      ...options,
    });
    assert.ok(answer.ok(), `${method} ${path}: ${await answer.text()}`);
    return (await answer.body()).length ? answer.json() : null;
  };
  const until = async (what, look) => {
    for (let n = 0; n < 600; n++) {
      const found = await look();
      if (found) return found;
      await new Promise((done) => setTimeout(done, 500));
    }
    throw new Error(`Too long: ${what}`);
  };
  const { collections } = await call("GET", "/collections");
  const collection = collections[0].id;
  const document = await call("POST", `/collections/${collection}/documents`, {
    data: Buffer.from(manual()),
    headers: {
      "X-File-Name": "harbour-manual.md",
      "Content-Type": "application/octet-stream",
    },
  });
  await until("the document", async () => {
    const { documents } = await call("GET", `/collections/${collection}`);
    return documents.some(
      (one) =>
        JSON.stringify(one).includes(document.version_id) &&
        one.state === "ready",
    );
  });
  const made = await call("POST", "/episodes", {
    data: {
      collection_id: collection,
      documents: [document.version_id],
      goal: "Know who looks after the harbour equipment",
      minutes: 10,
    },
  });
  const version = made.episode_version_id;
  const path = `/episode-versions/${version}`;
  const settled = () =>
    until("the podcast", async () => {
      const now = await call("GET", `${path}/making`);
      assert.notEqual(now.status, "failed", JSON.stringify(now.needs));
      return now.status !== "being_made" && now;
    });
  const approve = async (kind, audience) => {
    const { hashes } = await call("GET", `${path}/making`);
    const name = audience ? `${kind}_${audience}` : kind;
    await call("POST", `${path}/approvals`, {
      data: { kind, hash: hashes[name], ...(audience && { audience }) },
    });
  };
  await settled();
  await approve("outline");
  const now = await settled();
  assert.equal(now.status, "ready", JSON.stringify(now.needs));
  const script = await call("GET", `${path}/script`);
  for (const { number: chapter, lines } of script.chapters) {
    const seen = lines.filter((one) => one.factual && one.state === "checked");
    await call("POST", `${path}/chapters/${chapter}/approve`, {
      data: { lines: seen.map((one) => one.id) },
    });
    // Lines with a warning are approved one by one.
    for (const one of lines)
      if (one.factual && one.state === "look_at_this")
        await call("POST", `${path}/lines/${one.id}/approve`);
  }
  await approve("script");
  await approve("publication", "me");
  return version;
}

let shown;
process.on("uncaughtException", async (error) => {
  // What was on the screen says more than the error does.
  await shown?.screenshot({ path: `${folder}/99 Where it stopped.png` });
  console.error(error);
  process.exit(1);
});

for (const { name, who, ...size } of SIZES) {
  const context = await browser.newContext({ ...size, deviceScaleFactor: 2 });
  await context.grantPermissions(["microphone"], { origin: address });
  const page = await context.newPage();
  page.setDefaultTimeout(30_000);
  shown = page;
  page.on("pageerror", (e) => problems.push(`${name}: ${e.message}`));
  // A picture halfway through a sliding page shows nothing useful.
  await page.emulateMedia({ reducedMotion: "reduce" });
  const button = (label, on = page) =>
    on.getByRole("button", { name: label, exact: true });
  // On a desktop the source beside it has a "Close" too.
  const closeNotice = () =>
    button(
      "Close",
      page.getByRole("region", { name: "Ask a question" }),
    ).click();
  const says = (text, on = page) =>
    on.getByText(text, { exact: true }).first().waitFor();
  const picture = async (label, on = page) => {
    const wide = await on.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    if (wide) problems.push(`${name}: ${label}: the page is too wide`);
    number += 1;
    await on.screenshot({ path: `${folder}/${number} ${label}, ${name}.png` });
    console.log(`${name}: ${label}`);
  };
  const ask = async (question) => {
    await page.getByRole("textbox", { name: "Your question" }).fill(question);
    await page.keyboard.press("Enter");
  };
  const block = (question) =>
    page.getByRole("region", { name: `Your question: ${question}` });
  /** The answer is in the copy, with the right label, and it is shown. */
  const answered = async (question, words) => {
    await block(question).waitFor();
    const said = (await block(question).innerText()).replace(/\s+/g, " ");
    assert.ok(said.includes(LABEL) && said.includes("Test model"), said);
    assert.ok(!said.includes("Example answer"), said);
    assert.ok(said.includes(words), said);
  };
  const pause = async () => {
    if (await button("Pause").isVisible()) await button("Pause").click();
    await button("Play").waitFor();
  };

  await page.goto(address);
  await page.getByLabel("Name").fill(who);
  await page.getByLabel("Password").fill(password);
  await button("Sign in").click();
  await page.getByRole("heading", { name: "Your episodes" }).waitFor();
  const version = await publish(context.request);
  console.log(`${name}: a podcast was made from an invented document`);
  await page.goto(`${address}/listen/${version}`);
  await page.locator(".turn").first().waitFor();

  // Asked in the line about it, so that nothing is "covered later".
  const word = (text) =>
    page.locator(".turn:not(.answer .turn) .w", { hasText: text }).first();
  await word("lanterns").click();
  await page.locator(".turn.now", { hasText: "lanterns" }).waitFor();
  await ask(ANSWERED);
  await page.locator(".answer .turn.now", { hasText: "lanterns" }).waitFor();
  await answered(ANSWERED, "The night team must keep 40 lanterns ready");
  await picture("An answer from the documents");

  // A follow-up, asked in the answer.
  await pause();
  await block(ANSWERED).locator(".w", { hasText: "tower" }).click();
  await pause();
  await ask(FOLLOWUP);
  await page.getByText(`Follow-up: ${FOLLOWUP}`).waitFor();
  await answered(ANSWERED, FOLLOWUP);
  await pause();
  await page.getByText(`Follow-up: ${FOLLOWUP}`).scrollIntoViewIfNeeded();
  await picture("A follow-up, inside the answer it follows");

  await word("lanterns").click();
  await ask(PARTLY);
  await says("The documents answer part of this");
  await answered(PARTLY, "The documents do not cover the rest");
  await picture("Part of the question is covered");
  await closeNotice();

  await word("lanterns").click();
  await pause();
  await ask(LATER);
  await says("There is more to come");
  await answered(LATER, "except in the canteen");
  await picture("Covered later, with a jump");
  await pause();
  const place = () => page.locator(".turn.now .said").innerText();
  const before = await place();
  await button("Jump there").click();
  await page.locator(".turn.now", { hasText: "helmet" }).waitFor();
  await says("You jumped to a later part");
  await picture("After the jump, with a way back");
  await button("Back to where I was").click();
  await pause();
  assert.equal(await place(), before, "Back at the same line");

  await ask(OUTSIDE);
  await says("Not in the documents");
  assert.equal(await block(OUTSIDE).count(), 0, "Nothing was added");
  await picture("The documents do not cover it");
  await closeNotice();

  // Spoken.
  await word("lanterns").click();
  await button("Talk").click();
  await says("Listening. The podcast is paused.");
  await button("Play").waitFor();
  await page.waitForTimeout(1500);
  await picture("Talking, and the podcast is paused");
  await button("Done").click();
  const heard = page.getByLabel("Is this what you asked?");
  await heard.waitFor();
  const text = await heard.inputValue();
  await picture("Is this what you asked");
  await button("Ask this").click();
  await answered(text, "tide tables");
  await page.locator(".answer .turn.now", { hasText: "tide" }).waitFor();
  await picture("A spoken question, answered");
  await pause();

  // Every question has a mark that can be reached and chosen (T-PLY-11).
  const marks = page.locator(".marks .button");
  assert.ok((await marks.count()) >= 4);
  for (const mark of await marks.all()) {
    const [at] = (await mark.innerText()).split(" ");
    await mark.click();
    assert.equal(await page.locator(".controls .now").innerText(), at);
  }
  await page.locator(".marks").evaluate((row) => (row.scrollLeft = 0));
  console.log(`${name}: ${await marks.count()} question marks, each chosen`);

  // From the press to the call that stops the sound (PLY-009).
  const times = [];
  for (let n = 0; n < 100; n++) {
    if (n % 10 === 0) await word("lanterns").click();
    else await button("Play").click();
    await button("Pause").waitFor();
    times.push(
      await page.evaluate(() => {
        const real = HTMLMediaElement.prototype.pause;
        return new Promise((done) => {
          const talk = [...document.querySelectorAll(".talk button")][0];
          HTMLMediaElement.prototype.pause = function () {
            real.call(this);
            HTMLMediaElement.prototype.pause = real;
            done(performance.now() - from);
          };
          const from = performance.now();
          talk.dispatchEvent(
            new PointerEvent("pointerdown", { bubbles: true, button: 0 }),
          );
          window.dispatchEvent(new PointerEvent("pointerup"));
        });
      }),
    );
    await button("Cancel").click();
    await button("Pause").click();
  }
  times.sort((a, b) => a - b);
  console.log(
    `${name}: from the press to the pause, 100 tries: ${times[94].toFixed(1)} ms or less in 95 of them`,
  );
  assert.ok(times[94] < 200);

  const refused = await browser.newContext({ ...size, deviceScaleFactor: 2 });
  await refused.addCookies(await context.cookies());
  const other = await refused.newPage();
  other.setDefaultTimeout(30_000);
  await other.emulateMedia({ reducedMotion: "reduce" });
  await other.goto(page.url());
  await other.locator(".turn").first().waitFor();
  await button("Play", other).click();
  await button("Talk", other).click();
  await says("The browser did not allow the microphone", other);
  await button("Pause", other).waitFor();
  await picture("The microphone is refused, and the podcast plays on", other);
  await refused.close();
  await context.close();
}
await browser.close();
for (const problem of problems) console.error(problem);
process.exit(problems.length ? 1 : 0);
