# 六人S01：Solver准确性核验与公开实现对照

日期：2026-11-28。结论：**S01在声明的局部模型中未通过策略质量验证，完整六人强度仍未验证**。工程合法性与策略质量分开；本轮没有修改候选策略、范围、版本/指纹或 `strengthVerified=false`。本文件为本轮唯一文字验收记录，[机器证据](../validation/sixmax-eval-2026-11-28.json)保存数值与输入/源码/制品摘要。

## 范围、版本与运行方法

候选 `sixmax-reference/0.1`，分支 `codex/sixmax-s01`，HEAD仍为 `9cb792c5b61933142821540e8caa03329fe23a90`，含前轮未提交实现。候选manifest固定为 `8f2ff1c520d2bfabe000708d0a17fb0eef01f25245a3a00b89181d3c38f3cacb`。产品、Solver与运行数据只读；只新增Bot离线评估代码、公开来源和记录，不安装、不部署、不推送、不参赛。

Solver仓HEAD `2080e4864ff4e69fd1b22e77a505bfa70189b49f`，使用已有release二进制，SHA-256 `782f66de109b6fd2ce1152d9e51d640007de380fdfd451d5c4825d81db4b7208`；固定上游postflop-solver `9d1509fe5077d019825f833eed04b16d342dfda1`。未构建/安装/修改引擎。已有Solver只支持两人翻后模型；不能验证六位置完整翻前或多人均衡。本轮没有将六人输入改名为原生HU策略或调用HU Bot。

工作目录 `E:\poker\riverline-bot`，Python3.13.14、已有pytest/Treys、产品既有PokerKit0.7.8环境。运行前冻结[完整规格](../../lab/sixmax/comparison-spec.json)，其中包含预算、种子、牌序/位置、对手池、抽样单位和探索性区间定义。

```powershell
.\.venv\Scripts\python.exe -m lab.sixmax.solver_audit --output .artifacts/sixmax-eval-20261128/solver-r1
.\.venv\Scripts\python.exe -m lab.sixmax.match_audit --output .artifacts/sixmax-eval-20261128/match-r1
.\.venv\Scripts\python.exe -m pytest -q --import-mode=importlib tests/test_sixmax_evaluation.py
.\.venv\Scripts\python.exe -m ruff check lab/sixmax/public_baselines.py lab/sixmax/solver_audit.py lab/sixmax/match_audit.py tests/test_sixmax_evaluation.py
```

输出目录须不存在；复现改用新的独立目录，不覆盖既有输出。全部原始输入、原生制品、每手摘要只保留在忽略目录，不读写产品用户会话。小型机器收据记录原始结果摘要和hash。

## Solver核验：真实六人前缀中的两存活者河牌子博弈

构造可由PokerKit重放的6人100BB公开前缀：UTG/HJ/CO/BTN弃牌，SB补齐、BB check，翻牌/转牌双方check。河牌pot=200筹码（2BB），各剩9900。对每个私牌类型，用同一个公开前缀调用真实六人候选，仅发送自己的牌；牌面与对手范围属于**合成压力模型**，不是已知的六人条件真范围。没有考虑此前弃牌相关性，不据此宣称真实六人GTO。

受限树：OOP check或半pot下注100；IP在check后被树强制check，在bet后fold/call；无加注。候选实际选项必须精确落在树内才计分，没有将离树金额吸附到近似动作。树外/多人/翻前均未测。本轮报告的exploitability只指这个两人零和受限子博弈，不是整手/多人Bot exploitability。

四例分别为极化AA/错失顺子、set/错失顺子、带Ac组合阻断、公共皇家同花顺。每例2组合/方，联合去除重叠私牌后归一化；未删除难处理组合。Solver每例最多10秒/64MiB/100000迭代，实际四例全部 `quality-target`。用独立Treys计算每对牌的胜负/平分，以直接筹码结算重算行动Q，再穷举各私牌类型的纯策略最佳应对核验NashConv；不依赖引擎评估器/BR作为真值，也不需要新装SciPy。

实际引擎行动Q与独立枚举的最大误差≤`0.000020`筹码；四例独立NashConv均满足预注册≤0.02筹码。候选与Fish的策略重新在同一受限树下接受双边最佳应对测试，结果如下（数值单位BB/次子博弈，exploitability=NashConv/2）：

| 模型 | S01受限可剥削度 | 公开Fish受限可剥削度 |
| --- | ---: | ---: |
| AA/错失顺子 vs KK/88 | 0.500000 | 0.250000 |
| set/错失顺子 vs KK/88 | 0.500000 | 0.250000 |
| Ac阻断的非对称范围 | 0.391304 | 0.304348 |
| board皇家同花顺 | 0.500000 | 0.000000 |

这些是四个固定问题的值，不能平均后充当整手EV。零到达行动Q保持null；不填零、不将每街EV差相加。

已确认的具体缺陷：

1. 公共牌 `Tc Jc Qc Kc Ac`，自己的任意两张私牌均共享最大牌型；面对100筹码下注，S01因 `board-only` 不算强牌而fold。两人时call应得400的一半、再减当前支付100，局部净值100筹码=**1BB**，fold为0。独立结算和Solver一致，属于明确的策略错误。
2. `2c 3d 7h 9s Jc` 上AA被牌型阈值当成非强牌，选择check；在声明极化范围内，value bet相对check的局部差约**0.66665BB**，Ac阻断例约**0.50003BB**。这是条件模型内结论，不能泛化为所有范围都必须下注。
3. AcKc面对下注时，Ac阻断了对手AcAd，只剩声明的5c4c诈唬；call的局部Q为**3BB**，候选fold。当前策略没有消费条件范围或组合阻断，不能靠牌型阈值通过此准确性门。

