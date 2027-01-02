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
from auditor.chain import RAO, storage_key
from tests.fake_votes import HEAD, Steps, Votes, account, held, key, many, u16
def votes(scores, name):
    return Votes([1, 2, 3, 4, 5], {0: 0.3, 1: 0.45, 2: 0.25}, scores, {3: scores[1][3] / 100, 4: scores[1][4] / 100}, names={2: name})
def all_give(part): return {who: {3: part, 4: 100 - part} for who in range(3)}
name = '<img src=x onerror="document.title=1">'
down = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (votes(all_give(20), name), 100 * RAO)}, Tempo=(99).to_bytes(2, "little"))
again = Votes([1, 2, 3, 4, 5], {0: 0.3, 1: 0.45, 2: 0.25}, all_give(20), {3: 0.2, 4: 0.8}, registered={3: HEAD - 900})
moved = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (again, 100 * RAO)})
empty = Steps({HEAD - 7400: (votes(all_give(60), name), 0), HEAD - 210: (votes(all_give(60), name), 100 * RAO)})
same = Steps({HEAD - 7400: (votes(all_give(60), name), 100 * RAO), HEAD - 210: (votes(all_give(60), name), 100 * RAO)})
def crowd(part, pays, **more):
    one = Votes([1, 2, 3, 4, 5, 6, 7], {0: 0.3, 1: 0.45, 2: 0.25}, all_give(part), {3: part / 100, 4: 1 - part / 100}, **more)
    one.stored |= {storage_key("Emission", 7): many("Q", pays), storage_key("MaxAllowedUids", 7): (7).to_bytes(2, "little"), storage_key("MinNonImmuneUids", 7): bytes(2)}
    return one
