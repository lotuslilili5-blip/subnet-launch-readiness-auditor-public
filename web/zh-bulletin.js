import { calendar, labelsFor, pattern, share, split, templates, translate } from "./zh-words.js";

labelsFor({
  "More held back than before": "没有发给矿工的比例上升", "Less held back than before": "没有发给矿工的比例下降",
  "The dark part is what no miner gets.": "深色表示没有发给矿工的部分（held back）。",
  "Another split of all rewards": "奖励总额的分配方式变了",
  "Its owner divides them in another way than a week ago.": "子网主人设置的分配方式与一周前不同。",
  "What is held back is within the range of the weeks before.": "没有发给矿工的比例仍在前几周的范围内。",
  "Code that may touch rewards or powers changed": "可能影响奖励或权限的代码变了",
  "The others": "其他子网", "With the part held back now.": "列出目前没有发给矿工的比例。",
  "It pays no rewards now.": "目前不发放奖励。", "The subnet pays no rewards now.": "该子网目前不发放奖励。",
  "The subnet is too young to compare.": "子网运行时间太短，暂时无法比较。",
  "So it was in the weeks before.": "前几周也是如此。", "Held back over four weeks.": "四周内没有发给矿工的部分。",
  "The chain names no repository on GitHub for it.": "链上未登记该子网的 GitHub 仓库。",
  "The chain names no repository on GitHub for this subnet.": "链上未登记该子网的 GitHub 仓库。",
  "[Its repository] could not be read.": "暂时无法读取[该子网的仓库]。",
  "What the authors say": "作者的提交说明",
  "No message that says more than a version number.": "没有比版本号更详细的提交说明。",
  "Not found in their messages, tests or changelog.": "提交说明、测试和变更日志里均未找到。",
  "Powers: what the program can do that it could not do before": "权限变动，程序新增了哪些能力",
  "Rewards: names that speak of scores, weights or pay, and code that sets weights": "奖励变动，涉及评分、权重、发放的名称及设置权重的代码",
  "Rules: names that speak of checks, limits or filters": "规则变动，涉及检查、限制和筛选的名称",
  "Settings: what it runs with and needs from your machine": "运行设置和对设备的要求",
  "All changes on GitHub": "在 GitHub 查看全部变动", "All changes of that week on GitHub": "在 GitHub 查看该周的全部变动",
  "and others)": " 等）", "(": "（", ")": "）", "Its first commit:": "首个提交为", "None came since.": "此后没有新提交。",
  "The dark part above is what no miner gets. Below it, a commit: long where its message or a file speaks of scores, weights or pay.": "上图深色表示没有发给矿工的部分。下图每条竖线表示一次提交，长线表示提交说明或文件提到了评分、权重或发放。",
  "No step of a fifth of the rewards or more that lasted.": "没有发现幅度达到奖励五分之一且持续的变动。",
  "The owner's split of all rewards": "子网主人设置的奖励分配比例",
  "Somewhere between the two times: it was read every twelve hours.": "每十二小时读取一次，变动发生在这两个时刻之间。",
  "That is a call on the chain, and not a change of the code.": "这是一次链上操作，代码无需改动。",
  "So it was since the chain has a note of it.": "从链上有记录以来一直如此。",
  "A step after a commit does not prove that the commit caused it.": "变化发生在提交之后，不能据此认定由该提交引起。",
  "The times are those that the commits carry; one can have been pushed later.": "这里采用提交时间，实际推送时间可能更晚。",
  "Other branches, private code and what a team wrote in its chat are not read.": "不读取其他分支、私有代码或团队聊天记录。",
  "The block is not looked up yet, so that the commits before it are not known. A later refresh does that.": "尚未查到具体区块，暂时无法确定此前有哪些提交。后续刷新会继续查询。",
  "It is less than three days old: it may not last.": "变化发生还不到三天，可能不会持续。",
  "No commit on the main branch in the week before.": "此前一周主分支没有提交。",
  "One commit on the main branch in the week before.": "此前一周主分支有一次提交。",
  "The public history begins there.": "可查的公开记录从这里开始。",
  "The public history does not reach back to the week before it.": "公开记录没有覆盖此前一周。",
  "One commit that carries a date of that week came in with a merge later.": "有一次标为该周的提交在后来合并时才进入主分支。",
  "less than a minute before:": "不到一分钟前，", "The next one came less than a minute later:": "不到一分钟后的下一次提交为",
  "The owner changed the split of all rewards once": "子网主人改过一次奖励分配比例",
});
templates({
  "No commit in [its repository] in {n} days.": "过去 $1 天，[该子网的仓库]没有新提交。",
  "{p}, pays no rewards": "$1，暂不发放奖励", "{p}, and the recorded miner share is {p}": "$1，记录中的矿工份额为 $2",
  "On {n} more, the owner changed the split of all rewards in the last week.": "另有 $1 个子网的主人在上周修改了奖励分配比例。",
  "Subnet {n} changed how much it holds back.": "子网 $1 没有发给矿工的比例变了。",
  "The owner of subnet {n} changed the split of all rewards in the last week.": "子网 $1 的主人上周修改了奖励分配比例。",
  "Subnet {n} is too young to compare.": "子网 $1 运行时间太短，暂时无法比较。",
  "What subnet {n} holds back is within the range of the weeks before.": "子网 $1 没有发给矿工的比例仍在前几周的范围内。",
  "Of these {n} subnets, {n} changed how much is held back.": "这 $1 个子网中，$2 个没有发给矿工的比例变了。",
  "Of these {n} subnets, none changed how much is held back.": "这 $1 个子网没有发给矿工的比例都没变。",
  "On {n}, the owner changed the split of all rewards in the last week.": "其中 $1 个子网的主人上周修改了奖励分配比例。",
  "and {n} more": "另有 $1 项", "and {n} more, not listed": "另有 $1 项未列出",
  "Step {n}": "第 $1 次变动", "Held back over {n} days, and the commits. The arrow keys move through them; the steps are listed below.": "$1 天内没有发给矿工的部分和代码提交。用方向键逐次查看，变动列在下方。",
  "{p} held back.": "$1 没有发给矿工。", "{p} held back at the last block read.": "最近读取的区块中，$1 没有发给矿工。",
  "{p} held back for most of the last day.": "过去一天的大部分时间里，$1 没有发给矿工。",
  "Now: {p}.": "当前为 $1。", "Now the recorded share held back is {p}.": "当前记录中没有发给矿工的部分占 $1。",
  "{date}: not known": "$1，未知", "{date}: the chain has no note of it.": "$1，链上没有记录。",
  "So it was in all {n} days.": "$1 天内一直如此。",
  "In {n} days there were {n} steps of a fifth of the rewards or more.": "$1 天内，幅度达到奖励五分之一的变化有 $2 次。",
  "In {n} days there was one step of a fifth of the rewards or more.": "$1 天内，有一次变化幅度达到奖励的五分之一。",
  "**From {p} to {p}** held back between {date} and {date} UTC": "$3 至 $4 UTC 之间，**没有发给矿工的部分从 $1 变为 $2**",
  "**From {p} to {p}** held back at block {n}, {date} UTC": "**没有发给矿工的部分从 $1 变为 $2**（区块 $3，$4 UTC）", "{time} before:": "$1前，", "The next one came {time} later:": "下一次提交在 $1后，",
  "The owner changed the split of all rewards {n} times": "子网主人改过 $1 次奖励分配比例",
  "The chain has such a split only since {date}.": "链上从 $1 才开始记录这种分配方式。",
  "{date} to {date}": "$1 至 $2", "{p} to {p}": "$1 → $2",
  "The main branch had commits on {n} of the {n} days.": "$2 天中有 $1 天主分支有提交。",
  "The main branch had commits on {n} of the {n} days, so that one came shortly before a step says little.": "$2 天中有 $1 天主分支有提交，因此变化前恰有提交也说明不了多少问题。",
  "Its repository, {name}, could not be read.": "无法读取该子网的仓库 $1。",
  "It went to and fro: {n} more moves of a fifth or more within three days of it.": "变化有来回，三天内另有 $1 次幅度至少五分之一的变化。",
  "The middle of the three days before it is {p}, and of the readings since {p}.": "此前三天的中位数为 $1，此后读数的中位数为 $2。",
  "The middle of the readings of the three days after it is {p}.": "此后三天读数的中位数为 $1。",
  "The middle of the readings after it is {p}.": "此后读数的中位数为 $1。",
  "It moved in several parts: at this block from {p} to {p}.": "变化分几次发生，在该区块从 $1 变为 $2。",
  "The public history begins {time} after it.": "公开记录从 $1后开始。",
  "{n} commits on the main branch in the week before.": "此前一周主分支有 $1 次提交。",
  "{n} commits on the main branch in the week before; the newest {n}:": "此前一周主分支有 $1 次提交，以下是最近 $2 次。",
  "{n} commits that carry a date of that week came in with a merge later.": "有 $1 次标为该周的提交在后来合并时才进入主分支。",
});
pattern(/^([\d,]+) subnets? holds? back more than before, (\d+) less\.$/, (up, down) => `没有发给矿工的比例在 ${up} 个子网上升，在 ${down} 个子网下降。`);
pattern(/^In the repositor(?:y|ies) of (\d+) of the (\d+), nothing was committed in the last (\d+) days\.$/, (n, all, d) => `这 ${all} 个子网中，有 ${n} 个仓库在过去 ${d} 天没有提交。`);
pattern(/^Not in the bulletin: ([\d, ]+)\.$/, (ids) => `本页未收录的子网有 ${ids}。`);
pattern(/^([\d,]+) commits? in (\d+) days(?:, ([\d,]+) lines? that may touch rewards or powers)?$/, (n, days, lines) =>
  `${days} 天内有 ${n} 次提交` + (lines ? `，${lines} 行可能影响奖励或权限` : ""));