## 公开实现与适配边界

实际执行[PyPokerEngine公开样例](https://github.com/ishikota/PyPokerEngine/tree/a52a048a15da276005eca4acae96fb6eeb4dc034/examples/players)，固定commit `a52a048a15da276005eca4acae96fb6eeb4dc034`：[Fish](https://github.com/ishikota/PyPokerEngine/blob/a52a048a15da276005eca4acae96fb6eeb4dc034/examples/players/fish_player.py)、[Random](https://github.com/ishikota/PyPokerEngine/blob/a52a048a15da276005eca4acae96fb6eeb4dc034/examples/players/random_player.py)、[Honest](https://github.com/ishikota/PyPokerEngine/blob/a52a048a15da276005eca4acae96fb6eeb4dc034/examples/players/honest_player.py)，[MIT许可](https://github.com/ishikota/PyPokerEngine/blob/a52a048a15da276005eca4acae96fb6eeb4dc034/LICENSE.md)。原始九文件、版权与hash保留于 [references](../../references/pypokerengine-a52a048/README.md)，不进入实时Bot包。

执行原策略函数和Honest原1000次Monte Carlo/原评估器，未改为自写同名启发式。加载器仅桥接未安装的SDK基类、各自确定性RNG、牌面表示、call增量/街总额和合法菜单；所有整手以PokerKit结算，**不是原生PyPokerEngine比赛**。Random默认call分支概率为零的历史行为保留；选到禁用raise哨兵时按原ActionChecker的非法输出处理fold，共记录545次。这些是基础样例，特别是Random很弱，不能代表当前最强公开Bot。

亦查阅了[Fullhouse Deep CFR公开候选](https://github.com/advitrocks9/fullhouse-bot)。该候选需要NumPy/权重及Fullhouse观察/尺寸适配；当前环境未完成依赖、权重与适配核验，故**未运行、未比较**。项目自报比赛名次/收益没有被当成本轮证据；未以HU项目的历史6max名称冒充六人对手，也未安装依赖或重训模型。

## 480手有界探索性对照

预注册5个seed，每seed两副牌序，每副轮转Hero全部6个位置；4个Hero策略×2个冻结对手池，共**480手，53.52秒**。每个Hero策略在每个池60手。对手五席固定为混合池`Fish/Random/Fish/Random/Fish`或激进池`Random×5`，没有候选自我对弈。每种Hero策略使用相同牌序/位置/公共RNG计划，100BB逐手重置、50/100盲注、无ante/抽水。

指标为候选相对公开策略的**配对收益差**，不是候选绝对胜率。以“一副牌的六位置轮转”为一组，每池10组，嵌套于5个seed；10000次分层bootstrap先抽seed再抽组，不能把480手或每步动作当成480个独立样本。下表95%区间仅为这一小样本设计的探索性区间，未做多重比较/强对手/独立留出认证。

| 对手池 | 相对策略 | S01配对差 bb/100 | 探索性95%区间 bb/100 |
| --- | --- | ---: | --- |
| 混合 | Fish | -1757.50 | [-4538.12, 699.58] |
| 混合 | Random | +3432.72 | [604.32, 5695.59] |
| 混合 | Honest | +549.07 | [-2001.88, 2214.37] |
| 激进 | Fish | -4181.45 | [-6894.43, -2023.72] |
| 激进 | Random | +196.23 | [-1391.32, 1618.83] |
| 激进 | Honest | -2356.83 | [-5254.84, 642.20] |

绝对收益参考：S01在两池均约-29.17 bb/100；Fish为+1728.33/+4152.28，Random为-3461.88/-225.40，Honest为-578.23/+2327.67。Random频繁大额下注使这些弱样例场景的方差和bb/100尺度很大，不适合外推实战收益。候选122次决策中**97次未覆盖回退**：limped38、multiway7、vs_open12、vs_reraise40。它没有证据支持“整体更强”，相对Fish在激进样例池的结果还显示明显下行。

最终送交PokerKit的动作全部合法、480手全部终局守恒；无候选策略异常/本地超时。本轮测得各策略函数最大耗时均低于300ms，Honest最高255.67ms；这是本机离线函数计时，不冒充产品进程/UI时延验收。并未据结果加长样本或调整策略后重挑种子。

## 验收与下一步

- 引擎准确性门：四个固定模型的质量停止、独立行动EV和纯策略BR校验通过；对应范围/树之外未验证。
- 候选策略质量门：**失败**；存在共享最大牌型弃掉正call EV等明确错误，不应以S01工程通过作为策略可用/强度接纳。
- 整体强度：小样本与基础公开样例只能给出探索性对照；没有完整六人Solver、强对手或可靠整体强度认证。
- 新增评估单测 **5 passed，0.37秒**，覆盖皇家同花顺解析值、联合阻断、配对区组与单位、原Random分支/来源、观察隔离；新增评估文件Ruff通过。现有策略/包未变，不重复跑前轮76项或HU回归；封包、固定核心/归档与工作区检查见收尾核验。

按当前“验证/比较”授权，已记录缺陷而未改策略。后续策略增量优先修正确定性平分/价格判定，补条件范围/阻断与常见翻前防守，然后冻结新版本，用本包同规格复测；先修缺陷再增大样本。强公开对手适配和正式样本预算需单独固定，不以本轮均值决定发行。

收尾核验：34个本地链接、候选10个封包文件未变、HU五核心指纹与六份归档指纹、九份公开文件与固定上游Git blob逐字节一致、记录的源码/原始制品hash、新增评估文本LF/空白及 `git diff --check` 全部通过。产品与Solver工作区干净；保留前轮Bot实现diff及本轮评估新增，未提交/推送。
