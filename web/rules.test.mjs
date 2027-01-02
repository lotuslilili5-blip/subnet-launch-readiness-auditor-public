// The page about rules in a real browser: node --test web/rules.test.mjs
// It shows a small rules.json made up here, so nothing depends on the network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const BLOCK = 9_822_000, MOMENT = Date.UTC(2026, 11, 28, 12, 0) / 1000, DAY = 86_400;
const OWNER = "5DkBU7R4AHZPapnQgUZ5DTZk8KwsRTctF9eE6RKNgDa4XZXe", OTHER = "5ELAvsvXL9kU9CMzkFcRiqFjw3QGVgA7MrvEfcHsicv5WvWX";
const rule = (item, name, whom, values, more = {}) => ({ item, name, means: `About ${item}.`, for: whom, root: false, values, ...more });
const change = (netuid, index, ago, before, after) => ({ netuid, rule: index, block: BLOCK - ago * 7200, moment: MOMENT - ago * DAY, before, after });
const PAGE = {
  schema: "slra-rules-page/1", block: BLOCK, moment: MOMENT, first: BLOCK - 90 * 7200, left_out: 3,
  rules: [
    rule("MinBurn", "Lowest price of a place", "miners", [["0.0005 TAO", 3], ["1 TAO", 1]]),
    rule("Tempo", "Blocks between two payouts", "both", [["360 blocks (72 minutes)", 4]]),
    rule("Kappa", "Stake that must back a score", "validators", [["50 %", 4]], { root: true }),
    rule("SubtokenEnabled", "Started", "holders", [["yes", 3], ["not yet", 1]]),
    rule("SubnetOwner", "Owner", "holders", [[OWNER, 3], [OTHER, 1]]),
    rule("SubnetEmissionWeights", "Who gets the new alpha", "both", [["miners 100 %", 3], ["burned 40 %, miners 60 %", 1]]),
  ],
  subnets: [
    { netuid: 1, name: "One", began: 1, here: [0, 0, 0, 0, 0, 0] }, { netuid: 2, name: HOSTILE, began: 1, here: [1, 0, 0, 0, 1, 0] },
    { netuid: 3, name: "", began: 1, here: [0, 0, 0, 1, 0, 0] }, { netuid: 12, name: "Twelve", began: 1, here: [0, 0, 0, 0, 0, 1] },
  ],
  changes: [
    change(2, 0, 0.1, "0.0005 TAO", "1 TAO"), change(2, 4, 0.1, OWNER, OTHER), change(3, 3, 0.2, "yes", "not yet"),
    change(12, 1, 6, "99 blocks (20 minutes)", "360 blocks (72 minutes)"), { ...change(1, 2, 40, "40 %", "50 %"), note: "not an owner's setting" },
    { ...change(12, 5, 41, "miners 100 %", "burned 40 %, miners 60 %"), moved: [["burned", "0 %", "40 %"], ["miners", "100 %", "60 %"]] },
  ],
};
let browser, server, home, page, data;

before(async () => {
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const body = name === "rules.json" ? data : readFileSync(join(import.meta.dirname, name));
      if (!body) throw new Error("not there");
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/rules.html`;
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
const shown = () => page.locator(".entry:visible .number").allInnerTexts().then((all) => all.map(Number));

test("the log: each day, each subnet, the old value and the new one", async () => {
  await page.goto(home);
  await page.waitForSelector(".entry");
  assert.match(await text("#summary"), /In the last 7 days rules were changed 4 times, on 3 of 4 subnets\. .*block 9,822,000, 28 Dec, 12:00 UTC/);
  assert.deepEqual(await shown(), [2, 3, 12]);
  assert.match(await text(".day >> nth=0"), /Monday,? 28 December/);
  assert.match(await text(".entry >> nth=0"), /Lowest price of a place 0\.0005 TAO → 1 TAO Owner 5DkBU7…XZXe → 5ELAvs…WvWX/);
  assert.match(await text(".entry >> nth=1"), /Without a name/);
  assert.match(await text("#left-out"), /3 subnets connected with the contest/);
  assert.equal(await page.locator(".year a").count(), 4);
  await page.locator("details summary").click();
  assert.deepEqual(await shown(), [2, 3, 12, 1, 12]);
  assert.match(await text(".entry >> nth=3"), /Stake that must back a score 40 % → 50 % \(not an owner's setting\)$/);
  assert.doesNotMatch(await text(".entry >> nth=0"), /setting/); // that the owner changes is said as it is
  assert.match(await text(".entry >> nth=4"), /Who gets the new alpha burned 0 % → 40 %, miners 100 % → 60 %$/); // not the whole split twice
});

test("only what matters to miners, validators or holders", async () => {
  await page.goto(home);
  await page.waitForSelector(".entry");
  await page.getByText("Miners", { exact: true }).click();
  assert.deepEqual(await shown(), [2, 12]);
  assert.match(page.url(), /\?for=miners$/);
  await page.goto(`${home}?for=holders`);
  await page.waitForSelector(".entry");
  assert.deepEqual(await shown(), [2, 3]);
  assert.equal(await page.locator("input[value=holders]").isChecked(), true);
  await page.goto(`${home}?for=nobody`);
  await page.waitForSelector(".entry");
  assert.deepEqual(await shown(), [2, 3, 12]);
});

test("a click on a day leads to it, in the folded part too", async () => {
  await page.goto(home);
  await page.waitForSelector(".entry");
  await page.locator(".year a").nth(2).focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.locator("details").evaluate((one) => one.open), true);
  const day = Math.floor((MOMENT - 40 * DAY) / DAY);
  assert.match(page.url(), new RegExp(`#day-${day}$`));
  await page.goto("about:blank");
  await page.goto(`${home}#day-${day}`);
  await page.waitForSelector(".entry");
  assert.equal(await page.locator(`#day-${day}`).isVisible(), true);
});

