# 六人 Bot：策略边界、实现与工程验证

日期：2026-11-28。状态：**S01 源仓实现与工程验收完成；产品集成门待执行，策略质量/强度未验证**。

[独立局部策略验证](sixmax-validation-2026-11-28.md)检出 S01 局部策略质量失败；整局强度仍未验证。

研究范围：六人起手、100 BB、盲注 50/100、无 ante、无抽水现金桌。六人参考实现与 HU 策略独立；源仓工程验证不代表桌面产品集成通过。

## 1. 基线与已核验边界

| 对象 | 历史基线 | 依据与限制 |
| --- | --- | --- |
| 产品 | `491a8ba8def0a9ac2587cafc58311c4f388dabfe` | 当时的组件锁与观察合同 |
| Bot | `9cb792c5b61933142821540e8caa03329fe23a90` | S01 开发前基线 |
| Solver | `2080e4864ff4e69fd1b22e77a505bfa70189b49f` | 不含通用多人求解 |
| 固定来源 | 71 个文件的 SHA-256 与对应源仓提交及快照一致 | 证据来自历史产品组件检查 |
| HU | 完整 `v2.2.2-final-r9` 核心与适配器，HU 支持 100/50/30/20BB 输入 | [来源](../../provenance/baseline.json)、[适配器](../../adapters/riverline/worker.py)、[深度测试](../../tests/test_riverline_adapter_depth.py)；适配不等于四深度质量已验证 |
| 规则 | PokerKit **0.7.8** 支持 2/6 人整手、整数筹码、raise-to、短码全下、边池与返还 | 历史定向整手与座位测试通过 |
| 基础对手 | 历史产品的 `baseline-heuristic/1` 可运行于 2/6 人 | 只用私牌类别、价格和固定噪声，没有利用公共牌面或位置确定强度 |
| 历史 Bot 边界 | 请求 schema 接受六人输入，但 HU worker、注册、建桌及座位恢复不允许把 HU provider 用于六人局 | 不是现行产品功能承诺 |

历史验证覆盖组件指纹及规则和座位行为。公开观察、规则引擎和父进程管理可以复用，但新 provider 仍需单独验证。六人参考范围质量、局部 EV、真实对手分布、整体强度及所需样本量均未由这些工程测试确认。

### 可复用与不可复用

- 直接保留：PokerKit 的合法菜单/结算、产品的观察投影、physical/rule 座位映射、稳定 `playerId`、会话/手牌身份、固定组件机制、父进程校验与合法保底的设计。现有 `HuWorker` 写死来源/包目录，**不能原样实例化为六人 worker**。
- 可抽取的基础工具：`submission/hu_bot/poker.py` 的原创建牌型计算与 `hand_class`；S01 复制最小纯函数到新包，记录原文件哈希，保留原作者/许可语义，并用独立 oracle 验证。不得复制 `preflop_score`、HU `features.strength`、策略阈值、HU ranges、HU runtime/记忆/双人结算。冻结文件字节不变，新副本后续独立版本化。
- HU `V2Snapshot`、BTN/BB 节点、`1-actor` 对手定位、两个起始筹码与双人 EV 模型不适用六人。6 人弃到 2 人时仍是六人条件范围、死钱与历史，不转调 HU provider。
- 当前来源声明见 [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md)：原创策略未自动授予开源许可。新原创表也不自行指定新的发布许可。无权复制或再分发的外部图表不得进入工件。

## 2. 分层策略与数据计划

新 provider ID：`sixmax-reference/0.1`，包命名空间 `sixmax_bot`；质量标记 `experimental-hand-authored`，`strengthVerified=false`。它只代表可追踪的六人参考候选，不宣称多人 GTO、均衡、最优或可靠收益。`baseline-heuristic/1` 与 HU 发行继续独立保留。

