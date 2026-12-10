# Riverline 策略库与 Bot

翻前表、预制策略包与 Bot 策略源仓。[接续开发](docs/HANDOFF.md) · [能力与限制](docs/STATUS.md) · [三仓职责](docs/REPOSITORY-RESPONSIBILITIES.md) · [证据索引](docs/README.md)。本仓保持私有，原创策略未自动指定开源许可证。

## 离线运行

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
