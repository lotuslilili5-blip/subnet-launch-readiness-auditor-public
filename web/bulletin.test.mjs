// The bulletin in a real browser: node --test web/bulletin.test.mjs
// It shows a small bulletin.json made up here, so nothing depends on the network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const subnet = (netuid, now, old, change, code, name = `Subnet ${netuid}`, day = now) => ({
  netuid, name, repository: code && "https://github.com/a/b", now, day, low: old, high: old, change, code,
  recut: null, cut: "",
  turned: change ? { block: 9000 + netuid, moment: 1_790_000_000, before: old, after: day } : null,
  shares: [null, ...Array(100).fill(old), ...Array(11).fill(day), now],
  paid: { miners: 0.41 * (1 - now), validators: 0.41, owner: 0.18, burned: 0.41 * now, recycled: 0, others: 0 }, words: `miners ${Math.round(41 * (1 - now))} %, and so on`,
});
const changed = {
  commits: 2, files: 3, weighty: 1, compare: "https://github.com/a/b/compare/1...2", said: [`Faster ${HOSTILE}`],
  sections: [{ title: "Rewards", lines: [{ text: `\`SHARE\`: \`0.4\` -> \`0.2\` ${HOSTILE}`, told: false }], more: 3 }],
};
const BULLETIN = {
  schema: "slra-bulletin/1", block: 9_808_531, moment: 1_790_300_000, moments: Array.from({ length: 113 }, (_, at) => 1_790_300_000 - (112 - at) * 43200), days: 9, left_out: 3,
  subnets: [
    subnet(1, 0.0, 0.65, -1, null), subnet(2, 0.3, 0.0, 1, changed, HOSTILE), subnet(3, 1.0, 0.0, 1, { commits: 0 }),
    subnet(4, 0.5, 0.5, 0, changed), subnet(5, 1.0, 1.0, 0, { unread: true }), subnet(6, 0.0, 0.0, 0, null, ""),
  ],
};
const HOUR = 3600, FIRST = 1_782_524_000;
const moments = Array.from({ length: 180 }, (_, at) => FIRST + at * 12 * HOUR);
const commit = (moment, said, pay = []) => ({ id: "abcdef0123456789".repeat(2), moment, said, pay, speaks: pay.length > 0 });
const step = (at, before, after, more) => ({ block: 8_000_000 + at, moment: moments[at] - 5 * HOUR, earliest: moments[at] - 5 * HOUR, before, after, from: before, to: after, lasts: true, commits: 0, aside: 0, week: [], next: null, old: "1".repeat(40), new: "2".repeat(40), around: [], listed: "No commit on the main branch in the week before.", ...more });
const MONTHS = {
  schema: "slra-timeline/1", netuid: 2, name: HOSTILE, repository: "https://github.com/a/b", block: 9_808_531, moments, code: "read",
  now: "Now 10 % of the miners' rewards are held back (burned)", since: "So it is since 2026-09-24, step 4.", about: "The main branch had commits on 2 of the 90 days.",
  shares: moments.map((_, at) => (at < 20 ? null : at < 100 ? 0 : at < 178 ? 0.9 : 0.1)),
  steps: [
    step(100, 0, 0.9, { commits: 3, listed: "3 commits on the main branch in the week before; the newest 2:", week: [commit(moments[100] - 7 * HOUR, `Burn ${HOSTILE}`, ["sub/reward.py"]), commit(moments[100] - 60 * HOUR, "Tidy")], next: commit(moments[100] + 31 * HOUR, "Tell why") }),
    step(150, 0.9, 0.5, { aside: 1, listed: "No commit on the main branch in the week before. One commit came in with a merge later." }),
    step(160, 0.5, 0.9, { block: null, commits: null, earliest: moments[159], moment: moments[160] }),
    step(178, 0.9, 0.1, { lasts: false, commits: null, around: ["It is less than three days old: it may not last."], listed: "The public history begins 5 hours after it.", next: commit(moments[178], "Begin") }),
  ],
  commits: [[moments[99] + HOUR, 0, "Tidy"], [moments[100] - 7 * HOUR, 1, `Burn ${HOSTILE}`], [moments[102], 0, "Tell why"]],
  paid: { miners: 0.37 }, words: "miners 37 %, validators 41 %, owner 18 %, burned 4 %", split_since: moments[40],
  splits: [
    { earliest: moments[50], moment: moments[51], before: { miners: 0.41, validators: 0.41, owner: 0.18, burned: 0, recycled: 0, others: 0 }, after: { miners: 0, validators: 0.0554, owner: 0, burned: 0.9446, recycled: 0, others: 0 } },
    { earliest: moments[60], moment: moments[61], before: { miners: 0, validators: 0.0554, owner: 0, burned: 0.9446, recycled: 0, others: 0 }, after: { miners: 0.41, validators: 0.41, owner: 0.18, burned: 0, recycled: 0, others: 0 } },
  ],
};
let browser, server, home, page, data;

