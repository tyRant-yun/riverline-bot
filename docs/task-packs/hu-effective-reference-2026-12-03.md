# HU reference 0.4 有效筹码观察修复验收

实现提交 ec8ed0de50dd759b45ac35887b35167ce6f6a232，独立分支 codex/hu-effective-reference-20261203，工作树 E:/riverline-bot-worktrees/hu-sng-reference-20261203。仅新增 hu_cfr_effective 与专属测试；原0.1/0.2/0.3模块、发行包、冻结五文件均保留，产品共享文件由主负责人独占。

## 根因与行为

只读后独立实际复现：起始[200,19800]，短方已投100剩100，长方宣告raise-to19800，pot19900/call100。原0.3 capture在两个物理座位均反推出heroBet19700、depth198BB与ledger=conflict，policy.reason=ledger_conflict_safe_baseline，AK直接被安全门弃掉。错误来自未截断历史宣告与已截断call比较、反推投入，不是AK牌力阈值。

0.4新增内部 effective_observation：输入公开request/history保持逐字不变，并在私有metadata保留原declaredHistory/declaredBets/declaredPot；给冻结SDK投影有效街内raise-to、已投入、call、可争夺pot和补回未跟注超额的长方stack。上述例得到heroBet100/villainBet200、pot300/call100、depth2BB与ledger consistent，与真实宣告200的等价局面同prices/ledger/行动。已完成街的匹配投入跨街累计。无AK特殊规则，不改冻结策略核心。实时decide与离线probabilities都调用同一函数，bot-ranges累计权重和供rollout消费的query也走同一路径。

公开历史不被改成2BB假事件；私有SDK投影与真实宣告分离。手后bot-ranges仍必须完整公开前缀，applySeats只对实际Bot物理座位乘策略因子；Hero动作留在路径中。输出同0.3，保留小数factorsBB_SB和每步snapshots.weightsBB_SB。已知执行/投影故障返回unavailable，不造EV或填零。

## 实际检查

环境：既有 Windows / Python3.14.3 / chipzen-bot0.4.0；没有安装、外部平台或重型对局/求解。

命令：E:/riverline-bot/.venv/Scripts/python.exe -B -m pytest tests/test_hu_cfr_effective.py tests/test_hu_cfr_sng.py tests/test_hu_cfr_reference.py tests/test_hu_cfr_guard.py tests/test_hu_strength_b3_experiment.py tests/test_hu_reference_pilot.py -q -p no:cacheprovider => 94 passed in 10.42s。包含42个0.4专属测试：双座位、翻前/翻后、BB100/600、AKs/AKo/72、原始价与已cap call、剩余0.5BB/1BB、原公开记录不可变、价格/深度/ledger与等价局面同值、范围真实小数及同路径概率、完整公开前缀/信息隔离。此前小门39 passed in4.42s、42 passed in4.68s，不把多次统计加总为更多独立测试。

真实两包构建：hu_cfr_effective.build.build(originalB1Path, originalManifestSha, NEW_OUTPUT)，固定原B1两个独立场景。输出目录 E:/poker_coach/.data/reference-candidates/hu-effective-bot-v04-20261203；bundles.json列绝对path/SHA。

真实worker/故障命令：E:/riverline-bot/.venv/Scripts/python.exe -B E:/poker_coach/.data/reference-candidates/hu-effective-bot-v04-20261203/verify-light.py => passed，18条聚合检查，4.51秒。light-worker-receipt.json保留实际结果：每包双座位×翻前/翻后×BB100/600共8组超额和等价的成对worker决定，共两包16组；原宣告保留、ledger consistent、有效价格/可争夺pot正确且无coreFallback。每包6类父层故障（迟到、崩溃、错source、非法动作、过期身份、不完整proof）拒绝并关闭污染进程；核心损坏包拒绝；两真实worker的source-prefix、根call小数（old1326/new1322组合）、完整前缀actual bot-ranges与同worker probabilities抽样一致、applySeats不套Hero、已知执行故障unavailable、私密/答案/未来字段拒绝后合法query恢复均通过。原0.3根因双座位现场复现另在实现前执行，不冒充固定新版结果。script/receipt是本地可追溯证据，不提交源仓，也不重复覆盖封存运行。

初始总筹码仅1BB的BB座位已由盲注all-in，不能再产生需要call的Bot决定；产品应单列自动进程门。本轮覆盖remaining1BB及remaining0.5BB，未把无决策的终态伪造为合法请求。

## 可集成交付

生产 sourceCommit 固定 ec8ed0d；integration-handoff.json列17个允许文件Git blob SHA与两包manifest。仅需hu_cfr_effective九个运行模块（含observation.py）及原hu_cfr_reference八个支持模块，无需hu_cfr_sng/hu_cfr_guard/lab依赖。build.py是创作工具，不进入产品运行源映射。用Git blob导出，避免Windows工作树行尾差异。公开schema/回复/GuardClient调用同0.3；新provider hu-cfr-reference/0.4，新manifest contract riverline-hu-effective-package/1，manifest parentProvider0.3和精确parentSourceCommit明确派生，baseProvider仍0.1保持不可变原包和原采样盐。

old-limp manifest d61f7e907004e22ea63185611c017c75f384c172d0aeac883846d12e7437db93；new-no-rake manifest e3261603010a26546b28f4d5be1f0d42ffe873f65cb6fe09eb7b9f8b2b86525d。两包均strengthVerified=false。精确50/100+[10000,10000]才使用原翻前蓝图，其他深度/动态盲注明确冻结核心切换。B3保护不扩展规则门。source-prefix仍是原100BB蓝图来源范围，不能假称动态筹码覆盖。

主负责人负责产品provider注册、真正rollout选择0.4概率接口、UI/MCP、恢复权限与范围图权重消费，不应绕回legacy raw/core路径。查询允许大快照，但只用独立手后有界读取器，不扩大实时64KiB帧。没有0.4全覆盖时延/资源/整场强度门，本轮证据是正确性/工程门，不宣称整体实力提高或通用SNG/GTO。

提交前审阅暂存与git diff --check/git diff --cached --check均通过。原冻结核心、0.3模块与原支持模块的版本差异检查无改动；没有推送、部署、安装、平台对局或提交私人数据。
