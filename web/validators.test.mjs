// The page about validators in a real browser: node --test web/validators.test.mjs
// It shows a small validators.json made up here, so nothing depends on the network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const TODAY = 1364, BLOCK = TODAY * 7200 + 1200, MOMENT = Date.UTC(2026, 11, 28, 12, 0) / 1000;
const account = (name, share, more) => ({ name, address: `5${name}`, owner: false, share, lent: 0.25, own: 0, counted: 1, scores: true, scored: 100, ...more });
const spell = (first, last, who, kind) => ({ first, last, who, kind });
const subnet = (netuid, who, share, more = {}) => ({
  netuid, name: `Subnet ${netuid}`, block: BLOCK - 100, moment: MOMENT - 1200, who, line: 0.5, mechanisms: 1, short: `Line of ${netuid}.`,
  told: { decides: `Decision on ${netuid}.`, checked: "the same as the chain wrote down", owner: "", after: "After that.", earners: "Paid to some.", need: "So much alpha.", seat: "It takes the most conviction." },
  otherwise: 0, often: [0, 5], more: 0, changed: null, heir: null,
  accounts: [account("First", share, { owner: who === "owner" }), account("Second", 1 - share)],
  spells: [spell(TODAY - 89, TODAY, "First", who === "several" ? "several" : "now")], ...more,
});
const PAGE = {
  schema: "slra-who-decides/1", block: BLOCK, moment: MOMENT, first: TODAY - 89, last: TODAY, compared: 7, same: 7, left_out: 3,
  subnets: [
    subnet(1, "owner", 0.6), subnet(2, "owner", 0.9), subnet(3, "other", 0.7), subnet(4, "several", 0.4),
    subnet(5, "single", 1, { accounts: [account("Alone", 1)] }),
    subnet(6, "none", 0, { accounts: [], spells: [], told: { decides: "No score counts yet.", checked: "not compared", owner: "", after: "", earners: "", need: "", seat: "" } }),
    subnet(7, "owner", 0.97, { otherwise: 1, often: [5, 5] }), subnet(8, "owner", 0.6, { otherwise: 0.4, often: [2, 5] }),
    subnet(9, "other", 0.55, {
      name: HOSTILE, mechanisms: 2, more: 4, accounts: [account(HOSTILE, 0.55, { lent: 0.98 }), account("Owner9", 0.3, { owner: true, own: 1, counted: 0.2 }), account("Quiet", 0.15, { scores: false })],
      changed: { day: TODAY - 1, said: `${HOSTILE} decides now. In the week before: nobody alone.` },
      spells: [spell(TODAY - 60, TODAY - 40, "The owner", "other"), spell(TODAY - 38, TODAY - 38, "No score counted", "none"), spell(TODAY - 37, TODAY - 2, "Nobody alone", "several"), spell(TODAY - 1, TODAY, HOSTILE, "now")],
    }),
  ],
};
let browser, server, home, page, data;

