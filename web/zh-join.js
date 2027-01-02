import { labelsFor, pattern, templates, value, share, translate } from "./zh-words.js";

labelsFor({
  "by number": "按编号", "most earned back (ten or more)": "回本比例从高到低（至少十个新位置）",
  "best middle pay (five or more)": "收入中位数从高到低（至少五个位置）", "the lowest price": "注册费从低到高",
  "Of those who took a place 10 days ago or earlier": "注册已满 10 天的新位置",
  "Half had it back within": "回本位置中一半的用时", "Lost the place since": "后来失去了位置",
  "Places paid now": "目前获得发放的位置", "The middle one of these got last": "上次发放折算的日收入中位数",
  "none": "无", "nobody has had 10 days": "还没有新位置注册满 10 天",
  "miners get 0 % of the new alpha": "矿工分得新增 alpha 的 0 %",
  "what the place had cost is not known": "这个位置的注册费不清楚",
  "pay is often short here, so more may have earned it back than is seen": "这里获得奖励的持续时间短，可能整段落在两次抽查之间，实际回本的位置可能更多",
  "No place is paid now.": "目前没有位置获得发放。", "No place is taken yet.": "还没有位置被占用。",
  "No place can be bought now.": "目前不能付费注册位置。",
  "A place can be had for computing work (proof of work), too: that one costs no TAO.": "也可以用计算工作（工作量证明）取得位置，无需支付 TAO。",
  "What a miner has to do": "矿工需要做什么？", "What a place costs": "注册一个位置要多少钱？",
  "What places get today": "现在每个位置能分到多少？", "Who decides what you get": "谁决定发放？",
  "Do the rules stay as they are?": "规则最近有变吗？",
  "What a miner has to do here, and with which hardware, the chain does not say.": "链上没有说明矿工的任务和硬件要求。",
  "The owner names this code on the chain:": "子网主人在链上给出了代码地址：",
  "The owner names no repository on GitHub on the chain.": "子网主人没有在链上给出 GitHub 仓库地址。",
  "Not known: this part of the page's data could not be loaded.": "无法判断，这部分数据加载失败。",
  "Not known: this subnet is not in that part of the page's data.": "无法判断，这部分数据未收录该子网。",
  "TAO a day for each place that is paid, the best one on the left.": "每个获得发放的位置每天分到的 TAO，从左到右由高到低排列。",
  "Each line is a tenth of the one above it.": "每条水平线的数值是上一条的十分之一。",
  "The blue line is your machine.": "蓝线表示你的设备成本。",
  "A TAO must be worth more than 0 dollars.": "每枚 TAO 的美元价格必须大于 0。",
  "What does your machine cost, in dollars a day? Then it can be compared.": "请输入设备每天的美元成本，以便对照。",
  "What is a TAO worth, in dollars? Then your machine can be compared.": "请输入每枚 TAO 的美元价格，以便对照设备成本。",
  "none more than your machine costs": "没有位置的收入超过设备成本",
  "almost 0": "接近 0", "almost 0 TAO": "接近 0 TAO", "almost 0 TAO a day": "每天接近 0 TAO",
});