| 层 | 必需输入/数据 | 首期行为与后续模型 | 覆盖门 |
| --- | --- | --- | --- |
| 六位置开池 | UTG/HJ/CO/BTN/SB/BB、具体组合、之前全弃牌、真实筹码、整数尺寸 | S01 六位置独立原创 RFI；BB 无未加注开池节点，检查 option；SB 初版 raise/fold，不默认 HU limp | 169 类展开 1326 组合，频率合法、位置正确、BB option 不被算作 RFI |
| 对 open | Hero/raiser 位置、未行动玩家、open 尺度、冷跟/limp、有效筹码向量 | S01 极窄值牌骨架；S02 按有位/无位、盲注与非盲注分别 call/3bet/fold，独立冷跟门 | 每个有效位置对、各已接纳尺度、无 callers/有 callers 独立覆盖；未知不伪造表项 |
| 对 3bet | 原开池与再加注者、Hero 是否原开池者、是否 cold 3bet、尺寸与剩余行动人 | S02 原开池者 call/4bet/fold；cold-call/冷4bet独立，不能拿 opener 防守表替代 | open→3bet 真实路径、已投入金额与价格边界 |
| 对 4bet/5bet | 完整行动序列、全下状态、再加注是否重开、相关双方深度与身后玩家 | S03 分 call/raise/fold、jam/nonjam、冷4bet与5bet；无表不自动把 KK/AK 视为必跟 | 原开池与原3bettor方向均测；短码非完整加注不能当新策略节点 |
| 全下防守 | 多人投入、主池/边池资格、未匹配返还、call 价格、剩余玩家 | S01 仅 AA 继续的参考规则；S03 按联合范围、可争夺底池计算模型局部价值 | 1/2/3+ 对手、覆盖/被覆盖、有人尚未行动、无 raise 菜单 |
| limp/iso | limpers 位置/人数、已投入、Hero 位置、身后玩家 | S01 unsupported 回退；S03 独立 overlimp/iso/BB check，iso 尺度单列 | UTG limp、多人 limp、SB complete、limp-reraise |
| 挤压/冷跟 | opener、caller 顺序、Hero 与其后玩家、联合阻断、尺寸 | S01 unsupported 回退；S03 独立 squeeze/cold-call/冷4bet 表，不能将无 caller 的3bet表复用为真值 | open+1/2 callers、盲注 squeeze、身后再加注 |
| 多人翻后 | 条件化范围、公开牌面、每层 pot 资格、行动次序、SPR 向量、多人存活/全下人数 | S01 公开牌型的保守 value/check/fold；S04 有界联合抽样与行动价值候选，先单加注底池再多次加注底池 | 2/3/4+ 存活、1人all-in、无干边池下注、board-only、不同受益底池 |
| 未覆盖/错误 | 原因码、合法菜单、时限 | 能验证的策略外情形 `check→fold→call→min raise`，有合法菜单才返回；输入非法由父层拒绝/保底，不编造牌/EV | 回退率按节点/原因统计；不隐藏为 table hit |

### 范围制品合同（草案）

新增 `sixmax_bot/data/reference-100bb-v0.json`，另有 `sixmax_bot/data/source-v0.json` 来源与覆盖清单。运行只加载经校验的小型静态数据，无 HTTP、LLM、数据库或外部 Solver。

```text
schema = sixmax-reference/1
id, version, contentSha256, sourceStatus, strengthVerified
settings = {originPlayers:6, startingStackBb:100, sb:50, bb:100, ante:0, rake:0}
sources[] = {id, kind:original|licensed|solver-export, locator, retrievedAt,
             licenseStatus, redistribution, author, inputHash, verification}
nodes[] = {key, positions, publicLine, priceSpec, effectiveSpec,
           actions:[{kind, raiseToChips?, frequenciesByClass}], sourceIds, quality}
coverage[] = {nodeFamily, positionPairs, sizes, stackDomain, supported, fallbackReason}
```

169 类规范 `AA/AKs/AKo`，展开后对子6、同花4、非同花12，合计1326具体组合；显式列全169类和每个合法动作的频率，总和1，省略项不得猜成已验证弃牌。S01 可从明确的 RFI 集合编译全表，其余类明确 fold。JSON 表为运行参考，不当作教学答案或产品已接纳策略包。表的 content hash 覆盖规范化策略/设置/来源内容，不含 hash 自身。

每条表项限定**完整节点域**：位置对/身后人数、原公开路径、精确 raise-to 或已声明的尺度桶、起始深度/当前价格。禁止最近邻静默映射；不同尺度桶明确 `approximate`，离树项返回 `unsupported_price`。增加外部来源时先核准设置、许可、组合、范围方向、动作树、混合频率、EV 原点与数值质量，未查证写 `unknown`，未经许可不打包。本轮无外部数据许可已核验的结论。

### 多人模型必须明确的假设

