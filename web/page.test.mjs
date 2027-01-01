// The built page in a real browser: SITE=folder node --test web/page.test.mjs
// GitHub is played by a small repository on this computer, so nothing depends on the network.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { after, before, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
const SITE = resolve(process.env.SITE ?? "site");
const TOOL = resolve(import.meta.dirname, "..");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml", ".wasm": "application/wasm", ".woff2": "font/woff2" };
const HOSTILE = '<img src=x onerror="document.title=1">';
const FILES = {
  "README.md": "# A subnet\n",
  "logo.png": "not a picture",
  "requirements.txt": "bittensor==10.5.0\n",
  "neurons/miner.py": `import bittensor as bt\n\naxon = bt.Axon()\nbt.logging.info('${HOSTILE}')\nbt.${"MockWallet"}('${HOSTILE}')\n`,
  [`neurons/${HOSTILE.replaceAll("/", "")}.py`]: "import bittensor as bt\nbt.nothing_like_this\n",
  [`neurons/${"long".repeat(20)}.py`]: `import bittensor as bt\nbt.${"long".repeat(20)}\n`,
};

/** The chain is played too: Python's own stand-in answers for subnet 7, which names a/subnet, and for no other. */
const CHAIN = `
import json, sys
from tests.fake_chain import Chain
chain = Chain(7, name="<b>Seven</b>", repository="https://github.com/a/subnet", version_key=5)
print(json.dumps(chain.answers(7) | chain.answers(8)))`;

const temporary = mkdtempSync(join(tmpdir(), "page-"));
const repository = join(temporary, "subnet");
const git = (...command) => execFileSync("git", ["-C", repository, "-c", "user.name=a", "-c", "user.email=a@localhost", ...command]);
let browser, chain, home, server, patch, sha;

before(async () => {
  for (const [path, text] of Object.entries(FILES)) {
    mkdirSync(join(repository, path, ".."), { recursive: true });
    writeFileSync(join(repository, path), text);
  }
  symlinkSync("README.md", join(repository, "AGENTS.md"));
  git("init", "-q");
  git("add", "-A");
  git("commit", "-q", "-m", "A subnet");
  sha = String(git("rev-parse", "HEAD")).trim();
  const file = join(temporary, "tool.patch");
  try {
    execFileSync("python3", ["-m", "auditor", "migrate", "apply", repository, "--adapter", "--diff", file], { cwd: TOOL });
  } catch (error) {
    assert.equal(error.status, 1, "1 means that places are left"); // any other end is an error of the tool
  }
  patch = readFileSync(file, "utf8");
  chain = JSON.parse(execFileSync("python3", ["-c", CHAIN], { cwd: TOOL, maxBuffer: 1e8 }));
  server = createServer((request, response) => {
    const path = join(SITE, new URL(request.url, "http://localhost").pathname.replace(/\/$/, "/index.html"));
    try {
      const body = readFileSync(path);
      response.writeHead(200, { "content-type": TYPES[extname(path)] ?? "application/octet-stream" }).end(body);
    } catch {
      response.writeHead(404).end();
    }
  }).listen(0, "127.0.0.1");
  await new Promise((done) => server.once("listening", done));
  home = `http://127.0.0.1:${server.address().port}/`;
  browser = await chromium.launch({ channel: process.env.CHANNEL }); // Chromium, or a browser that is installed
});

after(async () => {
  await browser?.close();
  server?.close();
  rmSync(temporary, { recursive: true });
});

