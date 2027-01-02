// The chain's ordering at a block is conditional. Never present it as a forecast.
import { duration, labelsFor, pattern, templates } from "./zh-words.js";

labelsFor({
  "Is its place in danger?": "它的名额会被挤掉吗？",
  "Who goes first stands on the left.": "先让出名额的排在左边。",
  "protected": "在保护期内", "not in the line": "不在队伍中", "this miner": "这名矿工",
  "has lost its place since": "此后已失去名额", "got nothing with the last payout": "上次发放时没有收入",
  "was paid": "获得了发放",
  "That one got nothing with the last payout.": "排在前面的那一位上次没有拿到奖励。",
  "That one was paid with the last payout.": "排在前面的那一位上次拿到了奖励。",
  "All of these were paid with the last payout, so the next payouts decide who stands where.": "排在前面的上次都拿到了奖励，接下来的发放会决定排队顺序。",
  "None of these got anything with the last payout.": "排在前面的上次都没有拿到奖励。",
  "None of these got anything with the last payout, and neither did this miner: of those without pay, the one that came first goes first.": "上次发放时，排在前面的和这名矿工都没拿到奖励。没拿到奖励的名额中，先来的先让位。",
  "If none of these is left, the protected ones have to go.": "如果这些名额都已让出，接下来就轮到保护期内的名额。",
  "The last one of these is never taken: if no more are left, the protected ones have to go.": "链会保留其中最后一个名额。只剩这个名额时，就轮到保护期内的名额让位。",
  "If none of these is left, nobody can come.": "如果这些名额都已让出，就没有新人能再进来。",
  "The last one of these is never taken: if no more are left, nobody can come.": "链会保留其中最后一个名额。只剩这个名额时，就没有新人能再进来。",
  "The next payout can change that.": "下一次发放可能改变这个结果。",
  "This miner had a place then, too, and has this one only since.": "这名矿工当时也有名额，但现在这个是之后才取得的。",
  "It has had its place since before the first of the two payouts, but then under another hotkey: what that one got is not counted here.": "它在较早的那次发放之前就已占有这个名额，但当时用的是另一把热钥。这里没有计入那把热钥获得的奖励。",
  "It is the first to go: as the line stands now, whoever comes next gets this place.": "它排在第一位。按现在的队伍，下一个新人会拿到这个名额。",
  "Nobody can take a place now: the registration is closed.": "目前注册已关闭，没人能拿到名额。",
  "Nobody can take this place: the chain keeps it for the owner of the subnet.": "链为子网主人保留了这个名额，其他人无法取得。",
  "The order changes with each payout, and when the protection of a place ends.": "每次发放或有名额结束保护期时，队伍都会重新排序。",
  "This miner had lost its place, too, and took one again.": "这名矿工也曾失去名额，后来又取得了一个。",
  "What a place is paid as a validator counts too.": "名额作为验证者获得的奖励也算在内。",
  "Who goes is settled by a rule of the chain: of those whose protection has ended the one with the lowest pay, and of equals the one that came first.": "链上规则决定谁先让位。保护期已结束的名额中，收入最低的先让位。收入相同时，先来的先让位。",
});
templates({
  "position {n} of {n}": "排第 $1 位，共 $2 位",
  "{n} of these {n} got nothing with the last payout.": "这 $2 个名额中，有 $1 个上次没有拿到奖励。",
  "As the line stands now, whoever comes next gets UID {n}.": "按当前顺序，下一个新人会拿到编号为 UID $1 的名额。",
  "Here now is block {n} ({name}), and then is block {n} ({name}).": "当前为区块 $1（$2），之前为区块 $3（$4）。",
  "It has lost its place: at block {n} somebody else has it.": "它已失去名额。到区块 $1 时，这个名额已由别人持有。",
  "It has lost its place: the subnet went from {n} to {n} places, and at block {n} this hotkey has none of them.": "它已失去名额。子网名额从 $1 个减至 $2 个，到区块 $3 时，这把热钥没有名额。",
  "To ask about that one, ask for UID {n}.": "要查询接手的矿工，请输入 UID $1。",
  "It has lost its place: the places were numbered anew, and at block {n} this hotkey has none.": "它已失去名额。名额的编号重新排过，到区块 $1 时，这把热钥没有名额。",
  "What it is paid since is asked for with that one: {name}.": "要查询此后的收入，请用新热钥 $1。",
  "The last {n} of these are never taken: if no more are left, nobody can come.": "链会保留其中最后 $1 个名额。只剩这些名额时，就没有新人能再进来。",
  "It has no place at block {n}.": "在区块 $1，它没有名额。",
  "It is protected up to block {n}, for about {time} more.": "它受保护到区块 $1，大约还有 $2。",
  "The last {n} of these are never taken: if no more are left, the protected ones have to go.": "链会保留其中最后 $1 个名额。只剩这些名额时，就轮到保护期内的名额让位。",
  "This miner stood at position {n} of the line then, and at position {n} now.": "这名矿工当时排第 $1 位，现在排第 $2 位。",
  "This miner stood at position {n} of the line then, and is not in it now.": "这名矿工当时排第 $1 位，现在已不在队伍中。",
  "This miner stood at position {n} of the line then, as now.": "这名矿工当时和现在都排第 $1 位。",
  "This miner stood at position {n} of the line then.": "这名矿工当时排第 $1 位。",
  "This miner stood at position {n}.": "这名矿工当时排第 $1 位。",
  "UID {n} of subnet {n} has another hotkey since, and nobody took the place.": "子网 $2 的 UID $1 后来换了热钥，名额没有被别人拿走。",
  "Nobody took its place, but at block {n} UID {n} has another hotkey: a miner can move its place to a new one.": "没人拿走它的名额，但到区块 $1 时，UID $2 已换了热钥。矿工可以把名额转到新热钥上。",
});

