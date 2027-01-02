// Who decides what the miners are paid: validators.json, written by web/validators.py, as a page. Names that others
// wrote on the chain are shown as text, never as markup.
import { literal, word, count, day, drawn, elsewhere, make, minute, on, percent } from "./dom.js";

const BLOCKS = 7200; // of a day
const WIDE = 1000; // of a drawing

/** All scoring power, the strongest account first: whoever reaches over the line decides alone. */
function power(one) {
  const svg = drawn("svg", { viewBox: `0 0 ${WIDE} 100`, preserveAspectRatio: "none", role: "img", class: "power",
    "aria-label": `Scoring power: ${one.accounts.slice(0, 4).map((some) => `${some.owner ? "the owner" : some.name} ${percent(some.share)}`).join(", ") || "nobody has any"}${one.accounts.length > 4 ? ", and others" : ""}.` });
  const alone = one.who === "owner" || one.who === "other" || one.who === "single";
  let from = 0;
  one.accounts.forEach((some, at) => {
    const wide = some.share * WIDE;
    const gap = Math.min(3, wide / 3);
    const name = drawn("title", {}, `${some.owner ? "The owner" : some.name}: ${percent(some.share)}`);
    if (wide > 0) svg.append(drawn("rect", { x: from, y: 12, width: Math.max(0, wide - gap), height: 76, class: alone && at === 0 ? "alone" : "one" }, name));
    from += wide;
  });
  if (one.who !== "single") svg.append(drawn("line", { x1: one.line * WIDE, x2: one.line * WIDE, y1: 0, y2: 100 }));
  return svg;
}

const NAMES = { now: "as now", other: "another account", several: "nobody alone", none: "no score counted" };

/** One mark for each day: who decided, as far as it was read. */
function days(one, all) {
  const width = 90;
  const start = all.last - width + 1;
  const total = (kind) => one.spells.filter((some) => some.kind === kind).reduce((sum, some) => sum + some.last - some.first + 1, 0);
  const told = Object.keys(NAMES).filter(total).map((kind) => `${NAMES[kind]} on ${count(total(kind), "day")}`).join(", ");
  const svg = drawn("svg", { viewBox: `0 0 ${width} 10`, preserveAspectRatio: "none", role: "img", class: "days", "aria-label": `Who decided in the last ${width} days: ${told}.` });
  for (const some of one.spells) svg.append(drawn("rect", { x: some.first - start, y: 0, width: some.last - some.first + 1.02, height: 10, class: some.kind }));
  const middle = make("span", {});
  const point = (event) => {
    const box = svg.getBoundingClientRect();
    const at = start + Math.max(0, Math.min(width - 1, Math.floor(((event.clientX - box.left) / box.width) * width)));
    const some = one.spells.find(({ first, last }) => first <= at && at <= last);
    middle.replaceChildren(word(`${on(day, moment(all, at))}: ${some ? some.who : "not read"}`));
  };
  svg.addEventListener("pointermove", point);
  svg.addEventListener("pointerdown", point);
  svg.addEventListener("pointerleave", () => { middle.replaceChildren(word("")); });
  return [svg, make("figcaption", {}, make("span", {}, on(day, moment(all, start))), middle, make("span", {}, "now"))];
}

/** The days are counted in blocks. */
const moment = (all, number) => all.moment - (all.block - number * BLOCKS) * 12;

const CELLS = [
  ["Account", (some) => (some.owner ? `${some.name} (the owner)` : literal(some.name))],
  ["Scoring power", (some) => percent(some.share)],
  ["Of it lent by others", (some) => percent(some.lent)],
  ["Of its scores to its own neurons", (some) => (some.scores ? percent(some.own) : "gives no score that counts")],
  ["Counted by the chain", (some) => (some.scores ? percent(some.counted) : "")],
];

function accounts(one) {
  if (!one.accounts.length) return null;
  const rows = one.accounts.map((some) => make("tr", {}, ...CELLS.map(([, tell], at) => (at ? make("td", {}, tell(some)) : make("th", { scope: "row" }, tell(some))))));
  return make("div", { class: "wide", tabindex: "0", role: "group", "aria-label": "The accounts that score" },
    make("table", {}, make("thead", {}, make("tr", {}, ...CELLS.map(([title]) => make("th", { scope: "col" }, title)))), make("tbody", {}, ...rows)),
    one.more ? make("p", { class: "quiet" }, `And ${count(one.more, "more account")}, with less.`) : null);
}

const LISTED = 12; // spells

function before(one, all) {
  if (one.spells.length < 2) return null;
  const said = ({ first, last, who }) => {
    const [from, to] = [on(day, moment(all, first)), last === all.last ? "now" : on(day, moment(all, last))];
    return make("li", {}, `${first === last && last !== all.last ? from : `${from} to ${to}`}: ${who}`);
  };
  return [make("h4", {}, "Day by day"), make("ul", {}, ...one.spells.slice(-LISTED).reverse().map(said), one.spells.length > LISTED ? make("li", {}, "and more before that") : null)];
}