/** A visitor: `asked` holds every address outside the page that the browser asked for, `errors` what went wrong. */
async function visit(address = "", options = {}) {
  const { noChain, test, past, ...looks } = options; // the first three are about the chain that is played
  const context = await browser.newContext({ reducedMotion: "reduce", ...looks });
  const page = await context.newPage();
  const asked = [];
  const errors = [];
  page.on("request", (request) => /^(?!blob:)/.test(request.url().replace(home, "blob:")) && asked.push(request.url()));
  page.on("pageerror", (error) => errors.push(error.message));
  await context.route("https://api.github.com/**", (route) => {
    const headers = { "access-control-allow-origin": "*", "access-control-expose-headers": "x-ratelimit-remaining, x-ratelimit-reset" };
    const url = route.request().url();
    if (url.includes("/repos/busy/")) {
      const used = { ...headers, "x-ratelimit-remaining": "0", "x-ratelimit-reset": "1798200000" };
      return route.fulfill({ status: 403, headers: used, json: {} });
    }
    if (url.includes("/repos/far/")) return route.abort();
    if (!url.includes("/repos/a/subnet/")) return route.fulfill({ status: 404, headers, json: {} });
    if (url.includes("/commits?")) {
      const commit = { tree: { sha: "0" }, committer: { date: "2026-12-01T10:00:00Z" } };
      return route.fulfill({ headers, json: [{ sha, html_url: `https://github.com/a/subnet/commit/${sha}`, commit }] });
    }
    const tree = String(git("ls-tree", "-r", "-l", "-z", "HEAD")).split("\0").filter(Boolean).map((line) => {
      const [head, path] = line.split("\t");
      const [mode, type, , size] = head.split(/ +/);
      return { path, mode, type, size: Number(size) };
    });
    return route.fulfill({ headers, json: { tree, truncated: false } });
  });
  await context.route("https://raw.githubusercontent.com/**", (route) => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname).split("/").slice(4).join("/");
    return route.fulfill({ headers: { "access-control-allow-origin": "*" }, body: git("show", `HEAD:${path}`) });
  });
  await context.route(test ? "https://test.finney.opentensor.ai/**" : "https://entrypoint-finney.opentensor.ai/**", (route) => {
    if (noChain) return route.abort();
    const { method, params } = route.request().postDataJSON();
    const result = method === "state_queryStorageAt" ? [{ changes: params[0].map((key) => [key, chain.stored[key] ?? null]) }] : chain[method];
    return route.fulfill({ headers: { "access-control-allow-origin": "*" }, json: { result } });
  });
  await context.route("https://archive.chain.opentensor.ai/**", async (route) => {
    if (!past) return route.abort();
    return route.fulfill({ headers: { "access-control-allow-origin": "*" }, contentType: "application/json", body: await past(route.request().postData()) });
  });
  await context.route("https://example.com/", (route) => route.fulfill({ headers: { "access-control-allow-origin": "*" }, body: "" }));
  await page.goto(home + address);
  return { page, asked, errors };
}

const heading = (page, name) => page.getByRole("heading", { name, exact: true }).waitFor({ timeout: 60_000 });
const EXAMPLE = "An example: the official subnet template";

async function downloaded(page, source) {
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByText("Download the patch").click()]);
  const name = "bittensor-11-" + source + ".patch";
  assert.equal(download.suggestedFilename(), name);
  assert.ok((await page.locator(".take pre").first().innerText()).includes("git apply ~/Downloads/" + name + "\n"));
  return readFileSync(await download.path(), "utf8");
}

test("the examples work with the keyboard and fit a phone", async () => {
  const { page } = await visit();
  const links = page.locator(".examples a");
  const urls = (await links.evaluateAll(nodes => nodes.map(node => node.href))).map(href => new URL(href));
  assert.match(urls[0].pathname, /\/blob\/[a-f0-9]{40}\/docs\/updates\.md$/);
  assert.equal(urls[1].search, "?subnets=50");
  assert.ok(urls[1].pathname.endsWith("/bulletin.html"));
  assert.equal(urls[2].searchParams.get("netuid"), "13");
  assert.match(urls[2].searchParams.get("repo"), /data-universe\/tree\/[a-f0-9]{40}$/);
  assert.equal(urls[3].searchParams.get("repo"), urls[2].searchParams.get("repo"));
  assert.equal(urls[3].searchParams.has("netuid"), false);
  for (const width of [1280, 360]) {
    await page.setViewportSize({ width, height: 800 });
    await links.first().focus();
    for (let i = 0; i < 4; i++) {
      assert.ok(await links.nth(i).evaluate(node => node === document.activeElement));
      const box = await links.nth(i).boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width);
      await page.keyboard.press("Tab");
    }
  }
});