1. 范围应条件于每个玩家公开动作及此前弃牌；所有存活与已弃玩家的隐藏牌都通过统一无放回发牌建模，不能把独立胜率相乘。首期不估对手真实私牌、不维护经验对手画像。
2. “后面全部弃牌”的联合概率不能套 `Π(1-call_i)`：共同牌张阻断、动作选择与共同对手类型会产生相关性。S04 离线先做共享牌堆的联合范围采样，再按声明的条件行动模型模拟后续；弃牌玩家也有加权隐藏组合，不能总把其牌无条件放回。未知弃牌范围用紧/标准/宽模型包围结果，报告敏感性与采样误差，不称已知真值。
3. 100BB 只规定起始筹码。手中剩余筹码与已投入随玩家不同；记录每个对手的 `min(hero_stack+hero_street_bet, other_stack+other_street_bet)`、Hero 增量风险与全部累计投入。不能只取最短或最长对手的一个“有效筹码”作为整手策略真值。
4. 累计投入可由 `startingStacks[i]-stacks[i]` 在当前未结算决策点取得；`pot` 已含当前 bets，不再加一次。按不同投入高度切 pot，弃牌者贡献死钱但没有资格；每层仅由达到该层且未弃牌的玩家争夺，未匹配部分先返还。当前合法价格以菜单为准。用 PokerKit 结果作为结算 oracle，不复用 HU 双人 payoff。
5. 局部 Q 的原点在当前决策：`E[terminal hero chips]-current hero chips`，fold 为0；初始投入是沉没成本。计入后续支付/返还与每层可得份额、平分/奇数筹码；不把主池 equity 乘整个显示 pot，不将每街 EV 差相加。
6. S01 不计算上述 Q 或范围 equity，只记录公开事实与参考行为。因此 S01 无“行动更赚钱”的结论；多人模型的空缺不被 HU 结果填充。

## 3. 观察与运行合同草案

沿用 `riverline-bot/2` 的请求字段，S01 不添加任何私有字段；产品回复 schema 需声明六人 provider 的来源。`/1` 继续保持原 HU 100BB 语义；六人 provider 拒绝 `/1`、原生HU、非六个10000起始筹码。自100BB演化出的不同当前筹码是正常输入。

| 合同项 | 六人要求 |
| --- | --- |
| 输入 | 严格白名单：现有 `requestId/handId/sessionId/revision/sequence/playerId/originPlayers/actor/dealerSeat/street/ownCards/board/stacks/startingStacks/bets/active/pot/smallBlind/bigBlind/handIndex/history/legal/seed/budgetMs/contract`；拒绝 deck、holes、opponentCards、future board、答案及额外诊断 |
| 座位 | 所有数组、actor、dealerSeat、history.actor 均为 physical seat 0..5；规则 canonical 顺序为 SB/BB/UTG/HJ/CO/BTN。`r=(physical-dealerSeat+5+6)%6` 映射到 canonical；只在观察入口转换一次。输出没有 seat，仅还动作，由产品映回 rule actor |
| 身份 | `playerId` 是当前玩家稳定身份；`actor` 随按钮位置不等于身份。S01 无跨手记忆，不根据别的Bot调用窥探其牌；后续独立 `(sessionId,playerId)` 状态，不在同进程聚合不同玩家私牌。当前请求没有对手稳定ID列表，画像需要新公开合同，另立增量 |
| 金额 | Python `type(x) is int`（bool 非筹码）；金额非负且有界；盲注50/100；raise.amount、history.raise.amount 为当前街总额 raise-to，call.amount 为这次需要支付的增量。all-in 仍表示 `raise` 至菜单 max 或菜单 `call`；不发新 action kind |
| 历史 | history 只含当前公开前缀；call 事件可能无 amount，从盲注、历次raise-to和剩余筹码回放推导 capped call；跨街清 bets、保留累计投入。检查时序、actor范围、street顺序、牌唯一性和账本，不能推断未来行动；不能把每个raise事件都算完整加注而忽视短all-in |
| 当前权威 | `legal` 是规则权威，禁止自行放宽 raise/reopen；检查 actor active 且有行动资格、数组长度6、board街长、`sum(starts)==sum(stacks)+pot`，历史能重建时对齐当前bets/stack。冲突不修造输入 |
| 回复 | 与现有 reply 相同：四项请求身份回显、`source:sixmax-reference/0.1`、`action:{kind,amount?}`、`elapsedMs`、`fallback:string|null`；仅raise带amount；成功 `ok:true,reply`，错误 `ok:false,requestId,error`；stdout只JSONL |
| 诊断 | provider 内部 `DecisionTrace`：policy/data版本、nodeKey、coverage、reason、原目标/实际金额、elapsed；测试可读，默认不经产品回复输出，避免扩大严格schema。策略外回退用120字符以内固定原因码，正常节点行为fallback=null |
| 资源 | 请求≤64KiB、回复≤16KiB、history≤300；单个未完成请求；预算1..1000ms，产品当前300ms；局部deadline提前10ms，父层总窗沿用budget+100ms，预热≤5秒。S01查表/牌型有界；S04抽样只占剩余预算，有固定迭代上限 |
| 隔离 | 独立六人进程/包与严格来源握手；父层核对source、requestId、handId、revision、sequence和合法金额，超时关闭旧进程，不能把旧ready/回复交给新pending；崩溃/坏JSON/超大帧走合法保底。没有后台迟到任务继续写记忆 |

