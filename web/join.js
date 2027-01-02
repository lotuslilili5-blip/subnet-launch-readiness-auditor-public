// The page for whoever thinks of a place on a subnet: join.json, made by newcomers.py, with what the other pages know of who decides and of changed rules.
import { marked, literal, word, count, day, elsewhere, make, drawn, minute, on, share, length } from "./dom.js";

const DAY = 86_400; // seconds
const MONTH = 30; // days of changed rules
const TEN = 10, FEW = 5; // of fewer newcomers, or fewer paid places, nothing is compared
const OLD = 2; // days after which the page's data is called old
const middle = (some) => some[Math.floor(some.length / 2)];
const title = (one) => (one.name ? literal(one.name) : "Without a name");
const number = (value) => value.toLocaleString("en");
const much = (value) => (value >= 0.000001 ? value.toLocaleString("en", { maximumSignificantDigits: 2, maximumFractionDigits: 6 }) : value ? "almost 0" : "0");
/** Those of whom it can be said whether the place came back: all but who was paid for a place of which nobody knows the price. */
const judged = (one) => one.had - one.unknown;
const these = (one, known = "these ") => (one.unknown ? `the ${number(judged(one))} that can be judged` : known + number(one.had));
const above = (one, cost) => one.rates.filter((rate) => rate > cost).length;
/** The sentences of the report: **so** is bold. */
const spoken = (words) => (words ? make("p", {}, marked(words)) : null);

const ORDERS = [
  ["number", "by number", (one) => one.netuid],
  ["back", "most earned back (ten or more)", (one) => (one.had >= TEN ? -one.back / one.had : one.had ? 1 : 2)],
  ["had", "the most newcomers", (one) => -one.had],
  ["pay", "best middle pay (five or more)", (one) => (one.pays.length >= FEW ? -middle(one.pays) : one.pays.length ? 1 : 2)],
  ["price", "the lowest price", (one) => (one.open ? one.price : Infinity)],
];

/** What each of those who had ten days is counted as, the best first. ``cost``: of the reader's machine in TAO a day, or null. */
function groups(one, cost) {
  const far = cost === null ? 0 : above(one, cost);
  return (cost === null
    ? [["far", one.back, "earned back what the place had cost"], ["less", one.less, "paid, but less than that"]]
    : [["far", far, "earned more than place and machine cost"], ["back", one.back - far, "earned back the place, but not the machine"], ["less", one.less, "paid, but less than the place had cost"]]
  ).concat([["less", one.unknown, "paid, but what the place had cost is not known"], ["none", one.none, "with no pay observed"]]).filter(([, many]) => many);
}

function bar(one, cost) {
  let from = 0;
  const some = groups(one, cost);
  return drawn("svg", { viewBox: "0 0 100 10", preserveAspectRatio: "none", role: "img", "aria-label": some.map(([, many, words]) => `${number(many)} ${words}`).join(", ") }, ...some.map(([kind, many, words]) => {
    const piece = drawn("rect", { class: kind, x: from, y: 0, width: (100 * many) / one.had, height: 10 }, drawn("title", {}, `${number(many)} ${words}`));
    from += (100 * many) / one.had;
    return piece;
  }));
}

const key = (one, cost) => make("ul", { class: "key" }, ...groups(one, cost).map(([kind, many, words]) => make("li", {},
  drawn("svg", { viewBox: "0 0 10 10", "aria-hidden": "true" }, drawn("rect", { class: kind, x: 0, y: 0, width: 10, height: 10 })), `${number(many)} ${words}`)));

function row(one, cost) {
  const first = cost === null ? one.back : above(one, cost);
  const did = cost === null ? "earned the place back" : "earned more than place and machine cost";
  const words = !one.had ? "nobody has had 10 days"
    : !judged(one) ? (one.had === 1 ? "what the place had cost is not known" : `what the ${number(one.had)} places had cost is not known`)
    : !first ? `none of ${these(one, "")} ${did}`
    : cost === null ? `${number(first)} of ${number(one.had)} (${share(first, one.had)}) ${did}`
    : `${number(first)} of ${these(one, "")} (${share(first, judged(one))}) ${did}`;
  const get = cost === null ? null : one.pays.filter((pay) => pay > cost).length;
  const nobody = !one.started ? "not started yet" : one.miners === 0 ? "miners get 0\u00a0% of the new alpha" : null;
  return make("tr", {},
    make("th", { scope: "row" }, make("span", { class: "number" }, String(one.netuid)), make("a", { href: `?subnets=${one.netuid}` }, title(one)), nobody && make("p", { class: "quiet" }, nobody)),
    make("td", { class: "bar" }, one.had ? bar(one, cost) : null, make("p", {}, words), one.short ? make("p", { class: "quiet" }, "pay is often short here, so more may have earned it back than is seen") : null),
    make("td", { "data-head": "Half had it back within" }, one.back ? length(one.within) : "–"),
    make("td", { "data-head": "Lost the place since" }, one.had ? share(one.lost, one.had) : "–"),
    make("td", { "data-head": "A place costs" }, one.open ? `${much(one.price)} TAO` : "closed"),
    make("td", { "data-head": "Places paid now" }, one.pays.length ? `${number(one.pays.length)} of ${number(one.taken)}` : "none", get === null || !one.pays.length ? null : make("p", { class: "quiet" }, `${get ? number(get) : "none"} more than your machine costs`)),
    make("td", { "data-head": "The middle one of these got last" }, one.pays.length ? `${much(middle(one.pays))} TAO a day` : "–"));
}