before(async () => {
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const months = { "timeline/2.json": MONTHS, "timeline/4.json": { ...MONTHS, netuid: 4, code: "unread", steps: [], splits: [], paid: null, commits: [], about: "Its repository could not be read." } }[name];
      const body = name === "bulletin.json" ? data : months ? JSON.stringify(months) : readFileSync(join(import.meta.dirname, name));
      if (!body) throw new Error("not there");
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/bulletin.html`;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});
beforeEach(async () => {
  await page?.close();
  data = JSON.stringify(BULLETIN);
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
});

const text = (place) => page.locator(place).innerText().then((found) => found.replace(/\s+/g, " "));

test("small and nearly complete shares stay distinct from zero and all", async () => {
  data = JSON.stringify({ ...BULLETIN, subnets: [subnet(28, 0.001, 0.6, -1, null), subnet(46, 0.9998, 0, 1, null)] });
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.match(await text("#subnet-28 .told"), /^0.1 % held back/);
  assert.match(await text("#subnet-46 .told"), /^99.98 % held back/);
  const shown = await page.evaluate(async () => {
    const { percent } = await import("./dom.js");
    return [null, 0, 0.0002, 0.005, 0.995, 1].map(value => percent(value).replace(/\s/g, " "));
  });
  assert.deepEqual(shown, ["unknown", "0 %", "0.02 %", "0.5 %", "99.5 %", "100 %"]);
});

test("the largest changes stand first, and each subnet stands once", async () => {
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.match(await text("#summary"), /^2 subnets hold back more than before, 1 less\. In the repository of 1 of the 2, nothing was committed in the last 9 days\. Read at block 9,808,531/);
  assert.deepEqual(await page.locator("#board h2").allInnerTexts(), ["More held back than before", "Less held back than before", "Code that may touch rewards or powers changed", "The others"]);
  assert.deepEqual(await page.locator(".subnet .number").allInnerTexts(), ["3", "2", "1", "4"]);
  assert.match(await text("#subnet-3 .told"), /^100 % held back since .* UTC, block 9,003\. Before: 0 %\. Of all its rewards now: miners 0 %, and so on\. No commit in its repository in 9 days\.$/);
  assert.match(await text("#subnet-1 .told"), /^0 % held back since .* The chain names no repository/);
  assert.match(await text(".rest"), /^5 Subnet 5 100 % 6 without a name 0 %$/);
  assert.match(await text("#left-out"), /3 subnets/);
});

test("now is the last block, and not most of a day", async () => {
  data = JSON.stringify({ ...BULLETIN, subnets: [subnet(1, 0.35, 0.55, -1, null, "Again", 0), subnet(2, 0.5, 0.2, 0, changed, "Up", 0.2)] });
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.match(await text("#subnet-1 .told"), /^35 % held back at the last block read\. 0 % held back for most of the last day, and mostly so since .* UTC, block 9,001\. Before: 55 %\. Of all its rewards now: miners 27 %, and so on\./);
  assert.match(await text("#subnet-2 .told"), /^50 % held back at the last block read\. 20 % held back for most of the last day\. So it was in the weeks before: 20 %\. Of all its rewards now: /);
});

test("a zero does not hide that the recorded miner share is 0 %", async () => {
  const nothing = { paid: { miners: 0, validators: 0.82, owner: 0.18, burned: 0, recycled: 0, others: 0 }, words: "miners 0 %, validators 82 %, owner 18 %" };
  data = JSON.stringify({ ...BULLETIN, subnets: [{ ...subnet(7, 0, 0, 0, null), ...nothing }, { ...subnet(8, 0, 0, 0, null), paid: null, words: "none are paid now" }] });
  await page.goto(home);
  await page.waitForSelector(".rest");
  assert.match(await text(".rest"), /^7 Subnet 7 0 %, and the recorded miner share is 0 % 8 Subnet 8 0 %, pays no rewards$/);
  await page.goto(`${home}?subnets=7,8`);
  await page.waitForSelector(".subnet");
  assert.match(await text("#subnet-7 .told"), /Of all its rewards now: miners 0 %, validators 82 %, owner 18 %\./);
  assert.deepEqual(await page.locator(".elsewhere a").evaluateAll((all) => all.map((one) => one.getAttribute("href"))), ["validators.html?subnets=7,8", "rules.html?subnets=7,8", "newcomers.html?subnets=7,8"]);
  assert.match(await text("#subnet-8 .told"), /It pays no rewards now\./);
});

test("an owner who takes from the miners and burns nothing is no small thing", async () => {
  const cut = "In the last week its owner changed the split of all rewards, last between A and B: miners from 41 % to 20 %, owner from 18 % to 39 %.";
  const recut = { earliest: 1_790_000_000, moment: 1_790_043_200, before: { miners: 0.41 }, after: { miners: 0.2 } };
  data = JSON.stringify({ ...BULLETIN, subnets: [{ ...subnet(31, 0, 0, 0, changed), cut, recut }, { ...subnet(9, 1, 0, 1, null), cut, recut }, subnet(4, 0.5, 0.5, 0, null)] });
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.deepEqual(await page.locator("#board h2").allInnerTexts(), ["More held back than before", "Another split of all rewards", "The others"]);
  assert.match(await text("#summary"), /^1 subnet holds back more than before, 0 less\. On 1 more, the owner changed the split of all rewards in the last week\./);
  assert.match(await text("#subnet-31 .told"), /^0 % held back\. .* Of all its rewards now: .*\. In the last week its owner changed .* miners from 41 % to 20 %/);
  assert.match(await text("#subnet-9 .told"), /In the last week its owner changed/);
  await page.goto(`${home}?subnets=31`);
  await page.waitForSelector(".subnet");
  assert.match(await text("#summary"), /^The owner of subnet 31 changed the split of all rewards in the last week\. Read at/);
  await page.goto(`${home}?subnets=31,4`);
  await page.waitForSelector(".subnet");
  assert.match(await text("#summary"), /^Of these 2 subnets, none changed how much is held back\. On 1, the owner changed the split of all rewards in the last week\. Read at/);
});

test("a week that went to and fro is not called the same as before", async () => {
  const wild = subnet(120, 0.7, 0, 0, null);
  wild.high = 1;
  wild.shares = [...Array(99).fill(0), 1, ...Array(6).fill(0), ...Array(6).fill(1), 0.7];
  const back = subnet(8, 0, 0, 0, changed);
  back.shares = [...Array(103).fill(0), 1, 1, ...Array(8).fill(0)];
  data = JSON.stringify({ ...BULLETIN, subnets: [wild, back] });
  await page.goto(home);
  await page.waitForSelector(".subnet");
  assert.match(await text("#board > section:first-child > p"), /^What is held back is within the range of the weeks before\.$/);
  assert.match(await text("#subnet-8 .told"), /^0 % held back\. So it was in the weeks before; in the last week it was between 0 % and 100 %\./);
});

test("what others wrote stays text", async () => {
  await page.goto(home);
  await page.locator("#subnet-2 summary").click();
  assert.equal(await text("#subnet-2 .title"), HOSTILE);
  assert.match(await text("#subnet-2 details"), /SHARE: 0\.4 -> 0\.2 <img .*> Not found in their messages, tests or changelog\. and 3 more/);
  assert.equal(await page.locator("#board img").count(), 0);
  assert.notEqual(await page.title(), "1");
});

test("the address keeps the subnets that were asked for", async () => {
  await page.goto(home);
  await page.fill("#numbers", "SN4, 3 77");
  await page.click("#mine button");
  await page.waitForURL(/subnets=/);
  await page.waitForSelector(".subnet");
  assert.deepEqual(await page.locator(".subnet .number").allInnerTexts(), ["3", "4"]);
  assert.match(await text("#summary"), /^Of these 2 subnets, 1 changed how much is held back\. Not in the bulletin: 77\./);
  assert.ok(await page.locator("#subnet-4 details").evaluate((one) => one.open));
  assert.equal(await page.inputValue("#numbers"), "4, 3, 77");
  for (const [number, words] of [[3, /^Subnet 3 changed how much it holds back\. Read at/], [4, /^What subnet 4 holds back is within the range of the weeks before\. Read at/]]) {
    await page.goto(`${home}?subnets=${number}`);
    await page.waitForSelector(".subnet");
    assert.match(await text("#summary"), words);
  }
});

test("one subnet over months: each step beside what the code did", async () => {
  await page.goto(`${home}?subnets=2`);
  await page.waitForSelector("#subnet-2 .steps li");
  const steps = page.locator("#subnet-2 .steps > li");
  const read = async () => (await steps.allInnerTexts()).map((one) => one.replace(/\s+/g, " ")).reverse(); // the newest stands first
  let told = await read();
  assert.equal(told.length, 4);
  assert.deepEqual(await steps.evaluateAll((all) => all.map((one) => one.value)), [4, 3, 2, 1]);
  const drawing = await page.locator("#subnet-2 .lanes svg path").evaluateAll((all) => all.map((one) => one.getAttribute("d")));
  assert.match(drawing[1], /M98\d\S* 0H1000\S*V10H98/); // what is held back now has its own place at the end
  assert.match(told[0], /^From 0 % to 90 % held back at block 8,000,100, .* UTC$/); // the older ones are one line
  assert.match(await text("#subnet-2 .told"), /^Now 10 % of the miners' rewards are held back \(burned\)\. So it is since 2026-09-24, step 4\. Of all its rewards now: miners 37 %, validators 41 %, owner 18 %, burned 4 %\./);
  await page.locator("#subnet-2 .flags a").first().click();
  assert.match(page.url(), /#subnet-2-step-1$/);
  told = await read();
  assert.match(told[0], /3 commits on the main branch in the week before; the newest 2: 2 hours before: Burn <img .*> \(sub\/reward\.py\) 2 days before: Tidy and 1 more, not listed/);
  assert.match(told[0], /The next one came 36 hours later: Tell why/);
  assert.match(told[1], /No commit on the main branch in the week before\. One commit came in with a merge later\. None came since\./);
  assert.match(told[2], /^From 50 % to 90 % held back between .* and .* UTC The block is not looked up yet, so that the commits/);
  assert.match(told[3], /It is less than three days old: it may not last\. The public history begins 5 hours after it\. Its first commit: Begin$/);
  assert.equal(await page.locator("#board img").count(), 0);
  assert.equal(await steps.nth(3).locator("a", { hasText: "All changes of that week" }).getAttribute("href"), `https://github.com/a/b/compare/${"1".repeat(40)}...${"2".repeat(40)}`);
  assert.match(await text("#subnet-2 .months + p"), /commits on 2 of the 90 days/);
  await page.locator("#subnet-2 .splits summary").click();
  assert.match(await text("#subnet-2 .splits"), /^The owner changed the split of all rewards 2 times Somewhere .* a call on the chain, .* only since \d+ \w+\. UTC Miners Validators Owner Burned .* 41 % to 0 % 41 % to 6 % 18 % to 0 % 0 % to 94 %$/);
  assert.equal(await page.locator("#subnet-2 .months svg").count(), 2);
  assert.equal(await page.locator("#subnet-2 figure:not(.months)").count(), 0);
});

