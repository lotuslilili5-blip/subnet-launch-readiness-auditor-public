// The page for whoever thinks of a place on a subnet, in a real browser: node --test web/join.test.mjs
// It shows small files made up here, so nothing depends on the network.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join } from "node:path";
import { after, before, beforeEach, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const BLOCK = 9_820_900, MOMENT = Date.UTC(2026, 11, 28, 12, 0) / 1000, DAY = 86_400;
const one = (netuid, name, groups, more = {}) => {
  const [back, less, none, unknown] = groups;
  const had = back + less + none + unknown;
  return { netuid, name, started: true, open: true, miners: 0.41, code: "", price: 0.5, pledge: 0, came: had + 2, had, back, less, none, unknown, whose: 1, lost: back, back_lost: back, lasted: 7200, stay: 0, today: back, within: back ? 14_400 : null, cost: 0.4,
    rates: Array.from({ length: back }, (_, index) => back - index), pays: [5, 2, 1], taken: 256, accounts: 2, top: 0.7, held: 0, short: false,
    said: { first: "", price: `A place costs so much on ${netuid}.`, came: `**Of these ${had} so many** earned it back.`, kept: "So many lost it.", left: "So much was left.", now: "So many are paid." }, ...more };
};
const FILES = {
  "join.json": { schema: "slra-join-page/1", block: BLOCK, moment: MOMENT, last: BLOCK - 100, days: 30, left_out: 3,
    subnets: [
      one(1, "One", [6, 2, 2, 0]), one(2, HOSTILE, [0, 0, 1000, 0], { pays: [], accounts: 0, top: 0, price: 1.5 }),
      one(3, "", [1, 0, 0, 1], { open: false, pays: [3], accounts: 1, top: 1, said: { first: "**Closed.**", price: "No.", came: "Two came.", kept: "", left: "", now: "One." } }),
      one(12, "Twelve", [0, 0, 0, 0], { came: 0, cost: null }),
    ] },
  "validators.json": { subnets: [{ netuid: 1, told: { decides: "The owner decides alone.", earners: "All of the pay goes to one." } }] },
  "rules.json": { moment: MOMENT, rules: [{ name: "Lowest price" }, { name: "Protection" }], subnets: [{ netuid: 1 }, { netuid: 2 }],
    changes: [
      { netuid: 1, rule: 1, block: 9_800_000, moment: MOMENT - 3 * DAY, before: "5,000", after: "7,200" }, { netuid: 2, rule: 0, block: 9_790_000, moment: MOMENT - 4 * DAY, before: "1", after: "2" },
      { netuid: 1, rule: 0, block: 9_500_000, moment: MOMENT - 45 * DAY, before: "1", after: "2" },
    ] },
};
let browser, server, home, page, files;

before(async () => {
  server = createServer((request, response) => {
    const name = new URL(request.url, "http://localhost").pathname.slice(1);
    try {
      const body = name in FILES ? files[name] && JSON.stringify(files[name]) : readFileSync(join(import.meta.dirname, name));
      if (!body) throw new Error("not there");
      response.writeHead(200, { "content-type": TYPES[extname(name)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/join.html`;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});
beforeEach(async () => {
  await page?.context().close();
  files = { ...FILES };
  page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.clock.setFixedTime((MOMENT + 3_600) * 1000);
});

const text = (place) => page.locator(place).innerText().then((found) => found.replace(/\s+/g, " ").trim());
const order = () => page.locator("tbody .number").allInnerTexts().then((all) => all.map(Number));
const rows = () => page.locator("tbody tr").allInnerTexts().then((all) => all.map((row) => row.replace(/\s+/g, " ").trim()));

test("all subnets side by side", async () => {
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.match(await text("#summary"), /^Of 1,012 places that miners took 10 to 30 days ago, 7 \(1 %\) have earned back what they had cost\. All of these 7 have lost the place since\. Read at block 9,820,900, 28 Dec, 12:00 UTC\. Those who came are followed up to block 9,820,800\.$/);
  assert.deepEqual(await order(), [1, 2, 3, 12]); // by number: the page makes no ranking unless asked
  const found = await rows();
  assert.equal(found[0], "1One 6 of 10 (60 %) earned the place back 2 days 60 % 0.5 TAO 3 of 256 2 TAO a day");
  assert.equal(found[1], `2${HOSTILE} none of 1,000 earned the place back – 0 % 1.5 TAO none –`);
  assert.equal(found[2], "3Without a name 1 of 2 (50 %) earned the place back 2 days 50 % closed 1 of 256 3 TAO a day");
  assert.equal(found[3], "12Twelve nobody has had 10 days – – 0.5 TAO 3 of 256 2 TAO a day");
  assert.equal(await page.locator("tbody tr >> nth=0 >> svg").getAttribute("aria-label"), "6 earned back what the place had cost, 2 paid, but less than that, 2 with no pay observed");
  assert.match(await text("#left-out"), /3 subnets connected with the contest/);
  assert.equal(await page.title(), "Before you join a subnet"); // the hostile name stayed text
  assert.equal(await page.locator("#board img").count(), 0);
});

test("what pays nobody is said next to the name", async () => {
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [0, 0, 3, 0], { started: false }), one(2, "Two", [0, 0, 3, 0], { miners: 0 }), one(3, "Three", [2, 0, 1, 0])] };
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await page.locator("tbody th").allInnerTexts().then((all) => all.map((words) => words.replace(/\s+/g, " ").trim())), ["1One not started yet", "2Two miners get 0 % of the new alpha", "3Three"]);
  assert.match(await text("#summary"), /2 \(22 %\) have earned back what they had cost\. Both of these have lost the place since\./);
});

test("parts and times are written as the command writes them, to the last digit", async () => {
  const pairs = [[0, 5], [5, 5], [1, 8], [1, 40], [3, 40], [1, 893], [892, 893], [1, 200], [1, 201], [199, 200], [5, 8], [133, 200], [7, 9]];
  for (let whole = 1; whole < 130; whole += 3) for (let some = 0; some <= whole; some += 1) pairs.push([some, whole]);
  const blocks = [1, 5, 6, 100, 449, 450, 599, 600, 601, 1_050, 10_500, 14_399, 14_400, 16_200, 18_000, 19_800, 17_640, 15_480.5, 105_840];
  for (let some = 300; some < 220_000; some += 137) blocks.push(some, some + 0.5);
  const asked = "import json, sys\nfrom auditor.newcomers import share\nfrom auditor.rulebook import _length\npairs, blocks = json.load(sys.stdin)\nprint(json.dumps([[share(*one) for one in pairs], [_length(one) for one in blocks]]))";
  const told = JSON.parse(execFileSync(process.platform === "win32" ? "python" : "python3", ["-c", asked], { cwd: join(import.meta.dirname, ".."), input: JSON.stringify([pairs, blocks]) }));
  await page.goto(home);
  const shown = await page.evaluate(async ([pairs, blocks]) => {
    const { share, length } = await import("./dom.js");
    return [pairs.map((one) => share(...one).replace("\u00a0", " ")), blocks.map(length)];
  }, [pairs, blocks]);
  assert.deepEqual(shown, told);
});

test("a price that is not known says nothing against the place", async () => {
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [0, 0, 0, 2]), one(2, "Two", [0, 1, 1, 3]), one(3, "Three", [1, 0, 2, 3], { rates: [0.5] })] };
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  const did = async () => (await page.locator("tbody td.bar p").allInnerTexts()).map((some) => some.replace(/\s+/g, " "));
  assert.deepEqual(await did(), ["what the 2 places had cost is not known", "none of the 2 that can be judged earned the place back", "1 of 6 (17 %) earned the place back"]);
  await page.fill("#machine", "1");
  await page.fill("#tao", "10");
  assert.deepEqual(await did(), ["what the 2 places had cost is not known", "none of the 2 that can be judged earned more than place and machine cost", "1 of the 3 that can be judged (33 %) earned more than place and machine cost"]);
  await page.goto(`${home}?subnets=1,2,3`);
  await page.waitForSelector("#subnet-3");
  assert.equal(await text("#subnet-1 .machine"), "Of the 3 places that are paid now, 3 get more than the machine costs, 0.1 TAO a day.");
  assert.match(await text("#subnet-2 .machine"), /^With a machine that costs 0\.1 TAO a day, none of the 2 that can be judged would have earned/);
  assert.match(await text("#subnet-3 .machine"), /^With a machine that costs 0\.1 TAO a day, 1 of the 3 that can be judged \(33 %\) would have earned/);
});

test("one newcomer alone, and a subnet that is not started", async () => {
  const not = "The subnet is not started yet: until its owner does that, nobody is paid.";
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [1, 0, 0, 0], { started: false, pays: [], said: { ...FILES["join.json"].subnets[0].said, first: `**${not}**` } }), one(2, "Two", [0, 0, 1, 0], { pays: [] })] };
  files["validators.json"] = { subnets: [1, 2].map((netuid) => ({ netuid, told: { decides: `${not} The owner decides alone.` } })) };
  await page.goto(`${home}?subnets=1,2`);
  await page.waitForSelector("#subnet-2");
  await page.fill("#machine", "1");
  await page.fill("#tao", "10");
  const end = "would have earned more than place and machine cost, for the days that it had the place. No place is paid now.";
  assert.equal(await text("#subnet-1 .machine"), `With a machine that costs 0.1 TAO a day, this one ${end}`);
  assert.equal(await text("#subnet-2 .machine"), `With a machine that costs 0.1 TAO a day, not even this one ${end}`);
  assert.equal((await text("#subnet-1")).split(not).length, 2, "said once");
  assert.ok((await text("#subnet-2")).includes(`${not} The owner decides alone.`), "where nothing else says it, it stays");
});

test("where pay is often short, the table says so", async () => {
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [2, 0, 3, 0], { short: true }), one(2, "Two", [2, 0, 3, 0]), one(3, "Three", [3, 0, 0, 0])] };
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await page.locator("td.bar").allInnerTexts().then((all) => all.map((words) => words.replace(/\s+/g, " ").trim())),
    ["2 of 5 (40 %) earned the place back pay is often short here, so more may have earned it back than is seen", "2 of 5 (40 %) earned the place back", "3 of 3 (100 %) earned the place back"]);
});

test("few cases do not lead a list", async () => {
  const many = (more) => one(...more);
  files["join.json"] = { ...FILES["join.json"], subnets: [many([1, "One", [9, 0, 0, 0], { pays: [90, 80] }]), many([2, "Two", [5, 5, 0, 0], { pays: [5, 4, 3, 2, 1] }]), many([3, "Three", [0, 0, 0, 0], { pays: [] }]), many([4, "Four", [8, 2, 0, 0], { pays: [9, 9, 2, 2, 2] }])] };
  await page.goto(`${home}?by=back`);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await order(), [4, 2, 1, 3]);
  assert.match(await page.locator("#by option:checked").innerText(), /ten or more/);
  await page.goto(`${home}?by=pay`);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await order(), [2, 4, 1, 3]);
  assert.match(await page.locator("#by option:checked").innerText(), /five or more/);
});

test("old data is called old, with its year", async () => {
  await page.clock.setFixedTime((MOMENT + 9 * DAY) * 1000);
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.match(await text("#summary"), /These numbers are 9 days old, of 28 Dec 2026: what a place costs and gets may have changed\.$/);
});

test("in another order, which stays in the address", async () => {
  await page.goto(home);
  await page.selectOption("#by", "back");
  await page.click("#order button");
  await page.waitForURL(/by=back/);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await order(), [1, 2, 3, 12]); // three came for so few that nothing can be compared
  await page.goto(`${home}?by=price`);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await order(), [1, 12, 2, 3]); // the closed one last
  await page.goto(`${home}?by=nonsense`);
  await page.waitForSelector("tbody tr");
  assert.deepEqual(await order(), [1, 2, 3, 12]);
});

test("one subnet: what it costs, what it brought, who decides, and what was changed", async () => {
  await page.goto(home);
  await page.fill("#numbers", "1");
  await page.click("#mine button");
  await page.waitForSelector("#subnet-1");
  const said = await text("#subnet-1");
  for (const part of ["Subnet 1, One", "Of these 10 so many earned it back. So many lost it. So much was left.", "The owner names no repository on GitHub on the chain.", "A place costs so much on 1.", "So many are paid.",
    "The owner decides alone. All of the pay goes to one.", "In the last 30 days a rule was changed once.", "25 Dec, 12:00, block 9,800,000", "Protection: 5,000 → 7,200"]) assert.ok(said.includes(part), `${part} is not in: ${said}`);
  assert.ok(!said.includes("Lowest price"), "a change of 45 days ago is not of the last 30 days");
  assert.equal(await page.locator("#subnet-1 strong").first().innerText(), "Of these 10 so many");
  assert.deepEqual(await page.locator("#subnet-1 .key li").allInnerTexts(), ["6 earned back what the place had cost", "2 paid, but less than that", "2 with no pay observed"]);
  assert.match(await text(".elsewhere"), /More about subnet 1/);
  assert.equal(await page.locator(".pays").count(), 0, "three places need no drawing");
});

test("where the code is, if the owner names it", async () => {
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [6, 2, 2, 0], { code: "https://github.com/a-team/its-subnet" }), one(2, "Two", [6, 2, 2, 0], { code: "javascript:alert(1)" })] };
  await page.goto(`${home}?subnets=1,2`);
  await page.waitForSelector("#subnet-1");
  assert.equal(await page.locator("#subnet-1 a").getAttribute("href"), "https://github.com/a-team/its-subnet");
  assert.match(await text("#subnet-1"), /The owner names this code on the chain: github\.com\/a-team\/its-subnet/);
  assert.equal(await page.locator("#subnet-2 a").count(), 0);
  assert.match(await text("#subnet-2"), /The owner names no repository on GitHub on the chain\./);
});

test("many places are drawn, each step down a tenth, with the reader's machine across them", async () => {
  const pays = [3, 0.5, 0.4, 0.05, 0.04, 0.004];
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [6, 2, 2, 0], { pays })] };
  await page.goto(`${home}?subnets=1`);
  await page.waitForSelector(".pays");
  assert.deepEqual(await page.locator(".pays .level").allInnerTexts(), ["10", "1", "0.1", "0.01", "0.001"]);
  assert.equal(await page.locator(".pays .place").count(), 6);
  const at = (place) => page.locator(place).first().evaluate((line) => Number(line.getAttribute("y1")));
  assert.ok(Math.abs((await at(".pays .place")) - 25 * (1 - Math.log10(3))) < 0.01);
  assert.equal(await page.locator(".pays .mine").count(), 0);
  await page.fill("#machine", "1");
  await page.fill("#tao", "10");
  assert.ok(Math.abs((await at(".pays .mine")) - 50) < 0.01);
  assert.match(await text(".pays figcaption"), /The blue line is your machine\.$/);
  await page.fill("#machine", "100000");
  assert.equal(await page.locator(".pays .mine").count(), 0, "a line far outside is not drawn");
});

test("no number beside the drawing is broken into two lines, in English and in Chinese", async () => {
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "One", [6, 2, 2, 0], { pays: [12, 0.5, 0.4, 0.05, 0.04, 0.002] })] };
  for (const name of ["join.html", "join.zh.html"]) for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(home.replace("join.html", name) + "?subnets=1");
    await page.waitForSelector("figure");
    const lines = await page.locator("figure").evaluate((figure) => [...figure.querySelectorAll("*")].filter((one) => /^[\d.,]+$/.test(one.textContent) && !one.children.length)
      .map((one) => { const all = document.createRange(); all.selectNodeContents(one); return [one.textContent, new Set([...all.getClientRects()].map((part) => Math.round(part.top))).size]; }));
    assert.ok(lines.length >= 5, name);
    assert.deepEqual(lines.filter(([, count]) => count > 1), [], `${name}, ${width}`);
  }
});

test("the reader's own machine moves the line, and stays in this tab", async () => {
  await page.goto(`${home}?subnets=1`);
  await page.waitForSelector("#subnet-1");
  assert.equal(await page.locator("#subnet-1 .machine").innerText(), "");
  await page.fill("#machine", "10");
  await page.fill("#tao", "4");
  await page.waitForFunction(() => document.querySelector("#subnet-1 .machine").textContent);
  assert.match(await text("#subnet-1 .machine"), /^With a machine that costs 2\.5 TAO a day, 4 of these 10 \(40 %\) would have earned more than place and machine cost, for the days that they had the place\. Of the 3 places that are paid now, 1 gets more than the machine costs\.$/);
  assert.deepEqual(await page.locator("#subnet-1 .key li").allInnerTexts(), ["4 earned more than place and machine cost", "2 earned back the place, but not the machine", "2 paid, but less than the place had cost", "2 with no pay observed"]);
  assert.equal(new URL(page.url()).search, "?subnets=1", "what the machine costs is nobody's business");
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  assert.equal(await page.inputValue("#machine"), "10");
  assert.match((await rows())[0], /^1One 4 of 10 \(40 %\) earned more than place and machine/);
  for (const nonsense of ["", "-1", "abc"]) {
    await page.fill("#machine", nonsense);
    assert.match((await rows())[0], /^1One 6 of 10 \(60 %\) earned the place back/);
  }
  await page.fill("#machine", "1,5");
  await page.fill("#tao", "1");
  assert.match((await rows())[0], /^1One 5 of 10/);
});

test("how the numbers were read is said, and what is wrong with them", async () => {
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  const told = async (machine, tao) => {
    await page.fill("#machine", machine);
    await page.fill("#tao", tao);
    return text("#told");
  };
  assert.equal(await told("", ""), "");
  for (const [machine, tao, said] of [
    ["10", "4", "10 dollars a day, with a TAO at 4 dollars: your machine costs 2.5 TAO a day."],
    ["1,200", "300", "1,200 dollars a day, with a TAO at 300 dollars: your machine costs 4 TAO a day."],
    ["$1 200.50", "300", "1,200.5 dollars a day, with a TAO at 300 dollars: your machine costs 4 TAO a day."],
    ["0,125", "1", "0.125 dollars a day, with a TAO at 1 dollar: your machine costs 0.13 TAO a day."],
    ["1", "1,234,567.5", "1 dollar a day, with a TAO at 1,234,567.5 dollars: your machine costs almost 0 TAO a day."],
    ["0", "300", "0 dollars a day, with a TAO at 300 dollars: your machine costs 0 TAO a day."],
    ["10", "", "What is a TAO worth, in dollars? Then your machine can be compared."],
    ["", "300", "What does your machine cost, in dollars a day? Then it can be compared."],
    ["10", "0", "A TAO must be worth more than 0 dollars."],
    ["1e3", "300", "“1e3” cannot be read as a number. Type it like 1200 or 12.50."],
    ["10", "1,20,0", "“1,20,0” cannot be read as a number. Type it like 1200 or 12.50."],
    ["-1", "", "“-1” cannot be read as a number. Type it like 1200 or 12.50."],
  ]) assert.equal(await told(machine, tao), said);
  assert.equal(await page.locator("#told").getAttribute("role"), "status");
  assert.equal(await page.getByLabel("What your machine costs, in dollars a day").getAttribute("id"), "machine");
  assert.equal(await page.getByLabel("What a TAO is worth, in dollars").getAttribute("id"), "tao");
});

test("what is not there is said", async () => {
  files["validators.json"] = files["rules.json"] = null;
  await page.goto(`${home}?subnets=1,99`);
  await page.waitForSelector("#subnet-1");
  assert.match(await text("#summary"), /Not on this page: 99\./);
  const said = await text("#subnet-1");
  assert.match(said, /Who decides what you get Not known: this part of the page's data could not be loaded\./);
  assert.match(said, /Do the rules stay as they are\? Not known: this part of the page's data could not be loaded\./);
  files = { ...FILES };
  await page.goto(`${home}?subnets=3,2`);
  await page.waitForSelector("#subnet-3");
  assert.match(await text("#subnet-3"), /Closed\./);
  assert.match(await text("#subnet-3"), /Who decides what you get Not known: this subnet is not in that part of the page's data\./);
  assert.match(await text("#subnet-2"), /a rule was changed once/);
  files["join.json"] = null;
  await page.goto(home);
  await page.waitForFunction(() => /could not be loaded/.test(document.querySelector("#summary").textContent));
});

test("another language gets whole sentences, and never a name", async () => {
  await page.route("**/join.html*", (route) => route.fulfill({ contentType: "text/html", body: readFileSync(join(import.meta.dirname, "join.html"), "utf8").replace('<script type="module" src="join.js">', '<script type="module" src="other.js"></script>$&') }));
  await page.route("**/other.js", (route) => route.fulfill({ contentType: "text/javascript", body: 'import { language } from "./dom.js"; window.asked = []; language.say = (words) => { window.asked.push(words); return words.trim() && `<${words}>`; };' }));
  const asked = () => page.evaluate(() => window.asked);
  files["join.json"] = { ...FILES["join.json"], subnets: [one(1, "closed", [6, 2, 2, 0], { code: "https://github.com/someone/closed" }), one(12, "none", [0, 0, 0, 0], { came: 0, cost: null })] };
  await page.goto(`${home}?subnets=1`);
  await page.waitForSelector("article");
  let all = await asked();
  for (const words of ["**Of these 10 so many** earned it back.", "So many lost it.", "So much was left.", "So many are paid.", "The owner decides alone. All of the pay goes to one.", "3 subnets connected with the contest that this tool takes part in are left out."]) assert.ok(all.includes(words), words);
  assert.equal(await text("article h2"), "<Subnet 1, >closed");
  assert.equal(await text("article strong >> nth=0"), "Of these 10 so many");
  assert.ok((await text("article")).includes("github.com/someone/closed"));
  assert.deepEqual(all.filter((words) => words === "closed" || words.includes("github.com/someone")), []);
  await page.fill("#machine", "10");
  await page.fill("#tao", "300");
  assert.ok((await text("#told")).startsWith("<10 dollars a day"));
  await page.goto(home);
  await page.waitForSelector("tbody tr");
  all = await asked();
  assert.ok(all.some((words) => words.startsWith("Of 10 places that miners took 10 to 30 days ago,")));
  assert.deepEqual(await page.locator("tbody th a").allInnerTexts(), ["closed", "none"]);
  delete files["join.json"];
  await page.reload();
  assert.match(await text("#summary"), /^<The page's data could not be loaded \(the server answered 404\)\./);
});

test("it fits a phone, and nothing goes to another server", async () => {
  await page.setViewportSize({ width: 390, height: 800 });
  const asked = [];
  page.on("request", (request) => asked.push(new URL(request.url()).host));
  for (const address of [home, `${home}?subnets=1,2,3,12`]) {
    await page.goto(address);
    await page.waitForSelector("#board svg");
    await page.fill("#machine", "10");
    await page.fill("#tao", "4");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${address} is wider than a phone`);
  }
  assert.deepEqual([...new Set(asked)], [new URL(home).host]);
});
