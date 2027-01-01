/** What the tool found, as a page: the map, the patch, what is left, the launch check, every place. */

import { elsewhere } from "./dom.js";

const TALLEST = 280; // of a strip on the map, in pixels
const SHORTEST = 20;
const LINE = 8; // more is not drawn for a line, so a file of two lines stays small
const COLUMNS = 120; // of a file's outline, as in job.py
const FIRST = 40; // places of one list that are shown before a button for the others

const number = (count) => count.toLocaleString("en");
export const many = (count, one, more = `${one}s`) => `${number(count)} ${count === 1 ? one : more}`;

/** An element. Text is only ever set as text, because it comes from somebody's repository. */
export function el(tag, set = {}, ...inside) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(set)) {
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...inside.flat().filter((one) => one !== undefined && one !== ""));
  return node;
}

/** A command or several, with a button that copies them. */
export function commands(text) {
  const button = el("button", { type: "button", className: "copy", textContent: "Copy" });
  button.onclick = async () => {
    const copied = await navigator.clipboard.writeText(text).then(() => true, () => false);
    if (!copied) getSelection().selectAllChildren(button.previousSibling);
    button.textContent = copied ? "Copied" : "Selected";
    setTimeout(() => (button.textContent = "Copy"), 2000);
  };
  return el("div", { className: "commands" }, el("pre", {}, el("code", { textContent: text })), button);
}

/**
 * Fill `page` with a result of job.py. `source` is where the files came from ({name, sha, time, lines, large}),
 * `patch` the address of the patch, `run` the command that writes it on the reader's own computer.
 */
export function show(page, { result, source, patch, run, title }) {
  const places = result.files.flatMap((file) => file.places);
  const left = places.filter((place) => place.state === "left").length;
  const counts = { all: places.length, left, fixed: places.length - left };
  const at = (path, line = 0, text = line ? `${path}:${line}` : path) => {
    if (!source.lines) return el("span", { className: "code", textContent: text });
    const address = path.split("/").map(encodeURIComponent).join("/");
    return el("a", { className: "code", href: source.lines + address + (line ? `#L${line}` : ""), textContent: text });
  };
  const files = every(result.files, at);
  page.replaceChildren(
    ...[
      heading(source, title),
      board(result.board, source.unasked, at),
      verdict(result, counts),
      counts.all ? map(result.files, counts, files) : undefined,
      result.change.files || result.change.new.length ? take(result.change, patch, run, title ? "example" : patchSource(source)) : undefined,
      left ? toDo(result.files, left, at) : undefined,
      notes(result.notes, source.large, at),
      launch(result.audit, at),
      counts.all ? files.section : undefined,
    ].filter(Boolean),
  );
}

function heading({ name, sha, time, lines }, title) {
  const day = time && new Date(time).toLocaleDateString("en", { day: "numeric", month: "long", year: "numeric" });
  const commit = sha && el("a", { href: lines.replace("/blob/", "/tree/"), textContent: `commit ${sha.slice(0, 7)}` });
  return el(
    "header",
    {},
    el("h2", { id: "found", tabIndex: -1, textContent: title ?? name }),
    sha ? el("p", { className: "quiet" }, title ? `${name}, ` : "", commit, day ? ` of ${day}` : "") : undefined,
  );
}

function verdict({ scanned, sdk_to: sdk, files }, { all, left, fixed }) {
  let text;
  if (!scanned) text = "There is no Python file here, so nothing that could use bittensor's Python package.";
  else if (!all) text = `No breaking place found in ${many(scanned, "Python file")} for bittensor ${sdk}.`;
  else {
    text = `${many(all, "place")} in ${many(files.length, "file")} ${all === 1 ? "breaks" : "break"} on bittensor ${sdk}. `;
    if (!left) text += all === 1 ? "The patch repairs it." : "The patch repairs all of them.";
    else if (fixed) text += `The patch repairs ${number(fixed)}; ${number(left)} ${left === 1 ? "is" : "are"} left for you.`;
    else text += "The tool cannot repair this for you. What to do stands below.";
  }
  return el("p", { className: "verdict", textContent: text });
}

/** The shortest end of each path that no other path has: a file's name, with its folder where that is needed. */
export function names(paths) {
  const ends = (path) => path.split("/").map((_, start, parts) => parts.slice(-start - 1).join("/"));
  return paths.map((path) => ends(path).find((end) => paths.filter((one) => ends(one).includes(end)).length === 1) ?? path);
}

