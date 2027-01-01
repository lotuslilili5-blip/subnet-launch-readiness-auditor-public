// The page about newcomers: newcomers.json, made by newcomers.py, as one line for each subnet, or as what there is to say about some.
import { count, day, drawn, elsewhere, make, minute, on } from "./dom.js";

const FATES = [["paid", "paid at least once"], ["waiting", "present with no pay observed"], ["lost", "replaced with no pay observed"]];
const ORDERS = [
  ["came", "the most newcomers", (one) => -one.came],
  ["now", "the largest part of them paid at the last sample", (one) => -one.now / one.came],
  ["paid", "the largest part of them paid at least once", (one) => -one.paid / one.came],
  ["soon", "the earliest observed pay", (one) => one.first_pay ?? Infinity],
  ["price", "the lowest price of a place", (one) => (one.open === false ? Infinity : one.price_tao)],
];
const title = (one) => one.name || "Without a name";
const part = (some, all) => (!some ? "0 %" : some === all ? "100 %" : `${Math.min(99, Math.max(1, Math.round((100 * some) / all)))} %`).replace(" ", "\u00a0");
const much = (value) => (value ? value.toLocaleString("en", { maximumSignificantDigits: 2 }) : "0");

function bar(one) {
  let from = 0;
  const said = FATES.filter(([kind]) => one[kind]).map(([kind, words]) => `${one[kind].toLocaleString("en")} ${words}`).join(", ");
  return drawn("svg", { viewBox: "0 0 100 10", preserveAspectRatio: "none", role: "img", "aria-label": said }, ...FATES.filter(([kind]) => one[kind]).map(([kind, words]) => {
    const wide = (100 * one[kind]) / one.came;
    const piece = drawn("rect", { class: kind, x: from, y: 0, width: wide, height: 10 }, drawn("title", {}, `${one[kind].toLocaleString("en")} ${words}`));
    from += wide;
    return piece;
  }));
}

const key = () => make("ul", { class: "key" }, ...FATES.map(([kind, words]) => make("li", {},
  drawn("svg", { viewBox: "0 0 10 10", "aria-hidden": "true" }, drawn("rect", { class: kind, x: 0, y: 0, width: 10, height: 10 })), words[0].toUpperCase() + words.slice(1))));

function board(all, by) {
  const [, , place] = ORDERS.find(([name]) => name === by) ?? ORDERS[0];
  const some = all.subnets.filter((one) => one.came).sort((a, b) => place(a) - place(b) || b.came - a.came || a.netuid - b.netuid);
  const rows = some.map((one) => make("tr", {},
    make("th", { scope: "row" }, make("span", { class: "number" }, String(one.netuid)), make("a", { href: `?subnets=${one.netuid}` }, title(one))),
    make("td", { "data-head": "Places taken" }, one.came.toLocaleString("en")),
    make("td", { class: "bar" }, bar(one), make("p", { class: "quiet" }, one.started || one.paid ? `${part(one.paid, one.came)} ${one.paid ? "paid at least once" : "with observed pay"}` : "not started yet",
      one.lost ? `, ${part(one.lost, one.came)} replaced with no pay observed` : "", one.miners === 0 ? `; the miners' part is ${part(0)} now` : "")),
    make("td", { "data-head": "Median time to first observed pay" }, one.paid ? one.within : "–", " ", make("p", { class: "quiet" }, `current protection ${one.protection}`)),
    make("td", { "data-head": "Paid at last sample" }, one.now ? `${one.now.toLocaleString("en")} of ${one.came.toLocaleString("en")}` : "nobody", " ", one.now ? make("p", { class: "quiet" }, `${much(one.tao)} TAO a day`) : null),
    make("td", { "data-head": "A place costs" }, one.open === false ? "closed" : one.price)));
  const sum = (kind) => some.reduce((total, one) => total + one[kind], 0);
  const came = sum("came");
  const ten = some.filter((one) => one.came >= 10); // of one or two nobody can tell
  const none = ten.filter((one) => !one.paid);
  const asleep = none.filter((one) => !one.started).length;
  const days = Math.round((all.block - all.first) / 7200);
  const said = came
    ? `In the last ${days} days miners took ${came.toLocaleString("en")} places on ${some.length} of ${count(all.subnets.length, "subnet")}. Of these newcomers ${part(sum("paid"), came)} have been paid at least once, ${part(sum("now"), came)} were paid at the last sample, and ${part(sum("lost"), came)} were replaced with no pay observed. On ${none.length} of the ${count(ten.length, "subnet")} where ten or more came, no newcomer pay was observed${asleep ? `; ${asleep} of these ${asleep === 1 ? "has" : "have"} not been started yet` : ""}.`
    : `In the last ${days} days no miner took a place.`;
  const heads = ["Subnet", "Places taken", "What became of the miners", "Median time to first observed pay", "Paid at last sample", "A place costs"];
  const quiet = all.subnets.filter((one) => !one.came);
  return [said, [make("section", {}, key(),
    make("div", { class: "book fates" }, make("table", {}, make("thead", {}, make("tr", {}, ...heads.map((words) => make("th", { scope: "col" }, words)))), make("tbody", {}, ...rows))),
    make("p", { class: "quiet" }, "The median covers only newcomers with observed pay. Daily TAO estimates use pay at the last sample and the price at query time."),
    quiet.length ? make("p", {}, "Nobody came to ", ...quiet.flatMap((one, index) => [index ? ", " : "", make("a", { href: `?subnets=${one.netuid}`, title: title(one) }, String(one.netuid))]), ".") : null)]];
}

