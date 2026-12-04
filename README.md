# Riverline Bot

换环境先读[2026-12-04接续入口](docs/HANDOFF-2026-12-04.md)。main已汇总HU参考0.1→0.5、河牌保护及SNG适配，五文件策略核心仍为v2.2.2 final-r9；整体强度和GTO未认证。下一版按产品N01合同后实施HU/SNG和六人升级。[当前状态](docs/STATUS.md)

总产品：[poker_coach](https://github.com/tyRant-yun/poker_coach)；真实求解：[riverline-solver](https://github.com/tyRant-yun/riverline-solver)。本仓库保持私有，原创策略未自动指定开源许可证。

## 开发与产品接入

```powershell
py -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q --import-mode=importlib
.venv/Scripts/python.exe scripts/package-core.py
```

`build/core/`为固定五文件包，产品可用 `npm run bot:setup -- ../riverline-bot` 安装相同固定版本。离线适配器入口：

```powershell
.venv/Scripts/python.exe adapters/riverline/worker.py build/core
```

该入口接收有界JSONL，不连接比赛平台。更改策略需要新版本/指纹和对应集成验证，不能冒用旧v2.2.2标识。

六人100BB独立参考候选已升级为 `sixmax-reference/0.2`，修复平分/价格错误并补充多人参考防守，[固定基础基线验收通过](docs/task-packs/sixmax-baseline-v02-2026-11-28.md)。整体强度未认证，产品选择入口仍待集成；旧0.1源码/制品保留。使用已有Python环境离线运行：

```powershell
.venv/Scripts/python.exe scripts/package-sixmax.py
.venv/Scripts/python.exe -B -u adapters/riverline_sixmax/worker.py build/sixmax-core-v02
```

独立包不覆盖HU；协议、覆盖边界、测试命令与实际结果见[六人任务包](docs/task-packs/sixmax-bot-2026-11-28.md)。六人worker运行只用Python标准库，测试另需现有开发环境与产品PokerKit规则环境；不会自动安装或连接平台。

## 文档与目录

- [状态/目录/边界](docs/STATUS.md) · [后续开发](docs/DEVELOPMENT.md)
- [来源清单](provenance/baseline.json) · [第三方记录](THIRD_PARTY_NOTICES.md)
- [历史交付与旧说明](docs/archive/README.md) · [历史研究数据](reports/README.md)

`submission/hu_bot/v2_*`为当前核心，`submission/bot.py`主入口选择v2；旧策略保留作对照。`adapters/riverline`归属产品适配，`lab/tests/tools`用于离线研究与回归，`references`是冻结测试对照。完整文档入口见[docs](docs/README.md)。