观察隔离属于信息合同，现有 Python 子进程不是操作系统文件系统沙箱。新 provider 不打开产品数据目录、不联网、不导入运行时服务；本包不宣称已经有 OS 级防读取措施。

合法化只处理已声明的尺寸：目标≤max、目标≥min才raise；目标过大可截到max并记录 `size_capped`，目标低于min不能静默提高风险，返回节点定义的call/check/fold或安全回退。没有raise菜单绝不raise。父层最后独立验证，迟到、崩溃、错误策略输出都执行 `legal-safe/1`；其优先序为 check、fold、call、首项（若只有raise取min）。

## 4. 分阶段验证

| 阶段 | 可见行为与策略边界 | 依赖 / 合同 | 验证边界 |
| --- | --- | --- | --- |
| S01 最小闭环 | 可选择独立六人候选并完成一手；六位置RFI+窄值牌应对+牌型翻后；unsupported明确回退 | 固定请求与回复合同；数据v0原创；不需多人Solver | 源仓工程门；产品一次六位置整手/恢复/故障门；0非法/泄露、无六人调用HU；强度未验证 |
| S02 常见翻前 | 按位置/价格的对open、原开池对3bet、防守与显式cold-call，提高表覆盖 | S01；每个节点的表和来源/许可/覆盖先验收，不等外部求解器自动提供真值 | 位置对/离树尺寸/阻断/已投入门；169/1326展开与覆盖矩阵；局部行为证据，不宣称EV |
| S03 复杂翻前 | 4bet/5bet、all-in、limp/iso、squeeze/cold4bet；多人未行动与底池资格正确 | S02；联合范围/后续动作假设、多人结算oracle；数据v2 | 短all-in/reopen、多人全下/返还、多人冷跟、未知分支；局部Q仅固定模型下报告 |
| S04 翻后价值 | 单加注HU留存与3+多人底池的条件范围、有界联合rollout；随后扩3bet池 | S03；独立评估/结算、joint fold模型、可复现抽样/时限 | 小模型穷举oracle、采样区间/稳定性、板面/side-pot/期限；模型局部Q与实战分开 |
| S05 整体评估 | 给出对冻结对手池的收益和不确定性，决定是否扩大发行 | 固定S01或后续候选与独立对手版本；预算和最小收益门预注册 | 配对牌序、六位置轮转、多seed/多阵容、区间与下行；样本不足判未决 |

S02/S03 表的固定情景测试属于行为验证；只有引入可检验的后续行动与结算模型后，才开展局部行动价值门。不能把覆盖百分比或合法性变好写成策略更强。

## 5. 六人参考实现

### 文件与内部接口

以下入口实现了 S01 的源仓参考路径；产品集成边界见 §6。