test("the SN50 case links the commit to its line, including on a phone", async () => {
  const { page, asked, errors } = await visit("#sn50", { viewport: { width: 360, height: 740 } });
  const panel = page.locator("#sn50");
  const code = panel.locator("pre");
  await code.waitFor();
  const revision = "c337e20495e659b5c278823a69a7daf183261c04";
  assert.ok((await code.innerText()).includes("--to " + revision));
  assert.ok((await panel.locator("a").first().getAttribute("href")).endsWith("/commit/" + revision));
  assert.ok((await panel.locator("a").nth(1).getAttribute("href")).endsWith(revision + "/synth/validator/forward.py#L87"));
  const [download] = await Promise.all([page.waitForEvent("download"), panel.locator("a[download]").click()]);
  const record = JSON.parse(readFileSync(await download.path(), "utf8"));
  assert.equal(record.to, revision);
  assert.equal(record.step.block, 9320097);
  assert.equal(record.step.share, 0.2176);
  assert.match(await panel.innerText(), /9,320,097/);
  assert.match(await panel.innerText(), /21\.76%/);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await panel.locator("summary").focus();
  await page.keyboard.press("Enter");
  assert.equal(await code.isVisible(), false);
  assert.deepEqual([asked, errors], [[], []]);
});

test("a late sample cannot replace a failed check", async () => {
  const { page } = await visit("?repo=a/nothing");
  let release;
  const held = new Promise(resolve => { release = resolve; });
  await page.route("**/example.json", async route => {
    await held;
    await route.continue();
  });
  const ready = page.waitForEvent("requestfinished", request => request.url().endsWith("/example.json"));
  await page.goto(home);
  await page.locator("#repository").fill("invalid name");
  await page.keyboard.press("Enter");
  await page.locator("#problem").waitFor();
  release();
  await ready;
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  assert.equal(await page.locator("#result").innerText(), "");
});

test("the first visit shows the official template, and asks nobody but the page", async () => {
  const { page, asked, errors } = await visit();
  await heading(page, EXAMPLE);
  const { result } = JSON.parse(readFileSync(join(SITE, "example.json"), "utf8"));
  assert.equal(await page.locator(".strips a").count(), result.files.length);
  assert.match(await page.locator(".verdict").innerText(), new RegExp(`^${result.summary.findings_before} places in ${result.files.length} files break`));
  assert.equal(await downloaded(page, "example"), readFileSync(join(SITE, "example.patch"), "utf8"));
  assert.deepEqual([asked, errors], [[], []]);
});

test("a repository on GitHub gets the patch that the command-line tool writes", async () => {
  const { page, asked, errors } = await visit("?repo=a/subnet");
  await heading(page, "a/subnet");
  assert.equal(await downloaded(page, "a-subnet-" + sha.slice(0, 8)), patch);
  writeFileSync(join(temporary, "page.patch"), patch);
  git("apply", "--check", join(temporary, "page.patch"));
  assert.deepEqual([...new Set(asked.map((url) => new URL(url).host))].sort(), ["api.github.com", "raw.githubusercontent.com"]);
  assert.equal(asked.filter((url) => url.includes("logo.png")).length, 0, "a file that is not read is not fetched");
  assert.equal(await page.locator("#result a.code").first().getAttribute("href").then((link) => link.startsWith(`https://github.com/a/subnet/blob/${sha}/`)), true);

  // somebody's code and file names are text on this page, whatever stands in them
  for (const file of await page.locator(".every details").all()) await file.locator("summary").click();
  assert.ok((await page.locator(".every").innerText()).includes(HOSTILE));
  assert.equal(await page.locator("#result img").count(), 0);

  const blob = await page.locator("#result a[download]").getAttribute("href");
  await page.locator("#repository").fill("not a repository");
  await page.keyboard.press("Enter");
  await page.locator("#problem").waitFor();
  assert.equal(await page.locator("#result").innerText(), "");
  assert.equal(await page.evaluate(url => fetch(url).then(() => true, () => false), blob), false);
  assert.notEqual(await page.title(), "1");
  assert.deepEqual(errors, []);
});