test("the months tell what is under the pointer, and with the arrow keys", async () => {
  await page.goto(`${home}?subnets=2`);
  const lanes = page.locator("#subnet-2 .lanes");
  await lanes.waitFor();
  const box = await lanes.boundingBox();
  const at = (number) => page.mouse.move(box.x + (box.width * (number + 0.5)) / 179 / (1 + 1 / 80), box.y + 20);
  await at(99);
  assert.match(await text("#subnet-2 .now"), /: 0 % held back\. 2 commits in these 12 hours: Tidy; Burn <img/);
  await at(5);
  assert.match(await text("#subnet-2 .now"), /: the chain has no note of it\.$/);
  await lanes.focus();
  await page.keyboard.press("End");
  assert.match(await text("#subnet-2 .now"), /: 10 % held back\. No commit in these 12 hours\.$/);
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  assert.match(await text("#subnet-2 .now"), /: 90 % held back/);
});

test("without its months a subnet still shows its four weeks", async () => {
  await page.goto(`${home}?subnets=3,4`);
  await page.waitForSelector("#subnet-4 .months");
  assert.equal(await page.locator("#subnet-3 figure:not(.months) svg").count(), 1);
  assert.match(await text("#subnet-4 .months + p"), /^Its repository could not be read\./);
  assert.match(await text("#subnet-4"), /No step of a fifth of the rewards or more that lasted\./);
});

