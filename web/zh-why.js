import "./zh-place.js";
import { labelsFor, pattern, share, templates, value } from "./zh-words.js";

labelsFor({
  "Starting Python in this tab…": "正在当前标签页启动 Python…", "Reading the chain…": "正在读取链上记录…",
  "Write the subnet's number, such as 105, and the miner's UID, such as 237, or the address of its hotkey.": "请填写子网编号（如 105）和矿工位置 UID（如 237）或热钥地址。",
  "What all miners get changed": "矿工总发放量变化的影响", "Its part of that changed": "个人占比变化的影响",
  "Whose scores moved its part": "哪些账户的评分影响了个人占比？",
  "Not compared, as it is not known to have held one and the same place with both payouts.": "不能比较。无法确认两次发放期间该矿工一直持有同一个位置。",
  "Not compared, as no miner got anything with one of the two payouts.": "不能比较。其中一次发放时，所有矿工都没拿到奖励。",
  "Not said: what this tool works out from the scores is not what the chain wrote down, or the chain wrote down no pay.": "重算结果与链上记录不一致，或链上未记录发放，因此不列出账户。",
  "No account did this alone: several changed their scores, and it took them together. A score counts only as far as validators with about half of the power back it.": "多个账户变更了评分，共同影响了结果。分数只计到约半数打分权重支持的水平。",
  "No account's new scores made a difference that counts.": "没有哪个账户的新评分单独产生了显著影响。",
  "Its scoring power": "打分权重（scoring power）", "Of its scores, this miner gets": "分给这名矿工的评分比例",
  "Had it scored as then, the miner's part would be": "若仍按之前打分，矿工的占比", "The subnet's owner": "子网主人",
  "Link to this comparison": "本次对比的链接", "Rules that were changed in between": "期间变动的规则", "None.": "没有变动。",
  "none was paid": "未发放", "none given": "未评分", "almost 0": "接近 0",
  "With one of the two payouts no miner got anything.": "其中一次发放时，所有矿工都没拿到奖励。",
  "So there was nothing that this one had a part of, and what made the difference is not split into two sources.": "当时没有可分的奖励，无法计算个人占比，因此不拆分两个来源的影响。",
  "Scores from before that do not count.": "此前的评分不再有效。",
  "The chain does not say since when it has held its place, so the two payouts are not taken for those of one place.": "链上没有记录何时取得该位置，无法认定两次发放对应同一位置。",
  "The place belongs to the subnet's owner. What is given to it is burned or recycled, and paid to nobody.": "该位置属于子网主人。分给它的奖励会销毁（burned）或回收（recycled），不会发给任何人。",
  "This pay was still gathered partly before that change; the next payout shows all of it.": "本次发放仍有一部分在变动前累积，到下次发放才能看到全部影响。",
});
templates({
  "Reading the chain… {n} answers": "正在读取链上记录…已收到 $1 条回复",
  "There is no place {n} on subnet {n}.": "子网 $2 没有位置 $1。",
  "This stopped with an error ({name}).": "查询遇到错误，已停止（$1）。",
  "Then, {date} UTC": "之前，$1 UTC", "Now, {date} UTC": "现在，$1 UTC", "{amount} alpha a day": "每天 $1 alpha",
  "{date} UTC, block {n}.": "$1 UTC，区块 $2。", "{n} more, each with a smaller effect.": "另有 $1 个账户，影响更小。",
  "Each line is the payout worked out once more, with the earlier scores of this one account and everything else as it is now. The miner's part now is {p}.": "每行只把该账户的评分换回之前的值，其余条件保持不变，重新计算发放。该矿工现在的占比为 $1。",
  "The payouts at block {n} and block {n}. Hotkey": "对比区块 $1 和 $2 的发放。热钥",
  "{name}. The payouts at block {n} and block {n}. Hotkey": "$1。对比区块 $2 和 $3 的发放。热钥",
  "It took its place in block {n}, after the first of the two payouts.": "该矿工在较早的一次发放后，才在区块 $1 取得位置。",
  "In between it lost its place, UID {n}, and took it again in block {n}.": "期间该矿工失去位置 UID $1，后来在区块 $2 重新取得这个位置。",
  "In between it lost its place, UID {n}, and took another in block {n}.": "期间该矿工失去位置 UID $1，后来在区块 $2 取得另一个位置。",
  "Miner {n} of subnet {n} got nothing with either payout.": "子网 $2 的矿工 $1 在两次发放中都没拿到奖励。",
  "Miner {n} of subnet {n} took its place in block {n}, after the last payout, and has not been paid for it yet.": "子网 $2 的矿工 $1 在区块 $3 取得位置，当时最近一次发放已经过去，所以还没有收入。",
  "At that payout UID {n} belonged to another miner. To ask about that one, give its address: {name}.": "那次发放时，UID $1 属于另一名矿工。要查询那名矿工，请输入其地址 $2。",
  "This miner of subnet {n} had no place with either payout.": "子网 $1 的这名矿工在两次发放时都没有位置。",
  "This miner of subnet {n} has lost its place, UID {n}: {amount} → {amount} alpha a day.": "子网 $1 的这名矿工已失去位置 UID $2，每天 $3 → $4 alpha。",
  "Miner {n} of subnet {n} is paid now and was not before: {amount} → {amount} alpha a day.": "子网 $2 的矿工 $1 之前未获得发放，现在获得发放，每天 $3 → $4 alpha。",
  "Miner {n} of subnet {n} is not paid any more: {amount} → {amount} alpha a day.": "子网 $2 的矿工 $1 现在不再获得发放，每天 $3 → $4 alpha。",
  "Miner {n} of subnet {n} gets the same as before: {amount} alpha a day.": "子网 $2 的矿工 $1 与之前相同，每天 $3 alpha。",
  "Miner {n} of subnet {n} gets {p} less than before: {amount} → {amount} alpha a day.": "子网 $2 的矿工 $1 比之前少拿 $3，每天 $4 → $5 alpha。",
  "Miner {n} of subnet {n} gets {p} more than before: {amount} → {amount} alpha a day.": "子网 $2 的矿工 $1 比之前多拿 $3，每天 $4 → $5 alpha。",
  "Miner {n} of subnet {n} gets {n} times as much as before: {amount} → {amount} alpha a day.": "子网 $2 的矿工 $1 拿到之前的 $3 倍，每天 $4 → $5 alpha。",
});
pattern(/^(.+) → (.+)$/, (before, after) => value(before) && value(after) && value(before) + " → " + value(after));
pattern(/^(?:All miners together get ((?:(?:under|over) )?[\d.,]+)( % more than| % less than| times as much as) before|No miner gets anything any more): (.+?)\.(?: (This pay was.*))?$/,
  (n, change, reasons, rest) => {
    const how = !change ? "降为零" : change.includes("times") ? `为之前的 ${n} 倍` : `比之前${change.includes("more") ? "多" : "少"} ${share(n)} %`;
    const items = reasons.split(/ and (?=the (?:network makes|owner changed) )/).map((item) => {
      const pool = /^the owner changed the miners' part of the new alpha from (.*) to (.*)$/.exec(item);
      if (pool) return `子网主人把新发 alpha 中矿工的份额从 ${share(pool[1])} 调为 ${share(pool[2])}`;
      const minted = /^the network makes (.*) new alpha in a block, and it was (.*)$/.exec(item);
      if (minted) return `全网每个区块新发 ${minted[1]} alpha，此前为 ${minted[2]}`;
    });
    if (items.every(Boolean) && (!rest || value(rest))) return `矿工总发放量${how}。${items.join("。")}。${rest ? value(rest) : ""}`;
  });

