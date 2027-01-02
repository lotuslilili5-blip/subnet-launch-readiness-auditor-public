import { account, calendar, duration, labelsFor, pattern, share, templates } from "./zh-words.js";

labelsFor({
  "Account": "账户", "Scoring power": "打分权重", "Of it lent by others": "其中由他人委托的比例",
  "Of its scores to its own neurons": "评分中分给自有节点的比例", "Counted by the chain": "链采纳的比例",
  "gives no score that counts": "没有有效评分", "The accounts that score": "参与打分的账户",
  "Day by day": "逐日记录", "and more before that": "此前还有更多记录",
  "What somebody new would need": "新账户要单独决定结果，需要多少权重？", "Who could take over the subnet": "谁能接管子网？",
  "About to get another owner": "即将更换子网主人",
  "Another account has locked so much alpha that the chain makes it the owner unless somebody locks more, or the owner has announced to move to another account.": "其他账户已锁定足够的 alpha，若无人超过它，链会将子网交给它。这里也列出已公告的账户迁移。",
  "Somebody else decides than a week ago": "与一周前相比，决定结果的账户变了", "Two daily readings or more say so.": "至少两次每日读取都显示这一变化。",
  "The others would pay other miners": "其他账户会把奖励分给不同的矿工",
  "Another account than the owner's decides alone": "由子网主人之外的一个账户说了算",
  "Its scores are the result, whatever the others say.": "这个账户的评分决定结果，其他账户的评分无法改变它。",
  "The subnet's owner decides alone": "子网主人一个账户说了算", "The same, with the owner's own validator.": "由子网主人自己的验证者决定结果。",
  "Only the strongest validator counts": "只采纳权重最高的验证者的评分", "The owner has switched the vote off.": "子网主人已关闭共同投票。",
  "Nobody decides alone": "没有账户能单独决定", "Several accounts have to agree.": "需要多个账户达成一致。",
  "No score counts yet": "尚无有效评分", "The chain pays no miner.": "链暂时没有向矿工发放奖励。",
  "No score counts yet.": "尚无有效评分。", "No score counts yet, so the chain pays no miner.": "目前没有有效评分，链暂时没有向矿工发放奖励。",
  "The others would pay the same.": "其他账户会给出相同结果。", "The others would send all of the pay elsewhere.": "其他账户会把全部奖励分给其他节点。",
  "Nobody else gives a score.": "没有其他账户打分。",
  "Nobody else gives a score, so nobody's scores can be compared with it.": "没有其他账户打分，无法对比。",
  "The owner chose that only the strongest validator counts: the owner's own.": "子网主人设置为只采纳权重最高的验证者的评分，目前就是自己的验证者。",
  "The subnet lets one validator alone decide, the one with the most power: that of the subnet's owner.": "子网只让权重最高的验证者决定结果，目前是子网主人自己的验证者。",
  "The subnet's owner gives no score that counts.": "子网主人没有有效评分。", "Then no account decides alone.": "届时没有账户能单独决定结果。",
  "All of the miners' pay goes to neurons of the subnet's owner: the chain holds it back.": "矿工奖励全部分配给子网主人的节点，链会将其全部留出，不发给矿工。",
  "Scores are sealed at first, so that nobody can copy them at once.": "评分先封存，其他人无法立即照抄。",
  "Scores can be read as soon as they are given, so that others can copy them.": "评分提交后立即可见，其他人可以照抄。",
  "The owner need not agree.": "接管无需子网主人同意。", "No account has locked alpha to take it over.": "没有账户为接管子网锁定 alpha。",
  "The subnet has two mechanisms; this is the one with most of the pay.": "该子网有两种评分机制，此处展示发放较多的那一种。",
});
templates({
  "At this refresh that was so for {n} of {n} payouts.": "此次更新核对了 $2 次发放，其中 $1 次符合这一标准。",
  "On {n} of {n} subnets one account alone decides: on {n} the subnet's owner, on {n} another one.": "$2 个子网中，$1 个由一个账户说了算。其中 $3 个由子网主人决定，$4 个由其他账户决定。",
  "On {n} it takes several together, and on {n} the owner chose that only the strongest validator counts.": "$1 个需要多个账户共同决定。另有 $2 个由子网主人设置为只采纳权重最高的验证者的评分。",
  "On {n} it takes several together.": "$1 个需要多个账户共同决定。",
  "Without the account that decides, a tenth of the pay or more would go elsewhere, now and on {n} or more days of the last week.": "去掉决定结果的账户，至少十分之一的奖励会分给其他节点。现在如此，上周也至少有 $1 天如此。",
  "It takes {n} accounts together.": "需要 $1 个账户共同决定。", "The strongest has {p}.": "最高权重为 $1。",
  "The others would send {p} of the pay elsewhere.": "其他账户会把 $1 的奖励分给其他节点。",
  "Since {date}.": "自 $1 起。", "{name} (the owner)": "$1（子网主人）",
  "One account decides alone: the subnet's owner, with {p} of the scoring power.": "子网主人一个账户说了算，打分权重为 $1。",
  "One account decides alone: {name}, which is not the subnet's owner, with {p} of the scoring power.": "一个账户说了算。$1 并非子网主人，打分权重为 $2。",
  "Without it, the other {n} accounts would pay the same.": "去掉该账户，其他 $1 个账户会给出相同结果。",
  "Without it, the other account would pay the same.": "去掉该账户，另一个账户会给出相同结果。",
  "Without it, the other {n} accounts would pay {p} of the miners' pay to other neurons.": "去掉该账户，其他 $1 个账户会把矿工奖励的 $2 分给其他节点。",
  "Without it, the other account would pay {p} of the miners' pay to other neurons.": "去掉该账户，另一个账户会把矿工奖励的 $1 分给其他节点。",
  "No account decides alone: it takes {n} together.": "没有账户能单独决定，需要 $1 个账户共同决定。",
  "With its validator scoring too, it would have {p} of the power, which is not enough to decide alone.": "如果它的验证者也参与打分，权重将为 $1，仍不足以单独决定结果。",
  "With its validator scoring too, it would have {p} of the power and decide alone.": "如果它的验证者也参与打分，权重将为 $1，足以单独决定结果。",
  "{p} of the miners' pay goes to neurons of the subnet's owner: the chain holds it back.": "矿工奖励的 $1 分给了子网主人的节点，这部分不会发给矿工。",
  "That account also scores: {name}, with {p} of the power.": "该账户 $1 也参与评分，打分权重为 $2。",
  "To decide alone against all who score now: the weight of {n} alpha.": "要在当前所有打分者中单独决定结果，需要相当于 $1 alpha 的权重。",
  "From the subnet's pool that would cost about {n} TAO, as it is now.": "按当前子网池的情况，换取这些 alpha 约需 $1 TAO。",
  "The subnet's pool holds {n}, so that much cannot be bought from it.": "子网池中只有 $1，无法从中买到这么多。",
  "On root, {n} TAO weigh as much.": "在根网上，$1 TAO 对应相同的权重。",
  "The owner has the most conviction, {p}.": "子网主人的有效锁定占比（conviction）最高，为 $1。",
  "The nearest other account, {name}, has {p}, with {p} of the subnet's alpha locked.": "最接近的账户 $1 有效占比为 $2，锁定了子网 alpha 的 $3。",
  "No other account has locked alpha to take it over; the owner has {p}.": "没有其他账户为接管子网锁定 alpha。子网主人的有效占比为 $1。",
  "{name} becomes the owner around {date}, if nothing else changes.": "如果情况不变，$1 将在 $2 前后接管子网。",
  "It has the most conviction, {p}, with {p} of the subnet's alpha locked; the owner has {p}.": "该账户有效锁定占比最高，达到 $1，锁定了子网 alpha 的 $2。子网主人的有效占比为 $3。",
  "{name}, not the owner, has the most conviction, {p}, with {p} of the subnet's alpha locked; the owner has none.": "子网主人以外的账户 $1 有效锁定占比最高，达到 $2，锁定了子网 alpha 的 $3。子网主人的有效占比为零。",
  "Conviction is alpha that is locked for a hotkey: half of it counts after {n} days, and for the owner's own hotkey all of it at once.": "为热钥（hotkey）锁定的 alpha 按时间计入有效锁定量，$1 天后计入一半。子网主人自己的热钥立即全部计入。",
  "The payout at block {n}, {date} UTC, worked out again from the scores: within the {p} tolerance for the recorded payout distribution.": "区块 $1（$2 UTC）的发放按评分重算后，与链上分配记录的差异在 $3 容差内。",
  "The payout at block {n}, {date} UTC, worked out again from the scores: not compared with the chain, as the chain wrote down no pay.": "区块 $1（$2 UTC）按评分重算。链上未记录发放，无法对比。",
});
for (const suffix of ["", "s"]) {
  templates({
    [`And {n} more account${suffix}, with less.`]: "另有 $1 个权重较低的账户。",
    [`{n} more subnet${suffix} here`]: "展开其余 $1 个子网",
    [`All of the pay goes to one account that is not the owner's, with {n} neuron${suffix}.`]: "奖励全部分给子网主人以外的一个账户，它有 $1 个节点。",
    [`The rest, {p} of the pay, goes to one account that is not the owner's, with {n} neuron${suffix}.`]: "剩余的 $1 分给子网主人以外的一个账户，它有 $2 个节点。",
    [`The rest goes to {n} accounts that are not the owner's; the largest gets {p}, with {n} neuron${suffix}.`]: "其余部分分给子网主人以外的 $1 个账户。获得最多的账户拿到 $2，有 $3 个节点。",
    [`The pay goes to {n} accounts that are not the owner's; the largest gets {p}, with {n} neuron${suffix}.`]: "奖励分给子网主人以外的 $1 个账户。获得最多的账户拿到 $2，有 $3 个节点。",
  });
}
pattern(/^The rule: (?:since|from) (\d+ [A-Za-z]+ \d+)(?: on)?, a year after its registration, the subnet goes to the account whose hotkey has the most conviction, if that is more than ([\d.]+\s%) of the subnet's alpha(?: \(now ([\d,]+)\))?\.$/,
  (date, p, now) => `从注册满一年的 ${calendar(date)} 起，热钥有效锁定量最高的账户可以接管子网，前提是超过子网 alpha 的 ${p}${now ? "（目前为 " + now + "）" : ""}。`);
