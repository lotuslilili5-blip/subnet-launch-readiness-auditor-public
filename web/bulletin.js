// The bulletin: bulletin.json, written by web/bulletin.py, as a page. Everything in it that somebody else wrote is
// shown as text, never as markup.

const percent = (share) => `${Math.round(share * 100)}\u00a0%`;
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const minute = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
const on = (format, seconds) => format.format(new Date(seconds * 1000));
const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;

function make(tag, marks = {}, ...inside) {
  const one = document.createElement(tag);
  for (const [name, value] of Object.entries(marks)) one.setAttribute(name, value);
  one.append(...inside.filter((part) => part !== null));
  return one;
}

/** Text with names of code between backticks. */
function formatted(text) {
  return text.split("`").map((part, at) => (at % 2 ? make("code", {}, part) : part));
}

const range = (one) => (percent(one.low) === percent(one.high) ? percent(one.low) : `between ${percent(one.low)} and ${percent(one.high)}`);

function pay(one) {
  return [make("p", {}, ...held(one)), make("p", { class: "quiet" }, one.paid ? `Of all its rewards now: ${one.words}.` : "It pays no rewards now."), cut(one)];
}

/** What its owner did to the split of all rewards in the last week: the miners can get less without anything held back. */
const cut = (one) => (one.cut ? make("p", {}, one.cut) : null);
const WEEK = 15; // samples

const FREE = 0.005; // less than that is shown as 0 %

function held(one) {
  const held = (share) => (share < FREE ? "Nothing held back" : `${percent(share)} held back`);
  const blink = Math.abs(one.now - one.day) >= 0.1; // the last block says something else than most of the last day
  if (one.turned) {
    const since = ` since ${on(minute, one.turned.moment)} UTC, block ${one.turned.block.toLocaleString("en")}. Before: ${range(one)}.`;
    if (!blink) return [make("strong", {}, held(one.now)), since];
    return [make("strong", {}, `${held(one.now)} at the last block read.`), ` ${held(one.day)} for most of the last day, and mostly so${since}`];
  }
  const week = one.shares.slice(-WEEK, blink ? -1 : undefined).filter((share) => share !== null);
  const [low, high] = [Math.min(...week), Math.max(...week)];
  const swing = high - low < 0.1 ? "" : `; in the last week it was ${range({ low, high })}`;
  const before = one.low === null ? " The subnet is too young to compare." : one.high - one.low < 0.1 ? ` So it was in the weeks before${blink ? `: ${range(one)}` : ""}${swing}.` : ` In the weeks before: ${range(one)}${swing}.`;
  return [make("strong", {}, `${held(one.now)}${blink ? " at the last block read" : ""}.`), blink ? ` ${held(one.day)} for most of the last day.` : "", before];
}

