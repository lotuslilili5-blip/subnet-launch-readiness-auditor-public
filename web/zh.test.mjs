// Run against local snapshots by setting ZH_DATA to a directory with the five JSON files.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { basename, extname, join } from "node:path";
import { before, after, test } from "node:test";
const { chromium } = createRequire(import.meta.url)("playwright");
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".json": "application/json" };
const { ZH_DATA, ZH_SHOTS } = process.env;
let home, browser, server;
before(async () => {
  server = createServer((request, response) => {
    const path = new URL(request.url, "http://localhost").pathname;
    const root = path.endsWith(".json") ? ZH_DATA : (process.env.SITE || import.meta.dirname);
    try {
      const body = readFileSync(join(root, path));
      response.writeHead(200, { "content-type": types[extname(path)] }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = "http://127.0.0.1:" + server.address().port;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});

test("new names stay text, unknown sentences stay English, known sentences keep emphasis", async () => {
  const page = await browser.newPage();
  const name = '<img src=x onerror="document.title=1">';
  const news = "An entirely new finding.";
  const body = { block: 90, first: 10, moment: 7000, subnets: [{ netuid: 7, name, came: 0, said: ["**No pay was observed for these newcomers.**", "**" + news + "**"] }] };
  await page.route("**/newcomers.json", (r) => r.fulfill({ json: body }));
  await page.goto(home + "/newcomers.zh.html?subnets=7#subnet-7");
  assert.equal(await page.locator("article img").count(), 0);
  assert.ok((await page.locator("article h2").innerText()).includes(name));
  assert.match(await page.locator("article strong").first().innerText(), /没有观察到收入/);
  assert.equal(await page.locator("article [lang=en]").innerText(), news);
  assert.equal(await page.locator("[hreflang=en]").getAttribute("href"), "newcomers.html?subnets=7#subnet-7");
  assert.equal(await page.locator(".elsewhere a").first().getAttribute("href"), "bulletin.zh.html?subnets=7");
  await page.close();
});

for (const name of ["newcomers", "validators", "rules", "bulletin", "join"]) {
  test(name + " keeps every subnet's numbers and translates every sentence", { skip: !ZH_DATA }, async (t) => {
    const ids = JSON.parse(readFileSync(join(ZH_DATA, name + ".json"))).subnets.map((one) => one.netuid);
    // Separate tabs keep requests made by English font preloads out of the Chinese log.
    const page = await browser.newPage();
    const english = await browser.newPage();
    const fonts = [];
    page.on("request", (r) => { if (r.resourceType() === "font") fonts.push(basename(r.url())); });
    const render = async (zh, group) => {
      const tab = zh ? page : english;
      const query = group.length ? "?subnets=" + group.join(",") : "";
      await tab.goto(home + "/" + name + (zh ? ".zh" : "") + ".html" + query);
      await tab.waitForSelector("#board > section");
      if (zh) {
        assert.deepEqual(await page.locator("main [lang=en]").allTextContents(), []);
        assert.deepEqual(fonts, []);
      }
      const figures = () => tab.evaluate(({ ids, zh }) => {
        // Independently derive the English month spellings from the browser.
        const months = new Map();
        for (const month of ["short", "long"]) {
          const format = new Intl.DateTimeFormat("en-GB", { month, timeZone: "UTC" });
          for (let i = 0; i < 12; i++) months.set(format.format(Date.UTC(2026, i, 1)), i + 1);
        }
        function numbers(node) {
          const parts = [], quotes = [];
          const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
          while (walker.nextNode()) {
            const { data, parentElement } = walker.currentNode;
            // Commit titles are quoted in both languages. Compare their digits verbatim.
            const quoted = parentElement.closest("details > h4:first-of-type + ul, a[href*='/commit/'], code");
            (quoted ? quotes : parts).push(data);
          }
          for (const el of node.querySelectorAll("[aria-label],[title]")) parts.push(el.getAttribute("aria-label"), el.title);
          const text = parts.join(" ");
          const normalized = zh ? text : text.replace(/\b(\d{1,2}) ([A-Z][a-z]+)\b/g,
            (full, day, month) => months.has(month) ? `${months.get(month)} 月 ${day} 日` : full);
          return ([normalized, ...quotes].join(" ").match(/\d+(?:[.,]\d+)*/g) || []).sort();
        }
        return [numbers(document.querySelector("#summary")), numbers(document.querySelector("#board")), ...ids.map((id) => numbers(document.getElementById("subnet-" + id)))];
      }, { ids: group, zh });
      const initial = await figures();
      if (name !== "join") return initial;
      await tab.fill("#machine", "10");
      await tab.fill("#tao", "300");
      if (zh) assert.deepEqual(await page.locator("main [lang=en]").allTextContents(), []);
      await tab.evaluate(() => sessionStorage.clear());
      const changed = await figures();
      return initial.map((values, i) => [values, changed[i]]);
    };
    const size = name === "rules" ? 12 : 36;
    const groups = [[], [ids[0]]];
    for (let i = 0; i < ids.length; i += size) groups.push(ids.slice(i, i + size));
    for (const group of groups) {
      const en = await render(false, group);
      const zh = await render(true, group);
      zh.forEach((numbers, index) => assert.deepEqual(numbers, en[index], name + " " + (group[index - 2] ?? ["summary", "board"][index])));
    }
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await render(true, []);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      await page.fill("#numbers", String(ids[0]));
      await Promise.all([page.waitForURL("**/*?subnets=" + ids[0]), page.keyboard.press("Enter")]);
      await page.waitForSelector("#subnet-" + ids[0]);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      if (ZH_SHOTS) await page.screenshot({ path: join(ZH_SHOTS, name + "-" + width + ".png") });
    }
    assert.deepEqual(fonts, []);
    await english.close();
    t.diagnostic(ids.length + " subnets compared");
    await page.close();
  });
}

test("when the long timeline is unavailable, the four-week strip keeps the latest range", async () => {
  const page = await browser.newPage();
  const subnet = {
    netuid: 7, name: "Seven", low: 0.54, high: 0.59, now: 0.58, day: 0.58,
    shares: [0.52, 0.63, 0.58], code: null, paid: null,
  };
  await page.route("**/bulletin.json", (r) => r.fulfill({ json: {
    subnets: [subnet], block: 7, moment: 90000, moments: [1, 43201, 90000], days: 9,
  } }));
  await page.route("**/timeline/7.json", (r) => r.fulfill({ status: 404 }));
  await page.goto(home + "/bulletin.zh.html?subnets=7");
  await page.waitForSelector("#subnet-7");
  assert.deepEqual(await page.locator("main [lang=en]").allTextContents(), []);
  assert.match(await page.locator(".told").innerText(), /上周.*52\s%.*63\s%/);
  await page.close();
});

async function translated(sentences) {
  const page = await browser.newPage();
  try {
    await page.goto(home + "/why.zh.html");
    return await page.evaluate(async (items) => {
      const { language } = await import("./dom.js");
      return items.map((item) => language.say(item, () => { throw new Error("Not translated: " + item); }));
    }, sentences);
  } finally {
    await page.close();
  }
}

test("counts are places even when many belong to the same account", async () => {
  const result = await translated([
    "1,034 (80 %) have been paid at least once.",
    "1,034 paid at least once, 2 present with no pay observed",
    "At the last sample, one of them was paid.", "nobody",
    "The middle one of the 12 newcomers that are paid gets 3 alpha a day, worth 1 TAO.",
    "For miners and validators together. Once all are taken, each new one pushes out the one that earns least.",
  ]);
  assert.match(result[0], /^1,034 个（80 %）/);
  assert.match(result[1], /1,034 个.*2 个/);
  assert.match(result[4], /12 个位置/);
  assert.doesNotMatch(result.join(""), /人|那位|名新人/);
});

test("Chinese spacing keeps names and numbers intact", async () => {
  const [heading, when, owner, named, step] = await translated([
    "Subnet 67, ", "2 days before: ",
    "If the subnet's owner gives no new scores, its scores stop counting 3 hours from now.",
    "If Atlas  Lab gives no new scores, its scores stop counting 3 hours from now.",
    "So it is since 2026-12-10, step 2.",
  ]);
  assert.equal(heading + "Harnyx", "子网 67，Harnyx");
  assert.equal(when, "2 天前，");
  assert.match(owner, /如果子网主人不更新评分/);
  assert.match(named, /如果 Atlas  Lab 不更新评分/);
  assert.match(step, /第 2 次变动起/);
});

test("a place that costs nothing now can change price", async () => {
  const [free] = await translated(["A place (UID) costs nothing now, and the price moves with every place that is taken."]);
  assert.match(free, /现在.*不收费.*注册.*价格/);
});

test("a deposit is released by earnings, only the rest is not returned", async () => {
  const [locked] = await translated(["A place (UID) costs 0.011 TAO now; 50 % of that is not burned but locked, and only what the miner earns sets it free. The rest is not given back, and the price moves with every place that is taken."]);
  assert.match(locked, /0\.011 TAO.*50 %.*押金.*锁住.*收入.*解锁.*其余.*不退.*注册.*价格/);
});

test("join distinguishes loss of a place, unknown cost, and missed payouts", async () => {
  const lines = await translated([
    "Lost the place since", "pay is often short here, so more may have earned it back than is seen",
    "none of the 3 that can be judged earned the place back", "what the 2 places had cost is not known",
    "At that price this one would have earned it back.", "At that price not even this one would have earned it back.",
    "No place is paid now.", "No place is taken yet.",
    "**For 1 (under 1 %) no pay was observed.**",
    "**It has earned back what the place had cost**, within 1.5 days.",
    "**It has lost the place since**, within 35 hours.",
    "Pay is often short here: 2 (50 %) of those who earned it back were seen paid at one sample only, and no more 90 minutes later. So others will have been paid between two samples, and more of them may have earned the place back than is seen here.",
  ]);
  assert.match(lines[0], /后来失去了位置/);
  for (const line of [lines[1], lines[11]]) assert.match(line, /时间短.*两次抽查之间.*回本.*多/);
  assert.match(lines[2], /能判断的 3 个位置.*没有.*回本/);
  assert.match(lines[3], /2 个位置.*不清楚/);
  assert.match(lines[4], /这个位置.*回本/);
  assert.match(lines[5], /这个位置.*无法回本/);
  assert.match(lines[6], /目前没有位置获得发放/);
  assert.match(lines[7], /还没有位置被占用/);
  assert.match(lines[8], /低于 1 %.*抽查中没有看到发放/);
  assert.match(lines[9], /1.5 天/);
  assert.match(lines[10], /35 小时/);
  assert.match(lines[11], /90 分钟/);
});

test("join compares machine costs without changing the price or counts", async () => {
  const result = await translated([
    "With a machine that costs 0.05 TAO a day, 2 of the 3 that can be judged (67 %) would have earned more than place and machine cost, for the days that they had the place.",
    "With a machine that costs 1 TAO a day, not even this one would have earned more than place and machine cost, for the days that it had the place.",
    "“a<b” cannot be read as a number. Type it like 1200 or 12.50.",
  ]);
  assert.match(result[0], /0.05 TAO.*3 个位置.*2 个.*67 %.*设备成本/);
  assert.match(result[1], /1 TAO.*这个位置.*没有超过/);
  assert.match(result[2], /a<b.*1200.*12.50/);
});

test("calendar fields, Han spacing and verbatim names", async () => {
  const lines = await translated([
    "Read at block 1,234, 1 Jan, 12:08 UTC.", "21 Dec, 06:36", "Changed since 3 Oct",
    "Saturday, 5 September", "Since 5 Sept 2026.", "Then, 6 Feb, 11:34 UTC",
    "**2 of them (50 %), all of one account, have earned back what the place had cost**, half of these within 35 hours.",
    "A place costs almost 0 TAO today.", "If 星  云 3 Oct gives no new scores, its scores stop counting 3 hours from now.",
    "星 云 3 Oct. The payouts at block 123 and block 456. Hotkey", "21 Dec, 06:36: 70 %",
  ]);
  assert.deepEqual(lines.slice(0, 6), [
    "读取时间 1 月 1 日 12:08 UTC，区块 1,234。", "12 月 21 日 06:36", "自 10 月 3 日以来的变动",
    "9 月 5 日（星期六）", "自 2026 年 9 月 5 日起。", "之前，2 月 6 日 11:34 UTC",
  ]);
  assert.match(lines[6], /一半在 35 小时内回本/);
  assert.match(lines[7], /注册费是接近 0 TAO/);
  assert.ok(lines[8].includes("星  云 3 Oct"));
  assert.ok(lines[9].startsWith("星 云 3 Oct。"));
  assert.equal(lines[10], "12 月 21 日 06:36，70 %");
});

test("Chinese sentences preserve figures, quoted code and names across all page dictionaries", async () => {
  const groups = JSON.parse(readFileSync(new URL("../tests/fixtures/zh-sentences.json", import.meta.url)));
  const sources = Object.values(groups).flat();
  const results = await translated(sources);
  const figures = (s) => (s.match(/\d+(?:[.,]\d+)*/g) || []).sort();
  const code = (s) => s.match(/`[^`]*`/g) || [];
  const months = Array.from({ length: 12 }, (_, i) =>
    new Date(Date.UTC(2026, i, 1)).toLocaleString("en-GB", { month: "long", timeZone: "UTC" }));
  for (const [i, source] of sources.entries()) {
    const zh = results[i];
    assert.match(zh, /\p{Script=Han}/u, source);
    // Only normalize dates followed by a year or a time. "3 Oct" can be a name.
    const normalized = source.replace(/\b(\d{1,2}) ([A-Z][a-z]+)(?= \d{4}|, \d+:\d+ UTC)/g,
      (full, day, month) => {
        const index = months.findIndex((name) => name === month || name.slice(0, 3) === month);
        return index < 0 ? full : `${index + 1} 月 ${day} 日`;
      });
    assert.deepEqual(figures(zh), figures(normalized), source + " → " + zh);
    assert.deepEqual(code(zh), code(source), source);
    for (const name of ["3 Oct", "9 Oct", "tao.bot", "Kraken", "Yuma, a DCG Company"]) {
      if (source.includes(name)) assert.ok(zh.includes(name), zh);
    }
  }
});

test("joined reports distinguish the queue today from a conditional outcome and retain account names", async () => {
  const [status, history, owner, queue, outcome, next] = await translated([
    "Nobody decides alone now. In the week before: Yuma, a DCG Company.",
    "9 Oct decides now. In the week before: no score counted.",
    "No score counts now. In the week before: nobody alone.",
    "Nobody has to go now: 2 of 1,024 places are free. Once these are taken, 1 other has to go before it.",
    "That can also end with block 1,234, in about 3 days, when others have lost their protection: if nobody came before and all were paid as now, it would be the first to go.",
    "If the subnet's owner has given no new scores since this payout, its scores have stopped counting.",
  ]);
  assert.match(status, /Yuma, a DCG Company/);
  assert.match(history, /9 Oct.*没有有效评分/);
  assert.match(owner, /没有有效评分.*没有.*单独/);
  assert.match(queue, /1,024.*2.*空位占满后.*1 个名额/);
  assert.match(outcome, /1,234.*3 天.*可能.*如果.*没有新人.*收入.*一样.*第一/);
  assert.match(next, /子网主人.*失效/);
});

test("one place is not called all of them, and a small change of the split is said in Chinese", async () => {
  const [one, three, later, at, here, week] = await translated([
    "In the 24 hours before, 1 place got somebody new, and had been free.",
    "In the 24 hours before, 3 places got somebody new, and had been free.",
    "That can also end with block 1,234, in about 3 days, when others have lost their protection: if nobody came before and all were paid as now, it would be the first to go.",
    "At block 9,854,079 its owner's split of all rewards changed: by less than one percent.",
    "At this block its owner's split of all rewards changed: by less than one percent.",
    "In the last week its owner changed the split of all rewards, last between 2026-12-30 05:57 UTC and 2026-12-30 17:57 UTC: by less than one percent. That is a call on the chain, and not a change of the code.",
  ]);
  assert.match(one, /，1 个名额有了新人，原本空着。$/);
  assert.match(three, /，3 个名额有了新人，原本都空着。$/);
  assert.match(later, /^到区块 1,234（约 3 天后），会有其他名额的保护期结束，结果也可能改变。/);
  assert.doesNotMatch(later, /最早/);
  for (const said of [at, here, week]) assert.match(said, /修改了奖励分配.*变化不到百分之一。/);
});

test("two lost places are two, and not all between them", async () => {
  const said = await translated([
    "Those who lost them had stood at the positions 1 and 5 of the line then, and this miner at position 3.",
    "Those who lost them had stood at the positions 1 to 78 of the line then, and this miner at position 100.",
    "Those who lost them had stood between the positions 1 and 199 of the line then, half of them among the first 7.",
  ]);
  assert.match(said[0], /排在第 1 位和第 5 位，这名矿工排第 3 位/);
  assert.match(said[1], /排在第 1 位至第 78 位，/);
  assert.match(said[2], /排在第 1 位与第 199 位之间，其中一半排在前 7 位/);
});
