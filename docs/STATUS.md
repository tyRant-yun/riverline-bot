# 策略库与 Bot 当前状态

以代码基线 `4391643` 为准；各项资格见对应证据。[职责边界](REPOSITORY-RESPONSIBILITIES.md)。

| 能力/路径 | 当前状态 |
| --- | --- |
| 策略库所有权 | 翻前表、预制包目录/版本及通用读取归本仓；集中目录与通用数据读取扩展待实现，研究消费无需启动Bot |
| `policy_core/index.ts` | 无I/O公共核心，固定表/原生已准备节点的范围、分布、采样、比较与注册；不是独立文件库服务 |
| `policy_core/live.ts`、`practical.ts` | 公开状态适配与明确候选能力；实际能力/验收以[任务记录](task-packs/unified-policy-core-2026-12-04.md)为准，不代表新正式运行器/强度已通过 |
| `submission/hu_bot/v2_*` | 冻结HU v2.2.2 final-r9核心，五文件发行字节/允许指纹保持 |
| `submission/hu_bot/preflop_tables.json` | 既有翻前表资产；保留其原格式与版本，不冒充统一新包合同 |
| `hu_cfr_reference` / `hu_cfr_guard` / `hu_cfr_sng` / `hu_cfr_effective` / `hu_cfr_price` | 已有条件来源/保护/金额适配；具体深度、路径与来源限制仍有效，不因仓库职责扩展取得完整GTO资格 |
| `adapters/riverline` | HU有界JSONL与回放范围；自己的牌/公开事实隔离，v1/v2及原金额语义保持 |
| `sixmax_bot` / `adapters/riverline_sixmax` | 六人100BB有限参考0.2，[基础修复/基线](task-packs/sixmax-baseline-v02-2026-11-28.md)保留；整体强度未认证 |
| `scripts/package-core.py` / `package-sixmax.py` | 固定发行打包与清单；产品按精确提交/摘要接纳 |
| `references` / `reports` | 冻结对照及历史研究，非当前验收或实时答案入口 |