const spared = (n) => n ? `最后 ${n} 个不受保护的名额` : "最后一个不受保护的名额";
const ahead = (n) => n ? `它前面还有 ${n} 个名额要先让出` : "它排在第一个让位";
const once = (s) => s.startsWith("Once") ? "空位占满后，" : "按目前情况，";
pattern(/^Nobody has to go now: ([\d,]+) of ([\d,]+) places (?:is|are) free\.$/,
  (free, total) => `目前没人需要让位，${total} 个名额中还空着 ${free} 个。`);
pattern(/^([\d,]+) others? (?:has|have) to go before it\.$/, (n) => ahead(n) + "。");
pattern(/^(Were it open|Once that one is taken|Once these are taken), (?:it (?:is|would be) the first to go|([\d,]+) others? (?:would have|has|have) to go before it)\.$/,
  (when, n) => (when === "Were it open" ? "如果开放注册，" : once(when)) + ahead(n) + "。");
pattern(/^But if ([\d,]+) came at once, it would go all the same: (the chain never takes the last (?:([\d,]+) )?unprotected places?, and )?then the protected ones have to go\.$/,
  (many, rule, n) => `但如果一下子来了 ${many} 个新人，它仍要让位。${rule ? "链会保留" + spared(n) + "，" : ""}接着就轮到保护期内的名额。`);
pattern(/^It is protected up to block ([\d,]+), but that does not help(?:, as no place is unprotected|: the chain never takes the last (?:([\d,]+) )?unprotected places?, and there (?:is|are) only ([\d,]+))\.$/,
  (block, n, left) => `它的保护期到区块 ${block} 为止，但这也保不住名额。` + (left ? `链会保留${spared(n)}，而现在只有 ${left} 个。` : "现在所有名额都在保护期内。"));
pattern(/^(?:After that|That can also end with block ([\d,]+), in about ([\d,]+ (?:days?|hours?|minutes?|seconds?)), when others have lost their protection):?[, ]+if nobody came before and all were paid as now, (it would be (?:one of )?the last (?:([\d,]+) )?unprotected places?, which the chain does not take|it would be the first to go|([\d,]+) others? would have to go before it)\.$/,
  (block, time, result, n, count) => {
    const start = block ? `到区块 ${block}（约 ${duration(time)}后），会有其他名额的保护期结束，结果也可能改变。` : "保护期过后，";
    const end = result.includes("unprotected") ? "它将属于链会保留的" + spared(n) : ahead(count);
    return start + "如果在此之前没有新人进来，所有人的收入也和现在一样，" + end + "。";
  });
