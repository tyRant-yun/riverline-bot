# HU reference0.5 翻前全下价格保护验收

实现提交：`154a1c1b61f6600ce23fd307622865841be9d6c2`。新增 `hu_cfr_price`、专属测试和离线模型生成器，保留旧提供者及冻结核心。

## 根因和范围

独立实际重现用户公开合成局面：SBopen250，BBraise-to10232，SB有效起始9768、剩9518，pot10482/call9518，无可raise菜单。0.4正确投影pot10018/depth97.68BB/ledger consistent；AA、AK、72仍同样FOLD，reason=pdf_pressure_boundary_3bet_control。根因是冻结v2_policy._safe_btn_vs_3bet_boundary只在raise合法时安排强牌4bet，否则只要fold合法就无条件fold。它独立于上一轮有效金额冲突，不能靠更改合法call或让AA一律call掩盖。

0.5加入有界价格保护：只有原frozen-core决定fold、无故障且有效账本一致、翻前仅fold/call、末次公开动作是对手raise、有效call会使至少一方全下时，比较固定范围参考equity减采样裕度与有效call/(可争夺pot+call)。只救回达到价格的原fold，不把任何原call改fold，不覆盖原树内CFR、非全下、可raise或翻后。复用0.4金额投影和限定原规则B3河牌保护。在线decide、离线probabilities与actual bot-ranges都调用同一PriceProtection.prove；反事实rollout须消费同provider概率接口，不绕回旧core。

固定参考范围QQ+/AK（AA/KK/QQ/AKs/AKo），未阻断物理组合均匀；每169牌类固定seed抽4096组对手+均匀五张公共牌，Treys0.1.8评分。固定样本均值减sqrt(log(2*169/.01)/(2*4096))≈.03568作为保守decisionEquity。该采样裕度只在假定参考分布模型下解释，不是实际对手范围/收益的保证、完整GTO或整体强度证明。模型artifact SHA0343c3b8e643094caf693d9b3d301a57e6e1683b61b7f968a9f94b3507a57271；含169行wins/ties/losses、来源/seed/采样合同。无运行时采样/额外Solver/LLM/HTTP/数据库。用户价格下AA/KK call，AK/72 fold；AK较便宜价格可call，弱牌也按同一价格原则，不做牌名特判。实际对手更紧/更宽时适用性另评估，不显示伪造实际EV。

同时修正0.4继承的范围未来阻断问题：历史snapshots仅用各步request.board；最终query board只影响最终factors，不反向影响翻前/早街快照。保留浮点累计权重、完整公开前缀、applySeats仅实际Bot因子、Hero模型假设分离与已知故障unavailable。

## 协议与生产映射

新provider hu-cfr-reference/0.5、module hu_cfr_price、manifest riverline-hu-price-package/1；parentProvider0.4/parentSourceCommit ec8ed0d，baseProvider0.1维持原包/采样盐。GuardClient签名、policy与guard结构保留；新reply.priceProtection固定字段status/applied/modelId/modelSha256/equityEstimate/equityLowerBound/requiredEquity/contestablePot/effectiveCall/samples。状态闭集not-applicable/base-not-fold/core-fault/price-qualified/price-not-qualified；前3数值null，qualified必applied=true/actioncall；父层用同模型/有效报价严格校验，伪造值拒绝。原policy.origin表示底层冻结来源，新增对象如实说明额外覆盖。bot-ranges新增includesPreflopPriceProtection=true，快照/最终因子已包含该策略。完整细节见[源协议](../../hu_cfr_price/README.md)。

integration-handoff.json的productionFiles列19项sourcePath/productPath/sha256：hu_cfr_price十个运行py及preflop_price_equity.json映射engines/bot-hu-price/hu_cfr_price/*；原hu_cfr_reference八个支持py维持engines/bot-hu-reference/hu_cfr_reference/*。无hu_cfr_effective/hu_cfr_sng运行依赖。用精确提交Git blob导出，避免Windows工作树行尾差异。build.py/lab/tests/docs不纳入运行映射。包各自包含原B1完整base和冻结五文件；本地所有字节先SHA核验再执行。

独立 old-limp 与 new-no-rake 两包的 manifest 固定身份与字节摘要。old-limp manifest fba177c65fe58f4c1353e8b8f9461e075975e53ea5ed2efec6f37b02734920bd；new-no-rake manifest abe04bef9915e2907a15fb9ce7d615e62dfef5c3e0ca037162e5df3b3857a644。两个原B1 base manifest保持不变。两包均strengthVerified=false。独立query大快照走手后有界读取器（建议16MiB），实时决定仍64KiB；作答期间保护范围/诊断由产品权限隔离。

## 实际检查

离线复现环境：Windows、Python 3.14.3、chipzen-bot 0.4.0、Treys 0.1.8。运行 `python -B -m lab.hu_price_generate` 生成模型；分布、种子与采样合同随工件记录。

冻结后一次受影响集成命令：python -B -m pytest tests/test_hu_cfr_price.py tests/test_hu_cfr_effective.py tests/test_hu_cfr_sng.py tests/test_hu_cfr_reference.py tests/test_hu_cfr_guard.py tests/test_hu_strength_b3_experiment.py tests/test_hu_reference_pilot.py -q -p no:cacheprovider => **166 passed in45.18s**，含72项新0.5门及原0.4/0.3/B1/B3相关回归。此前70项19.48s、未来阻断新增后71项19.86s为小门，不加总成独立样本。双物理座位/两按钮位置、AA/KK/AK/72、短码/不同已投入、有效价格临界两侧、原call不改、非allin/可raise/翻后不动、价格证据伪造拒绝、0.4金额合同、浮点权重、Hero跳过和快照不见未来均有断言。

独立 worker / 故障验证（外部脚本未随源仓分发）： **passed**，18条聚合收据。含两包各8组超额下注/等价成对worker（沿0.4双座位、翻前/后、BB100/600）；每包20组用户牌力/双座位按钮/价格边界决定；实际query保护分布、完整公开前缀bot-ranges中AA正权重及Hero因子跳过；原树根真实小数（old1326/new1322）；未来final board不影响历史快照；known runtime fault unavailable；私密/答案/未来字段拒绝后有效query恢复；冻结core与model JSON分别损坏均拒绝。每包7类父层故障（迟到/崩溃/错source/非法/过期/不完整proof/伪造价格证据）均拒绝并关闭污染进程。light-worker-receipt.json独占创建封存，delivery-verification.json以script/receipt SHA补齐新增第7故障名（收据旧汇总名列表保留6项但执行脚本实际断言7项），不覆写原证据。

包的来源固定为实现提交 `154a1c1`，不随文档提交改变。

## 遗留边界

未验证全覆盖时延、RSS、对战强度或通用策略质量。固定参考范围未按真实对手校准，也不涵盖对手学习和多街适应。产品接入与各入口行为一致性需独立验证。
