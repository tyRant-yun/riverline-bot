# HU CFR reference 0.2 实验保护

`hu-cfr-reference/0.2` 是独立 wrapper，包内 `base/` 是完整、逐字节固定的 0.1 包。不要改 `hu_cfr_reference.PROVIDER`：翻前采样继续使用 0.1 的 family/treeHash/seed/handId/sequence/公开身份。冻结五文件核心、蓝图、旧 worker 均不修改。

仅处理原策略的 fold：原生 HU、100BB、两人仍在池、河牌、合法待跟；运行环境明确零抽水/无 ante。Bot/2 没有费用字段，生产接入必须限定这套规则，不能用于费用未知的牌局。枚举排除自身两牌和五张公牌后的全部 990 个对手组合，比较实际最佳五张牌的胜平负。发现一个可输反例即可否定；只有完整非输证明、且 `floor(minEquity*(P+C))-C >= 1` centibb 才改 call。不是判断 call 优于 raise，也不是范围均衡或完整 GTO。

保护最多使用原 100ms 预算扣除 6ms 预留；超时/异常保留原行动，报告 incomplete/deadline/error。父层在迟到、崩溃、错误身份或非法回复后销毁本 worker；实验遇故障停止，不记保底替代收益。缓存只存公开公牌与假设自身组合的证明，至多 128 项、保守计量 256KiB；价格每次重算，不缓存真实对手牌或身份。

包由 `python -B -m lab.hu_strength_b3.build_guard --base ABS --base-sha SHA --output ABS` 构建。包根 `worker.py --package ABS --manifest-sha256 SHA` 使用 Bot/2 决策协议，对外 source 必须为 0.2。所有本地文件先验 SHA，再导入；运行不读取 CFR、HTTP、数据库、LLM 或外部 Solver。旧包不覆盖，真实加载拒绝 synthetic-test。

离线 `--query` 支持 `probabilities`（严格完整 request）、`bot-ranges`（完整公开观察序列及最终公牌）、`source-prefix`（只描述源蓝图）和 `cache-stats`。范围复用 0.1 完整公开前缀因子构造，但逐组合调用保护后的真实概率；不传双方真实私牌。每个观察可额外传 `guardExecution`，其 status 若报告证明/运行故障，则范围 unavailable；没有执行故障信息时明确沿用 `assumesNoUnreportedRuntimeFaults` 条件。source-prefix 不能当作包含冻结翻后和保护的实际 Bot 全策略。

验收入口 `python -B -m lab.hu_strength_b3.accept_guard --bundle ABS --oracle ABS --window ABS --product ABS --output ABS`。`--light` 只做独立 oracle/SHA 与本地动作/概率检查，不证明 worker、资源或强度门通过。正式门及配对实验只在独立 Q1 compute-window released 后运行，结果保存在产品本线隔离目录，不进入发行或组件锁。

本地数学修复与整体强度分别验收。强制合法反例不是自然对局样本；若固定 pilot 没有自然触发，不声称测得总体收益改善。0.2 保持 `strengthVerified=false`，产品集成由主负责人单独执行。

2026-12-03 本轮唯一验收记录位于产品工作区 `E:/poker_coach/docs/task-packs/hu-bot-b3-execution-2026-12-03.md`，原始注册/制品/结果在其同名隔离数据目录。B3A/B3B 固定样本已结束，不覆盖原输出再跑；后续重新实验须另立计划/seed/目录。