test("the strip tells its numbers", async () => {
  await page.goto(home);
  const strip = page.locator("#subnet-3 svg");
  assert.equal(await strip.getAttribute("aria-label"), "Held back over four weeks. Before: 0\u00a0%. Now: 100\u00a0%.");
  const box = await strip.boundingBox();
  await page.mouse.move(box.x + box.width - 3, box.y + 9);
  assert.match(await text("#subnet-3 figcaption"), /: 100 % now$/);
  await page.mouse.move(box.x + 1, box.y + 9);
  assert.match(await text("#subnet-3 figcaption"), /: not known now$/);
});

test("it fits a phone", async () => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(`${home}?subnets=2,3`);
  await page.waitForSelector("#subnet-2 .months");
  await page.locator("#subnet-2 .splits summary").click();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 360);
  const boxes = await page.locator("#subnet-2 .flags a").evaluateAll((all) => all.map((one) => one.getBoundingClientRect().toJSON()));
  assert.equal(boxes.length, 4);
  for (const [at, one] of boxes.entries())
    for (const other of boxes.slice(at + 1))
      assert.ok(one.right <= other.left || other.right <= one.left || one.bottom <= other.top || other.bottom <= one.top, "two numbers cover each other");
});

test("without its data the page says so", async () => {
  data = "";
  await page.goto(home);
  await page.waitForFunction(() => /could not be loaded/.test(document.querySelector("#summary").textContent));
});

test("the Chinese report translates the whole description around verbatim code", async () => {
  const example = structuredClone(BULLETIN);
  example.subnets[1].code.sections[0].lines = [{ text: "the code of `Owner` changed (`src/v2.py`)" }];
  data = JSON.stringify(example);
  await page.goto(home.replace(".html", ".zh.html") + "?subnets=2");
  await page.waitForSelector("#subnet-2 h4");
  const line = page.locator("#subnet-2 li").filter({ hasText: "src/v2.py" });
  assert.deepEqual(await line.locator("code").allTextContents(), ["Owner", "src/v2.py"]);
  assert.match(await line.innerText(), /代码有变动/);
  assert.equal(await page.locator("#subnet-2 img").count(), 0);
  await page.locator(".lanes").press("Home");
  await page.locator(".lanes").press("ArrowRight");
  assert.match(await text(".months .now"), /没有发给矿工|链上没有记录/);
});