test("a folder and a zip from this computer give the same patch, and leave no trace on the network", async () => {
  const zip = join(temporary, "subnet.zip");
  git("archive", "--format=zip", "--prefix=subnet-main/", "-o", zip, "HEAD");
  const { page, asked, errors } = await visit();
  await page.evaluate(() => {
    const step = document.getElementById("step");
    window.steps = [];
    new MutationObserver(() => steps.push(step.textContent)).observe(step, { childList: true });
  });
  await page.locator("#zip").setInputFiles(zip);
  await heading(page, "subnet");
  const same = (text) => assert.equal(text.replaceAll("subnet-main", "subnet"), patch);
  same(await downloaded(page, "subnet"));
  await page.locator("#folder").setInputFiles(repository);
  await page.waitForFunction(() => document.getElementById("status").hidden, null, { timeout: 60_000 });
  same(await downloaded(page, "subnet"));
  assert.equal(await page.locator("#result a.code").count(), 0, "there is no address to link to");
  const steps = await page.evaluate(() => steps);
  assert.ok(steps.includes("Reading the files") && steps.includes("Running the launch check"), steps);
  assert.ok(!steps.some((step) => step.includes(" 0 files")), steps);
  assert.deepEqual([asked, errors], [[], []]);
});

test("what goes wrong is said, with something to do about it", async () => {
  const { page, errors } = await visit("?repo=a/nothing");
  const said = async (text) => page.locator("#problem", { hasText: text }).waitFor();
  await said("GitHub has no public repository a/nothing. Check the name; if it is private, open its folder.");
  const check = async (text) => {
    await page.locator("#repository").fill(text);
    await page.getByRole("button", { name: "Check subnet" }).click();
  };
  await check("not a repository");
  await said("Write the repository as owner/name, or paste its address from GitHub.");
  await check("busy/subnet");
  await said("GitHub answers 60 questions an hour from one address without an account");
  await page.locator("#zip").setInputFiles({ name: "a.zip", mimeType: "application/zip", buffer: Buffer.from("no zip") });
  await said("That file is not a zip.");
  await check("far/away");
  await said("GitHub could not be reached. Check your connection, then try again.");
  assert.equal(await page.locator("#status").isVisible(), false);
  assert.deepEqual(errors, []);
});

test("an error that bittensor 11 gave is explained, and somebody's text stays text", async () => {
  const { page, asked, errors } = await visit();
  const box = page.locator("#error");
  await box.fill("Traceback (most recent call last):\n  File 'a.py', line 3\nAttributeError: 'Subtensor' object has no attribute 'get_current_block'");
  await page.getByRole("button", { name: "Explain it" }).click();
  await page.locator("#answer li").first().waitFor({ timeout: 60_000 });
  assert.equal(await page.locator("#answer p").innerText(), "bittensor.Subtensor.get_current_block");
  assert.match(await page.locator("#answer").innerText(), /Subtensor\.block/);
  await box.fill(`ValueError: ${HOSTILE}`);
  await page.getByRole("button", { name: "Explain it" }).click();
  await page.getByText("This error is not about a name of bittensor").waitFor();
  assert.ok((await page.locator("#answer").innerText()).includes(HOSTILE));
  assert.equal(await page.locator("#answer img").count(), 0);
  assert.deepEqual([asked, errors], [[], []]);
});

test("a check can be stopped, and the next one works", async () => {
  const { page, errors } = await visit();
  await heading(page, EXAMPLE);
  await page.locator("#repository").fill("https://github.com/a/subnet/tree/main");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Stop" }).click();
  assert.equal(await page.locator("#status").isVisible(), false);
  assert.equal(await page.locator("#result a[download]").count(), 0);
  assert.ok(page.url().endsWith("?repo=https://github.com/a/subnet/tree/main"));
  await page.keyboard.press("Enter"); // the address has the focus again
  await heading(page, "a/subnet");
  assert.equal(await page.evaluate(() => document.activeElement.id), "found");
  assert.deepEqual(errors, []);
});

test("the map shows both states and leads to each file, by hand and by keyboard", async () => {
  const { page } = await visit();
  await heading(page, EXAMPLE);
  const colours = () => page.locator(".sheet i.fixed").first().evaluate((mark) => getComputedStyle(mark).backgroundColor);
  const blue = await colours();
  await page.getByLabel("As it is").check({ force: true });
  assert.notEqual(await colours(), blue);
  await page.locator(".strips a").first().focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.evaluate(() => document.activeElement.hash), "#file-2");
  assert.match(await page.locator("#tip").innerText(), /places/);
  await page.keyboard.press("Enter");
  await page.locator("#file-2 table").waitFor();
});