line = Steps({HEAD - 7400: (crowd(60, [9, 8, 7, 6, 5, 0, 0]), 100 * RAO), HEAD - 210: (crowd(20, [9, 8, 7, 2, 5, 0, 0], registered={5: HEAD - 900}), 100 * RAO)})
again = why.as_data(why.look(line, 7, 3, steps=3))
again["place"]["then"] |= {"length": 300, "without_pay": 0, "position": 1, "lost_since": [1]}
again["place"]["now"] |= {"length": 0, "without_pay": 0, "position": None, "protected": True}
late = crowd(20, [9, 8, 7, 2, 5, 0, 0])
late.stored |= {key("Keys", u16(7), u16(5)): account(205), key("BlockAtRegistration", u16(7), u16(5)): (HEAD - 210).to_bytes(8, "little"), key("Owner", held(account(205))): account(9)}
late = Steps({HEAD - 7400: (crowd(60, [9, 8, 7, 6, 5, 0, 0]), 100 * RAO), HEAD - 210: (late, 100 * RAO)})
print(json.dumps({"5": why.as_data(why.look(late, 7, 5, steps=3)), "7": again, "6": why.as_data(why.look(line, 7, 3, steps=3)), "3": why.as_data(why.look(down, 7, 3, steps=3)), "4": why.as_data(why.look(same, 7, 4, steps=3)), "1": why.as_data(why.look(moved, 7, 3, steps=3)), "2": why.as_data(why.look(empty, 7, 3, steps=3)), "0": why.as_data(why.look(same, 7, 0, steps=3))}))`;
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

test("Chinese comparisons keep the same figures for every outcome", async () => {
  for (const miner of ["3", "4", "1", "2", "0", "9", "8"]) {
    const target = ["9", "8"].includes(miner) ? "#problem" : "#result";
    const query = "?netuid=7&miner=" + miner;
    const figures = async (english = false) => {
      const words = await text(target);
      const months = Array.from({ length: 12 }, (_, i) =>
        new Date(Date.UTC(2026, i, 1)).toLocaleString("en-GB", { month: "short", timeZone: "UTC" }));
      const normalized = english ? words.replace(/\b(\d{1,2}) ([A-Z][a-z]+)\b/g, (full, day, name) =>
        months.includes(name) ? `${months.indexOf(name) + 1} 月 ${day} 日` : full) : words;
      return (normalized.match(/\d+(?:[.,]\d+)*/g) ?? []).sort();
    };
    await page.goto(home + query);
    await page.waitForSelector(target + " > *");
    const en = await figures(true);
    await page.goto(home.replace(".html", ".zh.html") + query);
    await page.waitForSelector(target + " > *");
    assert.deepEqual(await figures(), en);
    if (miner === "3") assert.match(await text(target), /月 \d+ 日 \d+:\d+ UTC/);
    assert.deepEqual(await page.locator("main [lang=en]").allTextContents(), []);
    assert.equal(await page.locator("#result img").count(), 0);
    assert.match(await text(target), /\p{Script=Han}/u);
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
    }
  }
});

test("the comparison can be submitted with the keyboard in Chinese", async () => {
  await page.goto(home.replace(".html", ".zh.html"));
  await page.fill("#netuid", "7");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.id), "miner");
  await page.keyboard.type("3");
  await page.keyboard.press("Enter");
  await page.waitForSelector("#result h2:focus");
  assert.match(await text("#result h2"), /子网 7 的矿工 3/);
  assert.match(await text(".way"), /矿工总发放量变化的影响/);
  assert.match(await text("#result ul"), /两次发放之间的区块数/);
});

test("how near its place is to being lost, then and now", async () => {
  await page.goto(`${home}?netuid=7&miner=6`);
  await page.locator(".line").waitFor();
  const said = await text("#result");
  assert.match(said, /Is its place in danger\? 1 other has to go before it\. As the line stands now, whoever comes next gets UID 6\. That one got nothing with the last payout\./);
  assert.match(said, /1 place got somebody new\. Who lost it had stood at position 1 of the line then, and this miner at position 4\./);
  const rows = (await page.locator(".line > div").allInnerTexts()).map((row) => row.replace(/\s+/g, " "));
  assert.equal(rows.length, 2);
  assert.match(rows[0], /^Then, .* UTC position 4 of 6$/);
  assert.match(rows[1], /^Now, .* UTC position 2 of 5$/);
  // the one that was lost stands in the line of then, and the miner in both; what gets nothing is drawn from the left
  assert.deepEqual(await page.locator(".line svg").evaluateAll((all) => all.map((one) => [...one.querySelectorAll("rect")].map((rect) => rect.getAttribute("class")))), [["paid", "unpaid", "lost", "me", "me"], ["paid", "unpaid", "me", "me"]]);
  assert.deepEqual(await page.locator("figcaption li").allInnerTexts(), ["this miner", "has lost its place since", "got nothing with the last payout", "was paid"]);
  const [then, above, now] = await page.locator(".line svg .me").evaluateAll((all) => all.map((one) => ["x", "y", "width"].map((name) => Number(one.getAttribute(name)))));
  assert.ok(then[0] > now[0]);
  assert.deepEqual(then.map(Math.round), [500, 4, 167]); // the fourth of six, and not wider than its place
  assert.deepEqual(above.map(Math.round), [500, 0, 167]);
  // whoever opens the link gets this line, and not that of the payouts, which were some blocks before
  const link = new URL(await page.getByText("Link to this comparison").getAttribute("href"), page.url()).searchParams;
  const [from, to] = ["from", "to"].map((name) => Number(link.get(name)));
  assert.equal(to - from, 7200);
  assert.match(said, new RegExp(`Here now is block ${to.toLocaleString("en")} \\(2026-12-28 \\d\\d:\\d\\d UTC\\), and then is block ${from.toLocaleString("en")} `));
});

test("a miner that lost its place and took one again is marked once, and an empty line is not drawn", async () => {
  await page.goto(`${home}?netuid=7&miner=7`);
  await page.locator(".line").waitFor();
  assert.deepEqual(await page.locator(".line svg").evaluateAll((all) => all.map((one) => [...one.querySelectorAll("rect")].map((rect) => rect.getAttribute("class")))), [["paid", "me", "me"]]);
  assert.match(await page.locator(".line > div").nth(1).innerText(), /protected/);
  assert.deepEqual(await page.locator("figcaption li").allInnerTexts(), ["this miner", "was paid"]);
});

test("a place that is in no line gets words and no picture", async () => {
  await page.goto(`${home}?netuid=7&miner=3`);
  await page.waitForSelector("#result h2");
  assert.match(await text("#result"), /Is its place in danger\? Nobody has to go now: 251 of 256 places are free\. Once these are taken, it keeps its place/);
  assert.equal(await page.locator(".line").count(), 0);
});

test("who came after the last payout is told until when it is protected, and whose the number was before", async () => {
  await page.goto(`${home}?netuid=7&miner=5`);
  await page.waitForSelector("#result h2");
  const said = await text("#result");
  assert.match(said, /^Miner 5 of subnet 7 took its place in block [\d,]+, after the last payout, and has not been paid for it yet\./);
  assert.match(said, /At that payout UID 5 belonged to another miner\. To ask about that one, give its address: 5\w{47}\./);
  assert.match(said, /Is its place in danger\? It is protected up to block /);
  assert.doesNotMatch(said, /`|lost its place/);
  // the address of the other one stands there as a code, like that of this one
  const [mine, other] = await page.locator("#result code").allInnerTexts();
  assert.match(other, /^5\w{47}$/);
  assert.notEqual(mine, other);
});
