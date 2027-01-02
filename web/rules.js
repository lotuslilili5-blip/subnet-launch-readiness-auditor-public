// The page about rules: rules.json, made by rules.py, as a log of 90 days, as one subnet's rules, or as one rule.
import { literal, word, count, day, drawn, elsewhere, make, minute, on } from "./dom.js";

const DAY = 86_400;
const OPEN = 14; // days of the log that are not folded
const long = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
const WHOM = [["all", "Everybody"], ["miners", "Miners"], ["validators", "Validators"], ["holders", "Holders of its alpha"]];
const GROUPS = [["all", "For everybody"], ["both", "For miners and validators"], ["miners", "For miners"], ["validators", "For validators"], ["holders", "For those who hold its alpha"]];

const matters = (rule, whom) => whom === "all" || rule.for === "all" || rule.for === whom || (rule.for === "both" && whom !== "holders");
const address = (words) => /^5\w{47}$/.test(words);
const brief = (words) => (address(words) ? make("span", { title: words }, `${words.slice(0, 6)}…${words.slice(-4)}`) : words);
const link = (query, ...inside) => make("a", { href: `?${new URLSearchParams(query)}` }, ...inside);

/** The old value and the new one; of a split only the parts that moved. */
const moved = (one, said = brief) => (one.moved ?? [["", one.before, one.after]]).flatMap(([part, before, after], index) => [
  index ? ", " : "", part ? `${part} ` : "", make("span", { class: "was" }, said(before)), " → ", make("span", { class: "now" }, said(after))]);

/** What an owner cannot have done by a setting, or only by another one. */
const whose = (one) => (one.note ? make("span", { class: "quiet" }, ` (${one.note})`) : "");

function moves(all, some, whole = false) {
  return make("dl", { class: "moves" }, ...some.map((one) => make("div", {},
    make("dt", {}, whole ? `${on(minute, one.moment)}, block ${one.block.toLocaleString("en")}` : all.rules[one.rule].name),
    make("dd", {}, whole ? `${all.rules[one.rule].name}: ` : "", ...moved(one, whole ? (words) => words : brief), whose(one)))));
}

const title = (one) => one?.name ? literal(one.name) : "Without a name";
const at = (moment) => Math.floor(moment / DAY);

function days(all, changes) {
  const [first, last] = [at(all.moment - (all.block - all.first) * 12), at(all.moment)];
  const many = new Map();
  for (const one of changes) many.set(at(one.moment), (many.get(at(one.moment)) ?? 0) + 1);
  const most = Math.max(1, ...many.values());
  const wide = last - first + 1;
  const bars = [...many].map(([when, number]) => {
    const said = `${on(day, when * DAY)}: ${count(number, "change")}`;
    return drawn("a", { href: `#day-${when}`, "aria-label": said }, drawn("title", {}, said),
      drawn("rect", { class: "space", x: when - first, y: 0, width: 1, height: 100 }),
      drawn("rect", { x: when - first + 0.1, y: 100 - (number / most) * 100, width: 0.8, height: (number / most) * 100 }));
  });
  return make("figure", { class: "year" },
    drawn("svg", { viewBox: `0 0 ${wide} 100`, preserveAspectRatio: "none", role: "group", "aria-label": "Changes on each day" }, ...bars,
      drawn("line", { x1: 0, x2: wide, y1: 100, y2: 100 })),
    make("figcaption", {}, make("span", {}, on(day, first * DAY)), make("span", {}, `up to ${count(most, "change")} a day`), make("span", {}, on(day, last * DAY))));
}

function log(all, changes) {
  const groups = [];
  for (const one of changes) {
    const when = at(one.moment);
    if (groups.at(-1)?.when !== when) groups.push({ when, some: new Map() });
    const { some } = groups.at(-1);
    some.set(one.netuid, [...(some.get(one.netuid) ?? []), one]);
  }
  const names = new Map(all.subnets.map((one) => [one.netuid, one]));
  const sections = groups.map(({ when, some }) => make("section", { class: "day", id: `day-${when}` },
    make("h2", {}, on(long, when * DAY)),
    ...[...some].map(([netuid, mine]) => make("article", { class: "entry" },
      make("h3", {}, make("span", { class: "number" }, String(netuid)), make("span", { class: "title" }, link({ subnets: netuid }, title(names.get(netuid))))),
      moves(all, mine)))));
  const cut = groups.filter(({ when }) => when > at(all.moment) - OPEN).length || Math.min(3, groups.length);
  const rest = sections.slice(cut);
  return [...sections.slice(0, cut), rest.length ? make("details", { class: "further" }, make("summary", {}, "The days before"), ...rest) : null];
}

