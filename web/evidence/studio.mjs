// From an upload to a published podcast, in the running app, on a phone and a desktop.
// node evidence/studio.mjs ../reports/evidence/screens
// It needs the test model (MODEL_PROVIDER=fake with ALLOW_TEST_MODEL=yes), which "make evidence"
// sets. Every document here is invented. What it adds is deleted at the end.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";

const SIZES = [
  {
    name: "phone",
    who: "ana",
    other: "ben",
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  },
  {
    name: "desktop",
    who: "ben",
    other: "ana",
    viewport: { width: 1280, height: 900 },
  },
];
const folder = process.argv[2];
const address = process.env.APP_ADDRESS ?? "http://localhost:3000";
const password = process.env.TEST_USER_PASSWORD ?? "citecast";
// So that a second run never finds the documents of the first one.
const run = Date.now().toString(36).slice(-4);
const GOAL = "Know who looks after the harbour equipment";
const FIRST_LINE =
  "This is an AI-generated episode, made from the documents listed with it.";

// ----- invented documents

/** A small PDF. A page is a list of lines, and "picture" puts a grey box on it. */
function pdf(pages, padding = 0) {
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\nstream\n0\nendstream",
  ];
  const kids = [];
  for (const lines of pages) {
    let y = 760;
    const content = lines
      .map((line) => {
        if (line === "picture") return "q 400 0 0 400 60 200 cm /I Do Q";
        const size = line.startsWith("# ") ? 16 : 11;
        y -= size * 1.35;
        const safe = line.replace(/^# /, "").replace(/[\\()]/g, "\\$&");
        return safe && `BT /F1 ${size} Tf 60 ${y} Td (${safe}) Tj ET`;
      })
      .join("\n");
    objects.push(
      `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    );
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${objects.length} 0 R /Resources << /Font << /F1 3 0 R >> /XObject << /I 4 0 R >> >> >>`,
    );
    kids.push(`${objects.length} 0 R`);
  }
  // Like a photo that no page shows. Only for the size of the file.
  if (padding)
    objects.push(
      `<< /Length ${padding} >>\nstream\n${"0".repeat(padding)}\nendstream`,
    );
  objects[1] = `<< /Type /Pages /Kids [${kids.join(" ")}] /Count ${kids.length} >>`;
  let out = `%PDF-1.4\n%${run}\n`;
  const places = objects.map((one, n) => {
    const at = out.length;
    out += `${n + 1} 0 obj\n${one}\nendobj\n`;
    return at;
  });
  const start = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  out += places
    .map((at) => `${String(at).padStart(10, "0")} 00000 n \n`)
    .join("");
  out += `trailer << /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

const wrap = (words) => {
  const lines = [""];
  for (const word of words.split(" ")) {
    if (`${lines.at(-1)} ${word}`.length > 88) lines.push("");
    lines.push(`${lines.pop()} ${word}`.trim());
  }
  return lines;
};
/** Every sentence is different and holds one claim. */
function sentences(count) {
  const who = ["morning crew", "harbour office", "night team", "crane desk"];
  const does = ["records", "inspects", "cleans", "measures", "labels"];
  const what = ["ropes", "winches", "lanterns", "buoys", "ladders", "pumps"];
  const where = ["pier", "warehouse", "slipway", "tower", "gatehouse"];
  const why = [
    "so that the next shift can find everything quickly and start its work without a delay",
    "because salt water slowly wears down every metal part that stays outside over the winter",
    "which keeps the written history of the equipment complete for people who come later",
  ];
  const at = (list, n) => list[n % list.length];
  return Array.from(
    { length: count },
    (_, n) =>
      `The ${at(who, n)} ${at(does, n + Math.floor(n / 4))} the ${at(what, n)} at the ${at(where, n + Math.floor(n / 6))}, ${at(why, n)}.`,
  );
}
const HARD = "Repairs that cost $5-10M must be approved by the harbour office.";
const WRONG =
  "Repairs that cost 5 to 20 million dollars must be approved by the harbour office.";
const RIGHT =
  "Repairs that cost 5 to 10 million dollars must be approved by the harbour office.";
const heads = ["Daily work", "Repairs", "Storage", "Winter", "Night shifts"];
function handbook() {
  const all = sentences(110);
  const pages = heads.map((head, n) => {
    const rules = [];
    if (n === 0)
      rules.push("The gate must stay closed until the tide has turned.");
    if (n === 1) rules.push("A damaged rope must be replaced within 24 hours.");
    // In the last chapter, so that the first one can be heard meanwhile.
    if (n === 4) rules.push(HARD);
    const text = [...rules, ...all.slice(n * 22, n * 22 + 22)];
    const paragraphs = [];
    for (let at = 0; at < text.length; at += 4)
      paragraphs.push("", ...wrap(text.slice(at, at + 4).join(" ")));
    return [`# ${head}`, ...paragraphs];
  });
  // Over 10 MB, because the web server once stopped there (the limit is 50 MB).
  return pdf(pages, 12_000_000);
}
const file = (name, buffer) => ({
  name: `${name.replace(".", ` ${run}.`)}`,
  mimeType: "application/octet-stream",
  buffer: Buffer.isBuffer(buffer) ? buffer : Buffer.from(buffer),
});
const title = (name) => name.replace(".", ` ${run}.`);