// Keep spaces outside a Latin account name without touching its internal spacing.
const inlineAccount = (name) => {
  const label = account(name);
  return /^\p{Script=Han}/u.test(label) ? label : " " + label + " ";
};
pattern(/^The strongest are (.+?), with ([\d.]+\s%) of the scoring power, and (.+?), with ([\d.]+\s%)\.$/,
  (a, p, b, q) => `权重最高的两个账户是${inlineAccount(a).trimEnd()}（${p}）和${inlineAccount(b).trimEnd()}（${q}）。`);
pattern(/^If (.+) gives no new scores, its scores stop counting ([\d.]+) (hour|day|minute|second)s? from now(, and then nobody's do: the chain pays no miner)?\.$/,
  (name, n, unit, none) => `如果${inlineAccount(name)}不更新评分，现有评分将在 ${duration(n + " " + unit)}后失效。${none ? "届时将没有有效评分，链不会向矿工发放奖励。" : ""}`);
pattern(/^Then (.+) decides alone, with ((?:under |over )?[\d.]+\s%) of the power that is left\.$/, (name, p) => `届时${inlineAccount(name)}占剩余权重的 ${share(p)}，能单独决定结果。`);
function previousDecision(who) {
  if (who === "no score counted") return "之前一周没有有效评分。";
  if (who === "nobody alone") return "之前一周没有哪个账户能单独决定结果。";
  return `之前一周由${inlineAccount(who)}决定。`;
}
pattern(/^(.+?) decides now\. In the week before: (.+)\.$/, (a, b) => `现在由${inlineAccount(a)}决定。` + previousDecision(b));
pattern(/^([^:]+), ((?:under |over )?[\d.]+\s%)\.$/, (name, p) => `${account(name)}，权重 ${share(p)}。`);
// The bulletin's chart tooltip has the same shape as an account's share.
pattern(/^(\d{1,2} [A-Z][a-z]+, \d+:\d+): ((?:under |over )?[\d.]+\s%)$/, (date, p) => calendar(date) + "，" + share(p));
pattern(/^(.+): ((?:under |over )?[\d.]+\s%)$/, (name, p) => `${account(name)}，${share(p)}`);
pattern(/^Scoring power: (.+)\.$/, (list) => "打分权重为 " + list.replace(/^the owner /, "子网主人 ").replaceAll(", the owner ", "，子网主人 ").replace(/, and others$/, " 等").replace(/^nobody has any$/, "暂无") + "。");
const states = { "as now": "与现在相同", "another account": "其他账户", "nobody alone": "多个账户", "no score counted": "无有效评分", "not read": "未读取" };
pattern(/^Who decided in the last (\d+) days: (.*)\.$/, (n, list) => `过去 ${n} 天的决定权分布为 ` + list.replace(/(as now|another account|nobody alone|no score counted) on ([\d,]+) days?/g, (_, state, days) => states[state] + " " + days + " 天") + "。");
pattern(/^(\d+ [A-Za-z]+)(?: to (now|\d+ [A-Za-z]+))?: (.+)$/, (date, end, who) =>
  calendar(date) + (end ? end === "now" ? " 至今" : " 至 " + calendar(end) : "") + "，" + (states[who.toLowerCase()] ?? account(who)));

labelsFor({
  "No score counts now.": "目前没有有效评分。",
  "Nobody decides alone now.": "目前没有哪个账户能单独决定结果。",
  "The subnet lets one validator alone decide, and none has any power yet.": "子网只让一个验证者决定结果，目前还没有验证者拥有打分权重。",
  "The subnet's owner gives no score that counts, and has no validator with scoring power.": "子网主人没有有效评分，名下也没有拥有打分权重的验证者。",
});
templates({
  "It can do so since {date}.": "自 $1 起就可以这样做。",
  "It has the most conviction, {p}, with {p} of the subnet's alpha locked; the owner has none.": "该账户有效锁定占比最高，达到 $1，锁定了子网 alpha 的 $2。子网主人的有效占比为零。",
  "{name}, not the owner, has the most conviction, {p}, with {p} of the subnet's alpha locked; the owner has {p}.": "子网主人以外的账户 $1 有效锁定占比最高，达到 $2，锁定了子网 alpha 的 $3。子网主人的有效占比为 $4。",
  "The owner chose that only the strongest validator counts: {name}.": "子网主人设置为只采纳权重最高的验证者 $1 的评分。",
  "The subnet lets one validator alone decide, the one with the most power: that of {name}, which is not the subnet's owner.": "子网只让权重最高的验证者决定结果。该验证者属于 $1，账户与子网主人不同。",
  "The payout at block {n}, {date} UTC, worked out again from the scores: it does not agree with what the chain wrote down, by {p} of the pay: do not rely on what follows.": "区块 $1（$2 UTC）按评分重算的结果与链上记录相差发放总量的 $3。请勿依赖以下结果。",
  "The payout at block {n}, {date} UTC, worked out again from the scores: not compared with the chain, as the node has forgotten the last payout.": "区块 $1（$2 UTC）按评分重算。节点已不保留上一次发放记录，无法与链上记录对比。",
});
pattern(/^(.+) becomes the owner with the next payout\.$/, (name) => inlineAccount(name).trimStart() + "将在下一次发放时成为子网主人。");
pattern(/^In the week before: (.+)\.$/, previousDecision);
pattern(/^If (.+) has given no new scores since this payout, its scores have stopped counting(, and then nobody's do: the chain pays no miner)?\.$/,
  (name, none) => `如果${inlineAccount(name)}自这次发放以来没有更新评分，原有评分就已失效。${none ? "这样就没有有效评分了，链不会向矿工发放奖励。" : ""}`);
pattern(/^The owner has announced that it moves its account, and this subnet with it, to (.+?)(?:, from (\d+ [A-Za-z]+ \d+) on)?\.$/,
  (name, date) => `子网主人已宣布${date ? "从 " + calendar(date) + " 起" : ""}将账户和这个子网一并迁至${name === "another one" ? "另一个账户" : inlineAccount(name).trimEnd()}。`);
