import { language } from "./dom.js";
import { calendar, labelsFor, pattern, say } from "./zh-words.js";
import "./zh-newcomers.js";
import "./zh-validators.js";
import "./zh-rules.js";
import "./zh-why.js";
import "./zh-bulletin.js";
import "./zh-join.js";

labelsFor({
  "Without a name": "未命名", "without a name": "未命名", "unknown": "未知", "now": "现在",
  "Show all subnets": "查看全部子网", "More about these subnets:": "继续查看这些子网的",
  "rewards held back": "奖励去向", "who decides the pay": "谁决定发放", "which rules were changed": "规则变动",
  "what became of new miners": "新矿工情况", ",": "、", ".": "。", ":": "：", "→": "→",
  "The subnet is not started yet: until its owner does that, nobody is paid.": "子网尚未启动。子网主人启动之前，所有人都拿不到奖励。",
});
pattern(/^More about subnet (\d+):$/, (id) => `继续查看子网 ${id} 的`);
pattern(/^Subnet (\d+)([,.])$/, (id, end) => `子网 ${id}${end === "," ? "，" : "。"}`);
pattern(/^(\d+) subnets?(\.?)$/, (n, end) => `${n} 个子网${end ? "。" : ""}`);
pattern(/^Read at block ([\d,]+), (.+ UTC)\.$/, (block, date) => `读取时间 ${calendar(date)}，区块 ${block}。`);
pattern(/^Not on this page: ([\d, ]+)\.$/, (ids) => `本页未收录的子网有 ${ids}。`);
pattern(/^([\d,]+) subnets? connected with the contest that this tool takes part in (?:is|are) left out\.$/, (n) => `统计排除了与本工具所参加的比赛有关的 ${n} 个子网。`);
pattern(/^The (?:page's data|bulletin) could not be loaded \((.*)\)\. Load the page again, or ask the chain yourself with the command below\.$/,
  (message) => `数据加载失败（${message.replace(/^the server answered /, "服务器返回 ")}）。请刷新页面，或用下方命令直接查询链上记录。`);

language.say = say;
language.to = (link) => link.replace(/^(bulletin|rules|validators|newcomers|why|join)\.html(?=[?#]|$)/, "$1.zh.html");
const english = document.querySelector("[hreflang=en]");
const update = () => {
  if (english) english.setAttribute("href", location.pathname.split("/").pop().replace(".zh.html", ".html") + location.search + location.hash);
};
update();
window.addEventListener("hashchange", update);
english?.addEventListener("click", update);