function board(all) {
  const place = make("div", {});
  const recent = all.changes.filter((one) => one.moment > all.moment - 7 * DAY);
  const show = (whom) => {
    const some = all.changes.filter((one) => matters(all.rules[one.rule], whom));
    place.replaceChildren(...(some.length ? [days(all, some), ...log(all, some).filter(Boolean)] : [make("p", {}, "No such rule was changed.")]));
  };
  const asked = new URLSearchParams(location.search).get("for");
  const start = WHOM.some(([whom]) => whom === asked) ? asked : "all";
  const choice = make("fieldset", { class: "whom" }, make("legend", {}, "Changes that matter to"),
    make("div", {}, ...WHOM.map(([whom, words]) => {
      const one = make("input", { type: "radio", name: "whom", value: whom });
      one.checked = whom === start;
      one.addEventListener("change", () => {
        history.replaceState(null, "", whom === "all" ? location.pathname : `?for=${whom}`);
        show(whom);
      });
      return make("label", {}, one, words);
    })));
  place.addEventListener("click", (event) => {
    const target = event.target.closest?.(".year a");
    if (target) open(target.getAttribute("href"));
  });
  show(start);
  const said = recent.length
    ? `In the last 7 days rules were changed ${recent.length === 1 ? "once" : `${recent.length} times`}, on ${new Set(recent.map((one) => one.netuid)).size} of ${count(all.subnets.length, "subnet")}. The chain sends nobody a message.`
    : `In the last 7 days no rule was changed on ${count(all.subnets.length, "subnet")}.`;
  return [said, [make("section", {}, choice, place)]];
}

/** A day in the folded part can be the aim of a link. */
function open(hash) {
  const fold = /^#day-\d+$/.test(hash) ? document.querySelector(hash)?.closest("details") : null;
  if (fold) fold.open = true;
}

function shares(values, here, all) {
  const total = all.subnets.length;
  let from = 0;
  return drawn("svg", { viewBox: `0 0 ${total} 10`, preserveAspectRatio: "none", "aria-hidden": "true" }, ...values.map(([words, number], index) => {
    const part = drawn("rect", { x: from + (from ? 0.3 : 0), y: 0, width: Math.max(0.5, number - 0.3), height: 10, ...(index === here ? { class: "here" } : {}) }, drawn("title", {}, `${words}: ${count(number, "subnet")}`));
    from += number;
    return part;
  }));
}

const table = (heads, rows) => make("div", { class: "book" }, make("table", {}, make("thead", {}, make("tr", {}, ...heads.map((words) => make("th", { scope: "col" }, words)))), make("tbody", {}, ...rows)));

function subnet(one, all) {
  const some = all.changes.filter((change) => change.netuid === one.netuid);
  const since = on(day, all.moment - (all.block - all.first) * 12);
  const row = (rule, index) => {
    const here = one.here[index];
    const [[most, number]] = rule.values;
    const [words, same] = rule.values[here];
    const own = address(words) || (words !== most && same !== number);
    const others = address(words) ? "" : words === most ? `the same on ${same} of ${all.subnets.length}` : same === number ? `the same on ${same}, as many have ${most}` : `${most} on ${number}, the same on ${same}`;
    return make("tr", {},
      make("th", { scope: "row" }, address(words) ? rule.name : link({ rule: rule.item }, rule.name), make("p", {}, `${rule.means}${rule.root ? " An owner cannot set it directly." : ""} `, make("code", {}, literal(rule.item)))),
      make("td", { class: own && !address(words) ? "own" : "" }, words),
      make("td", {}, others, address(words) ? "" : shares(rule.values, here, all)));
  };
  return make("section", { class: "rulebook", id: `subnet-${one.netuid}` },
    make("h2", {}, `Subnet ${one.netuid}, `, title(one)),
    make("h3", {}, `Changed since ${since}`),
    some.length ? moves(all, some, true) : make("p", {}, "Nothing."),
    ...GROUPS.flatMap(([whom, words]) => [make("h3", {}, words),
      table(["Rule", "Here", `On the ${all.subnets.length} subnets`], all.rules.map((rule, index) => (rule.for === whom ? row(rule, index) : null)).filter(Boolean))]));
}