function strip(one, all) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const width = one.shares.length;
  svg.setAttribute("viewBox", `0 0 ${width} 100`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Held back over four weeks. ${one.low === null ? "" : `Before: ${range(one)}. `}Now: ${percent(one.now)}.`);
  const draw = (name, marks) => {
    const part = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(marks)) part.setAttribute(key, value);
    svg.append(part);
    return part;
  };
  const known = one.shares.findIndex((share) => share !== null);
  if (known > 0) draw("path", { class: "unknown", d: `M0 0H${known}V100H0Z` });
  let path = "";
  one.shares.forEach((share, at) => {
    if (share) path += `M${at} 0H${at + 1.02}V${share * 100}H${at}Z`;
  });
  draw("path", { d: path });
  const line = draw("line", { y1: 0, y2: 100, x1: 0, x2: 0, visibility: "hidden" });
  const from = make("span", {}, on(day, all.moments[0]));
  const middle = make("span", {});
  const point = (event) => {
    const box = svg.getBoundingClientRect();
    const at = Math.max(0, Math.min(width - 1, Math.floor(((event.clientX - box.left) / box.width) * width)));
    line.setAttribute("x1", at + 0.5);
    line.setAttribute("x2", at + 0.5);
    line.setAttribute("visibility", "visible");
    const share = one.shares[at];
    middle.textContent = `${on(minute, all.moments[at])}: ${share === null ? "not known" : percent(share)}`;
  };
  svg.addEventListener("pointermove", point);
  svg.addEventListener("pointerdown", point);
  svg.addEventListener("pointerleave", () => {
    line.setAttribute("visibility", "hidden");
    middle.textContent = "";
  });
  return make("figure", {}, svg, make("figcaption", {}, from, middle, make("span", {}, "now")));
}

const link = (text, address) => make("a", { href: address }, text);

function long(seconds) {
  for (const [size, name] of [[86400, "day"], [3600, "hour"], [60, "minute"]])
    if (seconds >= (name === "minute" ? size : 2 * size)) return count(Math.round(seconds / size), name);
  return "less than a minute";
}

const drawn = (name, marks) => {
  const part = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(marks)) part.setAttribute(key, value);
  return part;
};

/** Three months: what was held back above, the commits of the main branch below, and a number at each step. */
function months(found) {
  const { moments, shares, commits, steps } = found;
  const last = moments.length - 1;
  const start = moments[0];
  const end = moments[last] + (moments[last] - start) / 80; // the last reading is no moment without a width
  const place = (moment) => Math.max(0, Math.min(1000, ((moment - start) / (end - start)) * 1000));
  // what was read at one moment holds until the next, and a step begins at its block
  const begins = moments.map((moment, at) => place(steps.find((step) => step.block && step.moment > (moments[at - 1] ?? 0) && step.moment <= moment)?.moment ?? moment));
  const held = drawn("svg", { viewBox: "0 0 1000 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  const known = shares.findIndex((share) => share !== null);
  if (known > 0) held.append(drawn("path", { class: "unknown", d: `M0 0H${begins[known]}V100H0Z` }));
  held.append(drawn("path", { d: shares.map((share, at) => (share ? `M${begins[at]} 0H${(begins[at + 1] ?? 1000) + 0.3}V${share * 100}H${begins[at]}Z` : "")).join("") }));
  const work = drawn("svg", { viewBox: "0 0 1000 100", preserveAspectRatio: "none", "aria-hidden": "true", class: "work" });
  for (const speaks of [0, 1]) {
    const some = commits.filter((one) => one[1] === speaks);
    work.append(drawn("path", { class: speaks ? "speaks" : "other", d: some.map(([moment]) => `M${place(moment)} 100V${speaks ? 0 : 55}`).join("") }));
  }
  const rows = []; // where the last number of each row stands: two close to each other do not cover each other
  const flags = make("div", { class: "flags" }, ...steps.map((step, at) => {
    const flag = make("a", { href: `#subnet-${found.netuid}-step-${at + 1}`, "aria-label": `Step ${at + 1}` }, String(at + 1));
    const left = place(step.moment) / 10;
    let row = rows.findIndex((last) => left - last > 8);
    if (row < 0) row = rows.length;
    rows[row] = left;
    flag.style.left = `${left}%`;
    flag.style.setProperty("--row", row);
    return flag;
  }));
  flags.style.height = `${rows.length * 1.6 + 0.2}rem`;
  const hair = make("div", { class: "hair", hidden: "" });
  const lanes = make("div", { class: "lanes", tabindex: "0", role: "group",
    "aria-label": `Held back over ${moments.length / 2} days, and the commits. The arrow keys move through them; the steps are listed below.` }, held, work, hair);
  const now = make("p", { class: "now", "aria-live": "polite" });
  const rest = "The dark part above is what no miner gets. Below it, a commit: long where its message or a file speaks of scores, weights or pay.";
  now.textContent = rest;
  let shown = last;
  const show = (at) => {
    shown = Math.max(0, Math.min(last, at));
    hair.hidden = false;
    hair.style.left = `${place(moments[shown]) / 10}%`;
    const share = shares[shown];
    const there = commits.filter(([moment]) => moment > moments[shown] && moment <= (moments[shown + 1] ?? Infinity));
    const what = share === null ? "the chain has no note of it." : `${percent(share)} held back.`;
    const said = share === null || found.code !== "read" ? "" : there.length
      ? ` ${count(there.length, "commit")} in these 12 hours: ${there.slice(0, 2).map((one) => one[2]).join("; ")}${there.length > 2 ? " ..." : ""}`
      : " No commit in these 12 hours.";
    now.textContent = `${on(minute, moments[shown])}: ${what}${said}`;
  };
  const point = (event) => {
    const box = lanes.getBoundingClientRect();
    const moment = start + ((event.clientX - box.left) / box.width) * (end - start);
    show(moments.findLastIndex((one) => one <= moment));
  };
  lanes.addEventListener("pointermove", point);
  lanes.addEventListener("pointerdown", point);
  lanes.addEventListener("pointerleave", () => { hair.hidden = true; now.textContent = rest; });
  lanes.addEventListener("keydown", (event) => {
    const to = { ArrowLeft: shown - 1, ArrowRight: shown + 1, Home: 0, End: last }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    show(to);
  });
  const axis = make("div", { class: "axis" });
  for (const first = new Date(start * 1000); first.getTime() / 1000 < end; first.setUTCMonth(first.getUTCMonth() + 1, 1)) {
    const at = place(first.setUTCHours(0, 0, 0, 0) / 1000);
    if (at > 850) break;
    const mark = make("span", {}, on(day, first.getTime() / 1000));
    mark.style.left = `${at / 10}%`;
    if (at === 0 || at > 90) axis.append(mark);
  }
  axis.append(make("span", { class: "end" }, "now"));
  return make("figure", { class: "months" }, flags, lanes, axis, now);
}