templates({
  "What it cost to join subnet {n}, and what it brought.": "子网 $1 的注册费和实际发放情况。",
  "What it cost to join {n} subnets, and what it brought.": "$1 个子网的注册费和实际发放情况。",
  "Those who came are followed up to block {n}.": "新位置跟踪至区块 $1。",
  "These numbers are {n} days old, of {date}: what a place costs and gets may have changed.": "数据来自 $2，距今已有 $1 天，注册费和发放情况可能已变。",
  "In the last {n} days a rule was changed once.": "过去 $1 天，规则改动过一次。",
  "In the last {n} days a rule was changed {n} times.": "过去 $1 天，规则改动过 $2 次。",
  "In the last {n} days none of the {n} rules that are compared was changed.": "过去 $1 天，对比的 $2 条规则都没有变动。",
  "All {n} changes": "查看全部 $1 次变动",
  "what the {n} places had cost is not known": "这 $1 个位置的注册费不清楚",
  "What each of the {n} places gets, from {amount} down to {amount} TAO a day": "$1 个位置的日收入，从 $2 降至 $3 TAO",
  "place {n}: {amount} TAO a day": "第 $1 个位置，每天 $2 TAO",
  "{n} more than your machine costs": "$1 个位置的收入超过设备成本",
  "“{name}” cannot be read as a number. Type it like 1200 or 12.50.": "无法把“$1”读作数字。请输入类似 1200 或 12.50 的数值。",
  "Of {n} places that miners took 10 to {n} days ago, {n} ({p}) have earned back what they had cost.": "矿工在 10 至 $2 天前注册的 $1 个位置中，$3 个（$4）已收回注册费。",
  "No miner took a place 10 to {n} days ago.": "10 至 $1 天前，没有矿工注册位置。",
  "{n} of these {n} ({p}) have lost the place since.": "这 $2 个中有 $1 个（$3）后来失去了位置。",
  "1 of these {n} ({p}) has lost the place since.": "这 $1 个中有 1 个（$2）后来失去了位置。",
  "All of these {n} have lost the place since.": "这 $1 个后来都失去了位置。",
  "Both of these have lost the place since.": "这两个后来都失去了位置。",
  "This one has lost the place since.": "后来也失去了这个位置。",
});
pattern(/^([^:]+): (.+) → (.+)$/, (name, a, b) =>
  value(name) && value(a) && value(b) && `${value(name)}：${value(a)} → ${value(b)}`);

const outcomes = new Map([
  ["earned back what the place had cost", "已收回注册费"],
  ["paid, but less than that", "获得过发放，但不足以收回注册费"],
  ["earned more than place and machine cost", "收入超过注册费和设备成本之和"],
  ["earned back the place, but not the machine", "已收回注册费，余款未超过设备成本"],
  ["paid, but less than the place had cost", "获得过发放，但不足以收回注册费"],
  ["paid, but what the place had cost is not known", "获得过发放，注册费不清楚"],
  ["with no pay observed", "在抽查中没有看到发放"],
]);
pattern(/^([\d,]+ (?:earned |paid, |with no pay ).+)$/, (list) => {
  const items = [];
  for (const entry of list.split(/, (?=\d[\d,]* )/)) {
    const [n, words] = entry.split(/ (.*)/);
    if (!outcomes.has(words)) return;
    items.push(`${n} 个位置${outcomes.get(words)}`);
  }
  return items.join("，");
});

function portion(words) {
  if (words === "this one" || words === "not even this one") return "这个位置的";
  const found = /^(none|[\d,]+) of (?:these |the )?([\d,]+)( that can be judged)?(?: \(((?:under |over )?[\d.]+\s%)\))?$/.exec(words);
  if (!found) return;
  const [, n, all, known, percent] = found;
  return (known ? "能判断的 " : "") + all + " 个位置中" +
    (n === "none" ? "没有位置" : `有 ${n} 个${percent ? "（" + share(percent) + "）" : ""}`);
}
pattern(/^(.+?) (earned the place back|earned more than place and machine cost)$/, (who, did) =>
  portion(who) && portion(who) + (did.endsWith("back") ? "回本" : "收入超过注册费和设备成本之和"));
pattern(/^([\d,.]+) dollars? a day, with a TAO at ([\d,.]+) dollars?: your machine costs ((?:almost )?[\d,.]+) TAO a day\.$/,
  (daily, price, cost) => `设备每天花费 ${daily} 美元，每枚 TAO 按 ${price} 美元折算，每天成本为 ${cost.replace("almost ", "接近 ")} TAO。`);
pattern(/^With a machine that costs ((?:almost )?[\d,.]+) TAO a day, (.+?) would have earned more than place and machine cost, for the days that (?:it|they) had the place\.$/,
  (cost, who) => portion(who) && `按设备每天花费 ${cost.replace("almost ", "接近 ")} TAO 计算，在持有位置期间，${portion(who)}收入${who === "not even this one" ? "没有" : ""}超过注册费和设备成本之和。`);
pattern(/^Of the ([\d,]+) places? that (?:is|are) paid now, (none|[\d,]+) gets? more than the machine costs(?:, ((?:almost )?[\d,.]+) TAO a day)?\.$/,
  (total, n, cost) => `目前获得发放的 ${total} 个位置中，${n === "none" ? "没有位置" : "有 " + n + " 个位置"}的收入超过设备成本${cost ? "（每天 " + cost.replace("almost ", "接近 ") + " TAO）" : ""}。`);