function board(all, by) {
  const [, , place] = ORDERS.find(([name]) => name === by) ?? ORDERS[0];
  const some = [...all.subnets].sort((a, b) => place(a) - place(b) || a.netuid - b.netuid);
  const sum = (kind) => some.reduce((total, one) => total + one[kind], 0);
  const had = sum("had"), back = sum("back"), lost = sum("back_lost");
  const since = !back || !lost ? "" : ` ${lost < back ? `${number(lost)} of these ${number(back)} (${share(lost, back)})` : back === 1 ? "This one" : back === 2 ? "Both of these" : `All of these ${number(back)}`} ${lost === 1 ? "has" : "have"} lost the place since.`;
  const said = had ? `Of ${number(had)} places that miners took 10 to ${all.days} days ago, ${number(back)} (${share(back, had)}) have earned back what they had cost.${since}` : `No miner took a place 10 to ${all.days} days ago.`;
  const heads = ["Subnet", "Of those who took a place 10 days ago or earlier", "Half had it back within", "Lost the place since", "A place costs", "Places paid now", "The middle one of these got last"];
  const body = make("tbody");
  const show = (cost) => body.replaceChildren(...some.map((one) => row(one, cost)));
  return [said, [make("section", {}, make("div", { class: "book worth" }, make("table", {}, make("thead", {}, make("tr", {}, ...heads.map((words) => make("th", { scope: "col" }, words)))), body)))], show];
}

/** Every place that is paid, the best one first, and what the reader's machine costs as a line. Each step down is a tenth. */
function pays(one, cost) {
  const some = one.pays.filter((pay) => pay > 0);
  const ends = [some[0], some.at(-1), ...(cost ? [Math.min(Math.max(cost, some.at(-1) / 10), some[0] * 10)] : [])];
  const top = Math.ceil(Math.log10(Math.max(...ends)) - 1e-9), low = Math.min(top - 1, Math.floor(Math.log10(Math.min(...ends)) + 1e-9));
  const y = (value) => (100 * (top - Math.log10(value))) / (top - low);
  const levels = Array.from({ length: top - low + 1 }, (_, step) => 10 ** (top - step));
  const across = (kind, value) => drawn("line", { class: kind, x1: 0, x2: some.length, y1: y(value), y2: y(value) });
  const seen = cost !== null && cost >= levels.at(-1) && cost <= levels[0];
  return make("figure", { class: "pays" },
    make("div", { class: "field" },
      drawn("svg", { viewBox: `0 0 ${some.length} 100`, preserveAspectRatio: "none", role: "img", "aria-label": `What each of the ${number(some.length)} places gets, from ${much(some[0])} down to ${much(some.at(-1))} TAO a day` },
        ...levels.map((value) => across("step", value)),
        ...some.map((pay, index) => drawn("line", { class: "place", x1: index + 0.1, x2: index + 0.9, y1: y(pay), y2: y(pay) }, drawn("title", {}, `place ${index + 1}: ${much(pay)} TAO a day`))),
        ...(seen ? [across("mine", cost)] : [])),
      ...levels.map((value) => {
        const level = make("span", { class: "level", "aria-hidden": "true" }, much(value));
        level.style.top = `${y(value)}%`;
        return level;
      })),
    make("figcaption", {}, `TAO a day for each place that is paid, the best one on the left. Each line is a tenth of the one above it.${seen ? " The blue line is your machine." : ""}`));
}