/** Every file with breaking places is a strip, as tall as it is long; every place a mark at its line. */
function map(files, counts, list) {
  const most = Math.max(...files.map((file) => file.lines));
  const short = names(files.map((file) => file.path));
  const tip = el("div", { className: "tip", role: "tooltip", id: "tip", hidden: true });
  const strips = files.map((file, index) => {
    const share = (TALLEST - SHORTEST) * Math.sqrt(file.lines / most);
    const height = Math.round(SHORTEST + Math.min(share, LINE * file.lines));
    const marks = [...new Map(file.places.map((place) => [place.line, place])).values()].map((place) => {
      const state = file.places.some((one) => one.line === place.line && one.state === "left") ? "left" : "fixed";
      const mark = el("i", { className: state });
      mark.style.top = `${((place.line - 1) / Math.max(file.lines, 1)) * 100}%`;
      mark.style.height = `${Math.max(3, height / Math.max(file.lines, 1))}px`;
      return mark;
    });
    const sheet = el("span", { className: "sheet" }, miniature(file, height), marks);
    sheet.style.height = `${height}px`;
    const strip = el(
      "a",
      { href: `#file-${index}`, tabIndex: index ? -1 : 0, "aria-label": `${file.path}: ${amounts(file)}` },
      sheet,
      el("span", { className: "code", textContent: short[index] }),
    );
    strip.style.setProperty("--turn", index);
    strip.onclick = (event) => (event.preventDefault(), list.open(index));
    const tell = () => {
      tip.replaceChildren(el("b", { className: "code", textContent: file.path }), el("br"), amounts(file));
      tip.hidden = false;
      const box = strip.getBoundingClientRect();
      const around = tip.parentNode.getBoundingClientRect();
      const middle = box.left + box.width / 2 - around.left - tip.offsetWidth / 2;
      tip.style.left = `${Math.max(8, Math.min(middle, around.width - tip.offsetWidth - 8))}px`;
    };
    strip.onpointerenter = strip.onfocus = tell;
    strip.onpointerleave = strip.onblur = () => (tip.hidden = true);
    return strip;
  });
  const row = el("div", { className: "strips", role: "group", "aria-label": "Files with breaking places" }, strips);
  row.style.setProperty("--widest", `${Math.max(4, Math.min(14, 36 / files.length))}rem`);
  row.onkeydown = (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1, Home: -strips.length, End: strips.length }[event.key];
    const now = strips.indexOf(document.activeElement);
    if (!step || now < 0) return;
    event.preventDefault();
    const next = strips[Math.max(0, Math.min(strips.length - 1, now + step))];
    strips[now].tabIndex = -1;
    next.tabIndex = 0;
    next.focus();
  };

  const figure = el("figure", { className: "map" });
  const choice = (value, text) => {
    const input = el("input", { type: "radio", name: "state", value });
    input.onchange = () => turn(value);
    return [input, el("label", {}, input, text)];
  };
  const [before, beforeLabel] = choice("before", "As it is");
  const [after, afterLabel] = choice("after", "With the patch");
  const key = (state, text) => el("span", { className: "key" }, el("i", { className: state }), text);
  const legends = {
    before: [key("left", `${many(counts.all, "place")} that ${counts.all === 1 ? "breaks" : "break"}`)],
    after: [
      counts.fixed ? key("fixed", `${number(counts.fixed)} repaired`) : undefined,
      counts.left ? key("left", `${number(counts.left)} left for you`) : undefined,
    ],
  };
  const legend = el("span", { className: "legend" });
  let chosen = false;
  const turn = (state, byHand = true) => {
    chosen ||= byHand;
    figure.dataset.state = state;
    (state === "after" ? after : before).checked = true;
    legend.replaceChildren(...legends[state].filter(Boolean));
  };
  figure.append(
    el("div", { className: "switch" }, el("fieldset", {}, el("legend", { textContent: "Show the files" }), beforeLabel, afterLabel), legend),
    el("div", { className: "band" }, row, tip),
    el("figcaption", {
      className: "quiet",
      textContent: "Each strip is one file, drawn line by line; longer files hang lower. Choose a strip to read its places.",
    }),
  );
  if (!counts.fixed) {
    turn("before");
    figure.querySelector("fieldset").remove();
  } else if (matchMedia("(prefers-reduced-motion: reduce)").matches) turn("after");
  else {
    turn("before", false);
    new IntersectionObserver(([seen], observer) => {
      if (!seen.isIntersecting) return;
      observer.disconnect();
      setTimeout(() => chosen || turn("after", false), 1200);
    }, { threshold: 0.3 }).observe(row);
  }
  return figure;
}

const amounts = ({ places }) => {
  const left = places.filter((place) => place.state === "left").length;
  const all = many(places.length, "place");
  return left === places.length ? `${all} left for you` : left ? `${all}, ${number(left)} left for you` : `${all}, all repaired`;
};