function said(one, repository) {
  const files = one.pay.slice(0, 2).flatMap((name, at) => [at ? ", " : " (", make("code", {}, name)]);
  if (files.length) files.push(one.pay.length > 2 ? " and others)" : ")");
  return [link(one.said, `${repository}/commit/${one.id}`), make("span", { class: "quiet" }, ...files)];
}

function step(one, number, found, open) {
  const item = make("li", { id: `subnet-${found.netuid}-step-${number}`, value: number });
  const sizes = make("strong", {}, `From ${percent(one.from)} to ${percent(one.to)}`);
  const place = one.block === null
    ? ` held back between ${on(minute, one.earliest)} and ${on(minute, one.moment)} UTC`
    : ` held back at block ${one.block.toLocaleString("en")}, ${on(minute, one.moment)} UTC`;
  const more = [];
  if (one.around.length) more.push(make("p", {}, one.around.join(" ")));
  if (found.code === "read" && one.block === null) more.push(make("p", {}, "The block is not looked up yet, so that the commits before it are not known. A later refresh does that."));
  else if (found.code === "read") {
    more.push(make("p", {}, one.commits === 0 && !one.aside ? make("strong", {}, one.listed) : one.listed));
    if (one.week.length) {
      const left = one.commits - one.week.length;
      more.push(make("ul", {},
        ...one.week.map((told) => make("li", {}, `${long(one.moment - told.moment)} before: `, ...said(told, found.repository))),
        left ? make("li", {}, `and ${left} more, not listed`) : null));
    }
    if (one.next) more.push(make("p", {}, one.commits === null ? "Its first commit: " : `The next one came ${long(one.next.moment - one.moment)} later: `, ...said(one.next, found.repository)));
    else if (one.commits !== null) more.push(make("p", {}, "None came since."));
    if (one.week.length && one.old) more.push(make("p", {}, link("All changes of that week on GitHub", `${found.repository}/compare/${one.old}...${one.new}`)));
  }
  item.append(more.length ? make("details", open ? { open: "" } : {}, make("summary", {}, sizes, place), ...more) : make("p", {}, sizes, place));
  return item;
}

const OPEN = 3; // steps: the older ones are one line each until somebody asks

function history(found) {
  const all = found.steps.length;
  const list = make("ol", { class: "steps" },
    ...found.steps.map((one, at) => step(one, at + 1, found, at >= all - OPEN)).reverse());
  const drawing = months(found);
  drawing.addEventListener("click", (event) => {
    const flag = event.target.closest(".flags a");
    const asked = flag && list.querySelector(`${flag.getAttribute("href")} details`);
    if (asked) asked.open = true;
  });
  return [drawing, make("p", { class: "quiet" }, found.about),
    all ? list : make("p", { class: "steps" }, "No step of a fifth of the rewards or more that lasted."), splits(found)];
}

const NAMES = { miners: "Miners", validators: "Validators", owner: "Owner", burned: "Burned", recycled: "Recycled", others: "Credits with other subnets" };