/** The sentences of the report: **so** is bold. */
const spoken = (words) => make("p", {}, ...words.split("**").map((piece, index) => (index % 2 ? make("strong", {}, piece) : piece)));

function subnets(all, numbers) {
  const found = all.subnets.filter((one) => numbers.includes(one.netuid));
  const missing = numbers.filter((number) => !found.some((one) => one.netuid === number));
  const said = [found.length === 1 ? `The newcomers of subnet ${found[0].netuid}.` : found.length ? `The newcomers of ${count(found.length, "subnet")}.` : "", missing.length ? `Not on this page: ${missing.join(", ")}.` : ""];
  return [said.filter(Boolean).join(" "), [
    make("section", {}, found.some((one) => one.came) ? key() : null, ...found.map((one) => make("article", { class: "fates fate", id: `subnet-${one.netuid}` },
      make("h2", {}, `Subnet ${one.netuid}, ${title(one)}`), one.came ? bar(one) : null, ...one.said.map(spoken)))),
    elsewhere(found.map((one) => one.netuid), "newcomers.html"),
    make("p", {}, make("a", { href: "newcomers.html" }, "Show all subnets"))]];
}

const summary = document.querySelector("#summary");
try {
  const answer = await fetch("newcomers.json", { cache: "no-cache" });
  if (!answer.ok) throw new Error(`the server answered ${answer.status}`);
  const all = JSON.parse((await answer.text()).replaceAll(" %", "\u00a0%"));
  const query = new URLSearchParams(location.search);
  const numbers = [...new Set(((query.get("subnets") ?? "").match(/\d+/g) ?? []).map(Number))];
  const by = ORDERS.some(([name]) => name === query.get("by")) ? query.get("by") : "came";
  const [text, parts] = numbers.length ? subnets(all, numbers) : board(all, by);
  document.querySelector("#numbers").value = numbers.join(", ");
  document.querySelector("#by").append(...ORDERS.map(([name, words]) => make("option", { value: name }, words)));
  document.querySelector("#by").value = by;
  if (all.left_out) document.querySelector("#left-out").textContent = `${count(all.left_out, "subnet")} connected with the contest that this tool takes part in ${all.left_out === 1 ? "is" : "are"} left out.`;
  const rules = all.terms_moment == null ? "" : ` Rules and prices read on ${on(minute, all.terms_moment)} UTC.`;
  summary.replaceChildren(text, make("br"), make("span", { class: "quiet" }, `Read from ${on(day, all.moment - (all.block - all.first) * 12)} to block ${all.block.toLocaleString("en")}, ${on(minute, all.moment)} UTC.${rules} Pay is sampled every 12 hours. Payments between samples may be missed. Protection uses current rules.`));
  document.querySelector("#board").replaceChildren(...parts.filter(Boolean));
} catch (error) {
  summary.textContent = `The page's data could not be loaded (${error.message}). Load the page again, or ask the chain yourself with the command below.`;
}