/** A file as small as on an editor's side: one stroke for each line, from its first letter to its last. */
function miniature({ outline }, height) {
  const canvas = el("canvas", { width: COLUMNS, height: height * 2 });
  const pen = canvas.getContext("2d");
  const line = (2 * canvas.height) / outline.length;
  pen.fillStyle = "rgb(27 16 64 / 0.34)";
  for (let at = 0; at < outline.length; at += 2)
    pen.fillRect(outline[at], (at / 2) * line, outline[at + 1] - outline[at], Math.min(line * 0.62, 5));
  return canvas;
}

// The name is also part of a shell command. Keep only safe characters from the input.
export function patchSource({ name, sha }) {
  const slug = name.replace(/[^a-z0-9_-]+/gi, "-").slice(0, 80).replace(/^-+|-+$/g, "") || "local";
  return /^[0-9a-f]{40}$/i.test(sha) ? slug + "-" + sha.slice(0, 8) : slug;
}

function take({ files, added, removed, new: copies }, patch, run, source) {
  const download = "bittensor-11-" + source + ".patch";
  const folders = copies.filter((path) => path.endsWith("/bittensor_v10.py") || path === "bittensor_v10.py");
  const adds = folders.length
    ? `, and adds the adapter, which keeps bittensor 10's names on bittensor 11, as ${folders.join(" and ")}`
    : "";
  return el(
    "section",
    { className: "take" },
    el("h3", { textContent: "Take the patch" }),
    el("p", {
      textContent: files
        ? `It changes ${many(files, "file")} of yours, ${many(added, "line")} added and ${number(removed)} removed${adds}.`
        : `It changes none of your files${adds}.`,
    }),
    el("a", { className: "button", href: patch, download, textContent: "Download the patch" }),
    el("p", { textContent: "In your repository, on a new branch:" }),
    commands(`git switch -c bittensor-11\ngit apply ~/Downloads/${download}\ngit diff --stat`),
    el("p", { textContent: "Or let the command-line tool write the same change:" }),
    commands(run),
    el("p", {
      textContent: "Then install bittensor 11, run your tests, and try a test network. The patch was made by reading your code, not by running it.",
    }),
  );
}

/** What the patch leaves for the owner, one entry for one reason. */
function toDo(files, left, at) {
  const reasons = new Map();
  for (const file of files)
    for (const place of file.places) {
      if (place.state !== "left") continue;
      const key = `${place.why}\n${place.do}`;
      if (!reasons.has(key)) reasons.set(key, { ...place, found: [] });
      reasons.get(key).found.push([file.path, place]);
    }
  const entries = [...reasons.values()].map((reason) =>
    el(
      "li",
      {},
      el("p", { textContent: reason.why }),
      reason.do ? el("p", {}, el("b", { textContent: "To do: " }), advice(reason.do)) : undefined,
      rest(reason.found.map(([path, { line, code }]) => el("li", {}, at(path, line), el("code", { textContent: code })))),
    ),
  );
  return el(
    "section",
    { className: "todo" },
    el("h3", { textContent: "Left for you" }),
    el("p", { textContent: `${many(left, "place")}, ${many(entries.length, "reason")}.` }),
    el("ul", { className: "reasons" }, entries),
  );
}

/** Some advice is a sentence, some is the code to write. */
const advice = (text) => (/^use |\.$/.test(text) ? text : el("code", { textContent: text }));

/** A list that shows its first entries, and the others at a click. */
function rest(entries) {
  const list = el("ul", { className: "places" }, entries.slice(0, FIRST));
  if (entries.length <= FIRST) return list;
  const button = el("button", { type: "button", textContent: `Show all ${number(entries.length)}` });
  button.onclick = () => {
    list.append(...entries.slice(FIRST));
    button.remove();
    entries[FIRST].querySelector("a")?.focus();
  };
  return [list, button];
}

function notes(found, large = [], at) {
  const all = [...found, ...large.map((path) => ({ path, line: 0, message: "Not read: the file is too large for this page." }))];
  if (!all.length) return undefined;
  return el(
    "section",
    { className: "notes" },
    el("h3", { textContent: "Look at these, too" }),
    rest(all.map(({ path, line, message }) => el("li", {}, at(path, line), el("span", { textContent: message })))),
  );
}

const STATES = { stop: "Stops it", look: "Look", "not checked": "Not checked", ok: "Holds" };
const CALLS = {
  "NO-GO": "something here stops the launch, or lets it fail without an error.",
  "LOOK FIRST": "nothing found that stops the launch, and some points need a person.",
  GO: "nothing found that speaks against the launch.",
};