templates({
  "In the last {n} days no miner took a place, so nobody can tell whether it pays.": "过去 $1 天没有矿工注册位置，无法判断回本情况。",
  "In the last {n} days miners took a place, less than 10 days ago: too early to tell whether it pays.": "过去 $1 天只注册了一个位置，还未满 10 天，判断回本情况为时过早。",
  "In the last {n} days miners took {n} places, all of them less than 10 days ago: too early to tell whether it pays.": "过去 $1 天矿工注册了 $2 个位置，都还未满 10 天，判断回本情况为时过早。",
  "A miner took a place here 10 to {n} days ago.": "10 至 $1 天前，有矿工在这里注册了一个位置。",
  "**It has earned back what the place had cost**, within {time}.": "这个位置在 $1 内**收回了注册费**。",
  "It was paid, but less than the place had cost.": "这个位置获得过发放，金额低于注册费。",
  "No pay was observed for it.": "这个位置在抽查中没有看到发放。",
  "It was paid, but what the place had cost is not known.": "这个位置获得过发放，注册费不清楚。",
  "Miners took {n} places here 10 to {n} days ago, for {n} account.": "10 至 $2 天前，矿工在这里注册了 $1 个位置，都属于 $3 个账户。",
  "Miners took {n} places here 10 to {n} days ago, for {n} accounts.": "10 至 $2 天前，矿工在这里注册了 $1 个位置，分属 $3 个账户。",
  "**{n} of them ({p}) has earned back what the place had cost**, within {time}.": "其中**$1 个（$2）已收回注册费**，用时不超过 $3。",
  "**{n} of them ({p}), of {n} accounts, have earned back what the place had cost**, half of these within {time}.": "其中**$1 个（$2）已收回注册费**，分属 $3 个账户，一半在 $4 内回本。",
  "**{n} of them ({p}), all of one account, have earned back what the place had cost**, half of these within {time}.": "其中**$1 个（$2）已收回注册费**，都属于同一个账户，一半在 $3 内回本。",
  "None of them was seen to earn back what the place had cost.": "抽查中没有看到位置回本。",
  "None of the {n} that can be judged was seen to earn back what the place had cost.": "能判断的 $1 个位置中，抽查时没有看到回本的。",
  "For {n} ({p}) no pay was observed.": "$1 个位置（$2）在抽查中没有看到发放。",
  "Pay is often short here: {n} ({p}) of those who earned it back were seen paid at one sample only, and no more {time} later.": "这里获得奖励的持续时间短。回本的位置中，$1 个（$2）只在一次抽查中看到发放，$3 后就没再看到。",
  "So others will have been paid between two samples, and more of them may have earned the place back than is seen here.": "其他位置的发放可能整段落在两次抽查之间，实际回本的位置可能更多。",
  "It still has the place, and was paid at the last sample.": "位置还在，上次抽查时获得了发放。",
  "It still has the place, but was not paid at the last sample.": "位置还在，上次抽查时没看到发放。",
  "**It has lost the place since**, within {time}.": "**后来失去了位置**，持有时间不超过 $1。",
  "**All of these have lost the place since**, half of them within {time}.": "**后来都失去了位置**，一半持有时间不超过 $1。",
  "**{n} of these {n} ({p}) has lost the place since**, within {time}.": "这 $2 个中**有 $1 个（$3）后来失去了位置**，持有时间不超过 $4。",
  "**{n} of these {n} ({p}) have lost the place since**, half of these within {time}.": "这 $2 个中**有 $1 个（$3）后来失去了位置**，其中一半持有时间不超过 $4。",
  "Who wants to go on has to pay for a new one.": "想继续挖矿就要重新付费注册。",
  "The one that is still there was paid at the last sample.": "还在的那个位置上次抽查时获得了发放。",
  "The one that is still there was not paid at the last sample.": "还在的那个位置上次抽查时没看到发放。",
  "The {n} that are still there were all paid at the last sample.": "还在的 $1 个位置上次抽查时都获得了发放。",
  "Half of them had paid {amount} TAO or less for the place.": "一半位置的注册费不超过 $1 TAO。",
  "Half of them had paid nothing or next to nothing for the place.": "一半位置注册时没有付费或费用极低。",
  "A place costs nothing today.": "现在注册不收费。",
  "A place costs {amount} TAO today.": "现在的注册费是 $1 TAO。",
  "At that price this one would have earned it back.": "按现在的价格，这个位置可以回本。",
  "At that price not even this one would have earned it back.": "按现在的价格，这个位置也无法回本。",
  "At that price none of these {n} would have earned it back.": "按现在的价格，这 $1 个位置都无法回本。",
  "At that price {n} ({p}) of these {n} would have earned it back.": "按现在的价格，这 $3 个位置中有 $1 个（$2）可以回本。",
  "One place is taken, and it is **not paid as a miner now**.": "已占用一个位置，**目前没有获得矿工奖励**。",
  "One place is taken, and it is **paid as a miner now**: {amount} TAO a day, by the last payout alone.": "已占用一个位置，**目前获得矿工奖励**，仅按上次发放折算为每天 $1 TAO。",
  "Of the {n} taken places **none is paid as a miner now**.": "已占用的 $1 个位置中，**目前没有位置获得矿工奖励**。",
  "Of the {n} taken places **one is paid as a miner now**: {amount} TAO a day, by the last payout alone.": "已占用的 $1 个位置中，**目前有一个获得矿工奖励**，仅按上次发放折算为每天 $2 TAO。",
  "Of the {n} taken places **{n} are paid as miners now**, those of {n} accounts.": "已占用的 $1 个位置中，**目前有 $2 个获得矿工奖励**，分属 $3 个账户。",
  "Of the {n} taken places **{n} are paid as miners now**, all of them of one account.": "已占用的 $1 个位置中，**目前有 $2 个获得矿工奖励**，都属于同一个账户。",
  "By the last payout alone the middle one of these gets {amount} TAO a day, the best one {amount}.": "仅按上次发放折算，这些位置的日收入中位数为 $1 TAO，最高为 $2 TAO。",
  "The account that gets most has {p} of it.": "分得最多的账户占 $1。",
  "{p} of the miners' pay falls to places of the subnet's owner: the chain gives that to nobody.": "矿工奖励中有 $1 分给子网主人自己的位置，链上不向任何人发放这部分奖励。",
});
pattern(/^([\d,]+) \(((?:under |over )?[\d.]+\s%)\) (?:was|were) paid, but (less than the place had cost|what the place had cost is not known)\.$/,
  (n, p, outcome) => `${n} 个位置（${share(p)}）获得过发放，${outcome.startsWith("less") ? "金额低于注册费" : "注册费不清楚"}。`);