test("the map plays the change once, unless the reader was faster", async () => {
  const { page } = await visit("", { reducedMotion: "no-preference", viewport: { width: 1280, height: 1400 } });
  await heading(page, EXAMPLE);
  assert.equal(await page.locator(".map").getAttribute("data-state"), "before");
  await page.locator('.map[data-state="after"]').waitFor();
  const second = (await visit("", { reducedMotion: "no-preference", viewport: { width: 1280, height: 1400 } })).page;
  await second.getByLabel("As it is").check({ force: true });
  await second.getByLabel("As it is").dispatchEvent("change");
  await second.waitForTimeout(1500);
  assert.equal(await second.locator(".map").getAttribute("data-state"), "before");
});

test("a subnet's number alone finds its code and holds it against the chain", async () => {
  const { page, errors } = await visit("?netuid=7");
  await heading(page, "a/subnet");
  const board = page.locator(".board");
  assert.equal(await board.locator("h3").innerText(), "Subnet 7, (b)Seven(/b): its code and the chain");
  assert.match(await board.locator(".call").innerText(), /^NO-GO: something here stops the launch/);
  assert.match(await board.innerText(), /asks for weights with version key 5 or higher/);
  assert.ok((await board.boundingBox()).y < (await page.locator(".verdict").boundingBox()).y, "it stands first");
  await board.getByText("What the chain says").click();
  assert.match(await board.locator("dl").innerText(), /Version key of weights\s+5 or higher/);
  assert.equal(await board.locator(".elsewhere").innerText(), "More about subnet 7: rewards held back, who decides the pay, which rules were changed, what became of new miners.");
  assert.deepEqual(errors, []);
});

test("a subnet of the test network", async () => {
  const { page, asked, errors } = await visit("?netuid=7&network=test", { test: true });
  await heading(page, "a/subnet");
  assert.equal(await page.locator(".board h3").innerText(), "Subnet 7, (b)Seven(/b), on the test network: its code and the chain");
  assert.equal(await page.locator(".elsewhere").count(), 0, "those pages are about the main network");
  assert.equal(await page.locator("#network").inputValue(), "test");
  assert.equal(asked.filter((url) => url.includes("entrypoint-finney")).length, 0, "the main network is not asked");
  await page.getByRole("button", { name: "Check subnet" }).click();
  assert.equal(new URL(page.url()).search, "?netuid=7&network=test");
  await page.locator("#network").selectOption({ label: "main network" });
  await page.getByRole("button", { name: "Check subnet" }).click();
  assert.equal(new URL(page.url()).search, "?netuid=7");
  assert.deepEqual(errors, []);
  const { page: other } = await visit("?network=elsewhere"); // only the two that the page offers
  assert.equal(await other.locator("#network").inputValue(), "finney");
});

test("the number is optional, stays in the address, and the check goes on without the chain", async () => {
  const { page } = await visit("?repo=a/subnet&netuid=7", { noChain: true });
  await heading(page, "a/subnet");
  assert.match(await page.locator(".board").innerText(), /The chain could not be reached: nothing about it was checked/);
  await page.locator("#netuid").fill("");
  await page.getByRole("button", { name: "Check subnet" }).click();
  await page.locator(".board").waitFor({ state: "detached" });
  await heading(page, "a/subnet");
  assert.equal(new URL(page.url()).search, "?repo=a/subnet");
  await page.locator("#repository").fill("");
  await page.locator("#netuid").fill("https://github.com/a/subnet"); // the address in the first field is understood
  await page.getByRole("button", { name: "Check subnet" }).click();
  await page.waitForFunction(() => document.getElementById("repository").value === "https://github.com/a/subnet");
  assert.equal(await page.locator("#netuid").inputValue(), "");
  await heading(page, "a/subnet");
  await page.locator("#repository").fill("");
  for (const [typed, said] of [["9x", /number, such as 13/], ["7", /could not be reached/], ["", /owner\/name/]]) {
    await page.locator("#netuid").fill(typed);
    await page.getByRole("button", { name: "Check subnet" }).click();
    await page.locator("#problem").filter({ hasText: said }).waitFor({ timeout: 60_000 });
  }
  const { page: other } = await visit("?netuid=8");
  await other.locator("#problem").filter({ hasText: "There is no subnet 8 on the main network." }).waitFor({ timeout: 60_000 });
});

