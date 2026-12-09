# Riverline 策略库与 Bot

本仓拥有策略数据与 Bot：翻前表、预制策略包目录/版本、通用读取入口，以及策略/适配器。研究产品可以独立读取策略数据，不要求启动 Bot，也不等待 Bot 整体强度认证。数据自身仍须满足声明的来源和质量要求。

当前已有冻结 HU 核心、六人参考候选、CFR 条件范围适配及 `policy_core` 公共核心；集中策略目录与通用数据读取的扩展尚待实现。先读[接续入口](docs/HANDOFF-2026-12-04.md)、[当前状态](docs/STATUS.md)及[三仓职责](docs/REPOSITORY-RESPONSIBILITIES.md)。旧格式/生成器/来源保留，不以新职责改名旧制品或假定统一新包合同已完成。

[产品](https://github.com/tyRant-yun/poker_coach)负责设计/UI/业务作业/保存；[Solver](https://github.com/tyRant-yun/riverline-solver)负责算法、优化、benchmark、数值核与原生格式/导出。本仓保持私有，原创策略未自动指定开源许可证。

## 策略读取与 Bot 运行

策略消费公共核心入口为 `policy_core/index.ts`；它接收受信来源或已准备节点，提供范围、分布、采样及比较，**不自行做文件 I/O**。调用研究查询不需要运行 Python Bot worker；现有类型/能力与限制见[统一策略核心](docs/task-packs/unified-policy-core-2026-12-04.md)。独立数据安装/目录/通用读取能力需后续扩展，不能把此入口当成已实现完整库服务。

旧 HU Bot 的开发与离线运行命令保留：

```powershell
py -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q --import-mode=importlib
.venv/Scripts/python.exe scripts/package-core.py
.venv/Scripts/python.exe adapters/riverline/worker.py build/core
```

`build/core` 为固定五文件包，有界 JSONL worker 不连接比赛平台。五文件策略核心仍为 v2.2.2 final-r9；产品可用 `npm run bot:setup -- ../riverline-bot` 安装固定版本。策略变更须新版本/指纹及相应验收，不冒用旧标识。

六人有限参考候选 `sixmax-reference/0.2` 的[基础基线证据](docs/task-packs/sixmax-baseline-v02-2026-11-28.md)保留，整体扑克强度未认证。使用已有环境：

```powershell
.venv/Scripts/python.exe scripts/package-sixmax.py
.venv/Scripts/python.exe -B -u adapters/riverline_sixmax/worker.py build/sixmax-core-v02
```

六人独立包不覆盖 HU；运行仅需 Python 标准库，测试另需开发环境及产品规则环境。[任务边界](docs/task-packs/sixmax-bot-2026-11-28.md)。新正式 Bot 仍按产品 N01–N10 验收，研究策略库不受其强度门阻挡。

- [状态/目录](docs/STATUS.md) · [开发队列](docs/DEVELOPMENT.md) · [文档](docs/README.md)
- [来源清单](provenance/baseline.json) · [第三方记录](THIRD_PARTY_NOTICES.md)
- [历史交付](docs/archive/README.md) · [历史研究数据](reports/README.md)

大型策略制品留 Git 外；清单、小样本与生成/读取代码可入库。保留冻结 HU、旧格式/来源和旧解，不搬迁大数据，不把研究可读等同实时 Bot 资格。