function subnet(one, all, whole = false) {
  const name = one.name ? literal(one.name) : "Without a name";
  const { told } = one;
  const more = whole
    ? make("div", { class: "whole" },
        ...[told.owner, told.after, told.earners].filter(Boolean).map((text) => make("p", {}, text)),
        accounts(one),
        ...(told.need ? [make("h4", {}, "What somebody new would need"), make("p", {}, told.need)] : []),
        ...(told.seat ? [make("h4", {}, "Who could take over the subnet"), make("p", {}, told.seat)] : []),
        ...(before(one, all) ?? []),
        make("p", { class: "quiet" }, `The payout at block ${one.block.toLocaleString("en")}, ${on(minute, one.moment)} UTC, worked out again from the scores: ${told.checked}.${one.mechanisms > 1 ? " The subnet has two mechanisms; this is the one with most of the pay." : ""}`))
    : null;
  return make("article", { class: "subnet", id: `subnet-${one.netuid}` },
    make("h3", {}, make("span", { class: "number" }, String(one.netuid)), make("span", { class: "title" }, whole ? name : make("a", { href: `?subnets=${one.netuid}` }, name))),
    make("div", { class: "told" }, make("p", {}, whole ? told.decides : one.short), one.heir ? make("p", {}, make("strong", {}, one.heir.said)) : null, one.changed ? make("p", {}, make("strong", {}, `Since ${on(day, moment(all, one.changed.day))}.`), ` ${one.changed.said}`) : null),
    make("figure", {}, power(one), ...days(one, all)),
    more);
}

const SHOWN = 10; // of a section; the others are folded

const by = (size) => (a, b) => size(b) - size(a) || a.netuid - b.netuid;
const most = (one) => one.accounts[0]?.share ?? 0;
const LASTS = 3; // readings of the last week

/** Each subnet stands once, in the first section that fits. */
const SECTIONS = [
  ["About to get another owner", "Another account has locked so much alpha that the chain makes it the owner unless somebody locks more, or the owner has announced to move to another account.", (one) => one.heir, (one) => -one.heir.since],
  ["Somebody else decides than a week ago", "Two daily readings or more say so.", (one) => one.changed, (one) => one.changed.day],
  ["The others would pay other miners", `Without the account that decides, a tenth of the pay or more would go elsewhere, now and on ${LASTS} or more days of the last week.`, (one) => one.otherwise >= 0.1 && one.often[0] >= LASTS, (one) => one.otherwise],
  ["Another account than the owner's decides alone", "Its scores are the result, whatever the others say.", (one) => one.who === "other", most],
  ["The subnet's owner decides alone", "The same, with the owner's own validator.", (one) => one.who === "owner", most],
  ["Only the strongest validator counts", "The owner has switched the vote off.", (one) => one.who === "single", most],
  ["Nobody decides alone", "Several accounts have to agree.", (one) => one.who === "several", (one) => -most(one)],
  ["No score counts yet", "The chain pays no miner.", () => true, () => 0],
];

function board(all) {
  const left = [...all.subnets];
  const sections = SECTIONS.map(([title, words, fits, size]) => {
    const some = left.filter(fits).sort(by(size));
    for (const one of some) left.splice(left.indexOf(one), 1);
    if (!some.length) return null;
    const cut = some.length > SHOWN + 2 ? SHOWN : some.length;
    const rows = some.map((one) => subnet(one, all));
    return make("section", {}, make("h2", {}, title), make("p", {}, words), ...rows.slice(0, cut),
      cut < rows.length ? make("details", { class: "further" }, make("summary", {}, `${count(rows.length - cut, "more subnet")} here`), ...rows.slice(cut)) : null);
  });
  const number = (who) => all.subnets.filter((one) => one.who === who).length;
  const [owner, other, single, several] = ["owner", "other", "single", "several"].map(number);
  const said = `On ${owner + other} of ${count(all.subnets.length, "subnet")} one account alone decides: on ${owner} the subnet's owner, on ${other} another one. On ${several} it takes several together`
    + (single ? `, and on ${single} the owner chose that only the strongest validator counts.` : ".");
  return [said, sections];
}

function mine(all, numbers) {
  const found = all.subnets.filter((one) => numbers.includes(one.netuid));
  const missing = numbers.filter((number) => !found.some((one) => one.netuid === number));
  const said = [found.length === 1 ? `Subnet ${found[0].netuid}.` : found.length ? `${count(found.length, "subnet")}.` : "", missing.length ? `Not on this page: ${missing.join(", ")}.` : ""];
  return [said.filter(Boolean).join(" "), [make("section", {}, ...found.map((one) => subnet(one, all, true)), elsewhere(found.map((one) => one.netuid), "validators.html"), make("p", {}, make("a", { href: "validators.html" }, "Show all subnets")))]];
}

const summary = document.querySelector("#summary");
try {
  const answer = await fetch("validators.json", { cache: "no-cache" });
  if (!answer.ok) throw new Error(`the server answered ${answer.status}`);
  const all = JSON.parse((await answer.text()).replaceAll(" %", "\u00a0%"));
  const asked = new URLSearchParams(location.search).get("subnets") ?? "";
  const numbers = [...new Set((asked.match(/\d+/g) ?? []).map(Number))];
  const [text, parts] = numbers.length ? mine(all, numbers) : board(all);
  document.querySelector("#numbers").value = numbers.join(", ");
  document.querySelector("#checked").replaceChildren(word(`At this refresh that was so for ${all.same} of ${all.compared} payouts.`));
  if (all.left_out) document.querySelector("#left-out").replaceChildren(word(`${count(all.left_out, "subnet")} connected with the contest that this tool takes part in ${all.left_out === 1 ? "is" : "are"} left out.`));
  summary.replaceChildren(word(text), make("br"), make("span", { class: "quiet" }, `Read at block ${all.block.toLocaleString("en")}, ${on(minute, all.moment)} UTC.`));
  document.querySelector("#board").replaceChildren(...parts.filter(Boolean));
} catch (error) {
  summary.replaceChildren(word(`The page's data could not be loaded (${error.message}). Load the page again, or ask the chain yourself with the command below.`));
}