| 实现入口 | 职责与接口 |
| --- | --- |
| `sixmax_bot/__init__.py` | 独立版本 `0.1.0`；不导入HU |
| `sixmax_bot/contracts.py` | `validate_request(raw)->SixmaxObservation`，冻结dataclass；严格白名单、整数、六维度、起始设置与当前账本 |
| `sixmax_bot/context.py` | `capture(obs)->SixmaxContext`；physical→canonical、公开动作回放、`RFI/BB_OPTION/VS_OPEN/VS_RERAISE/LIMPED/MULTIWAY/UNSUPPORTED`、价格/完整加注次数/全下标记、累计投入与多人深度 |
| `sixmax_bot/cards.py` | 最小 `evaluate/hand_class` 及六人自有made-hand标签；纯牌型函数可溯源提取，排除HU分数；不返回伪equity |
| `sixmax_bot/preflop.py` | `choose_preflop(context,table)->Intent`；精确节点匹配，未知返回reason |
| `sixmax_bot/postflop.py` | `choose_postflop(context)->Intent`；下述公开牌型v0，六人弃到两人仍此路径 |
| `sixmax_bot/reference.py` | 完整169类频率/设置/hash校验；不把未覆盖节点补成已验证范围 |
| `sixmax_bot/runtime.py` | `decide(observation,deadline)->Decision`；本地时限、合法化/回退；无跨玩家记忆 |
| `sixmax_bot/data/reference-100bb-v0.json`、`source-v0.json` | 六位置原创种子表、节点覆盖、设置、来源/质量与hash；不引用外部图表 |
| `adapters/riverline_sixmax/worker.py`、`source.json` | `python -u .../worker.py <package-dir>` JSONL；握手source新ID、contract `/2`，校验独立包hash；不依赖Chipzen SDK或新增pip安装 |
| `adapters/riverline_sixmax/integrity.py`、`client.py` | 校验源码、数据与适配器字节，拒绝额外模块/缓存/符号链接；源仓父层边界负责合法保底、时限、异常帧与进程代际隔离，不冒充产品TypeScript provider |
| `scripts/package-sixmax.py` | 校验白名单文件/数据hash，打包 `build/sixmax-core/`；与HU的 `build/core/` 并存，不触碰来源ZIP |
| `scripts/build-sixmax-reference.py`、`lab/sixmax/rules_probe.py` | 将原创种子显式编译为六位置表；以不改产品的PokerKit进程作小规模工程oracle，不读运行数据、不产生强度结论 |
| `tests/test_sixmax_contract.py`、`test_sixmax_context.py`、`test_sixmax_policy.py`、`test_sixmax_worker.py` | 下列固定场景；使用现有pytest/treys开发环境，临时目录独占；新文件用LF，不改既有Git属性 |

`Intent={kind,raise_to_chips?,reason,coverage}`，`Decision={action,fallback,elapsed_ms,trace}`；正常表项可返回分布，通过 `hash(policyVersion,dataHash,seed,playerId,handId,sequence,nodeKey)` 的固定无状态抽样选动作；重试相同观察可复现，不能由各玩家调用顺序影响。计时数值不要求重试一致。S01 数据全0/1，保留混合策略接口。

### 原创种子表与窄行为（直接编码定义，未验证质量）

RFI 条件：此前只有fold，无limp/raise；目标250筹码，SB目标300；缺raise或设置冲突走安全回退。集合内raise，集合外fold；BB仅免费check，不使用RFI表。语法 `22+` 为所有更高对子，`ATs+` 固定A和同花，低张T/J/Q/K；`KTs+` 为KTs/KJs/KQs；集合去重后显式编译169类。

| 位置 | RFI 集合 |
| --- | --- |
| UTG | `77+, ATs+, KQs, AQo+` |
| HJ | UTG加 `66, A9s, KJs, QJs, JTs, AJo` |
| CO | HJ加 `44,55, A2s-A8s, KTs, QTs, T9s, 98s, KQo, ATo` |
| BTN | CO加 `22,33, K8s,K9s, Q9s,J9s, 87s,76s,65s, KJo,KTo,QJo,QTo,JTo,A9o` |
| SB | 使用独立表项、内容初始同CO，尺寸300；不把BTN/HU的limp分支迁入 |
| BB | 无RFI；无人raise且可check则check |

这张表只是原创工程种子，尤其SB相对BTN的选择、边缘组合与尺寸均待质量门；没有声称这些范围“可靠”。表源 `original-design-2026-11-28`，许可状态 `owner-controlled-not-published`、外部来源none、覆盖仅上述域。不要以未导入的“标准六人范围”解释它。

S01 对手已加注的行为按如下优先级编码，均要求本地账本/设置成立：

1. AA：任何翻前加注路径，存在raise则至合法max，无raise但可call则call；这是人为值牌骨架，不是全下EV结论。
2. 恰好1次完整open、无limp/冷跟/短all-in、opener仍有筹码、raise-to在200..300、其余此前行动均fold：KK优先3bet，Hero相对opener翻后有位用3倍、无位4倍；尺寸超max截max，低于min不抬高；无合法raise时仅在call≤300时call，否则安全回退。
3. 同一单open节点，Hero BB且关闭本轮行动、所有其余玩家均已fold：QQ/AKs/AKo可call；用真实菜单增量，不把open金额当call金额。
4. 其他所有应对、价格/路径未知（包括limp/iso、squeeze、4bet/5bet非AA）：安全回退并标记 `unsupported_preflop_<family>`。KK在复杂节点并非已证明应弃，只是本候选未覆盖。

