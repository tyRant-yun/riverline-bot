# 统一策略公共核心：源交付与验收

2026-12-04。本增量实现独立、无外部依赖的 TypeScript 固定表核心。产品主线任务包为 `poker_coach/docs/task-packs/unified-policy-core-2026-12-04.md`；旧五文件核心、旧 provider、产品合同及源策略频率均未修改。仅本地提交，不推送或发布。

## 接口

入口 `policy_core/index.ts` 导出 `PolicyEngine`、`FixedTablePolicyEngine`（`fixed-table/1`）、`PolicyRegistry`，以及 `PolicyContext`（别名 `Context`）、`Position`、`PolicyAction`、`PolicyRow`、`PolicyNode`、`PolicyPack`、`PolicySource`、`SourceIdentity`、`RangeOptions`、`RangeResult`、`LegalAction`、`ActionFrequency`、`DistributionResult`、`DecisionResult`、`ComparisonResult`。

`new FixedTablePolicyEngine(sources)` 接受带固定 hash 的策略表数组，复制来源，避免调用方随后改写输入影响引擎。受信目录负责 accepted/许可/来源证据；构造器拒绝 `synthetic-test`，同时检查规则、重复节点/组合和基本结构。支持的当前执行域为无 ante、无抽水、chipEV 原生 HU 翻前；六人上下文及翻后分布查询明确返回 unavailable，不调用旧策略。

- `range(context, {allowApproximateDepth, allowActionTemplate?})`：按完整公开翻前路径逐组合乘入动作概率，按当前公共牌阻断，拒绝缺行、零联合兼容到达和所访问的低质量节点。返回结构兼容产品 `HeroReferenceRange`。近邻深度、双方起始不等及主动尺寸模板均明确标近似；超出所有参考深度域不套模板。全下与普通加注在任何金额匹配之前分流，非全下不能借同数字命中浅表全下。
- `distribution(context, ownCards, legal?)`：只接受双方对称且精确深度、精确完整路径及当前 actor 节点。返回 `status/source/actions/reason?`，每项 action 使用当前真实整数筹码，frequency 保留浮点，可选 EV 按当前 BB 口径。金额使用 BigInt 验证单位等价和整除，不四舍五入。传入 legal 时整套表菜单必须合法；不删动作、不限幅、不重新解释动作种类。未传 legal 仅供离线对照；实时消费者必须传规则引擎生成的合法菜单。
- `decide(context, ownCards, unitRandom, legal?)`：使用完整浮点累积分布和 `[0,1)` 独立随机值，返回完整同源 actions、selectedAction 和所选 frequency；不使用花色 hash 或最大概率动作代替混频。随机算法及预算监督由上层正式协议拥有。
- `compare(context, ownCards, actualAction)`：精确同源动作对照。菜单外返回 uncovered，frequency/gap 未知；只有完整有限行动 EV 才计算有限的 `maxEV-chosenEV`。频率低不产生错误标签，频率不是 EV。

`context.sourceHash?` 冻结来源；指定的 hash 缺失或深度不匹配时不换其它表。公开 context 不包含私牌或未来牌，只有 distribution/decide/compare 单独接收自己的两张牌。额外注入的非合同私有字段不被读取。range 输出 path 使用表单位，actions 执行输出使用当前实际单位，两者不可混用。

`PolicyRegistry.register(engine)` 注册并在空目录时初始化 active；`get(id?)` 默认返回 active；`use(id)` 全局切换。`replace(engine)` 仅替换已注册同 ID 实例，保留 active 选择。目录自身提供 range/distribution/decide/compare 委托，消费者应每次经此委托或 get 查询，不能捕获旧引擎实例后期待切换生效。

## 实际验证

Windows Node v24.18.0，复用产品已有 tsx/TypeScript，无依赖安装。下面限定测试 11/11 通过，无 skip；严格类型检查通过。

```powershell
node --import file:///E:/poker/poker_coach/node_modules/tsx/dist/loader.mjs --test tests/policy_core/fixed-table.test.ts
node E:/poker/poker_coach/node_modules/typescript/bin/tsc --strict --target ES2022 --module ESNext --moduleResolution Bundler --allowImportingTsExtensions --skipLibCheck --noEmit --types node --typeRoots E:/poker/poker_coach/node_modules/@types policy_core/index.ts tests/policy_core/fixed-table.test.ts
```