/** What the owner set for all rewards, where that changed: a call on the chain, which no commit shows. */
function splits(found) {
  if (!found.splits.length) return null;
  const names = Object.keys(NAMES).filter((name) => found.splits.some(({ before, after }) => before[name] || after[name]));
  const cell = (before, after) => (percent(before) === percent(after) ? percent(after) : `${percent(before)} to ${percent(after)}`);
  const rows = found.splits.toReversed().map((one) => make("tr", {}, make("th", { scope: "row" }, `${on(minute, one.earliest)} to ${on(minute, one.moment)}`),
    ...names.map((name) => make("td", {}, cell(one.before[name], one.after[name])))));
  const since = found.split_since ? ` The chain has such a split only since ${on(day, found.split_since)}.` : "";
  return make("details", { class: "splits" }, make("summary", {}, `The owner changed the split of all rewards ${found.splits.length === 1 ? "once" : `${found.splits.length} times`}`),
    make("p", {}, `Somewhere between the two times: it was read every twelve hours. That is a call on the chain, and not a change of the code.${since}`),
    make("div", { class: "wide", tabindex: "0", role: "group", "aria-label": "The owner's split of all rewards" }, make("table", {},
      make("thead", {}, make("tr", {}, make("th", { scope: "col" }, "UTC"), ...names.map((name) => make("th", { scope: "col" }, NAMES[name])))), make("tbody", {}, ...rows))));
}

/** What the figure alone would hide. */
function besides(one) {
  if (!one.paid) return ", pays no rewards";
  return one.now < FREE && one.paid.miners < FREE ? ", and the miners get nothing" : "";
}

function code(one, all, open) {
  const found = one.code;
  if (!found) return [make("p", { class: "quiet" }, "The chain names no repository on GitHub for it.")];
  if (found.unread) return [make("p", { class: "quiet" }, link("Its repository", one.repository), " could not be read.")];
  if (!found.commits) return [make("p", {}, "No commit in ", link("its repository", one.repository), ` in ${all.days} days.`)];
  const touched = found.weighty ? `, ${count(found.weighty, "line")} that may touch rewards or powers` : "";
  const details = make("details", open ? { open: "" } : {}, make("summary", {}, `${count(found.commits, "commit")} in ${all.days} days${touched}`));
  details.append(make("h4", {}, "What the authors say"),
    found.said.length ? make("ul", {}, ...found.said.map((text) => make("li", {}, text))) : make("p", {}, "No message that says more than a version number."));
  for (const { title, lines, more } of found.sections) {
    const shown = lines.map(({ text, told }) => make("li", {}, ...formatted(text), told === false ? make("em", { class: "unsaid" }, " Not found in their messages, tests or changelog.") : null));
    if (more) shown.push(make("li", {}, `and ${more} more`));
    details.append(make("h4", {}, title), make("ul", {}, ...shown));
  }
  details.append(make("p", {}, link("All changes on GitHub", found.compare)));
  return [details];
}

function subnet(one, all, found = undefined) {
  const [what] = code(one, all, found !== undefined);
  const inside = what.tagName === "DETAILS";
  return make("article", { class: "subnet", id: `subnet-${one.netuid}` },
    make("h3", {}, make("span", { class: "number" }, String(one.netuid)), make("span", { class: "title" }, found === undefined ? make("a", { href: `?subnets=${one.netuid}` }, one.name || "Without a name") : one.name || "Without a name")),
    make("div", { class: "told" }, ...(found ? [make("p", {}, make("strong", {}, `${found.now}.`), ` ${found.since}`), found.paid ? make("p", {}, `Of all its rewards now: ${found.words}.`) : null, cut(one)] : pay(one)), inside ? null : what),
    ...(found ? history(found) : [strip(one, all)]),
    inside ? what : null);
}

function section(title, words, some, all) {
  return some.length ? make("section", {}, make("h2", {}, title), make("p", {}, words), ...some.map((one) => subnet(one, all))) : null;
}

