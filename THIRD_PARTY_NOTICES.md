# 第三方与来源

本项目策略、范围 likelihood、状态层、评估器、记忆与实验工具为本次编写的原创实现。
没有复制 WizGTO、CFR-Poker-Bot、TexasSolver、ARES-HU 等项目源码，没有引入 AGPL solver。
两段用户提供的聊天规划作为需求与架构参考，原始 Canonical 存于 docs。

运行依赖：

- [Chipzen SDK / chipzen-bot 0.4.0](https://github.com/chipzen-ai/chipzen-sdk)：Apache-2.0。
  使用公开 Bot、GameState、Action、run_bot API；SDK 自带许可证随 Python distribution 保留。
- [websockets 15.0.1](https://github.com/python-websockets/websockets)：BSD-3-Clause，SDK 网络传输依赖。
- [Python](https://www.python.org/) 与 Debian 官方 Python 容器基础镜像：依各自随附许可分发。

仅开发依赖，不进入上传镜像：

- [Treys 0.1.8](https://github.com/ihendley/treys)：MIT，用于独立评估器 oracle 和离线结算。
- pytest：MIT；Ruff：MIT。

打包镜像保留 pip 安装后的 dist-info / licenses，不移除依赖许可文件。
未给用户原创策略自动指定新的开源许可证；策略所有权与发布许可由用户决定。

六人参考候选 `sixmax-reference/0.1` 的开池表与策略为本仓原创工程种子，无外部图表授权/数值质量声明。`sixmax_bot/cards.py` 仅从本仓冻结 `submission/hu_bot/poker.py` 提取 `straight_high`、`evaluate`、`hand_class` 基础函数，未复用HU评分/范围/策略；原始字节哈希与许可状态见 `sixmax_bot/data/source-v0.json`。六人实时路径仅用Python标准库；Treys仍只作开发oracle，PokerKit测试通过产品既有环境运行，不进入六人包。

离线公开对照增加 [PyPokerEngine](https://github.com/ishikota/PyPokerEngine) 原始样例及其牌型/抽样依赖（MIT，copyright 2016 ishikota），固定 `a52a048a15da276005eca4acae96fb6eeb4dc034`。九份源码原样保留于 `references/pypokerengine-a52a048`，含 `LICENSE.md` 和逐文件指纹；仅由 `lab/sixmax` 适配调用，不打入候选运行包，也未安装其发行。真实Solver核验通过既有独立进程调用固定AGPL上游，保留Solver仓已有许可，不把算法或许可证迁入Bot实时包。

六人0.2的联合未知牌/当前价格check-down参考模型为本仓原创，参数与假设见 `sixmax_bot/data/model-v1.json`，没有采用外部已解范围或复制HU策略。原0.1包/适配器/评估源码冻结在 `references/sixmax-reference-0.1`，仍由原所有者控制，不新增开源授权。