labelsFor({
  "The chain could not be reached, or its public node wants a rest: it takes about a hundred questions in a minute from one address. Wait a minute, then ask again.": "暂时无法连接链上节点，或公共节点正在限流。同一地址每分钟约可查询一百次。请等一分钟再试。",
  "The node gave no answer that can be read.": "无法读取节点的回复。",
  "The node gave no answer that can be read: Historical work rate limit exceeded.": "历史查询已达节点限额。请稍后再试。",
  "With that the chain wiped what validators had scored for it, so whose scores moved its part cannot be told.": "链上同时清除了验证者之前给它的评分，无法判断哪些账户的评分影响了它的占比。",
});
templates({
  "{name} is neither a number nor the address of a hotkey.": "请检查输入 $1。这里需要编号或热钥地址。",
  "It lost its place, UID {n}, right after this payout, in the same block.": "这次发放刚结束，它就在同一个区块失去了名额，编号为 UID $1。",
  "No clear record of the payout of subnet {n} in block {n}.": "区块 $2 中找不到子网 $1 的明确发放记录。",
  "Subnet {n} was registered only in block {n}: there is nothing to compare.": "子网 $1 到区块 $2 才注册，暂时无法对比。",
  "The payout in block {n} was the first one of subnet {n}: over how many blocks it was gathered is not written down, so it cannot be compared.": "区块 $1 的发放是子网 $2 的第一次发放。链上没有记录累积了多少个区块，因此无法比较。",
  "There is no subnet {n} on {name}.": "$2 网络上没有子网 $1。",
  "There is only one payout up to block {n} that could be compared.": "截至区块 $1 只有一次可用的发放记录，无法比较。",
  "The subnet must be a number from {n} to {n}.": "子网编号必须是 $1 至 $2 之间的数字。",
});