function board(all) {
  const by = (size) => (a, b) => size(b) - size(a) || a.netuid - b.netuid;
  const less = all.subnets.filter((one) => one.change > 0).sort(by((one) => one.day - one.high));
  const more = all.subnets.filter((one) => one.change < 0).sort(by((one) => one.low - one.day));
  const recut = all.subnets.filter((one) => !one.change && one.recut).sort(by((one) => one.recut.before.miners - one.recut.after.miners));
  const same = all.subnets.filter((one) => !one.change && !one.recut);
  const touched = same.filter((one) => one.code?.weighty).sort(by((one) => one.code.weighty));
  const rest = same.filter((one) => !one.code?.weighty);
  const silent = less.filter((one) => one.code && one.code.commits === 0).length;
  const summary = `${count(less.length, "subnet")} ${less.length === 1 ? "holds" : "hold"} back more than before, ${more.length} less.`
    + (recut.length ? ` On ${recut.length} more, the owner changed the split of all rewards in the last week.` : "")
    + (silent ? ` In the ${silent === 1 ? "repository" : "repositories"} of ${silent} of the ${less.length}, nothing was committed in the last ${all.days} days.` : "");
  const list = make("ul", { class: "rest" }, ...rest.map((one) => make("li", {}, make("a", { href: `?subnets=${one.netuid}` }, `${one.netuid} ${one.name || "without a name"}`), ` ${percent(one.now)}${besides(one)}`)));
  return [summary, [
    section("More held back than before", "The dark part is what no miner gets.", less, all),
    section("Less held back than before", "The dark part is what no miner gets.", more, all),
    section("Another split of all rewards", "Its owner divides them in another way than a week ago. What is held back is within the range of the weeks before.", recut, all),
    section("Code that may touch rewards or powers changed", "What is held back is within the range of the weeks before.", touched, all),
    rest.length ? make("section", {}, make("h2", {}, "The others"), make("p", {}, "With the part held back now."), list) : null,
  ]];
}

async function of(netuid) {
  try {
    const answer = await fetch(`timeline/${netuid}.json`, { cache: "no-cache" });
    return answer.ok ? await answer.json() : null;
  } catch {
    return null; // the strip of four weeks is shown instead
  }
}

function alone(one) {
  if (one.change) return `Subnet ${one.netuid} changed how much it holds back.`;
  if (one.recut) return `The owner of subnet ${one.netuid} changed the split of all rewards in the last week.`;
  if (one.low === null) return `Subnet ${one.netuid} is too young to compare.`;
  return `What subnet ${one.netuid} holds back is within the range of the weeks before.`;
}

async function mine(all, numbers) {
  const found = all.subnets.filter((one) => numbers.includes(one.netuid));
  const missing = numbers.filter((number) => !found.some((one) => one.netuid === number));
  const changed = found.filter((one) => one.change).length;
  const recut = found.filter((one) => one.recut).length;
  const summary = (found.length === 1
    ? alone(found[0])
    : `Of these ${found.length} subnets, ${changed || "none"} changed how much is held back.${recut ? ` On ${recut}, the owner changed the split of all rewards in the last week.` : ""}`)
    + (missing.length ? ` Not in the bulletin: ${missing.join(", ")}.` : "");
  return [summary, [make("section", {}, ...(await Promise.all(found.map(async (one) => subnet(one, all, await of(one.netuid))))), make("p", {}, make("a", { href: "bulletin.html" }, "Show all subnets")))]];
}

const summary = document.querySelector("#summary");
try {
  const answer = await fetch("bulletin.json", { cache: "no-cache" });
  if (!answer.ok) throw new Error(`the server answered ${answer.status}`);
  const all = await answer.json();
  const asked = new URLSearchParams(location.search).get("subnets") ?? "";
  const numbers = [...new Set((asked.match(/\d+/g) ?? []).map(Number))];
  const [text, parts] = numbers.length ? await mine(all, numbers) : board(all);
  document.querySelector("#numbers").value = numbers.join(", ");
  document.querySelector("#days").textContent = all.days;
  if (all.left_out) document.querySelector("#left-out").textContent = `${count(all.left_out, "subnet")} connected with the contest that this tool takes part in ${all.left_out === 1 ? "is" : "are"} left out.`;
  summary.replaceChildren(text, make("br"), make("span", { class: "quiet" }, `Read at block ${all.block.toLocaleString("en")}, ${on(minute, all.moment)} UTC.`));
  document.querySelector("#board").replaceChildren(...parts.filter(Boolean));
} catch (error) {
  summary.textContent = `The bulletin could not be loaded (${error.message}). Load the page again, or ask the chain yourself with the command below.`;
}
