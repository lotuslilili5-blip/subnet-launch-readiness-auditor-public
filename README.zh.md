# Bittensor 子网上线体检

想当矿工（miner）时，你可以用这个工具对照子网（subnet）的公开代码和链上记录，看看注册要付多少、奖励如何分配、规则最近有没有变。

[English](README.md) · [检查子网代码（英文）](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/)

## 不安装，直接用浏览器查

先打开[新矿工](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.zh.html)，在“只看这些子网”里输入子网编号，点“查看”。多个编号用逗号隔开。收藏结果页，下次打开就能查同一组子网。

| 想知道什么 | 在哪里看 |
| --- | --- |
| 过去有多少新位置收回了注册费？加上设备成本后呢？ | [进场前体检](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/join.zh.html)按抽查记录估算，输入每天的设备成本和 TAO 价格就能对照。 |
| 新位置注册后，多久才首次观察到收入？有多少个位置在此之前就被挤走（replaced）？ | [新矿工](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.zh.html)对照注册费用、保护期（immunity period）和抽查（sample）结果。 |
| 哪些奖励没有发给矿工（held back）？ | [奖励去向](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.zh.html)把销毁（burned）、回收（recycled）和代码提交（commit）放在同一条时间线上。 |
| 验证者（validator）打分时，一个账户说了算吗？ | [谁决定发放](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.zh.html)显示打分权重（scoring power），也能看子网是否可能被接管（take over）。 |
| 子网主人（owner）最近改过注册价格、保护期或分配方式吗？ | [规则变动](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.zh.html)可以按日期回看，也能对比不同子网的设置。 |
| 我的收入变了，是所有矿工分到的总量变了，还是我的占比变了？我的名额会不会被挤掉？ | [矿工收入](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.zh.html)对比两次发放（payout）。输入子网编号和矿工位置（UID）或热钥（hotkey）的公开地址，选好时间再点“对比”。 |

查询公开记录不需要连接钱包。只填公开信息，切勿输入私钥或助记词。

## 断网也能验证

下载本仓库后，用 Python 3.11 或更高版本运行 `python3 examples/why-offline/run.py`。它不联网，用[录下来的链上回答](examples/why-offline)重新算出两份真实的收入报告，大约一秒。加上 `--ask-the-chain` 会联网，把每条录音重新向公开节点问一遍，看是否一致。

## 看结果时请留意

- 新矿工页按注册位置统计，同一个账户可以有多个位置。页面定时抽查，两次之间的短暂发放可能漏掉。“没有观察到收入”只说明抽查时没看到。保护期按当前规则显示，注册时可能不同。
- 销毁和回收可以是规则设计的一部分。代码和奖励同时变化不能证明因果关系。链上也不记录打分动机。
- 账户按冷钥（coldkey）区分。一个人可以有多个账户，多人也可以共用一个账户。
- 报告页标有读取时间。个人对比依赖公共节点，历史数据缺失、位置中途换人时，可能无法比较。链上发放量和钱包实际可用余额也可能不同。
- 历史结果无法预测未来收入。遇到尚未翻译的句子，页面会保留英文原文。