test("no other address can be reached from the page, and it fits a phone", async () => {
  const { page } = await visit("?repo=a/subnet", { viewport: { width: 360, height: 740 } });
  for (const name of ["a/subnet", EXAMPLE]) {
    if (name === EXAMPLE) await page.goto(home);
    await heading(page, name);
    for (const file of await page.locator(".every details").all()) await file.locator("summary").click();
    await page.evaluate(() => Promise.all([...document.fonts].map((font) => font.load()))); // names get wider with it
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 360, name);
  }
  const other = () => page.evaluate(() => fetch("https://example.com/").then(() => "reached", () => "blocked"));
  assert.equal(await other(), "blocked");
  await page.goto("https://example.com/");
  assert.equal(await other(), "reached", "it is the page that blocks it");
});

test("a phone shows why each place breaks without scrolling sideways", async () => {
  const { page } = await visit("?repo=a/subnet", { viewport: { width: 390, height: 844 } });
  await heading(page, "a/subnet");
  await page.locator(".every summary").first().click();
  const row = page.locator("details[open] tbody tr").first();
  const why = await row.locator("td").last().boundingBox();
  const whole = await row.boundingBox();
  assert.ok(why.x >= 0 && why.x + why.width <= 390 && why.width > 200, JSON.stringify(why));
  assert.ok(why.y + why.height > whole.y + whole.height - 20, "no blank space below the reason");
});

test("without JavaScript the page says what to run instead", async () => {
  const { page } = await visit("", { javaScriptEnabled: false });
  assert.ok(await page.locator("noscript pre").isVisible());
  assert.equal(await page.locator("#ask").isVisible(), false);
});

test("a launch check that fails names the check, and a short file is a short strip", async () => {
  const { page } = await visit();
  await page.locator("#folder").setInputFiles(join(TOOL, "examples/fixtures/missing-validator"));
  await heading(page, "missing-validator");
  assert.equal(
    await page.locator(".launch > p").innerText(),
    "Apart from bittensor 11, 20 checks on documentation, tests, keys, scoring and start-up give 85.51 of 100. " +
      "That does not pass: Validator entrypoint failed, and no score makes up for that.",
  );
  const { height } = await page.locator(".strips .sheet").boundingBox();
  assert.ok(height < 50, `two lines are ${height} pixels tall`);
});

/** A node that knows the past, for subnet 7: Python's own stand-in, as the worker asks for other keys each time. */
const PAST = `
import json, sys
from auditor.chain import RAO
from tests.fake_votes import HEAD, Steps, Votes
def votes(part):
    return Votes([1, 2, 3, 4, 5], {0: 0.3, 1: 0.45, 2: 0.25}, {who: {3: part, 4: 100 - part} for who in range(3)}, {3: part / 100, 4: 1 - part / 100})
ask = Steps({HEAD - 7400: (votes(60), 100 * RAO), HEAD - 210: (votes(20), 100 * RAO)})
for line in sys.stdin:
    print(json.dumps([{"jsonrpc": "2.0", "id": one["id"], "result": ask(one["method"], one["params"])} for one in json.loads(line)]), flush=True)`;

test("why a miner's pay changed: the real worker asks a node, and the page shows its answer", async () => {
  const node = spawn("python3", ["-c", PAST], { cwd: TOOL, stdio: ["pipe", "pipe", "inherit"] });
  const waiting = [];
  createInterface({ input: node.stdout }).on("line", (line) => waiting.shift()(line));
  try {
    const { page, asked, errors } = await visit("why.html", {
      past: (text) => new Promise((done) => (waiting.push(done), node.stdin.write(`${text}\n`))),
    });
    await page.locator("#netuid").fill("7");
    await page.locator("#miner").fill("3");
    await page.locator("#ask-why button").click();
    await page.locator(".way").waitFor({ timeout: 60_000 });
    const said = (await page.locator("#result").innerText()).replace(/\s+/g, " ");
    assert.match(said, /^Miner 3 of subnet 7 gets \d+ % less than before: /);
    assert.match(said, /60 % → 20 %/);
    assert.match(said, /No account did this alone/);
    assert.ok(asked.filter((url) => url.startsWith("https://archive.chain.opentensor.ai")).length > 5, "it asked the node");
    assert.deepEqual(errors, []);
  } finally {
    node.kill();
  }
});
