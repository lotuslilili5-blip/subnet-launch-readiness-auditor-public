// What the pages about the chain share. Text goes in as text, never as markup.

/** Another language stands in here before a page's own script runs: a piece of text or a link of ours in, its own out. */
export const language = { say: (text) => text, to: (link) => link };
const SPOKEN = new Set(["title", "aria-label", "data-head", "placeholder", "label"]);

// Data supplied by a subnet, e.g. an account called "Owner", is never UI copy.
export const literal = (value) => document.createTextNode(value);

function mark(node, name, value) {
  if (value instanceof Text) return value.data;
  if (name === "href") return language.to(value);
  return SPOKEN.has(name) ? language.say(value, () => node.setAttribute("lang", "en")) : value;
}

export function word(part, parent) {
  if (typeof part !== "string") return part;
  let unknown = false;
  const text = language.say(part, () => { unknown = true; });
  if (!unknown) return text;
  if (parent instanceof SVGElement || parent instanceof HTMLOptionElement) {
    parent.setAttribute("lang", "en");
    return text;
  }
  const original = document.createElement("span");
  original.lang = "en";
  original.textContent = text;
  return original;
}

// Translate before splitting emphasis, code or a link. Neither the input nor the translation is HTML.
export function marked(text, tag = "strong", marks = {}) {
  const fragment = document.createDocumentFragment();
  let unknown = false;
  const words = language.say(text, () => { unknown = true; });
  const pieces = tag === "a" ? words.split(/\[([^\]]+)\]/) : words.split(tag === "code" ? "`" : "**");
  pieces.forEach((piece, index) => {
    if (index % 2 === 0) fragment.append(piece);
    else fragment.append(make(tag, marks, literal(piece)));
  });
  return unknown ? make("span", { lang: "en" }, fragment) : fragment;
}

export function percent(share) {
  if (share == null) return "unknown";
  if (share > 0 && share < 0.0001) return "under 0.01\u00a0%";
  if (share > 0.9999 && share < 1) return "over 99.99\u00a0%";
  const nearEnd = (share > 0 && share < 0.01) || (share > 0.99 && share < 1);
  return (nearEnd ? Number((100 * share).toFixed(2)) : Math.round(100 * share)) + "\u00a0%";
}
export const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
export const minute = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
export const on = (format, seconds) => format.format(new Date(seconds * 1000));
/** To the next even one from the middle between two, as Python rounds. */
const even = (value) => (value % 1 === 0.5 ? 2 * Math.round(value / 2) : Math.round(value));
/** A part of a whole, never nothing for something, nor all for less than all: auditor/newcomers.py has the same. */
export function share(some, all) {
  if (!some || some === all) return `${some ? 100 : 0}\u00a0%`;
  return `${some / all < 0.005 ? "under " : ""}${Math.min(99, Math.max(1, even((100 * some) / all)))}\u00a0%`;
}
/** How long so many blocks take: auditor/rulebook.py has the same. */
export function length(blocks) {
  const seconds = blocks * 12;
  const [size, name] = seconds < 60 ? [1, "seconds"] : seconds < 7_200 ? [60, "minutes"] : seconds < 172_800 ? [3_600, "hours"] : [86_400, "days"];
  const long = seconds / size;
  if (name !== "days") return `${even(long)} ${name}`;
  const middle = Number.isInteger(4 * long) && !Number.isInteger(2 * long); // .25 or .75
  return `${(middle ? even(10 * long) / 10 : long).toFixed(1).replace(/\.0$/, "")} ${name}`;
}
export const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;

export function make(tag, marks = {}, ...inside) {
  const one = document.createElement(tag);
  for (const [name, value] of Object.entries(marks)) one.setAttribute(name, mark(one, name, value));
  one.append(...inside.filter((part) => part !== null).map((part) => word(part, one)));
  return one;
}

export function drawn(name, marks, ...inside) {
  const part = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(marks)) part.setAttribute(key, mark(part, key, value));
  part.append(...inside.map((value) => word(value, part)));
  return part;
}

const PAGES = { "bulletin.html": "rewards held back", "validators.html": "who decides the pay", "rules.html": "which rules were changed", "newcomers.html": "what became of new miners" };

/** The same subnets on the other pages. */
export function elsewhere(numbers, here = "") {
  if (!numbers.length) return null;
  const links = Object.entries(PAGES).filter(([page]) => page !== here).map(([page, words]) => make("a", { href: `${page}?subnets=${numbers.join(",")}` }, words));
  return make("p", { class: "elsewhere" }, `More about ${numbers.length === 1 ? `subnet ${numbers[0]}` : "these subnets"}: `, ...links.flatMap((one, index) => (index ? [", ", one] : [one])), ".");
}

// The Chinese edition of this page is asked for the same subnets.
const chinese = globalThis.document?.querySelector('[hreflang="zh-Hans"][href$=".zh.html"]');
const alike = () => Object.assign(chinese, { search: location.search, hash: location.hash });
if (chinese) {
  alike();
  chinese.addEventListener("click", alike);
}
