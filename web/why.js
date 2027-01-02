/** Why a miner's pay changed: Python in a worker asks the chain and works it out, this shows it. */
import { literal, word, drawn, make, marked, on, minute } from "./dom.js";

const [form, netuid, miner, days, status, problem, page] = ["ask-why", "netuid", "miner", "days", "status", "problem", "result"].map((id) => document.getElementById(id));
let worker; // Python takes seconds to start, so it is kept for the next question
let asked = 0;

/** Three digits that count. */
const few = (value) => (value === 0 ? "0" : Math.abs(value) < 1e-6 ? "almost 0" : Number(value.toPrecision(3)).toLocaleString("en", { maximumFractionDigits: 9 }));
const signed = (value) => `${Math.abs(value) < 1e-6 ? "" : value > 0 ? "+" : "−"}${few(Math.abs(value))}`;
const part = (share) => (share === null ? "none was paid" : share === 0 ? "0\u00a0%" : share < 0.00001 ? "under 0.001\u00a0%" : `${Number((100 * share).toPrecision(3))}\u00a0%`);
const short = (address) => `${address.slice(0, 6)}…${address.slice(-4)}`;
const when = (one) => `${on(minute, Date.parse(one.time.replace(" UTC", "Z").replace(" ", "T")) / 1000)} UTC`;

function answer(task) {
  const mine = (worker ??= new Worker("worker.js", { type: "module" }));
  return new Promise((resolve, reject) => {
    const end = (why) => {
      mine.terminate();
      if (worker === mine) worker = undefined;
      reject(new Error(why));
    };
    mine.onerror = (event) => (event.preventDefault?.(), end(event.message || "no worker"));
    mine.onmessage = ({ data }) => {
      if (data.step) status.replaceChildren(word(data.step === "python" ? "Starting Python in this tab…" : `Reading the chain… ${data.count ? `${data.count} answers` : ""}`));
      else if (data.answer) resolve(JSON.parse(data.answer));
      else if (data.refused) reject(Object.assign(new Error(data.refused), { known: true }));
      else end(data.failed);
    };
    mine.postMessage({ pay: JSON.stringify(task) });
  });
}

/** The bars: then, what the two sources added or took away, now. Without the sources where the two cannot be compared. */
function way({ then, now, ...found }) {
  const split = found.alpha_a_day_by_what_all_get !== null;
  const middle = split ? then.alpha_a_day + found.alpha_a_day_by_what_all_get : 0;
  const most = 1.02 * Math.max(then.alpha_a_day, now.alpha_a_day, middle);
  const bar = (from, to, kind) => drawn("svg", { viewBox: "0 0 1000 10", preserveAspectRatio: "none", "aria-hidden": "true", class: kind }, drawn("rect", { x: (1000 * Math.min(from, to)) / most, y: 0, width: Math.max(from === to ? 0 : 2, (1000 * Math.abs(to - from)) / most), height: 10 }));
  const row = (words, from, to, value, kind, small = "") => make("div", { class: kind }, make("dt", {}, words), make("dd", { class: "drawn" }, bar(from, to, kind)), make("dd", {}, value, small ? make("small", {}, small) : ""));
  const tao = (one) => `${few(one.alpha_a_day * one.tao_for_an_alpha)} TAO`;
  return make("dl", { class: "way" },
    row(`Then, ${when(then)}`, 0, then.alpha_a_day, `${few(then.alpha_a_day)} alpha a day`, "end", tao(then)),
    ...(split
      ? [row("What all miners get changed", then.alpha_a_day, middle, signed(found.alpha_a_day_by_what_all_get), "part"),
        row("Its part of that changed", middle, now.alpha_a_day, signed(found.alpha_a_day_by_its_part), "part", `${part(then.part)} → ${part(now.part)}`)]
      : []),
    row(`Now, ${when(now)}`, 0, now.alpha_a_day, `${few(now.alpha_a_day)} alpha a day`, "end", tao(now)));
}

