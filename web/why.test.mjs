// The page about a miner's pay in a real browser: node --test web/why.test.mjs
// Python answers about a chain that is played, and a stand-in for the worker hands its answer over.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml" };
const PLAYED = `
import json
from auditor import why
from auditor.chain import RAO
from tests.fake_votes import HEAD, Steps, Votes
def votes(scores, name):
    return Votes([1, 2, 3, 4, 5], {0: 0.3, 1: 0.45, 2: 0.25}, scores, {3: scores[1][3] / 100, 4: scores[1][4] / 100}, names={2: name})
def all_give(part): return {who: {3: part, 4: 100 - part} for who in range(3)}
name = '<img src=x onerror="document.title=1">'
down = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (votes(all_give(20), name), 100 * RAO)}, Tempo=(99).to_bytes(2, "little"))
again = Votes([1, 2, 3, 4, 5], {0: 0.3, 1: 0.45, 2: 0.25}, all_give(20), {3: 0.2, 4: 0.8}, registered={3: HEAD - 900})
moved = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (again, 100 * RAO)})
empty = Steps({HEAD - 7400: (votes(all_give(60), name), 0), HEAD - 210: (votes(all_give(60), name), 100 * RAO)})
same = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (votes(all_give(60), name), 100 * RAO)})
print(json.dumps({"3": why.as_data(why.look(down, 7, 3, steps=3)), "4": why.as_data(why.look(same, 7, 4, steps=3)), "1": why.as_data(why.look(moved, 7, 3, steps=3)), "2": why.as_data(why.look(empty, 7, 3, steps=3)), "0": why.as_data(why.look(same, 7, 0, steps=3))}))`;
const WORKER = (answers) => `const told = ${JSON.stringify(answers)};
onmessage = ({ data }) => {
  const asked = JSON.parse(data.pay);
  postMessage({ step: "chain", count: 3 });
  const found = told[asked.who];
  postMessage(found ? { answer: JSON.stringify({ ...found, asked }) } : asked.who === "9" ? { refused: "There is no place 9 on subnet 7." } : { failed: "ValueError: no" });
};`;
let browser, server, home, page, worker;

before(async () => {
  worker = WORKER(JSON.parse(execFileSync("python3", ["-c", PLAYED], { cwd: join(import.meta.dirname, "..") })));
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const body = name === "worker.js" ? worker : readFileSync(join(import.meta.dirname, name));
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/why.html`;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});
beforeEach(async () => {
  await page?.close();
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
});

const text = (place) => page.locator(place).innerText().then((found) => found.replace(/\s+/g, " "));

test("the change, its two sources, whose scores and which rules", async () => {
  await page.goto(home);
  await page.fill("#netuid", "7");
  await page.fill("#miner", "3");
  await page.getByRole("button", { name: "Compare" }).click();
  await page.waitForSelector("#result h2");
  assert.match(await text("#result h2"), /^Miner 3 of subnet 7 gets .* alpha a day\.$/);
  assert.match(page.url(), /\?netuid=7&miner=3&days=1$/);
  const rows = (await page.locator(".way > div").allInnerTexts()).map((row) => row.replace(/\s+/g, " "));
  assert.equal(rows.length, 4);
  assert.match(rows[2], /^Its part of that changed −[\d.]+ 60 % → 20 %$/);
  assert.equal(await page.locator(".who tbody tr").count(), 3);
  assert.match(await text(".who tbody"), /The subnet's owner 30 % 60 % → 20 %/);
  assert.match(await text("#result"), /No account did this alone: several changed their scores/);
  assert.match(await text("#result ul"), /Blocks between two payouts: .* → 99 blocks/);
  assert.match(await page.getByText("Link to this comparison").getAttribute("href"), /^\?netuid=7&miner=5[\w]{47}&from=\d+&to=\d+$/);
  assert.equal(await page.title(), "Why did my miner's pay change?"); // the hostile name stayed text
  assert.equal(await page.locator("#result img").count(), 0);
});

test("a link asks by itself, and nothing is said where nothing happened", async () => {
  await page.goto(`${home}?netuid=7&miner=4&days=7`);
  await page.waitForSelector("#result h2");
  assert.equal(await page.inputValue("#days"), "7");
  assert.match(await text("#result"), /No account's new scores made a difference that counts\..*Rules that were changed in between None\./);
  await page.goto(`${home}?netuid=7&miner=0`);
  await page.waitForSelector("#result h2");
  assert.match(await text("#result"), /got nothing with either payout/);
  assert.equal(await page.locator(".way").count(), 0);
});

test("what cannot be answered is said", async () => {
  await page.goto(`${home}?netuid=7&miner=9`);
  await page.waitForSelector("#problem:not([hidden])");
  assert.equal(await text("#problem"), "There is no place 9 on subnet 7.");
  await page.fill("#miner", "8");
  await page.getByRole("button", { name: "Compare" }).click();
  await page.getByText("This stopped with an error (ValueError: no).").waitFor();
  await page.fill("#miner", "my miner");
  await page.getByRole("button", { name: "Compare" }).click();
  await page.getByText("Write the subnet's number, such as 105").waitFor();
  assert.equal(await page.locator("#status").isHidden(), true);
});

test("it fits a phone", async () => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto(`${home}?netuid=7&miner=3`);
  await page.waitForSelector("#result h2");
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test("two payouts that cannot be compared are shown, and not taken apart", async () => {
  await page.goto(`${home}?netuid=7&miner=1`);
  await page.locator(".way").waitFor();
  assert.equal(await page.locator(".way > div").count(), 2, "then and now, and no source");
  assert.match(await text("#result"), /took it again in block .* Not compared, as it is not known to have held one and the same place/);
  assert.doesNotMatch(await text("#result"), /What all miners get changed|NaN|null/);
  assert.equal(await page.locator("#result table").count(), 0);
  await page.goto(`${home}?netuid=7&miner=2`);
  await page.locator(".way").waitFor();
  assert.equal(await page.locator(".way > div").count(), 2);
  assert.match(await text("#result"), /With one of the two payouts no miner got anything\. .* Not compared, as no miner got anything/);
  assert.doesNotMatch(await text("#result"), /NaN|null/);
});