pattern(/^(As it stands(?: now)?|Once that one is taken|Once these are taken), it keeps its place, however many come at once: (.+)\.$/,
  (when, reason) => {
    const start = once(when) + "不管一下子来多少新人，它都能保住名额。";
    if (reason === "newcomers are not protected on this subnet, and without pay they go before it")
      return start + "这个子网的新人没有保护期，没有收入的新人会先让位。";
    const match = /^(?:([\d,]+) others? (?:has|have) to go first, and )?the chain never takes the last (?:([\d,]+) )?unprotected places?, (?:of which this is one|which this is|and this is (?:it|one of them))$/.exec(reason);
    if (match) return start + (match[1] ? ahead(match[1]) + "，而且" : "") + "链会保留" + spared(match[2]) + "，它就在其中。";
  });

// Changes count distinct places. Several occupants of one UID still count once.
pattern(/^In the (minute|[\d,]+ (?:minutes?|hours?|days?|seconds?)) before, (.+)\.$/, (span, rest) => {
  const start = "此前" + (span === "minute" ? "一分钟" : " " + duration(span)) + "里，";
  if (rest === "nobody took a place") return start + "没有人新取得名额。";
  const shrink = /^the subnet went from ([\d,]+) to ([\d,]+) places(?:, and ([\d,]+) of these got somebody new)?$/.exec(rest);
  if (shrink) return start + `子网名额从 ${shrink[1]} 个减至 ${shrink[2]} 个` + (shrink[3] ? `，其中 ${shrink[3]} 个有了新人` : "") + "。";
  const changed = /^([\d,]+) places? got somebody new(?:, (?:(and|([\d,]+) of which) had been free|(and the places were numbered anew)))?$/.exec(rest);
  if (changed) return start + changed[1] + " 个名额有了新人" + (changed[3] ? `，其中 ${changed[3]} 个原本空着` : changed[2] ? (changed[1] === "1" ? "，原本空着" : "，原本都空着") : changed[4] ? "，名额的编号也重新排过" : "") + "。";
});
function outside(why) {
  if (!why) return "";
  if (why === "protected") return "，当时还在保护期内";
  const last = /^(protected or )?(?:among )?the last (?:([\d,]+) )?unprotected places?$/.exec(why);
  if (last) return "，当时" + (last[1] ? "还在保护期内或" : "") + "属于" + spared(last[2]);
}
const lost = (who) => who === "Who lost the other" ? "失去另一个名额的矿工" : "失去名额的矿工";
pattern(/^(Who lost it|Who lost the other|Those who lost them) had not stood in the line then(?:, being (.+))?\.$/,
  (who, why) => outside(why) === undefined ? undefined : lost(who) + "当时不在队伍中" + outside(why) + "。");
pattern(/^(Who lost it|Who lost the other|Those who lost them|(One|[\d,]+) of those who lost them) had stood (?:at position |(at|between) the positions )([\d,]+)(?: (to|and) ([\d,]+))? of the line then(?:, half of them among the first ([\d,]+))?(?:, and this miner at position ([\d,]+))?(?:; ([\d,]+) more had not stood in it(?:, being (.+))?)?\.$/,
  (who, count, how, first, to, last, half, me, more, why) => {
    const reason = outside(why);
    if (reason === undefined) return;
    const some = count === "One" ? "中有一人" : count ? `中有 ${count} 人` : "";
    return lost(who) + some + `当时排在第 ${first} 位` + (!last ? "" : to === "to" ? `至第 ${last} 位` : how === "at" ? `和第 ${last} 位` : `与第 ${last} 位之间`)
      + (half ? `，其中一半排在前 ${half} 位` : "") + (me ? `，这名矿工排第 ${me} 位` : "")
      + (more ? `。另有 ${more} 人当时不在队伍中${reason}` : "") + "。";
  });