function scores(found) {
  const title = make("h3", {}, "Whose scores moved its part");
  if (!found.same_place) return [title, make("p", {}, "Not compared, as it is not known to have held one and the same place with both payouts.")];
  if (found.part_by_the_scores === null) return [title, make("p", {}, "Not compared, as no miner got anything with one of the two payouts.")];
  if (!found.scores.length) return [title, make("p", {}, "Not said: what this tool works out from the scores is not what the chain wrote down, or the chain wrote down no pay.")];
  const now = found.part_by_the_scores;
  const some = found.scores.filter((one) => Math.abs(one.part_had_it_scored_as_then - now) >= Math.max(0.000005, now / 200));
  const together = found.together ? make("p", {}, "No account did this alone: several changed their scores, and it took them together. A score counts only as far as validators with about half of the power back it.") : null;
  if (!some.length) return [title, together ?? make("p", {}, "No account's new scores made a difference that counts.")];
  const heads = ["Account", "Its scoring power", "Of its scores, this miner gets", "Had it scored as then, the miner's part would be"];
  const gave = (share) => (share === null ? "none given" : part(share));
  const rows = some.slice(0, 6).map((one) => make("tr", {},
    make("th", { scope: "row" }, one.owner ? "The subnet's owner" : one.name ? literal(one.name) : make("code", { title: literal(one.account) }, literal(short(one.account)))),
    ...[part(one.power), `${gave(one.gave_then)} → ${gave(one.gave_now)}`, part(one.part_had_it_scored_as_then)].map((text, index) => make("td", { "data-head": heads[index + 1] }, text))));
  return [title,
    make("p", {}, `Each line is the payout worked out once more, with the earlier scores of this one account and everything else as it is now. The miner's part now is ${part(now)}.`),
    make("div", { class: "who" }, make("table", {}, make("thead", {}, make("tr", {}, ...heads.map((words) => make("th", { scope: "col" }, words)))), make("tbody", {}, ...rows))),
    some.length > 6 ? make("p", {}, `${some.length - 6} more, each with a smaller effect.`) : null,
    together];
}

/** The line of those who have to go when somebody comes, then and now: who gets nothing, which places got somebody new since, and
 * the miner. A mark above the line shows the miner's place, so that it hides none beside it. */
function line({ then, now }) {
  if (!then.position && !now.position) return null;
  const others = then.lost_since.filter((place) => place !== then.position);
  const row = (words, one, lost) => {
    const wide = 1000 / one.length;
    const at = (kind, place, least, y, height) => {
      const width = Math.max(wide, least);
      return drawn("rect", { class: kind, x: Math.max(0, Math.min(wide * (place - 0.5) - width / 2, 1000 - width)), y, width, height });
    };
    return make("div", {},
      make("dt", {}, `${words}, ${when(one)}`),
      make("dd", { class: "drawn" }, one.length ? drawn("svg", { viewBox: "0 0 1000 14", preserveAspectRatio: "none", "aria-hidden": "true" },
        drawn("rect", { class: "paid", x: 0, y: 4, width: 1000, height: 10 }),
        ...(one.without_pay ? [drawn("rect", { class: "unpaid", x: 0, y: 4, width: wide * one.without_pay, height: 10 })] : []),
        ...lost.map((place) => at("lost", place, 2, 4, 10)),
        ...(one.position ? [at("me", one.position, 2, 4, 10), at("me", one.position, 10, 0, 3)] : [])) : null),
      make("dd", {}, one.position ? `position ${one.position.toLocaleString("en")} of ${one.length.toLocaleString("en")}` : one.protected ? "protected" : "not in the line"));
  };
  const key = (kind, words, shown = true) => (shown ? [make("li", {}, make("span", { class: kind }), words)] : []);
  return make("figure", {},
    make("dl", { class: "line" }, row("Then", then, others), row("Now", now, [])),
    make("figcaption", {}, make("p", {}, "Who goes first stands on the left."),
      make("ul", {}, ...key("me", "this miner"), ...key("lost", "has lost its place since", others.length > 0), ...key("unpaid", "got nothing with the last payout", then.without_pay + now.without_pay > 0),
        ...key("paid", "was paid", then.length + now.length > then.without_pay + now.without_pay))));
}