覆盖：浮点采样及边界/零概率；范围与分布逐组合一致；公共牌阻断；低频等 EV、有限 EV 差及缺失/非有限 EV；菜单外动作未知；当前 BB 可逆映射与非法菜单拒绝；近邻/不等深度仅展示；域外拒绝；主动模板与全下数字碰撞；缺行/低质量/零到达/六人拒绝；真实牌/未来牌隔离；来源复制/冻结；全局替换及同 ID 目录刷新。

测试数据为手写、标注的 solver-export 结构算术 fixture，只验证协议和数学，不是实际 Solver 导出或产品来源资格证据。此交付不包含数据求解、真实表策略质量、Bot 对战、强度实验、性能承诺或产品 UI/MCP 集成结论。产品按提交 SHA 固定集成后另验；旧策略未改变，未扩大旧 pytest/数值实验。

## 2026-12-05：原生声明树策略消费者

新增 `NativePolicyEngine`（`native-declared-tree/1`）与 `NativePolicySnapshot`。它读取受信适配器提供的已准备当前节点，不自行访问文件、产品研究库或HTTP，不代表实时求解运行器已经完成。输入必须绑定完整当时公开状态的 `postflopStateHash`、Context、输入/原生解摘要、声明模型及实际达标的质量；只向回调传白名单公开字段，自己的私牌仅用于之后的行查询，注入的对手私牌/未来牌不会被转发。

原生状态返回当前逐组合自有到达因子、完整动作混频与可选EV。真实f32概率容差与旧固定表严格容差分离，保留浮点原值，不把最大频率动作当策略。抽样与行动比较已提取为同一个基类供固定表/原生提供者共用；替换注册实例会同时改变范围、分布、决策与比较。缺准备状态、错公共前缀、未知/零兼容手牌、质量不足、非法菜单均返回 unavailable，无替代行动。缺EV不评分、离树尺寸不近似。

输出附 `PolicyModelEvidence`，明确 `given-range-discrete-tree`、模型/输入/解摘要及局部质量，不是全扑克或跨街组合安全证书。是否能在截止前准备真实节点、保持安全范围延续及实际Bot提交/暂停由产品与原生运行器另验；旧provider/冻结核心保持不变。

实际运行新3项与旧11项，共14/14通过；严格TypeScript检查通过。新门覆盖f32混频边界、等EV与非等EV比较、所有身份/质量/合法性反例、私牌/未来牌白名单隔离和全局替换。命令沿上节，再加 `tests/policy_core/native.test.ts`；未执行实战强度测试。

2026-12-05后续：`policy_core/live.ts` 提供真实公开筹码守恒/座位适配、翻牌根的同源范围和数据配置菜单、沿固定原生树匹配行动/发牌及当前账本。自己的牌和对手/未来字段均不进入根范围计划。超出对手可跟额的宣告按有效全下匹配，账本仍核对真实额与未跟注部分；普通离树尺寸不作近邻翻译。新增4项（含双按钮、机会节点、未知尺寸/错误账本及超额下注）与既有14项共18通过，严格类型检查通过；本阶段纯适配门不替代产品PokerKit/原生树实测。

`HeadsUpPolicyEngine` 集中阶段路由并复用同一抽样/比较：翻前读固定来源，翻后分布读原生节点；未准备节点不回到翻前策略。范围查询未指定原生公开状态hash时仍为明确的翻前参考范围，指定后才读取当前原生到达因子。调用方应通过注册器动态取得各阶段提供者，避免捕获旧实例。

零到达执行与评分分开：仅当受信适配器声明来自同一个完整已解原生根的原始策略向量（`policyCompleteness=original-fixed-tree`）、实际Bot自身仍有正到达且原始频率向量有效时，允许沿树使用该固定策略，即使对手公开动作使参考对手到达归零。不补对手范围、不新解局部博弈、不创建替代概率。此时模型证据明确 `conditionalEv=unavailable-zero-opponent-reach`，所有动作EV均不输出、比较不产生gap，范围仍unavailable。缺少完整原策略声明、自身零到达、缺行、离树或质量不足仍拒绝。

数学依据是完整策略在每个信息集定义动作分布，而条件到达分布需要非零分母；CFR的均衡结论属于整个声明博弈的平均策略，见[原始论文的策略定义和定理2](https://papers.neurips.cc/paper_files/paper/2007/file/08d98638c6fcd194a4b1e6992063e944-Paper.pdf)。上述执行规则是对同一固定原生策略的实现解释，不是对新子博弈重求解的安全性证明，也不授予完整扑克或bot/3正式资格。新增一项门覆盖仅原策略可执行、频率保留、范围与EV未知、自身零到达继续拒绝；现有18项加此项共19通过，严格类型检查通过。