function mine(all, numbers) {
  const found = all.subnets.filter((one) => numbers.includes(one.netuid));
  const missing = numbers.filter((number) => !found.some((one) => one.netuid === number));
  const said = [found.length === 1 ? `The rules of subnet ${found[0].netuid}. Bold is another value than the most frequent one.` : found.length ? `The rules of ${count(found.length, "subnet")}. Bold is another value than the most frequent one.` : "", missing.length ? `Not on this page: ${missing.join(", ")}.` : ""];
  return [said.filter(Boolean).join(" "), [...found.map((one) => subnet(one, all)), elsewhere(found.map((one) => one.netuid), "rules.html"), make("p", {}, link({}, "Show the changes of all subnets"))]];
}

function single(all, item) {
  const index = all.rules.findIndex((one) => one.item === item);
  if (index < 0) return [`There is no rule "${item}" on this page.`, [make("p", {}, link({}, "Show the changes of all subnets"))]];
  const rule = all.rules[index];
  const some = all.changes.filter((one) => one.rule === index);
  const names = new Map(all.subnets.map((one) => [one.netuid, one]));
  const rows = rule.values.map(([words, number], place) => make("tr", {},
    make("th", { scope: "row" }, words),
    make("td", {}, count(number, "subnet"), shares(rule.values, place, all)),
    make("td", {}, make("span", { class: "which" }, ...all.subnets.filter((one) => one.here[index] === place).map((one) => make("a", { href: `?subnets=${one.netuid}`, title: title(one) }, String(one.netuid)))))));
  return [`${rule.name}. ${rule.means}${rule.root ? " An owner cannot set it directly." : ""}`, [
    make("section", { class: "rulebook" }, make("h2", {}, rule.name), make("p", {}, "On the chain: ", make("code", {}, literal(rule.item))), table(["Value", "How many", "Which"], rows),
      make("h3", {}, `Changed since ${on(day, all.moment - (all.block - all.first) * 12)}`),
      some.length
        ? make("dl", { class: "moves" }, ...some.map((one) => make("div", {}, make("dt", {}, `${on(minute, one.moment)}, block ${one.block.toLocaleString("en")}`),
          make("dd", {}, link({ subnets: one.netuid }, `${one.netuid}, `, title(names.get(one.netuid))), ": ", ...moved(one)))))
        : make("p", {}, "Nobody has changed it.")),
    make("p", {}, link({}, "Show the changes of all subnets"))]];
}

const summary = document.querySelector("#summary");
try {
  const answer = await fetch("rules.json", { cache: "no-cache" });
  if (!answer.ok) throw new Error(`the server answered ${answer.status}`);
  const all = JSON.parse((await answer.text()).replaceAll(" %", "\u00a0%"));
  const query = new URLSearchParams(location.search);
  const numbers = [...new Set(((query.get("subnets") ?? "").match(/\d+/g) ?? []).map(Number))];
  const rule = query.get("rule");
  const [text, parts] = numbers.length ? mine(all, numbers) : rule ? single(all, rule) : board(all);
  document.querySelector("#numbers").value = numbers.join(", ");
  const choice = document.querySelector("#rule");
  for (const [whom, words] of GROUPS) {
    choice.append(make("optgroup", { label: words }, ...all.rules.filter((one) => one.for === whom && !address(one.values[0][0])).map((one) => make("option", { value: one.item }, one.name))));
  }
  if (rule) choice.value = rule;
  if (all.left_out) document.querySelector("#left-out").replaceChildren(word(`${count(all.left_out, "subnet")} connected with the contest that this tool takes part in ${all.left_out === 1 ? "is" : "are"} left out.`));
  summary.replaceChildren(word(text), make("br"), make("span", { class: "quiet" }, `Read at block ${all.block.toLocaleString("en")}, ${on(minute, all.moment)} UTC.`));
  document.querySelector("#board").replaceChildren(...parts.filter(Boolean));
  open(location.hash);
  if (location.hash) document.querySelector(/^#(day|subnet)-\d+$/.test(location.hash) ? location.hash : "#board")?.scrollIntoView();
} catch (error) {
  summary.replaceChildren(word(`The page's data could not be loaded (${error.message}). Load the page again, or ask the chain yourself with the command below.`));
}