function danger(place) {
  const [first, ...more] = place.said;
  return [make("h3", {}, "Is its place in danger?"), make("p", { class: "lead" }, marked(first, "code")), ...more.map((words) => make("p", {}, words)), line(place), make("p", { class: "quiet" }, place.rule)];
}

function show(found) {
  const [first, ...more] = found.said;
  const paid = found.then.rao_of_alpha || found.now.rao_of_alpha;
  const lasting = new URLSearchParams({ netuid: found.netuid, miner: found.hotkey, from: found.place.then.block, to: found.place.now.block });
  const title = make("h2", { tabindex: "-1" }, first);
  page.replaceChildren(make("section", {}, ...[
    title,
    make("p", { class: "quiet" }, `${found.name ? `${found.name}. ` : ""}The payouts at block ${found.then.block.toLocaleString("en")} and block ${found.now.block.toLocaleString("en")}. Hotkey `, make("code", {}, literal(found.hotkey)), ". ", make("a", { href: `?${lasting}` }, "Link to this comparison")),
    ...more.map((words) => make("p", {}, marked(words, "code"))),
    ...(paid ? [way(found)] : []),
    ...danger(found.place),
    ...(paid ? scores(found) : []),
    make("h3", {}, "Rules that were changed in between"),
    found.rules_changed.length
      ? make("ul", {}, ...found.rules_changed.slice(0, 8).map((one) => make("li", {}, `${when(one)}, block ${one.block.toLocaleString("en")}. `, make("strong", {}, `${one.name}: `), `${one.before} → ${one.after}`)))
      : make("p", {}, "None."),
  ].filter(Boolean)));
  title.focus();
}

async function ask(task) {
  const mine = ++asked;
  page.replaceChildren();
  problem.hidden = true;
  status.hidden = false;
  try {
    const found = await answer(task);
    if (mine === asked) show(found);
  } catch (error) {
    if (mine !== asked) return;
    problem.replaceChildren(make("p", {}, error.known ? error.message : `This stopped with an error (${error.message}).`));
    problem.hidden = false;
  } finally {
    if (mine === asked) status.hidden = true;
  }
}

function read(given) {
  const number = (name) => (/^\d{1,9}$/.test(given.get(name) ?? "") ? Number(given.get(name)) : null);
  const [subnet, who] = [number("netuid"), (given.get("miner") ?? "").trim()];
  if (!subnet || subnet > 65535 || !/^(\d{1,5}|[1-9A-HJ-NP-Za-km-z]{40,60})$/.test(who)) {
    problem.replaceChildren(make("p", {}, "Write the subnet's number, such as 105, and the miner's UID, such as 237, or the address of its hotkey."));
    problem.hidden = false;
    return;
  }
  const back = Math.min(30, Math.max(1, number("days") ?? 1));
  ask({ netuid: subnet, who, network: given.get("network") === "test" ? "test" : "finney", days: back, first: number("from"), last: number("to") });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const given = new URLSearchParams([["netuid", netuid.value.trim()], ["miner", miner.value.trim()], ["days", days.value]]);
  history.replaceState(null, "", `?${given}`);
  read(given);
});

const wanted = new URLSearchParams(location.search);
if (wanted.has("netuid")) {
  [netuid.value, miner.value] = [wanted.get("netuid"), wanted.get("miner") ?? ""];
  if ([...days.options].some((one) => one.value === wanted.get("days"))) days.value = wanted.get("days");
  read(wanted);
}
