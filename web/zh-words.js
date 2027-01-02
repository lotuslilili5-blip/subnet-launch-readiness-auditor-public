// Match only known wording. Substitutions carry the source's text, never computed quantities.
const labels = new Map();
const patterns = [];
export function labelsFor(pairs) {
  for (const [source, target] of Object.entries(pairs)) labels.set(source, target);
}

export function pattern(expression, render) {
  patterns.push([expression, render]);
}

const units = { day: "天", hour: "小时", minute: "分钟", second: "秒", block: "个区块", "payout period": "个发放周期" };
export const duration = (s) => s.replace(/ (day|hour|minute|second|block|payout period)s?\b/g, (_, unit) => " " + units[unit]);
export const share = (s) => s.replace(/^under /, "低于 ").replace(/^over /, "超过 ");
export const account = (name) => ["the owner", "The owner", "the subnet's owner"].includes(name) ? "子网主人" : name;

const parts = {
  miners: "矿工", validators: "验证者", owner: "子网主人", burned: "销毁", recycled: "回收",
  "credits with other subnets": "其他子网的额度", "gamma of other subnets": "其他子网的 gamma",
};
for (const [key, value] of Object.entries(parts)) {
  labelsFor({ [key]: value, [key[0].toUpperCase() + key.slice(1)]: value });
}

export function split(text) {
  if (text === "by less than one percent") return "变化不到百分之一";
  const result = [];
  for (const part of text.split(", ")) {
    const found = /^([a-z ]+?) (?:from )?((?:under |over )?[\d.]+\s%)(?: to ((?:under |over )?[\d.]+\s%))?$/.exec(part);
    if (!found || !Object.hasOwn(parts, found[1])) return;
    const [, name, before, after] = found;
    result.push(parts[name] + " " + share(before) + (after ? " → " + share(after) : ""));
  }
  return result.join("，");
}

export function value(s) {
  const key = s.replaceAll("\u00a0", " ");
  if (labels.has(key)) return labels.get(key);
  if (/^(?:[+\u2212]?[\d.,]+(?:\s%| TAO)?|5\w{47}|\w{6}…\w{4}|Yuma \d+|UTC|–)$/.test(s)) return s;
  if (/^(?:under|over) [\d.]+\s%$/.test(s)) return share(s);
  if (/^[\d,.]+ (?:days?|hours?|minutes?|seconds?|payout periods?|blocks?(?: \([\d,.]+ (?:days?|hours?|minutes?|seconds?)\))?)$/.test(s)) return duration(s);
  if (/^[\d.]+ to [\d.]+$/.test(s)) return s.replace(" to ", " 至 ");
  if (/^[\d.]+\s%(?: and [\d.]+\s%)+$/.test(s)) return s.replaceAll(" and ", " 和 ");
  if (s.endsWith("%")) return split(s);
}

// Only date fields are reformatted. A name or commit title may itself contain a date.
const months = new Map();
"January February March April May June July August September October November December".split(" ").forEach((name, i) => {
  months.set(name, i + 1);
  months.set(name.slice(0, 3), i + 1);
});
months.set("Sept", 9);
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export function calendar(s) {
  const match = /^(?:([A-Z][a-z]+),? )?(\d{1,2}) ([A-Z][a-z]+)(?: (\d{4}))?(?:,? (\d+:\d+))?( UTC)?$/.exec(s);
  if (!match) return s;
  const [, weekday, day, month, year, time, zone] = match;
  if (!months.has(month) || (weekday && !weekdays.includes(weekday))) return s;
  const date = `${year ? year + " 年 " : ""}${months.get(month)} 月 ${day} 日`;
  const suffix = weekday ? `（星期${"一二三四五六日"[weekdays.indexOf(weekday)]}）` : "";
  return date + suffix + (time ? " " + time : "") + (zone || "");
}

export function translate(s) {
  const label = value(s);
  if (label !== undefined) return label;
  const date = calendar(s);
  if (date !== s) return date;
  if (s.startsWith("**") && s.endsWith("**") && !s.slice(2, -2).includes("**")) {
    const inner = translate(s.slice(2, -2));
    if (inner) return "**" + inner + "**";
  }
  for (const [expression, render] of patterns) {
    const found = expression.exec(s);
    if (found) {
      const out = render(...found.slice(1));
      if (out !== undefined) return out;
    }
  }
  // Reports can join several sentences. If one is unknown keep the entire original.
  const sentences = s.split(/(?<=\.(?:\*\*)?) (?=(?:\*\*)?[A-Z0-9])/);
  if (sentences.length > 1) {
    const results = sentences.map(translate);
    if (results.every(Boolean)) return results.join("");
  }
}

export function say(text, unknown) {
  const s = text.trim();
  if (!s) return text;
  const result = translate(s);
  if (result === undefined) {
    unknown?.();
    return text;
  }
  // Remove spaces introduced between Han characters by a translation, never
  // the original internal spacing of a quoted name or commit message.
  const copy = result.replace(/(?<=(\p{Script=Han})) +(?=(\p{Script=Han}))/gu,
    (gap, a, b) => s.includes(a + gap + b) ? gap : "");
  return text.replace(s, () => copy).replace(/^ +(?=[，。：、）])/u, "").replace(/(?<=[，。：、（]) +$/u, "");
}

// Reusable slots in exact English sentences. A slot never parses a number.
const slots = {
  n: /[\d,.]+/, p: /(?:under |over )?[\d.]+\s?%/, name: /.+?/, time: /[\d,.]+ (?:days?|hours?|minutes?|seconds?)/,
  date: /\d+ [A-Za-z]+(?: \d{4})?(?:,? \d+:\d+)?/, one: /one|a|[\d,]+/, amount: /(?:almost )?[\d,.]+/,
};
export function templates(rows) {
  for (const [source, target] of Object.entries(rows)) {
    const types = [];
    const regex = source.split(/\{(\w+)\}/).map((part, i) => {
      if (!(i % 2)) return part.replace(/[.*+?^$()|[\]\\]/g, "\\$&");
      types.push(part);
      return "(" + slots[part].source + ")";
    }).join("");
    pattern(new RegExp("^" + regex + "$"), (...args) => target.replace(/\$(\d+)/g, (_, index) => {
      const arg = args[index - 1];
      switch (types[index - 1]) {
        case "date": return calendar(arg);
        case "p": return share(arg);
        case "time": return duration(arg);
        case "one": return /^(one|a)$/.test(arg) ? "一" : arg;
        case "amount": return arg.replace("almost ", "接近 ");
        default: return arg;
      }
    }));
  }
}