/** The code held against the subnet's settings on the chain; `unasked` says why there is none. */
function board(found, unasked, at) {
  if (unasked) return el("section", { className: "board" }, el("h3", { textContent: "On the chain" }), el("p", { textContent: unasked }));
  if (!found) return undefined;
  const { subnet, verdict: call, points, settings } = found;
  const entry = ({ id, state, title, detail, path, line, next }) =>
    el(
      "li",
      { className: "point" },
      el("span", { className: "status", textContent: STATES[state] ?? state }),
      el(
        "div",
        {},
        el("p", {}, el("b", { textContent: title }), ". ", detail),
        path ? el("p", {}, at(path, line)) : undefined,
        next && id !== "package" && id !== "audit" ? el("p", { textContent: next }) : undefined, // both stand below
      ),
    );
  const holds = points.filter((point) => point.state === "ok");
  const open = points.filter((point) => point.state !== "ok");
  const more = (text, inside) => el("details", {}, el("summary", { textContent: text }), inside);
  return el(
    "section",
    { className: "board" },
    el("h3", { textContent: `Subnet ${subnet.netuid}${subnet.name ? `, ${subnet.name}` : ""}${subnet.network === "test" ? ", on the test network" : ""}: its code and the chain` }),
    el("p", { className: "call" }, el("b", { textContent: call }), `: ${CALLS[call]}`),
    el("p", { className: "quiet", textContent: `Settings of block ${number(subnet.block)}. The code was read and not run: a GO means that nothing was found, not that the subnet works.` }),
    el("ul", { className: "checks" }, open.map(entry)),
    holds.length ? more(`${many(holds.length, "point")} ${holds.length === 1 ? "holds" : "hold"}`, el("ul", { className: "checks" }, holds.map(entry))) : undefined,
    more("What the chain says", el("dl", { className: "settings" }, settings.flatMap((one) => [el("dt", { textContent: one.name }), el("dd", { textContent: one.value })]))),
    subnet.network === "finney" ? elsewhere([subnet.netuid]) : undefined,
  );
}

const STATUS = { fail: "Failed", warn: "Warning", pass: "Passed" };

function launch({ percent, threshold, hard_fail_reasons: reasons, checks }, at) {
  const entry = ({ status, name, summary, evidence, scored }) =>
    el(
      "li",
      { className: status },
      el("span", { className: "status", textContent: STATUS[status] ?? status }),
      el(
        "div",
        {},
        el("p", {}, el("b", { textContent: name }), scored ? "" : " (not scored)", ". ", summary),
        status === "pass" || !evidence.some((one) => one.line)
          ? undefined
          : rest(evidence.filter((one) => one.line).map((one) => el("li", {}, at(one.path, one.line), el("span", { textContent: one.message })))),
      ),
    );
  const order = ["fail", "warn"];
  const open = checks.filter((check) => check.status !== "pass");
  open.sort((one, other) => order.indexOf(one.status) - order.indexOf(other.status));
  const passed = checks.filter((check) => check.status === "pass");
  const failed = reasons.map((reason) => reason.split(": ")[0]).join(" and "); // why stands with the check
  const verdict = failed
    ? `That does not pass: ${failed} failed, and no score makes up for that.`
    : `${percent >= threshold ? "That passes" : "That does not pass"}: the limit is ${threshold}.`;
  return el(
    "section",
    { className: "launch" },
    el("h3", { textContent: "Ready for launch?" }),
    el("p", {
      textContent:
        `Apart from bittensor 11, ${many(checks.length, "check")} on documentation, tests, keys, scoring and start-up give ` +
        `${percent} of 100. ${verdict}`,
    }),
    el("ul", { className: "checks" }, open.map(entry)),
    passed.length
      ? el("details", {}, el("summary", { textContent: `${many(passed.length, "check")} passed` }), el("ul", { className: "checks" }, passed.map(entry)))
      : undefined,
  );
}

/** Every place, file by file: the map as text. */
function every(files, at) {
  const entries = files.map((file, index) => {
    const row = ({ line, code, why, state }) =>
      el(
        "tr",
        { className: state },
        el("td", {}, at(file.path, line, String(line))),
        el("td", {}, el("code", { textContent: code })),
        el("td", { textContent: state === "left" ? "Left for you" : "Repaired" }),
        el("td", { textContent: why }),
      );
    const entry = el(
      "details",
      { id: `file-${index}` },
      el("summary", {}, el("span", { className: "code", textContent: file.path }), ` ${amounts(file)}`),
    );
    entry.addEventListener(
      "toggle",
      () => {
        const head = ["Line", "Code", "With the patch", "Why it breaks"].map((text) => el("th", { scope: "col", textContent: text }));
        const table = el("table", {}, el("thead", {}, el("tr", {}, head)), el("tbody", {}, file.places.map(row)));
        entry.append(el("div", { className: "table" }, table));
      },
      { once: true },
    );
    return entry;
  });
  return {
    section: el("section", { className: "every" }, el("h3", { textContent: "Every place, file by file" }), entries),
    open(index) {
      entries[index].open = true;
      entries[index].scrollIntoView();
      entries[index].querySelector("summary").focus({ preventScroll: true });
    },
  };
}