/** What the reader's machine changes, in words. */
function machine(one, cost) {
  const said = [];
  if (judged(one)) {
    const some = above(one, cost), alone = one.had === 1;
    const many = alone ? (some ? "this one" : "not even this one") : some ? `${number(some)} of ${these(one)} (${share(some, judged(one))})` : `none of ${these(one)}`;
    said.push(`With a machine that costs ${much(cost)} TAO a day, ${many} would have earned more than place and machine cost, for the days that ${alone ? "it" : "they"} had the place.`);
  }
  if (one.pays.length) {
    const some = one.pays.filter((pay) => pay > cost).length;
    said.push(`Of the ${count(one.pays.length, "place")} that ${one.pays.length === 1 ? "is" : "are"} paid now, ${some === 1 ? "1 gets" : `${some ? number(some) : "none"} ${some ? "get" : "gets"}`} more than the machine costs${said.length ? "" : `, ${much(cost)} TAO a day`}.`);
  } else said.push("No place is paid now.");
  return said.join(" ");
}

const LOST = "Not known: this part of the page's data could not be loaded.";
const ASLEEP = "The subnet is not started yet: until its owner does that, nobody is paid. "; // auditor/scores.py
const ABSENT = "Not known: this subnet is not in that part of the page's data.";

function decides(one, voters) {
  const found = voters?.subnets.find((other) => other.netuid === one.netuid)?.told;
  const first = found && !one.started ? found.decides.replace(ASLEEP, "") : found?.decides; // that stands at the top
  return make("p", {}, found ? [first, found.earners].filter(Boolean).join(" ") : voters ? ABSENT : LOST);
}

function rules(one, book) {
  if (!book?.subnets.some((other) => other.netuid === one.netuid)) return [make("p", {}, book ? ABSENT : LOST)];
  const some = book.changes.filter((change) => change.netuid === one.netuid && change.moment > book.moment - MONTH * DAY);
  if (!some.length) return [make("p", {}, `In the last ${MONTH} days none of the ${book.rules.length} rules that are compared was changed.`)];
  return [make("p", {}, `In the last ${MONTH} days a rule was changed ${some.length === 1 ? "once" : `${some.length} times`}.`),
    make("ul", { class: "changes" }, ...some.slice(0, 8).map((change) => make("li", {}, make("span", { class: "quiet" }, `${on(minute, change.moment)}, block ${number(change.block)} `), make("br"), `${book.rules[change.rule].name}: ${change.before} → ${change.after}`))),
    some.length > 8 ? make("p", {}, make("a", { href: `rules.html?subnets=${one.netuid}` }, `All ${some.length} changes`)) : null];
}

/** What a miner has to do is in the subnet's own code. The address was written by the subnet's owner. */
function code(one) {
  const where = /^https:\/\/(github\.com\/[\w.-]+\/[\w.-]+)$/.exec(one.code)?.[1];
  const said = "What a miner has to do here, and with which hardware, the chain does not say. The owner names ";
  return make("p", {}, said + (where ? "this code on the chain: " : "no repository on GitHub on the chain."), where ? make("a", { href: one.code }, literal(where)) : null);
}

function subnets(all, numbers, voters, book) {
  const found = all.subnets.filter((one) => numbers.includes(one.netuid));
  const missing = numbers.filter((wanted) => !found.some((one) => one.netuid === wanted));
  const moving = [];
  const articles = found.map((one) => {
    const [strip, own, places] = [make("div", { class: "bar" }), make("p", { class: "machine" }), make("div")];
    moving.push((cost) => {
      strip.replaceChildren(...(one.had ? [bar(one, cost), key(one, cost)] : []));
      own.replaceChildren(...(cost === null ? [] : [make("span", {}, machine(one, cost))]));
      places.replaceChildren(...(one.pays.filter((pay) => pay > 0).length >= FEW ? [pays(one, cost)] : []));
    });
    return make("article", { class: "worth one", id: `subnet-${one.netuid}` },
      make("h2", {}, `Subnet ${one.netuid}, `, title(one)), spoken(one.said.first), strip, spoken(one.said.came), spoken(one.said.kept), own, spoken(one.said.left),
      make("h3", {}, "What a miner has to do"), code(one),
      make("h3", {}, "What a place costs"), spoken(one.said.price),
      make("h3", {}, "What places get today"), spoken(one.said.now), places,
      make("h3", {}, "Who decides what you get"), decides(one, voters),
      make("h3", {}, "Do the rules stay as they are?"), ...rules(one, book));
  });
  const said = [found.length === 1 ? `What it cost to join subnet ${found[0].netuid}, and what it brought.` : found.length ? `What it cost to join ${count(found.length, "subnet")}, and what it brought.` : "", missing.length ? `Not on this page: ${missing.join(", ")}.` : ""];
  return [said.filter(Boolean).join(" "), [make("section", {}, ...articles), elsewhere(found.map((one) => one.netuid)), make("p", {}, make("a", { href: "join.html" }, "Show all subnets"))],
    (cost) => moving.forEach((move) => move(cost))];
}