S01 翻后：区分总存活与仍能下注人数；无有筹码对手可争的新边池时不主动下注。牌型为自己参与形成的set/两张私牌各配公共牌构成的two-pair、straight/flush/full-house/quads/straight-flush时，免费节点最多下注半pot；已有本街下注/加注则check。面对一次下注且没有之后的加注，仅上述强牌、call≤当前pot的1/4时call，其余fold；不算draw equity、不bluff、不check-raise。牌面对自己形成同等最佳五张（board-only）不算强牌；board trips配无关私牌不算set，board two-pair加无关私牌不算two-hole-two-pair。顺子/同花需至少一张私牌参与最佳五张且优于board-only；葫芦/四条须有私牌贡献到组成组（河牌与纯board rank相同排除）。这些牌型条件不能理解成相对范围强度。

半pot下注：无待跟注时 `raise_to=own_street_bet+floor(pot/2)`，合法化后返回；目标低于min则check。其他翻后节点正常保守check/fold为 `reference-postflop-v0`，但无法解析、多人全下边池冲突或离开上述域时 `unsupported_postflop` 回退。正常保守策略与运行失败需分别统计。

### S01 测试场景与完成门

| 场景 | 具体断言 |
| --- | --- |
| 六位置RFI | 每个按钮物理位置0..5，所有169类/1326组合展开；UTG 77 raise、76s fold、BTN 76s raise；SB目标300；BB option check；不存在把physical0永久当SB |
| 单open | UTG open250、其余fold、BB KK→1000；BTN对HJ open250且无caller的KK→750；BB QQ→call150；BB前有caller的QQ走unsupported；多raise不落单open表 |
| 复杂前缀 | open250→3bet1000→4bet2200→5bet、AA继续/非AA明确回退；raise仅菜单min/max内；短all-in后无raise菜单绝不raise；有人all-in但其他玩家仍可行动不能当整手结束 |
| 多人筹码 | 六人起始10000，前缀形成不等剩余；回放capped call、跨街bets归零、折叠玩家死钱；pot含bets不双算；非法ledger拒绝。另用规则层不等起始筹码fixture测试通用边池，不能将其宣称provider支持非100BB起始 |
| 翻后 | 3人pot、单挑留存、强牌小注/小价call、面对raise回退；paired board空牌check/fold；river board straight所有人共享不得价值下注；有all-in且无可争边池不下注 |
| 观察隔离 | 多加deck/holes/对手牌/未来牌/答案/历史私有字段全部拒绝；改变未发送私牌和未来牌、保持同一可见前缀与seed，动作相同；不将不同playerId的私牌留入全局状态 |
| 帧/身份/期限 | handshake source与包hash错误拒绝；过期身份/sequence、重复迟到帧、崩溃、静默、坏JSON、超大行、策略异常均显式legal-safe；超时后旧进程回包不能影响下一请求；预算与计时允许环境裕量，正常300ms预算不得进入父层超时 |
| 产品整手与恢复 | 六人100BB选新provider，固定Hero六位置+轮转完成整手，0非法动作、0泄露、非所有动作均为父层fallback；检查requested/executed；下一手身份稳定、重启/备份导入可恢复，缺包/坏hash明确不可用；HU四深度旧入口不变 |

已实现的源仓复核命令：

```powershell
# 在 Bot 仓库根目录运行；开发依赖需事先准备。
.\.venv\Scripts\python.exe -m pytest -q --import-mode=importlib tests/test_sixmax_contract.py tests/test_sixmax_context.py tests/test_sixmax_policy.py tests/test_sixmax_worker.py
.\.venv\Scripts\python.exe scripts/package-sixmax.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_riverline_adapter_depth.py
```

首版清单已固定在 `adapters/riverline_sixmax/source.json`；首次生成使用 `scripts/package-sixmax.py --refresh-source`，之后默认打包只校验、不自动更新指纹。未来代码变化需新版本/允许指纹及对应验收，不以刷新清单替代验证。现有目标包只可原样复核；不同包不覆盖已有目录。实时worker只依赖Python标准库；工程oracle另外需要现有产品PokerKit环境，缺失即失败，不自动安装。