pattern(/^(?:All of these still have the place, and|Of the ([\d,]+) that are still there,) (all|none|one|[\d,]+) (?:was|were) paid at the last sample\.$/,
  (left, paid) => (left ? `还在的 ${left} 个位置中，` : "这些位置都还在，") + "上次抽查时" +
    (paid === "none" ? "没有看到发放。" : (paid === "all" ? "全部" : paid === "one" ? "有一个" : `有 ${paid} 个`) + "获得了发放。"));
pattern(/^(When that is taken off, the|The) middle one of all (that can be judged )?had (?:((?:almost )?[\d,.]+) TAO left for each day that it had the place|nothing left)(?:, and the best tenth ((?:almost )?[\d,.]+) TAO (?:for each day that they had it, )?or more)?\.$/,
  (deduct, known, middle, top) => (deduct === "The" ? "" : "扣除注册费后，") + (known ? "能判断的" : "全部") +
    "位置按持有期间的日均余额排序，排在中间的位置" + (middle ? `平均每天剩 ${middle.replace("almost ", "接近 ")} TAO` : "没有结余") +
    (top ? `，排在前十分之一的位置平均每天至少剩 ${top.replace("almost ", "接近 ")} TAO` : "") + "。");

// A share at the beginning of the next sentence may start with a lowercase word.
pattern(/^(.+\.) ((?:under|over) [\d.]+\s% of the miners' pay .+)$/, (first, rest) => {
  const a = translate(first), b = translate(rest);
  if (a && b) return a + b;
});