/** A number as people write it: 1200, 1,200, 1 200, $12.50 and 12,50. Null for nothing, NaN for what is no number. */
function typed(field) {
  let words = field.value.trim().replace(/^\$\s*/, "");
  if (!words) return null;
  if (/^[1-9]\d{0,2}(?:([, \u00a0\u202f'’])\d{3})(?:\1\d{3})*(?:\.\d*)?$/.test(words)) words = words.replace(/[, \u00a0\u202f'’]/g, "");
  words = words.replace(",", ".");
  return /^(\d+\.?\d*|\.\d+)$/.test(words) ? Number(words) : NaN;
}

const dollars = (value) => `${value.toLocaleString("en", { maximumFractionDigits: 6 })} ${value === 1 ? "dollar" : "dollars"}`;

/** What the reader's machine costs in TAO a day, or null; and how the two numbers were read, or what is wrong with them. */
function machines(fields) {
  const [costs, worth] = fields.map(typed);
  const wrong = fields.find((field) => Number.isNaN(typed(field)));
  if (wrong) return [null, `“${wrong.value.trim()}” cannot be read as a number. Type it like 1200 or 12.50.`];
  if (costs === null && worth === null) return [null, ""];
  if (worth === 0) return [null, "A TAO must be worth more than 0 dollars."];
  if (costs === null) return [null, "What does your machine cost, in dollars a day? Then it can be compared."];
  if (worth === null) return [null, "What is a TAO worth, in dollars? Then your machine can be compared."];
  return [costs / worth, `${dollars(costs)} a day, with a TAO at ${dollars(worth)}: your machine costs ${much(costs / worth)} TAO a day.`];
}

/** What the reader types is remembered for this tab alone; a browser may refuse even that. */
const kept = {
  read(name) { try { return sessionStorage.getItem(name) ?? ""; } catch { return ""; } },
  write(name, value) { try { sessionStorage.setItem(name, value); } catch { /* then it is typed again */ } },
};

async function read(name) {
  const answer = await fetch(name, { cache: "no-cache" });
  if (!answer.ok) throw new Error(`the server answered ${answer.status}`);
  return JSON.parse((await answer.text()).replaceAll(" %", "\u00a0%"));
}

const summary = document.querySelector("#summary");
try {
  const query = new URLSearchParams(location.search);
  const numbers = [...new Set(((query.get("subnets") ?? "").match(/\d+/g) ?? []).map(Number))];
  const other = (name) => (numbers.length ? read(name).catch(() => null) : null);
  const [all, voters, book] = await Promise.all([read("join.json"), other("validators.json"), other("rules.json")]);
  const by = ORDERS.some(([name]) => name === query.get("by")) ? query.get("by") : "number";
  const [text, parts, show] = numbers.length ? subnets(all, numbers, voters, book) : board(all, by);
  document.querySelector("#numbers").value = numbers.join(", ");
  document.querySelector("#by").append(...ORDERS.map(([name, words]) => make("option", { value: name }, words)));
  document.querySelector("#by").value = by;
  const fields = ["machine", "tao"].map((name) => document.querySelector(`#${name}`));
  const again = () => {
    const [cost, told] = machines(fields);
    for (const one of fields) kept.write(one.id, one.value);
    document.querySelector("#told").replaceChildren(word(told));
    show(cost);
  };
  for (const one of fields) {
    one.value = kept.read(one.id);
    one.addEventListener("input", again);
  }
  again();
  if (all.left_out) document.querySelector("#left-out").replaceChildren(word(`${count(all.left_out, "subnet")} connected with the contest that this tool takes part in ${all.left_out === 1 ? "is" : "are"} left out.`));
  const age = Math.floor((Date.now() / 1000 - all.moment) / DAY);
  const old = age >= OLD ? make("strong", {}, ` These numbers are ${age} days old, of ${on(day, all.moment)} ${new Date(all.moment * 1000).getUTCFullYear()}: what a place costs and gets may have changed.`) : null;
  summary.replaceChildren(...[word(text), make("br"), make("span", { class: "quiet" }, `Read at block ${number(all.block)}, ${on(minute, all.moment)} UTC. Those who came are followed up to block ${number(all.last)}.`), old].filter(Boolean));
  document.querySelector("#board").replaceChildren(...parts.filter(Boolean));
} catch (error) {
  summary.replaceChildren(word(`The page's data could not be loaded (${error.message}). Load the page again, or ask the chain yourself with the command below.`));
}