产品集成需另验六人整手、现有 Bot 边界、座位及深度、类型、组件指纹和 UI/MCP 用户路径。源仓通过只证明六人参考候选的工程行为，不证明局部 EV 或整体强度。

## 6. 产品集成合同

1. `contracts/bot.ts`：保持 `/1`、`/2` 请求原义；reply source加新ID，父层按requested provider核对source，禁止仅把枚举放宽后信任错来源。新增六人golden与拒绝字段fixture；设置/ledger语义双方一致。
2. `runtime/bots/registry.ts`：新增独立六人包目录/来源manifest、provider与worker；可抽一个通用有界JSONL transport，但保留HU兼容。catalog列 `tableSizes:[6]`、100BB/无抽水/无ante、参考等级/强度未证；包不可用不能悄悄替换基础对手。避免当前 `botCatalog()[1]` 的下标耦合扩散。
3. `runtime/game/service.ts`：建桌许可由catalog桌型/深度能力检查；当前“六人只能baseline”与HU专属报错需精确替换；维持六人100BB门。`bots()`沿用physical观察、自有牌、300ms和规则actor映回；持久化requested/executed/fallback，导入备份路径复核新ID与真实replay，不放宽旧验证。
4. `src/modules/play/seating.ts`、`runtime/game/seating.ts`：botIdSchema增加新ID；恢复校验的六人baseline硬编码改为明确新provider许可；不可移除canonical ring、Hero身份和稳定playerIds门。只有新增对手画像时才讨论公开对手ID合同。
5. `src/modules/play/PlayPage.tsx`：catalog筛选已有框架可复用；检查切桌型时的选项重置、底部候选说明与手内来源文案（当前多处只区分HU/基础对手）；新ID要显示“六人参考候选，强度未验证”，无包显示不可用。共享域类型/其他消费点先rg新旧ID再改。
6. 新候选使用独立包和 manifest，不复用 HU 来源 ZIP、哈希或 SDK 安装流程，也不覆盖现有 HU 包。
7. 产品组件锁固定通过验证的源码提交与逐文件哈希，覆盖新包、数据来源和适配器白名单。仅修改文档不要求刷新现有运行快照。
8. 测试：新 `tests/game/sixmax-bot.test.ts`/golden、现有bot/seating/whole-hand/multidepth、UI候选入口与MCP同业务服务。手牌导入含私有replay数据仍遵循当前权限，不传给worker；六人Bot上线不使六人Solver/教学答案自动可用。

## 7. 三类验收互不替代

- **工程合法性**：合法动作、整数/raise-to、观察隔离、座位/身份、时限、迟到/崩溃隔离、结算/恢复与来源字节。门是0非法/泄露，回退原因可追踪；失败则不能发布该增量。
- **局部行动价值**：冻结完整公共节点、各玩家联合条件范围、后续策略模型、可争底池与EV原点，在小模型穷举/独立结算oracle下比较所有合法候选。共同随机数比较差值，报告标准误/区间及模型敏感性；候选胜在特定模型不外推六人均衡。最差模型下行与未覆盖项一起报告。
- **整体强度**：离线冻结对手池（基础对手、独立风格基线、若有许可的独立强对手），候选只替换一个固定席位，其余五对手保持阵容；再轮换候选六位置。每个seed用同一预生成牌序/按钮计划配对旧版与候选，合法发牌顺序保持；相同行动分歧会影响runout，仍保留牌序配对。至少5个独立seed用于pilot估方差，不当作足够样本门。
- 以完整“牌序块×六位置轮转”为聚类单位计算配对bb/100差，区组bootstrap或预注册的cluster区间；不能把同牌序/六次轮转/同桌五个Bot动作算独立样本。按位置、对手阵容、2/3/4+人底池、fallback率和最差seed分别报告。自我对弈只能做稳定性/回归，不是独立强度证明。
- 冻结主指标/对手集合/样本预算/最小实际收益阈值再正式跑，不边看结果边延长并宣布显著。晋级要求主配对差95%区间下界超过预注册阈值，且工程门与下行约束通过；区间跨0或预算不足则“强度未决”。先测pilot方差再决定成本。

## 8. 工程实测与未验证范围

S01 实现独立 `sixmax-reference/0.1`、原创参考表、JSONL worker、父进程边界和不可覆盖打包；生成路径为 `build/sixmax-core/`。策略标记为 `experimental-hand-authored`、`strengthVerified=false`。