test("one subnet: what it changed, every rule, and how the others have it", async () => {
  await page.goto(home);
  await page.waitForSelector(".entry");
  await page.fill("#numbers", "2, 99");
  await page.locator("#mine button").click();
  await page.waitForSelector(".rulebook");
  assert.match(await text("#summary"), /The rules of subnet 2\. .*Not on this page: 99\./);
  assert.match(await text(".rulebook .moves"), new RegExp(`28 Dec, 09:36, block 9,821,280 Lowest price of a place: 0\\.0005 TAO → 1 TAO .*Owner: ${OWNER} → ${OTHER}`));
  const rows = (await page.locator("tbody tr").allInnerTexts()).map((row) => row.replace(/\s+/g, " "));
  assert.equal(rows.length, 6);
  assert.match(rows[2], /Lowest price of a place About MinBurn\. MinBurn 1 TAO 0\.0005 TAO on 3, the same on 1/);
  assert.match(rows[3], /Kappa\. An owner cannot set it directly\. Kappa 50 % the same on 4 of 4/);
  assert.deepEqual(await page.locator("td.own").allInnerTexts(), ["1 TAO"]);
  assert.deepEqual(await page.locator(".elsewhere a").evaluateAll((all) => all.map((one) => one.getAttribute("href"))), ["bulletin.html?subnets=2", "validators.html?subnets=2", "newcomers.html?subnets=2"]);
  assert.equal(await page.locator("tbody svg").count(), 5);
  assert.equal(await page.title(), "Which rules did the subnets change?"); // the hostile name stayed text
  assert.equal(await page.locator("#board img").count(), 0);
});

test("one rule: every value, and which subnets have it", async () => {
  await page.goto(home);
  await page.waitForSelector(".entry");
  assert.equal(await page.locator("#rule option").count(), 5); // everybody has another owner
  await page.selectOption("#rule", "MinBurn");
  await page.locator("#one button").click();
  await page.waitForSelector(".rulebook");
  assert.equal(await page.locator("#rule").inputValue(), "MinBurn");
  assert.match(await text("#summary"), /^Lowest price of a place\. About MinBurn\. /);
  assert.match(await text(".rulebook"), /On the chain: MinBurn/);
  const rows = (await page.locator("tbody tr").allInnerTexts()).map((row) => row.replace(/\s+/g, " "));
  assert.deepEqual(rows, ["0.0005 TAO 3 subnets 1 3 12", "1 TAO 1 subnet 2"]);
  assert.match(await text(".moves"), /0\.0005 TAO → 1 TAO/);
  await page.goto(`${home}?rule=${encodeURIComponent(HOSTILE)}`);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("There is no rule"));
  assert.equal(await page.locator("img[src=x]").count(), 0);
});

test("nothing was changed", async () => {
  data = JSON.stringify({ ...PAGE, changes: [] });
  await page.goto(home);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("no rule was changed on 4 subnets"));
  assert.match(await text("#board"), /No such rule was changed/);
});

test("without the data it says so", async () => {
  data = "";
  await page.goto(home);
  await page.waitForFunction(() => document.querySelector("#summary").textContent.includes("could not be loaded (the server answered 404)"));
});

test("nothing is wider than a phone, and nothing breaks the page's own rules", async () => {
  const problems = [];
  page.on("console", (one) => ["error", "warning"].includes(one.type()) && !one.location().url.endsWith(".woff2") && problems.push(one.text())); // build.py brings the typeface
  page.on("pageerror", (error) => problems.push(error.message));
  for (const query of ["", "?subnets=2,12", "?rule=MinBurn"]) {
    for (const width of [360, 820, 1280]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(home + query);
      await page.waitForSelector(".entry, .rulebook");
      const [inner, whole] = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
      assert.ok(whole <= inner, `${query} at ${width}: ${whole}`);
    }
  }
  assert.deepEqual(problems, []);
});

test("a name that is also a label stays verbatim on every day", async () => {
  const example = structuredClone(PAGE);
  example.subnets.find((one) => one.netuid === 12).name = "Owner";
  data = JSON.stringify(example);
  for (const url of [home, home.replace(".html", ".zh.html")]) {
    await page.goto(url);
    await page.waitForSelector(".entry");
    assert.deepEqual(await page.locator('.entry a[href="?subnets=12"]').allTextContents(), ["Owner", "Owner"]);
  }
});