pattern(/^Of all its rewards now: (.+)\.$/, (list) => split(list) && "当前全部奖励的分配为 " + split(list) + "。");
pattern(/^In the last week its owner changed the split of all rewards, last between ([-\d :]+ UTC) and ([-\d :]+ UTC): (.+?)\. That is a call on the chain, and not a change of the code\.$/,
  (from, to, parts) => split(parts) && `上周子网主人修改了奖励分配，最近一次在 ${from} 至 ${to} 之间。${split(parts)}。这是一次链上操作，代码无需改动。`);
pattern(/^At this block its owner's split of all rewards changed: (.+)\.$/, (list) => split(list) && "在这个区块，子网主人修改了奖励分配。" + split(list) + "。");
pattern(/^Now (.+?) of the (miners' rewards|rewards that neither validators nor owner get) are held back \((burned|recycled|burned and recycled)\)\.$/,
  (p, base, how) => (base.startsWith("miners") ? "目前矿工奖励的 " : "目前扣除验证者和子网主人份额后，剩余奖励的 ") + share(p) + " 没有发给矿工（" + how.split(" and ").map(translate).join("和") + "）。");
pattern(/^So it is since ([\d-]+)(?:, step (\d+))?\.$/, (date, step) => `自 ${calendar(date)}${step ? " 的第 " + step + " 次变动起" : " 起"}一直如此。`);
pattern(/^That is new: on ([-\d :]+ UTC) it was ((?:under |over )?[\d.]+\s%)\.$/, (date, p) => `这是新变化，${calendar(date)} 时为 ${share(p)}。`);
pattern(/^([\d,]+) commits on the main branch in the week before; the newest, and (\d+) picked by (?:its|their) words:( The public history begins there\.)?$/,
  (n, picked, start) => `此前一周主分支有 ${n} 次提交，列出最近一次和按内容选出的 ${picked} 次。${start ? "公开记录从这里开始。" : ""}`);
pattern(/^(.+): ((?:under |over )?[\d.]+\s%) held back\.(?:( No commit in these 12 hours\.)| ([\d,]+) commits? in these 12 hours: (.*))?$/,
  (date, p, none, n, messages) => `${calendar(date)}，${share(p)} 没有发给矿工。${n ? "这 12 小时内有 " + n + " 次提交，" + messages : none ? "这 12 小时内没有提交。" : ""}`);
const range = (s) => s.replace("between ", "").split(" and ").map(share).join(" 至 ");
pattern(/^\*\*((?:under |over )?[\d.]+\s%) held back\*\* since (.+ UTC), block ([\d,]+)\. Before: (.+)\.$/,
  (p, date, block, before) => `**${share(p)} 没有发给矿工**，自 ${calendar(date)}（区块 ${block}）起。此前为 ${range(before)}。`);
pattern(/^(Before|In the weeks before|So it was in the weeks before): ([^;]+?)(?:; in the last week it was (.+))?\.$/,
  (when, before, week) => (when === "Before" ? "此前为 " : "前几周为 ") + range(before) + (week ? "，上周为 " + range(week) : "") + "。");

// The bulletin describes a change around quoted identifiers. Keep even words like
// "and", "new" and "Owner" verbatim inside the backticks.
const descriptions = [
  [/^@ is gone \(@\)$/, "移除 @（@）"],
  [/^@ is new \(@\)$/, "新增 @（@）"],
  [/^@ cannot be started without @ now \(@\)$/, "现在启动 @ 必须提供 @（@）"],
  [/^@ must be set now, or the program stops \(@\)$/, "现在必须设置 @，否则程序会停止（@）"],
  [/^reads the coldkey \(@\)$/, "读取冷钥（@）"],
  [/^The branch @ had commits on ([\d,]+) of the ([\d,]+) days\.$/, "分支 @ 在这 $2 天中有 $1 天有提交。"],
  [/^The branch @ had commits on ([\d,]+) of the ([\d,]+) days, so that one came shortly before a step says little\.$/, "分支 @ 在这 $2 天中有 $1 天有提交。因此，变动前不久有提交，这一点说明不了什么。"],
  [/^the code of (.+) changed \(@\)$/, "$1 的代码有变动（@）"],
  [/^the text of (.+) changed \(@\)$/, "$1 的文字有变动（@）"],
  [/^@: @ -> @ \(@\)$/, "@ 从 @ 改为 @（@）"],
  [/^new: (.+) \(@\)$/, "新增 $1（@）"],
  [/^gone: (.+) \(@\)$/, "移除 $1（@）"],
  [/^new code in ([\d,]+) files? that (?:is|are) new: (.+)$/, "$1 个新文件中有新增代码，涉及 $2"],
  [/^@ is new: @, so it is on unless you turn it off \(@\)$/, "新增 @，值为 @，默认开启（@）"],
  [/^@ is new: @ \(@\)$/, "新增 @，值为 @（@）"],
  [/^@ is gone \(was @\) \(@\)$/, "移除 @，原值为 @（@）"],
  [/^another image, whose content is not in this repository: @ -> @ \(@\)$/, "镜像从 @ 换为 @，仓库中不含镜像内容（@）"],
  [/^talks to (.+) \(@\)$/, "连接到 $1（@）"],
  [/^starts a program: one that is chosen while it runs \(@\)$/, "启动运行时才选定的程序（@）"],
  [/^starts a program: (.+) \(@\)$/, "启动程序 $1（@）"],
  [/^runs text as code \(@\)$/, "将文本作为代码运行（@）"],
  [/^New settings, not demanded where they are read: (.+), in (.+)$/, "新增可选设置 $1，见 $2"],
  [/^([\d,]+) packages? change(?:s)? version: (.+)$/, "$1 个软件包的版本有变动，涉及 $2"],
  [/^([\d,]+) packages? (?:is|are) gone: (.+)$/, "移除 $1 个软件包，包括 $2"],
  [/^([\d,]+) packages? (?:is|are) new: (.+)$/, "新增 $1 个软件包，包括 $2"],
  [/^the database is changed when this is installed: (.+)$/, "安装时会修改数据库，涉及 $1"],
  [/^([\d,]+) values? change(?:s)?: (.+) \(@\)$/, "$1 处值有变动，涉及 $2（@）"],
];
pattern(/^([^`]*`.*)$/, (text) => {
  const quoted = [];
  const frame = text.replace(/`[^`]*`/g, (code) => { quoted.push(code); return "@"; });
  if (frame.includes("`") || frame.split("@").length !== quoted.length + 1) return;
  for (const [match, replacement] of descriptions) {
    if (!match.test(frame)) continue;
    const result = frame.replace(match, replacement)
      .replaceAll(" (was @)", "（原值 @）").replace(/ and ([\d,]+) more/g, " 等，另有 $1 项")
      .replaceAll(" and ", " 和 ").replaceAll(", ", "、").replaceAll(" -> ", " → ");
    let i = 0;
    return result.replaceAll("@", () => quoted[i++]);
  }
});

pattern(/^So it was in the weeks before; in the last week it was (between [\d.]+\s% and [\d.]+\s%)\.$/,
  (week) => "前几周也是如此，上周为 " + range(week) + "。");
pattern(/^((?:under |over )?[\d.]+\s%) held back for most of the last day, and mostly so since (.+ UTC), block ([\d,]+)\.$/,
  (p, date, block) => `过去一天的大部分时间里，${share(p)} 没有发给矿工。自 ${calendar(date)}（区块 ${block}）起大致如此。`);

labelsFor({
  "Since then it is again as it was a week ago.": "此后又恢复到一周前的状态。",
  "The chain has no note of it yet.": "链上暂时没有这项记录。",
  "Validators receive that allocation.": "这部分奖励发给验证者。",
});
templates({
  "{n} commits on the main branch in the week before; the newest {n}: The public history begins there.": "之前一周主分支有 $1 次提交，以下为最近 $2 次。公开记录从这里开始。",
  "It moved in several parts: between these two from {p} to {p}.": "变动分了几次发生，在这两次之间从 $1 变为 $2。",
  "Now {p} of the miners' rewards are held back.": "目前矿工奖励中有 $1 没有发给矿工。",
  "Now {p} of the rewards that neither validators nor owner get are held back.": "目前扣除验证者和子网主人份额后，剩余奖励中有 $1 没有发给矿工。",
  "The recorded miner share is {p}.": "记录中的矿工份额为 $1。",
  "The recorded miner share of all rewards is now {p}.": "记录中矿工占全部奖励的份额现为 $1。",
});
pattern(/^At block ([\d,]+) its owner's split of all rewards changed: (.+)\.$/,
  (block, list) => split(list) && `在区块 ${block}，子网主人修改了奖励分配。${split(list)}。`);