| 实际检查 | 版本/环境 | 结果 |
| --- | --- | --- |
| `node scripts/components-check.mjs --bot=../riverline-bot --solver=../riverline-solver` | 历史产品仓库根目录，Node v24.18.0 | 71 pinned files通过，两个源仓HEAD匹配锁 |
| `node --import tsx --test --test-name-pattern="PokerKit: deterministic\|seat mapping:" tests/game/whole-hand.test.ts tests/game/seating.test.ts` | 同工作目录/版本；已有 `.venv-rules`、PokerKit0.7.8；测试名正则使用单个 `|`（此表为Markdown转义） | **2 passed, 0 failed**；六人短all-in不重开、主池/边池/返还与守恒、全位置映射/轮转；不是整套产品验收 |
| 六人四文件pytest：上节命令，另加 `-s` 输出工程摘要 | Bot源仓；Python3.13.14、pytest9.0.2，已有Treys与产品PokerKit0.7.8；最终LF制品manifest生成后执行 | **76 passed，7.16秒**；含900手独立Treys牌型排序对照、169/1326展开、所有按钮物理位置、公开账本、短all-in、通用规则边池/返还、坏包/字节码拒绝、异常/迟到/阻塞stdin隔离；不证明策略EV |
| `scripts/package-sixmax.py --refresh-source` | 新候选首次清单与 `build/sixmax-core/`，无pip安装 | 10个包文件、3个适配器文件固定；校验后打包通过。测试另验证坏包不执行、原目录不被覆盖与同包可重复复核 |
| `python -m ruff check`（仅新增六人包/适配器/脚本/lab/四测试文件） | 既有Bot `.venv`，仓库原规则 | 通过 |
| `python -m pytest -q --import-mode=importlib tests/test_riverline_adapter_depth.py` | 未改HU适配器与五核心文件，既有SDK环境 | **2 passed，0.52秒**；100/50/30/20BB与v1语义、缺起始筹码/泄漏/伪账本拒绝 |
| 产品定向Bot边界/真实HU消费者/座位映射测试 | `node --import tsx --test --test-name-pattern="Bot boundary:\|fixed HU Python consumer\|Bot observation\|seat mapping:" tests/game/bot.test.ts tests/game/seating.test.ts`（管道符为Markdown转义） | **3 passed**；新增六人request也经真实产品schema接受，现有reply schema仍拒绝新source，明确记录产品集成尚未完成 |
| 36手合成整手工程闭环 | 6个按钮物理位置×6个Hero位置，固定seed0..35；Hero被动、其余5席六人候选；每步以真实PokerKit重放 | **283次provider决策，0父层故障保底、0策略异常/本地超时、0非法动作；36手终局均筹码守恒**。81次显式未覆盖回退：limped53、multiway13、vs_open12、vs_reraise3；其余202次正常参考行为。不是强度对局 |
| 行动价值、强度、产品 UI/MCP 及恢复 | 未在源仓工程验证中执行 | **未验证**。不据此宣称产品已支持六人候选或策略更强。 |

Windows 的换行转换会改变 JSON 字节指纹。生成器和打包器明确写入 LF，包测试逐文件校验；冻结 HU 工件保留原始 CRLF 字节。最终 manifest SHA-256 为 `8f2ff1c520d2bfabe000708d0a17fb0eef01f25245a3a00b89181d3c38f3cacb`，参考表语义哈希为 `3ff4e0553e5c415365e8444d79f4c0fb828b4a3287ba55853a2c7d482fdd0ba1`。修正后重跑六人 76 项测试及 Ruff，均通过。

结果仍受以下证据边界约束：

1. **产品集成**：历史产品 schema 接受新请求，但回复不接受新来源。源仓父层客户端不是桌面 provider；整手、恢复和 UI/MCP 仍需按 §6 验证。
2. **参考质量**：S01原创种子仅工程闭环；S02/S03可靠六人范围尚无已接纳数据。外部数据的可得性、价格/尺寸/节点覆盖、许可与数值证据未知；原创建模也必须注明假设与未验证质量。
3. **多人模型**：联合弃牌/条件范围与多人可争底池的可检验模型需S03/S04交付；产品当前HU Solver不能直接生成六人策略。
4. **强度/资源**：对手池与晋级阈值、pilot方差、正式样本预算待S05冻结；当前无六人整体强度结论，不以少量胜率、HU历史或自我对弈替代。
