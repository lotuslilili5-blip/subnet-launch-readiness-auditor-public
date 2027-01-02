import { labelsFor, pattern, share, templates } from "./zh-words.js";

labelsFor({
  "Subnet": "子网", "Places taken": "新注册位置", "What became of the miners": "新注册的位置后来怎么样了",
  "Median time to first observed pay": "首次观察到收入的用时中位数", "Paid at last sample": "上次抽查获得发放",
  "A place costs": "注册费用", "nobody": "没有位置获得发放", "Nobody came to": "没有新注册位置的子网有",
  "the most newcomers": "新注册位置最多", "the largest part of them paid at the last sample": "上次抽查获得发放的比例最高",
  "the largest part of them paid at least once": "至少获得一次发放的比例最高", "the earliest observed pay": "最早观察到收入",
  "the lowest price of a place": "注册费用最低",
  "The median covers only newcomers with observed pay. Daily TAO estimates use pay at the last sample and the price at query time.": "中位数只统计观察到收入的新位置。每日 TAO 按上次抽查的发放量和查询时的价格估算。",
  "No pay was observed for these newcomers.": "这些新位置都没有观察到收入。",
  "The owner has closed the registration: no place can be bought now.": "子网主人已关闭注册，暂时不能购买位置。",
  "At the last sample, none of them were paid.": "上次抽查时，这些位置都没获得发放。",
  "At the last sample, one of them was paid.": "上次抽查时，其中一个位置获得了发放。",
  "At the last sample, it was paid.": "上次抽查时，这个位置获得了发放。",
  "At the last sample, it was not paid.": "上次抽查时，这个位置没获得发放。",
  "A place costs less than one day of that.": "注册费低于按此水平发放一天的数额。",
  "In between, when all places are taken, one without pay is among the first to be pushed out.": "这段时间里，位置满了，尚未得到奖励的位置最容易被挤走。",
  "The protection may have been another one when they came, and the owner can set a longer one.": "注册时的保护期可能不同，子网主人也可以延长保护期。",
  "Pay is sampled every 12 hours.": "每 12 小时抽查一次发放记录。",
  "Payments between samples may be missed.": "两次抽查之间的发放可能漏掉。",
  "Protection uses current rules.": "保护期按当前规则显示。",
});
const fates = {
  "paid at least once": "至少获得一次发放",
  "present with no pay observed": "仍在，尚未观察到收入",
  "replaced with no pay observed": "被挤走前没有观察到收入",
};
for (const [key, label] of Object.entries(fates)) labelsFor({ [key[0].toUpperCase() + key.slice(1)]: label });
pattern(/^([\d,]+ (?:paid at least once|present with no pay observed|replaced with no pay observed)(?:, .*)?)$/, (list) => {
  const values = list.split(", ").map((item) => {
    const [n, ...words] = item.split(" ");
    const fate = fates[words.join(" ")];
    return fate ? n + " 个" + fate : null;
  });
  if (values.every(Boolean)) return values.join("，");
});
pattern(/^(not started yet|(?:under )?[\d.]+\s% (?:paid at least once|with observed pay))(?:, ((?:under )?[\d.]+\s%) replaced with no pay observed)?(?:; the miners' part is ([\d.]+\s%) now)?$/,
  (first, lost, pool) => share(first).replace("not started yet", "尚未启动").replace("paid at least once", "至少获得一次发放").replace("with observed pay", "观察到收入")
    + (lost ? `，${share(lost)} 被挤走前没有观察到收入` : "") + (pool ? `。矿工当前份额为 ${pool}` : ""));
pattern(/^On (\d+) of the ([\d,]+) subnets? where ten or more came, no newcomer pay was observed(?:; (\d+) of these (?:has|have) not been started yet)?\.$/,
  (none, total, asleep) => `在新注册位置至少有十个的 ${total} 个子网中，有 ${none} 个没有观察到新位置获得发放${asleep ? "，其中 " + asleep + " 个尚未启动" : ""}。`);
templates({
  "current protection {time}": "当前保护期 $1", "{n} of {n}": "$1 / $2", "{n} TAO a day": "每天 $1 TAO",
  "In the last {n} days miners took {n} places on {n} of {n} subnets.": "过去 $1 天，$4 个子网中有 $3 个出现新注册记录，共注册 $2 个位置。",
  "Of these newcomers {p} have been paid at least once, {p} were paid at the last sample, and {p} were replaced with no pay observed.": "其中 $1 至少获得一次发放，$2 在上次抽查时获得发放，$3 在被挤走前没有观察到收入。",
  "Read from {date} to block {n}, {date} UTC.": "从 $1 读取至区块 $2（$3 UTC）。",
  "Rules and prices read on {date} UTC.": "规则和价格读取于 $1 UTC。",
  "The newcomers of subnet {n}.": "子网 $1 的新注册位置。", "The newcomers of {n} subnets.": "$1 个子网的新注册位置。",
  "In the last {n} days no miner took a place.": "过去 $1 天没有矿工注册。",
  "In the last {n} days miners took {n} places, for {n} accounts.": "过去 $1 天，矿工为 $3 个账户注册了 $2 个位置。",
  "In the last {n} days miners took {n} places, for one account.": "过去 $1 天，矿工为一个账户注册了 $2 个位置。",
  "In the last {n} days miners took a place, for one account.": "过去 $1 天，矿工为一个账户注册了一个位置。",
  "Median time to first observed pay was {time}.": "从注册到首次观察到收入，用时中位数为 $1。",
  "First pay was observed within {time}.": "在 $1 内首次观察到收入。",
  "At the last sample, {n} ({p}) were paid.": "上次抽查时，$1 个（$2）获得发放。",
  "The owner has set the miners' part of the new alpha to {p}: miners get none of it.": "子网主人将矿工份额设为 $1，矿工分不到新发的 alpha。",
  "A place (UID) costs nothing now, and the price moves with every place that is taken.": "现在注册一个位置（UID）不收费。每次注册都会改变价格。",
  "A place (UID) costs {n} TAO now; {p} of that is not burned but locked, and only what the miner earns sets it free.": "现在注册一个位置（UID）需 $1 TAO，其中 $2 作为押金锁住，不会销毁，只能靠挖矿收入逐步解锁。",
  "The rest is not given back, and the price moves with every place that is taken.": "其余费用不退。每次注册都会改变价格。",
  "A place (UID) costs {n} TAO now; that is not given back, and the price moves with every place that is taken.": "现在注册一个位置（UID）需 $1 TAO，费用不退。每次注册都会改变价格。",
  "All {n} places are taken: whoever comes pushes out one that is no longer protected and is paid least.": "$1 个位置已满。再有注册时，保护期已过且获得奖励最少的位置会被挤走。",
  "{n} of {n} places are taken: nobody is pushed out now.": "$2 个位置已占用 $1 个，目前注册不会挤走已有位置。",
  "The middle one of the {n} newcomers that are paid gets {amount} alpha a day, worth {amount} TAO.": "获得发放的 $1 个位置中，每日发放量的中位数为 $2 alpha，约合 $3 TAO。",
  "The newcomer that is paid gets {amount} alpha a day, worth {amount} TAO.": "这个位置每天获得 $1 alpha，约合 $2 TAO。",
});
for (const plural of [false, true]) {
  const suffix = plural ? "s" : "";
  templates({
    [`{n} ({p}) ${plural ? "have" : "has"} been paid at least once.`]: "$1 个（$2）至少获得一次发放。",
    [`{n} ({p}) ${plural ? "are" : "is"} still there, with no pay observed.`]: "$1 个（$2）仍在，尚未观察到收入。",
    [`{n} ({p}) ${plural ? "were" : "was"} replaced with no pay observed.`]: "$1 个（$2）被挤走前没有观察到收入。",
    [`The place is protected for {n} block${suffix} ({time}).`]: "保护期为 $1 个区块（$2）。",
    [`A place costs as much as {n} day${suffix} of that.`]: "注册费相当于按这个数额发放 $1 天。",
    [`For {one} newcomer${suffix} the first pay was seen only after a time longer than today's protection.`]: "有 $1 个位置从注册到首次观察到发放，用时超过当前保护期。",
  });
}
