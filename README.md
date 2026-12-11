# Riverline HU Bot

[English](README.en.md) · [当前状态](docs/STATUS.md) · [文档索引](docs/README.md)

Riverline Bot 是独立的德州扑克练习对手运行时、离线评测与产品适配仓库。它根据自己的手牌及公开牌局事件选择动作，不负责求解研究树，也不声称提供 GTO 策略。要下载 Windows 工作台，去 [Riverline 发布仓](https://github.com/tyRant-yun/riverline-releases)；要看 CFR/DCFR 的求解实现和基准，去 [Riverline Solver](https://github.com/tyRant-yun/riverline-solver)。

## 目前能验证什么

| 路径 | 状态与边界 |
| --- | --- |
| `submission/hu_bot/v2_*` | 冻结 HU 五文件策略核心 v2.2.2 final-r9；[来源清单](provenance/baseline.json)固定文件指纹。 |
| `adapters/riverline` | 供产品集成的有界 JSONL 适配层，接收自己的手牌和公开事件，不连接比赛平台。 |
| `sixmax_bot`、`adapters/riverline_sixmax` | 独立六人 100BB 参考实现 `sixmax-reference/0.2`；通过[基础基线](docs/task-packs/sixmax-baseline-v02-2026-11-28.md)，不代表整体强度，也不等于 Windows HU 预览版支持六人桌。 |
| `policy_core`、`lab`、`tests`、`tools` | 策略组件开发、离线实验及回归。[当前状态](docs/STATUS.md)区分已验证行为与未验收工作。 |

## 从仓库根目录验证

```powershell
py -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q --import-mode=importlib
.venv/Scripts/python.exe scripts/package-core.py
.venv/Scripts/python.exe adapters/riverline/worker.py build/core
```

最后一条启动本地 worker，等待标准输入 JSONL。`build/core/` 是产品集成用的固定五文件包。若改策略，必须更新版本与指纹，再验收产品适配，不能沿用旧版本号。

六人参考另行打包，不覆盖 HU：运行 `.venv/Scripts/python.exe scripts/package-sixmax.py`，然后运行 `.venv/Scripts/python.exe -B -u adapters/riverline_sixmax/worker.py build/sixmax-core-v02`。协议及测试依赖见[六人任务包](docs/task-packs/sixmax-bot-2026-11-28.md)。

## 开发与证据

- [开发顺序](docs/DEVELOPMENT.md) · [换环境接续](docs/HANDOFF-2026-12-04.md)
- [历史基线和旧说明](docs/archive/README.md) · [原始研究记录](reports/README.md)
- [第三方记录](THIRD_PARTY_NOTICES.md)。仓库可见性并不授予原创策略开源许可；第三方组件按各自许可处理。
