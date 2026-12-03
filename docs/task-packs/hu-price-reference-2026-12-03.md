# HU reference0.5 翻前全下价格保护验收

实现提交154a1c1b61f6600ce23fd307622865841be9d6c2，独立分支codex/hu-price-reference-20261203，源工作树E:/riverline-bot-worktrees/hu-sng-reference-20261203。文件负责人为本Bot源线；仅新hu_cfr_price、专属测试、离线模型生成器与本文，主负责人独占产品菜单/统计/UI/合同/组件锁/集成。旧0.1/0.2/0.3/0.4身份、发行包、源模块与五文件冻结核心均不改。

## 根因和范围

独立实际重现用户公开合成局面：SBopen250，BBraise-to10232，SB有效起始9768、剩9518，pot10482/call9518，无可raise菜单。0.4正确投影pot10018/depth97.68BB/ledger consistent；AA、AK、72仍同样FOLD，reason=pdf_pressure_boundary_3bet_control。根因是冻结v2_policy._safe_btn_vs_3bet_boundary只在raise合法时安排强牌4bet，否则只要fold合法就无条件fold。它独立于上一轮有效金额冲突，不能靠更改合法call或让AA一律call掩盖。

0.5加入有界价格保护：只有原frozen-core决定fold、无故障且有效账本一致、翻前仅fold/call、末次公开动作是对手raise、有效call会使至少一方全下时，比较固定范围参考equity减采样裕度与有效call/(可争夺pot+call)。只救回达到价格的原fold，不把任何原call改fold，不覆盖原树内CFR、非全下、可raise或翻后。复用0.4金额投影和限定原规则B3河牌保护。在线decide、离线probabilities与actual bot-ranges都调用同一PriceProtection.prove；反事实rollout须消费同provider概率接口，不绕回旧core。

固定参考范围QQ+/AK（AA/KK/QQ/AKs/AKo），未阻断物理组合均匀；每169牌类固定seed抽4096组对手+均匀五张公共牌，Treys0.1.8评分。固定样本均值减sqrt(log(2*169/.01)/(2*4096))≈.03568作为保守decisionEquity。该采样裕度只在假定参考分布模型下解释，不是实际对手范围/收益的保证、完整GTO或整体强度证明。模型artifact SHA0343c3b8e643094caf693d9b3d301a57e6e1683b61b7f968a9f94b3507a57271；含169行wins/ties/losses、来源/seed/采样合同。无运行时采样/额外Solver/LLM/HTTP/数据库。用户价格下AA/KK call，AK/72 fold；AK较便宜价格可call，弱牌也按同一价格原则，不做牌名特判。实际对手更紧/更宽时适用性另评估，不显示伪造实际EV。

同时修正0.4继承的范围未来阻断问题：历史snapshots仅用各步request.board；最终query board只影响最终factors，不反向影响翻前/早街快照。保留浮点累计权重、完整公开前缀、applySeats仅实际Bot因子、Hero模型假设分离与已知故障unavailable。

## 协议与生产映射

新provider hu-cfr-reference/0.5、module hu_cfr_price、manifest riverline-hu-price-package/1；parentProvider0.4/parentSourceCommit ec8ed0d，baseProvider0.1维持原包/采样盐。GuardClient签名、policy与guard结构保留；新reply.priceProtection固定字段status/applied/modelId/modelSha256/equityEstimate/equityLowerBound/requiredEquity/contestablePot/effectiveCall/samples。状态闭集not-applicable/base-not-fold/core-fault/price-qualified/price-not-qualified；前3数值null，qualified必applied=true/actioncall；父层用同模型/有效报价严格校验，伪造值拒绝。原policy.origin表示底层冻结来源，新增对象如实说明额外覆盖。bot-ranges新增includesPreflopPriceProtection=true，快照/最终因子已包含该策略。完整细节见[源协议](../../hu_cfr_price/README.md)。