before(async () => {
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const body = name === "validators.json" ? data : readFileSync(join(import.meta.dirname, name));
      if (!body) throw new Error("not there");
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/validators.html`;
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

test("it counts, and each subnet stands once, in the first section that fits", async () => {
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.match(await text("#summary"), /On 6 of 9 subnets one account alone decides: on 4 the subnet's owner, on 2 another one\. On 1 it takes several together, and on 1 the owner chose/);
  assert.match(await text("#summary"), /block 9,822,000, 28 Dec, 12:00 UTC/);
  const sections = await page.locator("#board > section").evaluateAll((all) => all.map((one) => [one.querySelector("h2").textContent, [...one.querySelectorAll(".number")].map((some) => Number(some.textContent))]));
  assert.deepEqual(sections.map(([, numbers]) => numbers), [[9], [7], [3], [2, 1, 8], [5], [4], [6]]);
  assert.match(sections[1][0], /would pay other miners/);
  assert.match(await text("#left-out"), /3 subnets connected with the contest/);
  assert.match(await text("#checked"), /7 of 7/);
});

test("a subnet that is about to get another owner stands first", async () => {
  const heir = { who: "5Third", since: TODAY - 3, said: `${HOSTILE} becomes the owner around 22 January 2027, if nothing else changes.` };
  data = JSON.stringify({ ...PAGE, subnets: PAGE.subnets.map((one) => (one.netuid === 2 || one.netuid === 9 ? { ...one, heir } : one)) });
  await page.goto(home);
  const [first] = await page.locator("#board > section").evaluateAll((all) => all.map((one) => [one.querySelector("h2").textContent, [...one.querySelectorAll(".number")].map((some) => Number(some.textContent))]));
  assert.deepEqual(first, ["About to get another owner", [2, 9]]);
  assert.match(await text("#subnet-9 .told"), /<img .* becomes the owner around 22 January 2027, if nothing else changes\. Since 27 Dec\./);
  await page.goto(`${home}?subnets=2`);
  assert.match(await text("#subnet-2"), /becomes the owner around .* Who could take over the subnet It takes the most conviction\./);
  assert.equal(await page.title(), "Who decides what a subnet's miners are paid");
});

test("the bar shows who reaches over the line", async () => {
  await page.goto(home);
  const bar = page.locator("#subnet-3 .power");
  assert.equal(await bar.getAttribute("aria-label"), "Scoring power: First 70\u00a0%, Second 30\u00a0%.");
  const drawn = await bar.evaluate((svg) => ({ rects: [...svg.querySelectorAll("rect")].map((one) => [one.getAttribute("class"), Math.round(one.getAttribute("x"))]), line: svg.querySelector("line").getAttribute("x1") }));
  assert.deepEqual(drawn, { rects: [["alone", 0], ["one", 700]], line: "500" });
  assert.equal(await page.locator("#subnet-4 .alone").count(), 0);
  assert.equal(await page.locator("#subnet-5 line").count(), 0); // no vote, no line
});

test("the days tell who decided, and where nothing was read", async () => {
  await page.goto(home);
  const days = page.locator("#subnet-9 .days");
  assert.equal(await days.getAttribute("aria-label"), "Who decided in the last 90 days: as now on 2 days, another account on 21 days, nobody alone on 36 days, no score counted on 1 day.");
  await days.scrollIntoViewIfNeeded();
  const box = await days.boundingBox();
  const over = async (day) => {
    await page.mouse.move(box.x + ((day + 0.5) / 90) * box.width, box.y + box.height / 2);
    return text("#subnet-9 figcaption");
  };
  assert.match(await over(0), /30 Sept: not read/);
  assert.match(await over(30), /30 Oct: The owner/);
  assert.match(await over(88), /27 Dec: <img/);
});

test("one subnet with all that is known of it", async () => {
  await page.goto(`${home}?subnets=9, 77`);
  assert.match(await text("#summary"), /Subnet 9\. Not on this page: 77\./);
  const said = await text("#subnet-9");
  for (const part of ["Decision on 9.", "Since 27 Dec.", "After that.", "Paid to some.", "So much alpha.", "Owner9 (the owner)", "gives no score that counts", "And 4 more accounts, with less.", "the same as the chain wrote down", "two mechanisms", "27 Dec to now: <img", "21 Nov to 26 Dec: Nobody alone", "20 Nov: No score counted"]) assert.ok(said.includes(part), `${part} in ${said}`);
  assert.equal(await page.locator("#numbers").inputValue(), "9, 77");
  assert.deepEqual(await page.locator(".elsewhere a").evaluateAll((all) => all.map((one) => one.getAttribute("href"))), ["bulletin.html?subnets=9", "rules.html?subnets=9", "newcomers.html?subnets=9"]);
  assert.equal(await text(".elsewhere"), "More about subnet 9: rewards held back, which rules were changed, what became of new miners.");
  assert.equal(await page.locator(".subnet").count(), 1);
  await page.click("text=Show all subnets");
  await page.waitForSelector("#subnet-1");
});

test("a subnet on which nobody scores", async () => {
  await page.goto(`${home}?subnets=6`);
  assert.match(await text("#subnet-6"), /No score counts yet\./);
  assert.equal(await page.locator("#subnet-6 table").count(), 0);
  assert.equal(await page.getByText("What somebody new would need").count(), 0);
});

test("what others wrote stays text", async () => {
  for (const address of [home, `${home}?subnets=9`]) {
    await page.goto(address);
    await page.waitForSelector("#subnet-9");
    assert.equal(await page.locator("#board img").count(), 0);
    assert.equal(await page.title(), "Who decides what a subnet's miners are paid");
  }
});

test("a long section shows its first ten, and the rest on demand", async () => {
  data = JSON.stringify({ ...PAGE, subnets: Array.from({ length: 15 }, (_, at) => subnet(at + 1, "owner", 0.99 - at / 100)) });
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.equal(await page.locator(".subnet:visible").count(), 10);
  await page.getByText("5 more subnets here").click();
  assert.equal(await page.locator(".subnet:visible").count(), 15);
  assert.equal(await page.locator("#subnet-15 .power").isVisible(), true);
});

test("the table of accounts has a head and whole names, on a phone too", async () => {
  data = JSON.stringify({ ...PAGE, subnets: [subnet(1, "owner", 0.6, { accounts: [account("Foundry", 0.6, { owner: true }), account("Kraken", 0.4)] })] });
  for (const width of [1280, 360]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${home}?subnets=1`);
    const table = page.locator("#subnet-1 table");
    assert.equal(await table.locator("thead th").nth(1).evaluate((cell) => getComputedStyle(cell).display + (cell.offsetHeight > 10)), "table-celltrue");
    const row = table.locator("tbody tr").nth(1);
    assert.ok((await row.boundingBox()).height < 40, `one line at ${width}`);
    assert.deepEqual(await row.locator("th, td").allInnerTexts(), ["Kraken", "40\u00a0%", "25\u00a0%", "0\u00a0%", "100\u00a0%"]);
  }
});

test("it fits a phone", async () => {
  await page.setViewportSize({ width: 360, height: 740 });
  for (const address of [home, `${home}?subnets=9,3`]) {
    await page.goto(address);
    await page.waitForSelector(".subnet");
    assert.ok((await page.evaluate(() => document.documentElement.scrollWidth)) <= 360, address);
  }
});

test("without its data the page says so", async () => {
  data = "";
  await page.goto(home);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("could not be loaded"));
  assert.match(await text("#summary"), /404/);
});

test("percentages stay on one line in the Chinese account table at 390px", async () => {
  data = JSON.stringify({ ...PAGE, subnets: [subnet(67, "owner", 0.6)] });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(home.replace("validators.html", "validators.zh.html") + "?subnets=67");
  const table = page.locator("#subnet-67 table");
  await table.waitFor();
  const numbers = await table.locator("tbody td").evaluateAll((cells) => cells.map((cell) => {
    const range = document.createRange();
    range.selectNodeContents(cell);
    return [cell.textContent, new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size];
  }));
  assert.ok(numbers.some(([label]) => /^100\s%$/.test(label)));
  assert.ok(await table.evaluate((el) => el.parentElement.scrollWidth <= el.parentElement.clientWidth));
  assert.deepEqual(numbers.filter(([, lines]) => lines !== 1), []);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
});
