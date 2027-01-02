// The page about newcomers in a real browser: node --test web/newcomers.test.mjs
// It shows a small newcomers.json made up here, so nothing depends on the network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const BLOCK = 9_820_800, MOMENT = Date.UTC(2026, 11, 28, 12, 0) / 1000;
const one = (netuid, name, came, paid, lost, more = {}) => ({
  netuid, name, started: true, came, accounts: came, paid, lost, waiting: came - paid - lost, first_pay: paid ? 3600 * netuid : null, within: `${12 * netuid} hours`,
  late: 0, price: "0.03 TAO", price_tao: 0.03, protection: "17 hours", taken: 256, places: 256, now: paid, alpha: 40, tao: 0.4123, miners: 0.41, said: [`In the last 30 days ${came} came.`, "**So many (30 %) have been paid.** Half of them soon.", HOSTILE], ...more });
const PAGE = {
  schema: "slra-newcomers-page/1", block: BLOCK, moment: MOMENT, terms_moment: MOMENT + 3600, first: BLOCK - 30 * 7200, left_out: 3,
  subnets: [
    one(1, "One", 10, 9, 0, { now: 0, miners: 0 }), one(2, HOSTILE, 1000, 1, 999, { price: "1.5 TAO", price_tao: 1.5 }), one(3, "", 40, 0, 10, { open: false, price: "0.0005 TAO", price_tao: 0.0005 }),
    one(12, "Twelve", 0, 0, 0),
  ],
};
let browser, server, home, page, data;

before(async () => {
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const body = name === "newcomers.json" ? data : readFileSync(join(import.meta.dirname, name));
      if (!body) throw new Error("not there");
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/newcomers.html`;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});
beforeEach(async () => {
  await page?.close();
  data = JSON.stringify(PAGE);
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
});

const text = (place) => page.locator(place).innerText().then((found) => found.replace(/\s+/g, " "));
const order = () => page.locator("tbody .number").allInnerTexts().then((all) => all.map(Number));

test("all subnets: who came, and what became of them", async () => {
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.match(await text("#summary"), /In the last 30 days miners took 1,050 places on 3 of 4 subnets\. Of these newcomers 1 % have been paid at least once, under 1 % were paid at the last sample, and 96 % were replaced with no pay observed\. On 1 of the 3 subnets where ten or more came, no newcomer pay was observed\. Read from 28 Nov to block 9,820,800, 28 Dec, 12:00 UTC/);
  assert.match(await text("#summary"), /Rules and prices read on 28 Dec, 13:00 UTC.*every 12 hours.*current rules/);
  assert.deepEqual(await order(), [2, 3, 1]);
  const rows = (await page.locator("tbody tr").allInnerTexts()).map((row) => row.replace(/\s+/g, " "));
  assert.equal(rows[0], `2${HOSTILE} 1,000 under 1 % paid at least once, 99 % replaced with no pay observed 24 hours current protection 17 hours 1 of 1,000 0.41 TAO a day 1.5 TAO`); // never all for less than all, and as the command has it
  assert.equal(rows[1], "3Without a name 40 0 % with observed pay, 25 % replaced with no pay observed – current protection 17 hours nobody closed");
  assert.equal(rows[2], "1One 10 90 % paid at least once; the miners' part is 0 % now 12 hours current protection 17 hours nobody 0.03 TAO");
  assert.equal(await page.locator("tbody tr >> nth=1 >> svg").getAttribute("aria-label"), "30 present with no pay observed, 10 replaced with no pay observed");
  assert.match(await text("#board"), /Nobody came to 12\./);
  assert.match(await text("#left-out"), /3 subnets connected with the contest/);
  assert.deepEqual(await page.locator(".key li").allInnerTexts(), ["Paid at least once", "Present with no pay observed", "Replaced with no pay observed"]);
  assert.equal(await page.title(), "What becomes of new miners?"); // the hostile name stayed text
  assert.equal(await page.locator("#board img").count(), 0);
});

test("where nothing has started, nobody can be paid", async () => {
  const asleep = [one(4, "Four", 14, 0, 10, { started: false }), one(5, "Five", 12, 0, 0, { started: false }), one(6, "Six", 9, 0, 9)];
  for (const [more, said, first] of [
    [asleep, "On 3 of the 5 subnets where ten or more came, no newcomer pay was observed; 2 of these have not been started yet.", "4Four 14 not started yet, 71 % replaced with no pay observed – current protection 17 hours nobody 0.03 TAO"],
    [asleep.slice(1), "On 2 of the 4 subnets where ten or more came, no newcomer pay was observed; 1 of these has not been started yet.", "5Five 12 not started yet – current protection 17 hours nobody 0.03 TAO"],
  ]) {
    data = JSON.stringify({ ...PAGE, subnets: [...PAGE.subnets, ...more] });
    await page.goto(home);
    await page.waitForSelector("tbody tr");
    assert.ok((await text("#summary")).includes(said), await text("#summary"));
    assert.ok((await page.locator("tbody tr").allInnerTexts()).map((row) => row.replace(/\s+/g, " ")).includes(first));
  }
});

test("in another order", async () => {
  for (const [by, numbers] of [["now", [2, 3, 1]], ["paid", [1, 2, 3]], ["soon", [1, 2, 3]], ["price", [1, 2, 3]], ["nothing", [2, 3, 1]]]) {
    await page.goto(`${home}?by=${by}`);
    await page.waitForSelector("tbody tr");
    assert.deepEqual(await order(), numbers, by);
  }
  await page.selectOption("#by", "price");
  await page.locator("#order button").click();
  await page.waitForURL(/by=price/);
  await page.waitForSelector("tbody tr");
  assert.equal(await page.locator("#by").inputValue(), "price");
  assert.deepEqual(await order(), [1, 2, 3]); // whoever cannot come, last
});

test("one subnet: the sentences of the report", async () => {
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  await page.fill("#numbers", "2, 12, 99");
  await page.locator("#mine button").click();
  await page.waitForSelector(".fate");
  assert.match(await text("#summary"), /^The newcomers of 2 subnets\. Not on this page: 99\./);
  assert.equal(await page.locator(".fate").count(), 2);
  assert.equal(await page.locator(".fate svg").count(), 1);
  assert.equal(await text(".fate >> nth=0 >> strong"), "So many (30 %) have been paid.");
  assert.equal(await page.locator(".fate img").count(), 0);
  assert.deepEqual(await page.locator(".elsewhere a").evaluateAll((all) => all.map((one) => one.getAttribute("href"))), ["bulletin.html?subnets=2,12", "validators.html?subnets=2,12", "rules.html?subnets=2,12"]);
});

test("nobody came at all", async () => {
  data = JSON.stringify({ ...PAGE, subnets: PAGE.subnets.slice(3) });
  await page.goto(home);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("no miner took a place"));
});

test("without data it says so", async () => {
  data = "";
  await page.goto(home);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("could not be loaded"));
});

test("it fits on a phone, and nothing is lost there", async () => {
  await page.setViewportSize({ width: 360, height: 740 });
  for (const query of ["", "?subnets=2"]) {
    await page.goto(home + query);
    await page.waitForSelector(query ? ".fate" : "tbody tr");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 360);
  }
});

test("the Chinese edition is asked for the same subnets", async () => {
  await page.goto(`${home}?subnets=1#subnet-1`);
  await page.waitForSelector("#board > *");
  await page.click("nav [hreflang=zh-Hans]");
  await page.waitForURL("**/newcomers.zh.html?subnets=1#subnet-1");
});