integration-handoff.json的productionFiles列19项sourcePath/productPath/sha256：hu_cfr_price十个运行py及preflop_price_equity.json映射engines/bot-hu-price/hu_cfr_price/*；原hu_cfr_reference八个支持py维持engines/bot-hu-reference/hu_cfr_reference/*。无hu_cfr_effective/hu_cfr_sng运行依赖。用精确提交Git blob导出，避免Windows工作树行尾差异。build.py/lab/tests/docs不纳入运行映射。包各自包含原B1完整base和冻结五文件；本地所有字节先SHA核验再执行。

两包输出E:/poker_coach/.data/reference-candidates/hu-price-bot-v05-20261203/，独立old-limp/new-no-rake，bundles.json固定路径/身份/摘要。old-limp manifest fba177c65fe58f4c1353e8b8f9461e075975e53ea5ed2efec6f37b02734920bd；new-no-rake manifest abe04bef9915e2907a15fb9ce7d615e62dfef5c3e0ca037162e5df3b3857a644。两个原B1 base manifest保持不变。两包均strengthVerified=false。独立query大快照走手后有界读取器（建议16MiB），实时决定仍64KiB；作答期间保护范围/诊断由产品权限隔离。

## 实际检查

既有Windows、Python3.14.3、chipzen-bot0.4.0、Treys0.1.8。离线命令E:/riverline-bot/.venv/Scripts/python.exe -B -m lab.hu_price_generate仅生成一次，exclusive create，非求解或对局；其分布/种子/模型性质写入artifact。未安装、推送、部署、参赛或跑整体强度实验。

冻结后一次受影响集成命令：E:/riverline-bot/.venv/Scripts/python.exe -B -m pytest tests/test_hu_cfr_price.py tests/test_hu_cfr_effective.py tests/test_hu_cfr_sng.py tests/test_hu_cfr_reference.py tests/test_hu_cfr_guard.py tests/test_hu_strength_b3_experiment.py tests/test_hu_reference_pilot.py -q -p no:cacheprovider => **166 passed in45.18s**，含72项新0.5门及原0.4/0.3/B1/B3相关回归。此前70项19.48s、未来阻断新增后71项19.86s为小门，不加总成独立样本。双物理座位/两按钮位置、AA/KK/AK/72、短码/不同已投入、有效价格临界两侧、原call不改、非allin/可raise/翻后不动、价格证据伪造拒绝、0.4金额合同、浮点权重、Hero跳过和快照不见未来均有断言。

真实两包worker/故障命令：E:/riverline-bot/.venv/Scripts/python.exe -B E:/poker_coach/.data/reference-candidates/hu-price-bot-v05-20261203/verify-light.py => **passed**，18条聚合收据。含两包各8组超额下注/等价成对worker（沿0.4双座位、翻前/后、BB100/600）；每包20组用户牌力/双座位按钮/价格边界决定；实际query保护分布、完整公开前缀bot-ranges中AA正权重及Hero因子跳过；原树根真实小数（old1326/new1322）；未来final board不影响历史快照；known runtime fault unavailable；私密/答案/未来字段拒绝后有效query恢复；冻结core与model JSON分别损坏均拒绝。每包7类父层故障（迟到/崩溃/错source/非法/过期/不完整proof/伪造价格证据）均拒绝并关闭污染进程。light-worker-receipt.json独占创建封存，delivery-verification.json以script/receipt SHA补齐新增第7故障名（收据旧汇总名列表保留6项但执行脚本实际断言7项），不覆写原证据。

提交前审阅暂存、git diff --cached --check与git diff --check通过；相对0203f5e，hu_cfr_effective/hu_cfr_sng/hu_cfr_reference/submission/hu_bot差异为空。实现提交154a1c1不可因后续文档提交更换包来源；本文另作纯文档提交。

## 遗留边界

本轮不执行整体match/强对手强度实验、全覆盖时延/RSS或通用策略认证；工程门不能当实力提高。固定参考范围无真实对手校准，多街/对手学习不在本增量。实际用户问题通过主线UI/MCP/恢复/报告接入与产品集成验收收尾；旧0.4/报告不悄改身份，已知策略缺陷应显式提示。新型号与路径全入口一致性由主负责人验收，Bot源码不代替产品结果。
