// What the pages about the chain share. Text goes in as text, never as markup.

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
export const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;

export function make(tag, marks = {}, ...inside) {
  const one = document.createElement(tag);
  for (const [name, value] of Object.entries(marks)) one.setAttribute(name, value);
  one.append(...inside.filter((part) => part !== null));
  return one;
}

export function drawn(name, marks, ...inside) {
  const part = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(marks)) part.setAttribute(key, value);
  part.append(...inside);
  return part;
}