// ----- the journey

await mkdir(folder, { recursive: true });
const browser = await chromium.launch({
  args: ["--autoplay-policy=no-user-gesture-required"],
  ...(process.env.BROWSER_FILE
    ? { executablePath: process.env.BROWSER_FILE }
    : { channel: "chrome" }),
});
const problems = [];
const contexts = [];
let number = 0;
/** The podcast of the first person, which the second one reviews. */
let first = null;

for (const { name, who, other, ...size } of SIZES) {
  const context = await browser.newContext({ ...size, deviceScaleFactor: 2 });
  contexts.push(context);
  const page = await context.newPage();
  page.setDefaultTimeout(60_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  page.on("pageerror", (e) => problems.push(`${name}: ${e.message}`));
  /** Refusals that a step asks for. The browser reports each of them. */
  let expected = false;
  page.on("console", (message) => {
    if (message.type() !== "error" || expected) return;
    problems.push(`${name}: ${message.text()} ${message.location().url}`);
  });
  const button = (label, exact = true) =>
    page.getByRole("button", { name: label, exact });
  const link = (label) => page.getByRole("link", { name: label, exact: true });
  const says = (text) => page.getByText(text).first().waitFor();
  const heading = (text) => page.getByRole("heading", { name: text }).first();
  const picture = async (label, top = true) => {
    if (top) await page.evaluate(() => scrollTo(0, 0));
    const wide = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    if (wide > 0)
      problems.push(`${name}: ${label}: ${wide} pixels wider than the screen`);
    number += 1;
    const file = `Studio ${String(number).padStart(2, "0")} ${label}, ${name}.png`;
    await page.screenshot({ path: `${folder}/${file}` });
    console.log(`${name}: ${label}`);
  };
  const row = (document) =>
    page.locator(".documents > li", { hasText: title(document) });
  const add = (files) => page.getByLabel("Files to add").setInputFiles(files);

  const panel = page.getByRole("region", { name: "The chosen line" });
  const approveAll = async () => {
    for (;;) {
      const rest = button("Approve the rest of this chapter");
      const left = await rest.count();
      if (!left) break;
      await rest.first().click();
      await page.waitForFunction(
        (n) =>
          [...document.querySelectorAll("button")].filter((one) =>
            one.textContent.startsWith("Approve the rest"),
          ).length < n,
        left,
      );
    }
    // Lines with a warning are approved one by one.
    await button("Not approved", false).click();
    while (await page.locator("[data-line]").count()) {
      const before = await page.locator("[data-line]").count();
      await page.locator("[data-line] .open-line").first().click();
      await panel.getByRole("button", { name: "Approve" }).click();
      await panel
        .getByRole("button", { name: "Approve" })
        .waitFor({ state: "detached" });
      await panel.getByRole("button", { name: "Close" }).click();
      assert.ok((await page.locator("[data-line]").count()) < before);
    }
  };

  const signed = await context.request.post(`${address}/api/sessions`, {
    data: { name: who, password },
  });
  assert.ok(signed.ok(), "Signed in");

  // ----- documents
  await page.goto(`${address}/studio`);
  await says("Test model: the text is not real writing.");
  if (await heading("Add your first document").isVisible())
    await picture("Before the first document");
  await add([
    file("Harbour handbook.pdf", handbook()),
    file(
      "Rope rules.md",
      `# Ropes\n\nThis is edition ${run} of the rope rules.\n\nA damaged rope must be replaced within 48 hours.\n\n${sentences(6).join(" ").replaceAll("harbour", "rope")}\n`,
    ),
    file("Old plan.pdf", pdf([["picture"], ["picture"]])),
    file(
      "Crane notes.pdf",
      pdf([
        ["# Cranes", "", ...wrap(sentences(4).join(" "))],
        ["picture"],
        ["# Checks", "", ...wrap(sentences(12).slice(8).join(" "))],
      ]),
    ),
  ]);
  await says("Reading");
  await picture("Files being read");
  await row("Harbour handbook.pdf").getByText("Ready").waitFor();
  await row("Rope rules.md").getByText("Ready").waitFor();
  await row("Old plan.pdf").getByText("This looks like a scan").waitFor();
  await row("Crane notes.pdf").getByText("1 of 3 pages could not").waitFor();
  await row("Crane notes.pdf")
    .getByRole("button", { name: "See what is missing" })
    .click();
  await says("Page 2 is a picture. We cannot read text in pictures yet.");
  await row("Harbour handbook.pdf").scrollIntoViewIfNeeded();
  await picture("Ready, a scan, and a part that is missing", false);
  await button("Use it without them").click();
  await says("You chose to use the document without them.");
  expected = true;
  await add([file("Photo.png", "not a document")]);
  await says("We can read PDF, Word, PowerPoint, Markdown and text files.");
  await button("Remove").last().click();
  expected = false;
  await row("Harbour handbook.pdf")
    .getByRole("button", { name: "Show text" })
    .click();
  await says("Page 1 of 5");
  await button("Next page").click();
  await says("Page 2 of 5");
  await picture("The text that was read", false);
  await button("Close").click();

  // ----- goal, format, length and voices
  await page.evaluate(() => scrollTo(0, 0));
  await link("Make a podcast").click();
  await heading("Documents and goal").waitFor();
  // Only one short document at first.
  const tick = (document) =>
    page.getByRole("checkbox", { name: title(document) });
  for (const one of await page.getByRole("checkbox").all())
    if (await one.isEnabled()) await one.uncheck();
  await tick("Crane notes.pdf").check();
  assert.ok(await tick("Old plan.pdf").isDisabled(), "A scan is not offered");
  await button("Next").click();
  await says("Write a goal first. It decides what the podcast covers.");
  await picture("No goal yet", false);
  await page.getByLabel("What should listeners").fill(GOAL);
  expected = true;
  await button("Next").click();
  await says("There is not enough text for a podcast. Add a document.");
  expected = false;
  await picture("Too little text");
  await button("Back").click();
  assert.equal(
    await page.getByLabel("What should listeners").inputValue(),
    GOAL,
    "Going back keeps the goal",
  );
  await tick("Harbour handbook.pdf").check();
  await tick("Rope rules.md").check();
  await tick("Crane notes.pdf").uncheck();
  await picture("Documents and goal");
  await button("Next").click();
  await heading("How long?").or(page.getByText("How long?")).first().waitFor();
  const minutes = page.getByLabel("Minutes", { exact: true });
  await minutes.fill("900");
  await says(/^Choose from \d+ to \d+ minutes?\.$/);
  await page
    .getByLabel("Host A", { exact: true })
    .selectOption({ label: "Bright, curious" });
  await says("Choose two different voices.");
  assert.ok(await button("Plan the podcast").isDisabled());
  await picture("A length and voices that do not fit", false);
  await page
    .getByLabel("Host A", { exact: true })
    .selectOption({ label: "Warm, steady" });
  await minutes.fill("9");
  await picture("Format, length and voices");
  await button("Plan the podcast").click();

  // ----- the outline
  await heading("Your outline is almost ready").waitFor();
  await says("Two documents disagree on a rule");
  const approve = button("Approve and write the script");
  assert.ok(await approve.isDisabled(), "A conflict is settled first");
  await picture("The outline, and two documents that disagree");
  await button("Use this one", false).first().click();
  await says("Settled by");
  await heading("Your outline is ready").waitFor();
  await button("Rename chapter 1").click();
  await page.getByLabel("Title of chapter 1").fill("Work on every day");
  await button("Done").click();
  await button("Save changes").scrollIntoViewIfNeeded();
  await picture("The outline, changed", false);
  await button("Save changes").click();
  await approve.waitFor();
  await says("1. Work on every day");
  await page.getByText("Plan again", { exact: true }).click();
  await button("Stop").click();
  await heading("Stopped").waitFor();
  await picture("Stopped");
  await button("Continue").click();
  await approve.click();

  // ----- being made
  await says(/Making the chapters|line needs you/);
  await picture("The chapters are being made");
  // Real voices take minutes for what the test tones do in seconds.
  const voices = { timeout: 1_200_000 };
  await heading("1 line needs you").waitFor(voices);
  await link("Listen to chapter 1").waitFor(voices);
  await picture("A line that needs a person");
  await link("Listen to chapter 1").click();
  await says("Preview, not approved");
  await says("Questions open after publication");
  await button("Play").click();
  await page.locator(".turn.now .w.on").waitFor();
  await picture("A preview of a finished chapter", false);
  await link("Back to Studio").click();

  // ----- the script
  await link("Open the line").click();
  await page.getByText(HARD).first().click();
  await panel.getByText("The voices cannot say this").waitFor();
  await picture("Why a line needs a person", false);
  const edit = async (words) => {
    await panel.getByRole("button", { name: "Edit" }).click();
    await panel.getByLabel("Sentence 1", { exact: true }).fill(words);
    await panel.getByRole("button", { name: "Save and check" }).click();
  };
  await edit(WRONG);
  await panel.getByText("is not in the source").first().waitFor();
  await picture("An edit that the checks refuse", false);
  await edit(RIGHT);
  await page.getByText(RIGHT).first().waitFor();
  await button("Needs you 0").waitFor();
  await button("All").click();
  await page.locator("[data-line]", { hasText: RIGHT }).waitFor();
  if (!(await panel.isVisible()))
    await page
      .locator("[data-line]", { hasText: RIGHT })
      .locator(".open-line")
      .click();
  await panel.getByRole("button", { name: "Approve" }).waitFor();
  await page.keyboard.press("Escape");
  await picture("A line with its source", false);
  await panel.getByRole("button", { name: "Show the whole page" }).click();
  await page.locator(".viewer mark").waitFor();
  assert.equal(
    (await page.locator(".viewer mark").innerText()).replace(/\s+/g, " "),
    HARD,
    "The exact quote is marked",
  );
  await picture("The page behind a line, with the quote marked", false);
  await page.locator(".viewer").getByRole("button", { name: "Close" }).click();
  await panel.getByRole("button", { name: "Approve" }).click();
  await panel
    .getByRole("button", { name: "Approve" })
    .waitFor({ state: "detached" });
  await panel.getByRole("button", { name: "Close" }).click();
  await approveAll();
  await button("All").click();
  await page
    .getByRole("button", { name: "Approve the script" })
    .and(page.locator(":enabled"))
    .waitFor(voices);
  await picture("Every line approved");
  await button("Approve the script").click();

  // ----- publication
  await heading("Before you publish").waitFor();
  await says("Not expert-reviewed.");
  await picture("Before publishing");
  await button("Publish").click();
  await heading("Published as version 1").waitFor();
  await page.getByText("People I choose").click();
  await page.getByLabel("Who reviews it?").fill(other);
  await page.getByLabel("Who can hear it?").last().fill(other);
  await button("Ask for a review").click();
  await says(`Waiting for ${other} to review.`);
  await picture("Published, and waiting for a review to share it");

  // ----- listening
  await link("Listen").click();
  await page.locator(".turn").first().waitFor();
  await says("Test model: the text is not real writing.");
  await says("Not expert-reviewed.");
  assert.ok((await page.locator(".said").first().innerText()).includes("AI-"));
  await button("Play").click();
  await page.locator(".turn.now .w.on").waitFor();
  await page.locator(".cite").first().waitFor();
  await picture("Listening to the podcast", false);
  await page.locator(".cite").first().click();
  await says("Source you chose");
  await picture("The source of a line in the player", false);
  await button("Show the whole page").click();
  await page.locator(".viewer mark").waitFor();
  assert.ok(await button("Pause").isVisible(), "It plays on");
  await picture("The page behind a line in the player", false);
  await page.locator(".viewer").getByRole("button", { name: "Close" }).click();
  await button("Close").click();
  await button("Pause").click();
  const made = page.url().split("/").pop();
  first ??= made;
  console.log(`${name}: from an upload to a podcast that plays. ${FIRST_LINE}`);

  // ----- Studio afterwards
  await page.goto(`${address}/studio`);
  await heading("Your podcasts").waitFor();
  await heading("Your podcasts").scrollIntoViewIfNeeded();
  await picture("Studio, with documents and podcasts", false);
  if (name === "desktop") {
    // Ana asked Ben to review hers. He approves every line, and she shares it.
    await page.goto(`${address}/studio/${first}/script`);
    await says("0 of");
    await picture("A podcast to review for someone else");
    await approveAll();
    await button("Approve the script").click();
    await heading("The script was approved by ben").waitFor();
    const hers = await contexts[0].newPage();
    await hers.goto(`${address}/studio/${first}/publish`);
    await hers.getByRole("button", { name: "Share it", exact: true }).click();
    await hers.getByText("Reviewed by ben on").first().waitFor();
    await hers.close();
    console.log("Reviewed by ben, and then shared by ana");
    await page.goto(`${address}/studio`);
  }
  await row("Harbour handbook.pdf")
    .getByRole("button", { name: "Delete" })
    .click();
  await says("1 podcast uses this document.");
  await picture("Deleting a document that a podcast uses", false);
  await button("Keep").click();

  // ----- what can go wrong. The answers of the API are put in here, and the screens are real
  const answer = (path, change) =>
    page.route(path, async (route) => {
      const real = await route.fetch();
      await route.fulfill({ response: real, json: change(await real.json()) });
    });
  const choices = "**/api/studio/choices";
  const making = `**/api/episode-versions/${made}/making`;
  await answer(choices, (all) => ({
    ...all,
    model: { provider: null, problem: "none" },
  }));
  await page.goto(`${address}/studio/new`);
  await says("No language model is set, so a podcast cannot be made.");
  assert.equal(await button("Next").count(), 0, "Nothing can be started");
  await picture("No model is set");
  await page.unroute(choices);
  const broken = (needs, status) => (now) => ({
    ...now,
    published: false,
    status,
    needs,
  });
  await answer(making, (now) => ({
    ...broken([{ kind: "failed", why: "UnreachableError" }], "failed")(now),
    host: "models.example.com",
  }));
  await page.goto(`${address}/studio/${made}`);
  await says("We could not reach the model at models.example.com.");
  await picture("The model cannot be reached");
  await page.unroute(making);
  await answer(
    making,
    broken(
      [
        { kind: "words", chapter: 1, words: ["OIDC"] },
        { kind: "model", chapter: 2 },
      ],
      "needs_you",
    ),
  );
  await page.reload();
  await says("1 word needs a pronunciation");
  await page.getByLabel(/say it as/).fill("O I D C");
  await page
    .getByRole("region", { name: "Words to pronounce" })
    .getByRole("button", { name: "Listen" })
    .click();
  await page
    .getByRole("region", { name: "Words to pronounce" })
    .getByRole("button", { name: "Stop" })
    .waitFor();
  await picture("A word to pronounce, and a chapter the model refused");
  await page.unroute(making);
  expected = true;
  await page.route("**/api/collections", (route) => route.abort());
  await page.goto(`${address}/studio`);
  await says("Your documents could not load.");
  await picture("Citecast cannot be reached");
  await page.unroute("**/api/collections");
  expected = false;
  await page.close();
}

for (const context of contexts) {
  const get = async (path) =>
    (await context.request.get(`${address}/api${path}`)).json();
  const { collections } = await get("/collections");
  const { documents } = await get(`/collections/${collections[0].id}`);
  for (const one of documents.filter((d) => d.name.includes(` ${run}.`)))
    await context.request.delete(
      `${address}/api/documents/${one.id}?withdraw=true`,
    );
}
console.log("The documents of this run are deleted, with their podcasts");
await browser.close();
for (const problem of problems) console.error(problem);
process.exit(problems.length ? 1 : 0);
