// What the pages share, in a real browser: node --test web/dom.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";

const { chromium } = createRequire(import.meta.url)("playwright");
let browser, server, home;

before(async () => {
  server = createServer((request, response) => {
    const script = request.url === "/dom.js";
    response.writeHead(200, { "content-type": script ? "text/javascript" : "text/html" }).end(script ? readFileSync(join(import.meta.dirname, "dom.js")) : "<!doctype html><title>x</title>");
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  home = `http://127.0.0.1:${server.address().port}/`;
  browser = await chromium.launch(process.env.CHANNEL ? { channel: process.env.CHANNEL } : {});
});
after(async () => {
  await browser?.close();
  server?.close();
});

/** What stands in the page after a script has used dom.js. */
async function made(script) {
  const page = await browser.newPage();
  await page.goto(home);
  const html = await page.evaluate(`(async () => { const { drawn, elsewhere, language, make } = await import("/dom.js"); document.body.replaceChildren(...(${script})()); return document.body.innerHTML; })()`);
  await page.close();
  return html;
}
const SOME = `() => [make("p", { title: "a tip", class: "quiet" }, "one", make("b", {}, "two"), null, " three"), drawn("title", {}, "drawn"), elsewhere([7], "why.html")]`;

test("without another language the words stand as they are", async () => {
  const html = await made(SOME);
  assert.match(html, /^<p title="a tip" class="quiet">one<b>two<\/b> three<\/p><title>drawn<\/title>/);
  assert.match(html, /More about subnet 7: <a href="bulletin.html\?subnets=7">rewards held back<\/a>/);
});

test("another language gets each piece of text and each link to another page, and never the marks", async () => {
  const html = await made(`() => { language.say = (text) => "<" + text.toUpperCase() + ">"; language.to = (link) => link.replace(".html", ".zh.html"); return (${SOME})(); }`);
  assert.match(html, /^<p title="&lt;A TIP&gt;" class="quiet">&lt;ONE&gt;<b>&lt;TWO&gt;<\/b>&lt; THREE&gt;<\/p><title>&lt;DRAWN&gt;<\/title>/);
  assert.match(html, /<a href="bulletin.zh.html\?subnets=7">&lt;REWARDS HELD BACK&gt;<\/a>/);
});
