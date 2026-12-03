# 08：期权Vega策略

## 可选Bar信号与Tick算法回测

仅原08的`run_backtest.py`新增`--execution-model tick`，默认`bar`保留原回测。
不修改z01/08或10的启动配置，不连接CTP或DolphinDB，不读取、迁移或重置Live检查点及每日计数库。
选约、Vega配仓、IV、Delta、指数特征和分钟帧继续使用原Bar输入；Tick只提供执行报价及一档模拟盘口。
改变成交时间和数量会改变后续实际持仓及对冲轨迹，不要求与Bar撮合报表相同。

Tick执行复用公共`NTAlgoRuntime`，使用回测引擎的模拟时钟：默认等待10秒、每轮3次、冷却180秒，
首次对手价0跳，重报相对最新对手价偏移1跳；只重报剩余量。撤单回报先入账，再推进算法任务。
目标变化只停止对应合约任务，不重置其他期权任务；已确认部分成交仍触发原策略对冲。
Bar不更新执行盘口，也不放行`next_market`等待的子单；该模式在Tick回测中等待本合约严格更晚的报价。
`native`模式允许向当时已知的Tick盘口提交，不回用订单产生之前的历史成交。

启动参数集中在[策略YAML](config/strategy.yaml)的`m5_index_blend_tick`项，策略与风险参数
继续读取[vega_backtest.json](config/vega_backtest.json)。原`m5_index_blend`继续用于Bar回测。
Tick项默认区间为2026-11-26至2026-12-01，`data_mode: prepared`直接读取
`/workspace/data/temp_bomber1/dx1/data/prepared`；该目录须直接包含`manifest.json`、
`index.feather`和`issues.feather`，且包含IM M1与MO M5的对应日期数据。
基础资料显式读取`/workspace/data/temp_bomber1/ctp/role`中的`opt_basic.feather`和`fut_basic.feather`。
指数文件独立配置在`index_feature_file`和`index_feature_config`，当前指向远程日志中已读取的
2026-11-20至2026-12-01版本。更换数据位置时修改该Tick项，Bar、指数与Tick均须覆盖回测区间。
**固定CTP字段，无需tick_manifest.json，也无需重复配置字段映射。**
同一YAML启动项的`tick_sources`已配置远程期货、期权Tick根目录，无需逐日列路径：

```yaml
      start_day: "2026-11-26"
      end_day: "2026-12-01"
      tick_sources:
        - /workspace/data/temp_bomber1/ctp/tick/fut
        - /workspace/data/temp_bomber1/ctp/tick/opt
      tick_availability: received
```

按固定的`根目录/YYYY/YYYYMMDD/`结构，先依据`start_day/end_day`选择日期目录，
再读取其中的CSV/Feather；不会进入区间外的日期目录扫描文件。根目录、年份目录、单日目录和具体文件均可填写。
已声明的单文件夹输入继续可用。重叠路径去重；相对路径按`pro`运行目录解析。
行内`TradingDay`仍二次过滤；所有配置路径在区间内均无可用文件时明确报错，不回退读取其他日期。
须覆盖所选区间及可能交易的期权和期货。数据可混合多个合约，未注册合约过滤。
字段固定为`InstrumentID、TradingDay、ActionDay、UpdateTime、UpdateMillisec、receivedTime、
BidPrice1、BidVolume1、AskPrice1、AskVolume1、LastPrice`。
`tick_availability`中`received`使用接收时间排序；
`event`假设行情在事件时刻即刻可见，缺少接收时间时只能使用此假设，报告会保存该口径。
无时区时间按Asia/Shanghai解释；ActionDay缺失时使用TradingDay，CFFEX日盘不猜测夜盘日期。

快照只生成QuoteTick，不把累计Volume增量视为真实逐笔成交。缺边价格、CTP DBL_MAX及无量侧在执行缓存中无效，
不回退Last或Bar。原生QuoteTick需数字价格，缺边用零数量编码；该侧价格仅用于序列化，不能作为执行参考。
此模式强制`liquidity_consumption=True`，不使用无限盘口量或排队位置模型；涨跌停时的新增期权风险规则仍须单独确定。
快照不能还原两次更新之间的排队与成交过程；报价接收时间与模拟交易延迟是显式假设，不能宣称复现每笔Live成交。

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1

# 使用已选中的完整Bomber SDK解释器；原生验收使用合成行情。
python -B -m tests.run_option_tick_native

# 先填写YAML中的tick_sources及本机数据路径，全部回测参数从YAML读取。
python -u \
  demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend_tick
```

离线回测没有必需的账号或DolphinDB环境变量；当前入口不加载`env_file`，不要在该启动项中添加此字段。
默认显式零报单/撤单延迟，可分别设置非负毫秒值；不会将真实时间等待用于回测。
Tick启动项选用`native`以按当时已知盘口下单；如改为`next_market`，会额外等待本合约下一条更晚Tick。
Tick模式不能使用仅认证Bar的`--replay-inputs/--prepare-replay-inputs`，Bar的prepared数据仍可使用。
`same_init`保留逐事件回调顺序，不启用原生Bar合批优化。当前文件Feed仍全量排序，应先验证短区间，再评估内存和性能。
除原财务报告外输出`algorithm_events.jsonl`，记录子单、定价、撤单及冷却任务状态；`summary.json.tick_execution`
保存Tick来源、可见时间口径、算法参数、报单次数及延迟配置。没有匹配Tick时拒绝回退Bar撮合。

本地无完整编译SDK时，执行`tests.test_option_tick_backtest`验证实际Python算法、风控及归属链，
其SDK和撮合回报是替身。正式使用前须在目标完整SDK执行上面的原生验收，并以真实短区间数据核验财务报表。

## 独立CTP进程（新入口）

与10同时运行时使用 `run_direct.py`，无需启动 `demos/shared_account/account.py`。
先正常停止旧08、10及旧账户服务，保留全部原状态文件。

```bash
PYTHONPATH=.:/workspace/worker/pj/KiChaos IMPLUSE_VERSION=all \
  /workspace/worker/env/chs-live/bin/python -u demos/08_option_vega/run_direct.py \
  --connect --enable-orders --confirm-simnow --run-forever
```

默认读取本目录 `config/.env`、`config/strategy.yaml` 的 `live_simnow`，
新策略ID为 `option-vega-direct`，成交账本和信号分别保存在
`results/direct/state.json`、`results/direct/signal.json`。首次零归属启动，
以后自动从这两个新文件恢复。原08检查点、信号及柜台残留仓位不会被接管或自动平掉。

按原 `FrontID + SessionID + OrderRef` 保存策略关联，取得 `ExchangeID + OrderSysID`
后匹配成交。重连查询活动单和真实成交，补记漏回报、去重后才重新授权；
网络断开可重建会话重试三次。跨日结转本策略今昨仓，存在未结束过夜订单时闭闸等待核验。
冻结按策略/合约/方向/今昨桶持久化，部分成交只消耗相应冻结，撤单只释放剩余量。
平仓分阶段先昨后今，反手在平仓成交后才开新方向。
SHFE/INE使用明确平昨/平今；DCE/CZCE/CFFEX发送通用平仓，逻辑归属按昨优先扣减，
物理桶仍由交易所规则决定。

`demos/shared_account/account.json` 仅提供纯账户设置；默认两进程共用
`demos/shared_account/results/daily_orders.sqlite3` 原子累计同账户200笔日限额，
无需额外服务。不要为两个进程指定不同的 `--counter-file`，也不要清除计数文件。
账户总量/名义限额须为null，各策略原有有限风控及柜台资金核验继续生效。
不带三个连接授权参数运行同一文件，可离线检查配置。
现有 `run_live.py` 及其原运行方式保留。

08与z01的NT直连统一使用各自`config/strategy.yaml`中的`direct_nt_algo`启动项。
原08使用`--config-file demos/08_option_vega/config/strategy.yaml --config-id direct_nt_algo`，
z01使用`--config-file demos/z01_08_option_vega/config/strategy.yaml --config-id direct_nt_algo`。
两份启动项完整声明各自账户、env、报告、计数和检查点路径：原08沿用`results/direct/v4`，
z01沿用本账号的`results/direct`。若部署实际使用其他检查点，保留原路径并用CLI覆盖。
两者首次偏移0跳、重报每次前进1跳，等待10秒、最多报单3次；连接与报单仍须显式授权。

以**回测、Live、自定义特征**为三条主线。两个入口使用相同的策略、风险校验机制和特征契约，执行与仓位由`bomber/framework`负责。默认MO认购、同月IM和000852指数；IV与Delta使用同月期货价格，选约/增仓/退出/对冲保持原strategy1逻辑。

本文对应当前代码与随附配置，历史交付文档中的命令不作为当前默认值。阅读入口：

- [策略逻辑与计算公式](#1-策略逻辑)
- [回测启动与数据要求](#2-回测)
- [Live启动、恢复与持续管理](#3-live)
- [自定义特征生成与使用](#4-自定义特征)
- [启动参数、策略参数与默认值](#5-参数参考)
- [验证、日志及常见错误](#6-验证与诊断)

## 目录

| 文件 | 职责 |
| --- | --- |
| `run_backtest.py` | 文件准备、公共模拟Backend/结算接线及回测报告 |
| `run_live.py` | 在线参数、行情/参考/执行渠道选择、期权时段接线及公共常驻调度启动 |
| `run_worker.py` | IPC worker入口，复用公共worker，不创建CTP交易连接 |
| `feature/` | 特征生成/导出、声明加载、标准文件读取及回测分钟帧适配 |
| `strategy.py` | 策略决策、实际自有仓位管理与执行回报处理 |
| `vega_signal.py` | 策略配置、共享JSON参数声明、风控限额转换、数值算法与信号状态 |
| `live.py` | Live分钟帧适配、健康检查、公共执行装配与只读诊断 |
| `recovery.py` | 应用恢复/跨日约束、Recording窗口状态续接，调用公共账户与持久化能力 |
| `config/strategy.yaml` | 启动模式、数据路径、交易日、输出目录与依赖JSON路径 |
| `config/vega_backtest.json`、`config/vega_live.json` | Vega预算、选约/对冲时点和风险参数 |
| `config/market_dolphindb.json` | 公共行情源配置：流表、时间标签、量口径和时效 |
| `reports.py` | 复用公共交易日报告，追加08信号及保存只读策略快照 |

解析、结算、模拟撮合、目标差额、OMS、归属、风险、日历及共享账户复用[框架](../../bomber/framework/README.md)。探针/验收在[scripts/integration/options](../../scripts/integration/options)，测试在[tests](../../tests)。目录不保留旧模块的转发壳。

回测在`run_backtest.py`、Live在`live.py`创建`OptionVegaStrategy`，声明各自的行情周期、来源及执行路由，并直接调用公共`assemble_strategy()`；策略文件不负责运行环境装配。

同步到服务器时须同步本次删除项，不能只覆盖新增文件。根目录`features.py`已迁入`feature/`包；策略目录下的`continuous.py`已合并到`run_live.py`与`recovery.py`，`configuration.py`的两个共享函数已合并到`vega_signal.py`，须删除服务器上的这些旧文件，不保留转发壳。持续运行由公共`bomber/framework/trader/runtime/live/continuous.py`维护，YAML/JSON解析由公共`bomber/framework/cli.py`维护。旧辅助模块导入路径已由工厂、脚本和测试统一替换；两个运行入口及JSON检查点格式保持不变。

## 1. 策略逻辑

实现见[strategy.py](strategy.py)，数值公式与配置见[vega_signal.py](vega_signal.py)。本节描述当前执行行为，公式例子不是实际回测或成交结果。

### 1.1 组合目标、输入和数量含义

策略每天在指定时点新增认购期权空头，用Vega预算决定新增手数，在若干对冲时点用同月期货调整已成交期权的Delta敞口。当前没有均线交叉、指数突破或“IV高于历史波动率”才开仓的条件。

| 输入/数量 | 用途 |
| --- | --- |
| 指数特征值`I` | 作为执行价过滤基准，要求`K > I`；可以是原始指数、MA20或价格量纲的组合特征 |
| 同月期货收盘价`F` | 反解IV、计算Greeks、评估退出，不能直接用主力合约或指数特征替代 |
| 期权收盘价`C`、执行价`K` | 定价、时间价值过滤及退出指标 |
| 期权/期货条款及交易日历 | 上市期、到期月、剩余交易日、乘数和合约映射 |
| `actual` / 日志`positions` | 框架已经记账的**本策略**净仓，负数为空头；不是全账户总仓 |
| `working` | 本策略仍在途的带方向委托数量 |
| `option_goals` / `future_goals` | 希望达到的目标净仓，不是本次买卖增量，也不证明已成交 |

Recording只记录目标，没有成交持仓；Model的持仓来自模型成交；SimNow来自归属到本策略的柜台成交。多个策略可以持有同一合约，持仓所有权由公共归属账本与策略ID确定，不采用“每个品种只能由一个策略管理”的约束；同一物理账户的执行写入仍需通过共享账户服务协调。

### 1.2 每个Bar是否都会交易

当前帧路径以`valuation_ns`作为估值时点，以`request_ns`记录实际消费/请求时点，按上海时间判断日内时点。上游封闭帧后不再补入迟到数据；封闭不代表所有候选都齐全。

每帧按以下顺序处理：

1. 读取实际仓位和在途数量，保护已停止交易、待现金结算的期权。
2. 恢复后等待持仓依赖获得新场次行情，未齐返回`RESUME_WAIT`，超时按实际缺失原因报错。
3. 到达显式最终清仓日/时点时优先清仓，并返回。
4. 到达当日`option_slot`时选约、增仓，再评估期权退出。
5. 到达`hedge_slots`时评估期货Delta对冲。
6. 业务目标有变化才提交完整组合，执行端根据实际仓位及在途计算订单差额。

不是每分钟都会下单；错过`option_slot`不会在之后任意分钟补开。M5期权之间可由M1期货/指数继续推进决策，旧期权报价保留其真实时间并接受时效检查，不读取未来M5价格。

### 1.3 选月与选执行价

只有当前时点等于`option_slot`、当天尚未处理选约，并且没有期权在途委托时，才尝试选约。当前JSON模板设为14:00；不加载模板的原始CLI默认是13:58。

从外部提供的当日认购链筛选：

1. 合约仍在上市区间，尚未达到停止交易时点。
2. `K > I`，剩余交易日不少于`min_remaining_days`。
3. `entry_quote_policy=synchronized`要求三腿缓存时点都等于本帧；`latest`读取当时已完成且未超龄的最新报价，允许13:58读取13:55期权M5，禁止使用14:00未来价格。
4. 在以上合格合约中取最近的最后交易日，再计算该月份的Greeks。
5. 每个`delta_targets`档取Delta距离最小的候选；同一合约可命中多个档。

这里使用的是多头认购正Delta；卖出后风险方向由负手数体现。选择最近合格月不等于读取主力标记换月；所选月IV全部不可用时，不自动再选下一月。无候选、整手配仓为零或累计限额拒绝后，当日机会也视为已处理。存在期权在途而跳过时，不会自动延后到另一个配置外时点。

### 1.4 IV、Greeks与缓存

`source_iv`使用同月期货价反解Black76认购IV，搜索区间为`[0.0001, 5.0]`，二分64次，保留源代码的价格边界和迭代行为。设波动率为`sigma`、交易年期限为`T`：

```text
d1 = (ln(F/K) + sigma² × T / 2) / (sigma × sqrt(T))
d2 = d1 − sigma × sqrt(T)
C  = exp(−r × T) × (F × N(d1) − K × N(d2))
```

`N`为标准正态累计分布，`phi`为密度。当前Greeks沿用源口径：

```text
Delta = N(d1)
Gamma = phi(d1) / (F × sigma × sqrt(T))
Vega  = phi(d1) × F × sqrt(T) × exp(−r × Tc)
```

剩余交易日`Ndays`不含当日、包含最后交易日。开仓`T=Ndays/252`；对冲另外加当日剩余分钟`R/(240×252)`。`Tc`为到最后交易日的自然日差/365，用于Vega折现。定价函数保留源代码全天240分钟、15:00结束的期限口径；Live是否在14:57暂停由外部期权日历决定，两者职责不同。

只有`C − max(F−K, 0) >= min_time_value`才尝试新IV。新计算不可用时，沿用本策略最近一次成功反解的IV，不限制缓存年龄，与旧版`_iv_cache`一致；仍用当前价格和期限重算Greeks，不刷新旧IV时间。`max_iv_age_seconds`及对应CLI仅为旧配置兼容保留，不再生效。

当次计算与历史缓存都无可用IV时，对冲只跳过该合约，继续汇总同月份其他有效合约，不再冻结整月份期货目标；整月没有有效贡献时该月目标归零。缺少新鲜期权/期货价格仍报错，`max_market_age_seconds`及执行端风控保持原样，不能靠IV缓存绕过行情检查。5点反解门槛、选约、退出、成交与对冲时点、限仓及费用均不因这次IV对齐而改变。当前IV算法不额外做搜索区间可达性及最终重定价误差检查。

### 1.5 Vega预算与新增手数

`nav`是策略的配置本金，不自动跟随账户净值复利变化。每日新增配仓共享预算：

```text
B = nav × vega_budget / 100
每个选中Delta档j：
    w_j = 1 / (Gamma_j × 期权乘数m_j)
    D   = sum(w_j × Vega_j × m_j)
    a_j = B × w_j / D
```

取整前理想条件下`sum(a_j × Vega_j × m_j)=B`，且各档的现金Gamma贡献相等，并非各档手数或Vega相等。重复命中同一合约先合并`a_j`，不会让每档分别再用一份预算。

`Vega`按`sigma`变化1.0计量。例如`nav=40,000,000`、`vega_budget=1.25`，`B=500,000`，对应波动率上升1个百分点的线性现金敏感度尺度为5,000。预算参数不是保证金比例或1.25倍本金。

合并后依次Python `round`取整、应用单合约增量上限、总量超限时同比缩放并`int`向下取整、去掉0手，最后转成负数空头增量。`round`为半偶舍入；缩放后的余数不再分配。因此实际配仓可能低于预算或为零，不保证达到理论Vega额度。

### 1.6 累加旧仓、常规退出与限额

当日负增量累加到已有**目标**，保留未被选中的旧合约。例如原目标A=-1，当日新增B=-1，最终A=-1、B=-1；再次选中A则可能变成A=-2。若超过累计单合约或期权总手数上限，拒绝整批新增，保留原目标，记录`RISK_LIMIT`。

每日分配使用新预算B，不先扣除旧仓Vega；累计风险不是通过“总组合Vega恰好等于B”控制，仍受手数和公共执行端限额约束。

同一`option_slot`内先处理新增目标，再对所有非零、未停止交易的期权目标评估：

```text
退出指标E = C − (F − K)
E <= 0 → 该期权目标设为0
```

这里没有`max(F−K,0)`，与IV筛选的时间价值口径不同。例：`F=7100,K=7000,C=100`时E=0，目标置零；`F=6800,K=7000,C=30`时E=230，不退出。`close_remaining_days`只是旧参数兼容，不是“剩2天必平”的现行规则。没有新候选时仍可评估旧目标退出；若有期权在途，本帧选约和常规退出均不执行。

新增与退出在本帧合并后提交，不强制先开仓再平仓。目标置零之后仍需真实成交才能认为实际持仓已归零。

### 1.7 Delta对冲与零期货仓

保留原有`hedge_slots`定时对冲：该日/时点登记各月份重算任务，无在途的月份立即重算；仅本月有在途则保留待办，成交后按最新实际持仓及当时已可见报价补做，其他月份不受阻塞。另外，每笔普通期权成交入账后（包括部分成交、全部成交及买入平仓），立即按该月份**已成交actual**重算同月期货目标：

```text
exposure_f    = sum(actual_option_lots_i × option_multiplier_i × Delta_i)
future_goal_f = round(−exposure_f / future_multiplier_f)
```

例如空1手认购、乘数100、Delta=0.30、期货乘数200，计算`round(0.15)=0`；所以有期权持仓而没有期货仓位不必然异常。空10手时为`round(1.5)=2`。所需手数超过`max_future_lots`时报错，不静默截限。

这是期货最终目标，不是新增买卖量。刚提交但未成交的期权新增不提前纳入；待平但未成交的期权仍属于敞口。成交触发仅重算对应月份，不修改期权目标或消费`hedge_sent`中的定时标记。期货已有同方向在途时，执行端按实际仓位加在途量只补不足；若调整方向与尚未结束的在途量冲突，保留最新目标，收到后续期货成交回报后继续推进，不等下一个定时点。期货回报只有本月存在定时待办时才补算Greeks，不递归对冲。

本次成交触发与定时对冲共用同一IV缓存、缺失处理、Delta公式、整手舍入及风险上限。缺IV时先沿用成功缓存；仍没有IV则只跳过该合约，汇总同月其他有效合约，整月无贡献时目标归零。价格时效、手数和名义金额限制保持有效。正常到期现金结算、最终清仓和停机不触发重新开对冲仓。

日志`OPTION_FILL_HEDGE_CALCULATED`记录每笔期权成交后的计算目标；`OPTION_FILL_HEDGE`表示向执行端提交，`FILL_HEDGE_WAIT_WORKING`表示等待相反方向的原在途量结束。`next_market`保持原样：立即计算和提交不等于同一时间戳保证成交，仍需对应期货后续真实行情。没有新增追价、撤单重报或假定成交。

### 1.7.1 旧版选约与规模对齐回放

2026-11-20对齐回放显式使用`--option-slot 13:58 --entry-quote-policy latest`。
同一份`index-blend.csv`标准数据包含原始`close`及`ma20/ma60/index_blend`；
改用`--index-value-field close --index-signal-minutes 5`后，只在真实5分钟端点
缓存原始指数收盘价用于选约：13:58读取13:55指数M5端点，而不是13:58的M1值。
M1报价及决策时钟继续推进。文件、声明、可见时间及其他行情保持原样，
不重新生成特征，也不将MA值当原始指数。

`--max-option-lots 0 --max-total-option-lots 0 --max-future-lots 0`表示按旧版
不设置这三项手数限制：配仓不再做100手截限／200手缩放，累计目标不再因这组
阈值被整批拒绝，期货也不会被100手限制阻断。0会转换为公共风险契约的`None`，
不是将目标手数变为0。名义金额、报价时效、保证金及拒单处理仍生效。
默认参数和原JSON限制保持不变，只有这次显式对齐命令启用上述设置。

按实际持仓计算、每笔期权成交后即时补对冲、原五个定时点、显式零目标平仓及
公共到期结算继续保留。13:58仅使用当时已可见报价生成目标；在`next_market`
与M5数据下，期权通常最早14:00成交，期货随后M1成交，不伪造旧回测13:59成交。

### 1.8 最终清仓、现金结算和恢复

2026-11-20月份待办补丁：`hedge_sent`表示时点已登记，未完成月份另存于
`pending_scheduled_hedges`，检查点保存并校验原时点。恢复后仍等待新鲜行情；
被多个时点阻塞的同月任务可合并为一次当前实际持仓重算，日志保留所有原时点。
`SCHEDULED_HEDGE_DEFERRED`记录延期月份，`SCHEDULED_HEDGE_CALCULATED`记录原时点
及完成时的目标，`SCHEDULED_HEDGE_RETRY`记录成交后确有目标变化的提交。
到期、最终清仓及停机不因为待办重新开仓。

性能只缓存静态InstrumentId字符串、反向身份索引及已验证的交易日计数；
不缓存实际仓位或在途数量，健康依赖查询也使用同一权威批量接口。
`performance.json`新增`strategy_position_snapshot`耗时及
`strategy_static_identity_builds`计数，用于核查全周期瓶颈；prepared解析、数据校验、
行情时钟、撮合、IV/Delta公式、费率与回测周期均沿用本轮对齐基线。

回测把最后一个交易日作为`final_day`；Live仅显式提供`--flatten-day YYYYMMDD`才指定主动清仓日。到当天`flatten_slot`及以后优先清仓，不再选约或对冲；有在途先等待，后续帧重新检查。`flatten_requested=true`只表示进入过清仓分支，不证明全部成交。

正常午休、收盘或操作员停止是保存持仓的生命周期操作，与策略主动清仓不同。已停止交易的期权不再发送普通平仓，而由公共现金结算模块处理实际残仓；回测缺最终结算资料不能用最后close替代。Live成交事实来自柜台，模拟结算不会写成真实账户事实。

Model/SimNow恢复后以已归属成交数量重建目标，不继续旧会话未完成开仓意图，等待持仓依赖更新。Recording只续接内存目标与每日选约标记，不把零成交当成旧目标被平掉；重启Recording进程是新的观察会话。

## 2. 回测

在安装Bomber原生扩展及依赖的环境中，从项目根目录运行：

```bash
python -u demos/08_option_vega/run_backtest.py \
  --data-root /实际数据根目录 \
  --index-feature-file /实际路径/index-minute.csv \
  --calendar-id china.cffex \
  --option-product MO --future-product IM --index-code 000852 \
  --start-day 2026-09-01 --end-day 2026-09-11 \
  --frame-wait-seconds 5 --bar-timestamp end \
  --log-level WARNING --no-tearsheet --require-fills
```

`--data-root`按公共路径规则推导交易腿与基础条款；期货与资料可逐项传`--fut-dir --fut-basic --opt-basic`。期权M1固定使用`data_root/kline/opt`，自定义`--opt-dir`仅用于M5。不读取`.env`补文件路径。完整参数见`python demos/08_option_vega/run_backtest.py --help`。

### YAML启动参数与JSON策略参数

回测和Live入口均复用公共`bomber.framework.cli.ConfigArgumentParser`，共用[config/strategy.yaml](config/strategy.yaml)，通过不同配置ID选择各自参数。安装YAML读取依赖后，可直接启动回测：

```bash
python -m pip install -r bomber/framework/requirements-config.txt
python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend
```

配置采用`experiment_setups -> 配置ID -> 参数名/值`，`description`仅作为说明。`m5_index_blend`与M5启动命令一致：期权M5、期货/指数M1、14:00开仓、原生日历、`index_blend`列以及`next_market`撮合；`opt_dir`须指向真实M5文件。`live_recording`、`live_model`、`live_simnow`分别用于三个Live执行模式。各入口只加载选中的配置，不混入其他ID的参数；把回测ID传给Live会报未知参数。复制一组参数即可添加实验，不需要修改Python。

模板中的`data_root`、M5 `opt_dir`、特征文件路径和起止日期是部署示例，首次使用必须改成当前机器实际覆盖的数据。可直接覆盖路径和日期，无需修改代码：

```bash
python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --data-root /实际路径/数据根目录 \
  --opt-dir /实际路径/M5期权目录 \
  --index-feature-file /实际路径/index-blend.csv \
  --index-feature-config /实际路径/index-blend.csv.dataset.json \
  --start-day 2026-07-01 --end-day 2026-08-24
```

上述特征文件需真正覆盖所选日期、代码和历史可见时间。修改回测日期不会生成缺失特征或行情。

启动YAML引用`strategy_config: demos/08_option_vega/config/vega_backtest.json`或`vega_live.json`；策略JSON保存`nav/vega_budget/delta_targets/option_slot/hedge_slots`和持仓、名义本金等限额。回测与Live保留各自原有手数上限，不把回测100手配置直接用于Live。`delta_targets/hedge_slots`在JSON中使用列表，仍复用原有CLI类型和`OptionVegaConfig`业务校验。

Live启动YAML通过`market_config`引用`config/market_dolphindb.json`，原始指数Schema仍在`feature/index.json`。账户凭据继续从用途专属环境变量读取，不放入JSON。日期、模式、状态文件、连接/报单授权和运行时长放YAML，策略JSON不允许这些字段。

优先级为**显式CLI > 启动YAML > 策略JSON > 原有默认值**；YAML中的`null`沿用下一层。现有CLI或旧YAML内的策略参数仍可作为显式覆盖，不自动改写用户文件。仅使用CLI时也可传`--strategy-config /路径/参数.json`，无需YAML依赖。例如同一数据集改用MA20：

```bash
python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --index-value-field ma20 \
  --report-dir tests/results/backtest/option-vega-m5-ma20
```

配置键使用`start_day`、`index_value_field`等参数名，也接受`start-day`形式；`--config_file/--config_id`保留下划线别名。日期、时点和指数代码应加引号，如`"2026-08-13"`、`"14:00"`、`"000852"`；布尔开关写`true/false`，可重复参数（如`commission_product_multiplier`）使用YAML列表。所有相对路径（包括YAML引用的JSON）与普通CLI一致，按运行目录解析，示例应在`pro`根目录启动。

文件不存在、ID不存在、重复键、未知参数、类型/枚举或互斥选项错误均停止启动；配置不会新增任意Namespace属性，也不会绕过M5对齐、数据覆盖或特征可见时间检查。回测与Live报告的`parameter_config`均记录文件路径与配置ID。普通CLI和`--help`无需PyYAML，也不强制使用配置文件。原`config/backtest.yaml`已统一更名为`config/strategy.yaml`，同步时删除旧文件并更新启动路径。

- 分钟行情使用真实期权与同月期货；`--bar-timestamp start/end`声明交易腿源标签，期权可用`--options-bar-timestamp`单独覆盖。不会以前一分钟价格补造同步开仓输入。
- 指数是标准特征CSV/Parquet，旁边必须有同名`.manifest.json`。Schema/计算版本、原始字节SHA256与时间标签均核验。传输需保留文件字节，包括换行格式。
- 可传`--calendar-id china.cffex`直接调用框架`NativeCalendarProvider`，无需导出或加载日历文件。日历保留回测开始日至规则维护末端的日期，回测行情仍只加载`--start-day`至`--end-day`，避免在回测末端把日历不足误判成临近到期。报告记录日历标识、规则版本、指纹和实际交易日范围。当前原生日历维护至2026-12-31；超出维护范围或原生扩展不可用时明确报错，不回退为工作日猜测。
- `--calendar`仍可提供完整`date/is_trading_day`文件，与`--calendar-id`互斥；两项均省略时沿用已知行情日期推导。期权到期判断需要足够的后续交易日；超过已知日历末端时，只有剩余日期下界已达到对应阈值才允许继续。
- 每日期权交易时点默认13:58，对冲默认10:00/11:00/13:30/14:00/14:55。每日新增目标累加，持仓使用成交归属数量；总量与单腿限额仍生效。
- 最后回测日默认14:50清仓，指数还须至少覆盖之后两分钟，交易腿也需真实后续报价完成撮合。`remaining_positions_or_working`和`report_errors`必须为空。

日历日期不代表文件已覆盖该日期。按日预检会一次检查全部请求交易日，分别记录`MISSING_OPTION_CHAIN`与`MISSING_INDEX_FEATURE`：前者同时给出与条款匹配的认购文件数和上市期内候选数，后者给出当日指数特征分钟数。失败日志展示前10个缺失日期及实际期权目录、条款与特征路径；全部缺失项写入本次`<report-dir>/input_failed_*/input_issues.json`。预检不会跳过缺失交易日或自动缩短回测区间。若M5目录只覆盖部分日期，修改开始日期不能补齐区间内的缺口。

### 使用期权M5、期货M1行情

默认仍为期权M1。若已有真实五分钟期权Feather，在原回测命令中增加：

```bash
--opt-dir /实际路径/五分钟期权目录 \
--option-bar-minutes 5 \
--option-slot 14:00 \
--options-bar-timestamp end \
--execution-timing next_market
```

路径随期权周期选择：`--option-bar-minutes 1`必须提供`--data-root`，读取其`kline/opt`，即使YAML仍保留M5的`opt_dir`也不会使用；`--option-bar-minutes 5`必须显式配置`opt_dir`或传`--opt-dir`，不回退读取默认M1目录。启动日志打印最终周期与实际目录。

因此同一配置切回M1只需：

```bash
python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --option-bar-minutes 1
```

这只切换期权周期和数据目录；配置中的14:00开仓时点仍保留，需要改回13:58时再显式传`--option-slot 13:58`。

读取规格、策略订阅和引擎回放分别声明期权`5-MINUTE`、期货`1-MINUTE`；指数自定义特征仍为一分钟。复用公共`BarReadSpec`和撮合网关，与12示例使用相同多周期能力，不转换或填充期权M5为M1。这个参数声明源文件已经是M5，不能用来修复M1文件缺口，也不自动聚合M1。

开仓使用同一时点的完整三腿行情。M5模式须显式选择五分钟完成时刻，如14:00；不会把默认13:58自动改成14:00，也不把14:00完整Bar提前用于13:58。起点标签M5以5分钟右移；期货起点标签仍以1分钟右移。旧M1命令与Live默认订阅保持原样。

期货M1继续推进分钟决策，M5之间只保留此前真实期权报价的原时间，并按原有新鲜度限制使用，不读取下一根M5。`next_market`由公共网关等待下单后本合约下一根真实Bar：期货不等待期权M5，期权也不会因期货M1到达而提前放行。它使用下一根完整Bar处理后的盘口，不承诺下一根开盘价。默认`native`保留原有撮合行为，建议M5研究时显式选择`next_market`。

`summary.json`记录`bar_specs`、各类时间标签和`execution_timing`。缺少开仓时点的真实三腿行情仍报错；到期实际残仓仍由公共现金结算模块处理。

期权OHLC默认严格拒绝（`option_ohlc_policy: reject`）。若研究数据存在高低价未包围开收价的异常，可显式在启动YAML中设置`option_ohlc_policy: expand_range`，或传`--option-ohlc-policy expand_range`，复用公共读取器在内存中将high扩为原OHLC最大值、low扩为最小值。原始Feather不改写，open、close、volume及时间保持原值；零成交量Bar不因此删除。读取器保留`source_high/source_low`并在`input_issues.json`写入`OHLC_RANGE_EXPANDED`警告，`input_coverage.json`记录读取策略，`summary.json`记录实际选项。此项仅影响期权文件回测，期货仍严格拒绝。扩展区间是明确的研究修整假设，可能影响原生Bar撮合及收益；volume=0不能证明哪一个价格正确，正式数据仍需核对来源。

### 到期现金结算

期权使用公共`OptionCashSettlementModule`，IF/IH/IM期货对冲仓使用同一公共流程的`FutureCashSettlementModule`。
YAML启动参数可分别配置两个来源，以下为部署路径示例，须按实际目录填写：

```yaml
    option_settlements: /root/bbnt/data/daily/opt
    future_settlements: /root/bbnt/data/daily/fut
    settlement_available_time: "16:00"
```

也可在回测命令中追加：

```bash
--option-settlements /实际路径/官方期权日行情目录 \
--future-settlements /实际路径/官方股指期货日行情目录 \
--settlement-available-time 16:00 --exercise-fee-per-contract 0
```

期权、期货目录内文件均为`YYYY-MM-DD.feather`，统一固定读取`code,trade_date,settlePrice`，只需指定目录，不配置列名。
日行情使用已确认的固定格式：`trade_date,code,secShortName,exchangeCD,preSettlePrice,preClosePrice,openPrice,highestPrice,lowestPrice,closePrice,settlePrice,turnoverVol,turnoverValue,openInt`。
额外行情列不参与结算校验；只按opt_basic/fut_basic指定的到期日读取本次合约，code须为真实合约，例如IM2605。
此前结算价列名拼写有误，读取器现统一使用`settlePrice`；旧的三个`future_settlement_*_column`配置项已移除，应从启动YAML中删除。

也可传标准CSV/Parquet/Feather结算文件，列为`symbol,last_trade_date,settlement_price`，可选`available_at,fee_per_contract`。
期权允许零终值；期货最终交割结算价必须为有限正数。没有实际残仓可不提供终值，有残仓缺终值则失败。
来源应保证所选到期日价格字段确为最终结算价，不使用分钟close或其他月份价格代替。
`settlement_available_time`共用于两个来源，逐行`available_at`优先；16:00是配置假设，不是对来源实际发布时间的证明。
期货结算费按每手配置或文件`fee_per_contract`收取，不重复套用普通成交费及`delivery_fee_multiplier`。

期货最后交易日来自fut_basic，期权来自opt_basic；截止后撤销未终结委托，并停止普通交易。
公共结算模块按权威终值生成了结成交，更新原生账户、持仓和各策略归属；08收到回报后清零对应目标。
因此旧月IM在结算后不会再成为下一交易日恢复所需的行情腿。结算回报前保留实际残仓，不能仅将字典置零冒充了结。
缺少持有合约的终值时，分别明确提示`--option-settlements`或`--future-settlements`，不等到跨日行情过期才失败。
该接线仅用于文件回测的IF/IH/IM现金交割，不扩展商品期货实物交割，也不替代Live柜台的权威结算和仓位核对。

普通成交费用由公共FeeModel处理，结算费用单独记录。模拟仍使用基础NETTING/Bar撮合与比例保证金，不代表完整卖方保证金、期货交割或实物行权。

回测默认保存在`results/backtest/<期权品种>/<开始日>-<结束日>/<run-id>/`：`summary.json`、`orders/fills/positions/account.csv`、`signals.csv`、期权`settlements.csv`、期货`future_settlements.csv`、`feature_frames.json`、`strategy_parameters.json`、输入诊断和费用报告。summary分别记录两个结算来源、已加载终值数量和实际结算次数；启动时也打印两个来源与已加载数量。`--report-dir`替换根目录；运行编号保留，重复回测不覆盖此前结果。准备失败仍使用公共`<report-dir>/input_failed_*`诊断目录。

## 3. Live

Live分别配置交易腿行情、指数特征、参考条款和执行渠道。`recording`只记录目标；`model`使用参考价模型；`simnow`需要显式发单授权。连接凭证使用部署环境或项目`.env`，不写入命令与报告。

| 配置ID | 执行行为 | 检查点 | 同账户已有Hybrid写入进程时 |
| --- | --- | --- | --- |
| `live_recording` | 实时判断并记录目标，不连接TD报单，不产生成交仓位 | 不接受`state_file/resume` | 可作为独立行情观察进程运行 |
| `live_model` | 按参考价格模型执行，模型持仓不是柜台仓位 | 独立模型检查点 | 不占用TD；本文命令未配置账户跟随端 |
| `live_simnow` | 使用CTP SimNow成交回报管理自有仓位 | 与独立Live身份匹配的交易检查点 | 不另启同账户写入进程，应接入共享账户服务 |

### 环境准备

所有相对路径按项目根目录解析。用**实际启动的同一个Python**安装配置依赖，避免安装到另一个虚拟环境：

```bash
python -m pip install -r bomber/framework/requirements-config.txt
```

Live/特征生成需要用途专属DolphinDB环境变量：

| 变量组 | 用途 |
| --- | --- |
| `DDB_MARKET_HOST/PORT/USERNAME/PASSWORD/ENABLE_SSL` | 期权/期货分钟流与指数DFS查询；数据表映射在JSON声明 |
| `DDB_MARKET_STREAMING_PORT` | 分钟推送的本地订阅端口，例如`0`自动分配；不是数据库服务端口 |
| `DDB_REFERENCE_HOST/PORT/USERNAME/PASSWORD/ENABLE_SSL` | 条款和交易时段参考来源，需与实际参考服务器一致 |
| `DDB_REFERENCE_DATABASE` | 未显式传`reference_database`时的参考库；时段库可由YAML单独指定 |
| `CTP_*` | 仅选择CTP行情或SimNow交易时需要；Recording+DolphinDB命令不需要CTP登录 |

终端已`export`的值优先于当前`load_dotenv()`默认加载的`.env`。用途专属变量优先于兼容的旧`DDB_*`，只修改旧变量不会覆盖已有`DDB_MARKET_*`。例如切换行情服务器时，替换下方占位值后执行：

```bash
export DDB_MARKET_HOST='新的行情服务器地址'
export DDB_MARKET_PORT='8902'
export DDB_MARKET_USERNAME='实际用户名'
export DDB_MARKET_PASSWORD='实际密码'
export DDB_MARKET_ENABLE_SSL='false'
export DDB_MARKET_STREAMING_PORT='0'
```

这不会自动切换参考服务器；按部署另行配置`DDB_REFERENCE_*`。期权/期货条款表名可由`DDB_OPT_BASIC_TABLE/DDB_FUT_BASIC_TABLE`指定，时段库表在YAML中显式声明。凭据不写入版本化YAML/JSON。

SimNow交易需要`CTP_TD_ADDRESS/CTP_BROKER_ID/CTP_ACCOUNT_ID/CTP_PASSWORD`，本入口要求BrokerID为`9999`；`CTP_APP_ID/CTP_AUTH_CODE`按环境提供，`CTP_PRODUCTION_MODE`默认true。仅当交易腿行情选择CTP时还需要`CTP_MD_ADDRESS`；使用DolphinDB行情不会因此订阅CTP行情。`CTP_TD_FLOW_PATH/CTP_MD_FLOW_PATH`可覆盖连接流文件目录，仍不能绕过账户写入锁。

### Recording常驻与定时验收

同一配置文件选择Live Recording：

```bash
python -u -m demos.08_option_vega.run_live \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id live_recording \
  --run-forever
```

三个Live示例默认`run_forever: true`，交易日由公共会话日历的窗口提供，`expected_trading_day: null`不固定日期。可显式传`--expected-trading-day YYYYMMDD`核对首个窗口；后续窗口随日历推进。三个Live示例使用DolphinDB完成分钟流与原始指数Bar投影，期权仍为M1；流表名、时间标签及累计量口径在`config/market_dolphindb.json`中声明，须与实际来源一致。

使用`live_model`或`live_simnow`前，在同一YAML中填写对应的`state_file`：新会话使用独立新文件，恢复已有会话同时设置`resume: true`。模板保留`null`，未填写时原有检查点校验会阻止启动，不自动创建空状态接管已有仓位。`live_simnow`已明确设置`enable_orders/confirm_simnow: true`；任一授权缺失、Recording带报单参数或Model带物理发单授权仍报错。恢复时仍需通过原有身份与仓位核验，不能把共享账户检查点直接交给独立`run_live`入口。

关闭常驻、按指定交易日运行900秒：

```bash
python -u -m demos.08_option_vega.run_live \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id live_recording \
  --no-run-forever --expected-trading-day 20261106 --seconds 900
```

日期须替换为实际会话交易日。定时模式不由常驻调度器等待开盘，盘前启动仍可能因没有行情而超过就绪期限；盘前/跨休市使用`--run-forever`。

### Model新建与恢复

选择一个不存在的模型检查点路径，启动新会话：

```bash
python -u -m demos.08_option_vega.run_live \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id live_model \
  --state-file demos/08_option_vega/results/state/model.json \
  --run-forever
```

重启恢复同一检查点，增加`--resume`：

```bash
python -u -m demos.08_option_vega.run_live \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id live_model \
  --state-file demos/08_option_vega/results/state/model.json \
  --resume --run-forever
```

这里的原仓位是模型成交账本，不会接管同账户的柜台持仓。检查点已存在却不传`resume`，或传了`resume`但文件不存在，均会报错。

### 独立SimNow与共享账户入口

当该账户没有其他写入进程、且需要恢复与独立入口身份匹配的原检查点时：

```bash
python -u -m demos.08_option_vega.run_live \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id live_simnow \
  --state-file /实际路径/独立Live原检查点.json \
  --resume --run-forever --enable-orders --confirm-simnow
```

新会话使用独立的新路径并省略`--resume`，须通过启动时账户/持仓核验，不能用空文件规避原仓归属。SimNow跨日自动恢复沿用当前`strict`和`fills`约束，不更改账户、策略、来源或风险参数来绕过身份校验。已有共享账户检查点使用后文的`scripts.integration.options.shared`，不与上述独立检查点互换。该命令也不支持把08热加入正在运行的Hybrid进程。

常驻复用公共`run_continuous`，不用另写循环。交易时段从`dfs://bomber_static/fut_trading_session`读取**期权品种MO**的规则（IO/HO对应各自规则），不能套用IM/IF/IH期货时段。本文部署示例采用MO的09:30–11:30、13:00–14:57规则，实际以时段表为准；`no_session_overrides: true`表示部署已明确没有额外日期例外，有例外时应配置公共例外表并关闭此声明。

盘前启动先等待开盘，不在9:10启动行情就绪倒计时；午休、收盘按窗口关闭决策，完成各模式的停机核验/检查点保存，SimNow处理撤单及最终对账，保留成交仓位，进程继续等待。下一窗口重新加载当日资料；Model/SimNow恢复原归属账本并校验持仓条款，Recording只续接内存中的每日选约标记和目标，不伪造成交。Recording重启进程后是新观察会话；持仓合约从当日资料消失、来源身份变化或停机对账失败仍会报错，不丢弃原仓或盲目重启。SimNow当日报单额度累计包含午休前和重启前的订单，额度用完等待下一交易日。

常驻期间`seconds`不作为退出条件。按Ctrl+C或SIGTERM正常清理后退出；若需原900秒验收，使用`--no-run-forever --expected-trading-day YYYYMMDD --seconds 900`。该入口不绕过公共账户锁：已有Hybrid占用同一CTP账户时可并行启动08 **Recording**；08独立SimNow不能作为第二个账户写入进程启动。多策略实盘仍使用共享账户服务。下面的`shared --run-forever`入口和检查点保持原调用方式。

### 按交易日归档

默认目录示例：

```text
results/
  live/MO/option-vega-recording-MO-20261106/
    summary.json              # 最新会话摘要
    sessions.jsonl            # 当天各次会话摘要，追加
    signals.jsonl             # 实时策略信号，追加
    events.txt                # 执行事件，追加；停机再次收集迟到回报
    strategy_parameters.json  # 最新会话实际生效参数
    strategy_state.json       # 最新自有仓位/目标/决策，只读报告快照
    feature_frames.json       # 最近最多256帧诊断，非完整日历史
  backtest/MO/20260813-20260930/<run-id>/
```

`report_dir`为可指定的输出根目录，品种、执行模式及会话交易日决定子目录；同交易日重启继续追加明细，下一交易日另建目录。定时模式日期来自显式参数，常驻来自日历窗口，并由对应生命周期核验；Recording不登录TD，不能把其日期当成已核验的柜台日期。报告不迁移旧纳秒目录，也不改变原`state_file`、归属账本或恢复格式；`strategy_state.json`不能替代正式检查点。特征生成仍按显式`--output-dir`与原始事件日期区间导出，不把研究快照改写为当天行情。

例如，以DolphinDB分钟推送和DFS指数记录实时目标（日期按柜台实际交易日替换）：

```bash
python -u -m demos.08_option_vega.run_live \
  --connect --mode recording --expected-trading-day 20261105 \
  --market-source dolphindb --market-bar-table stream_cffex_1min \
  --market-bar-timestamp end --market-volume-mode cumulative \
  --market-bar-max-age-seconds 120 \
  --index-source dolphindb-dfs --index-poll-seconds 1 \
  --frame-wait-seconds 20 --seconds 900
```

表名、时间标签和量口径须按真实来源声明。CTP行情可显式选择`--market-source ctp`；指数仍独立通过特征渠道接入。完整参数见`python -m demos.08_option_vega.run_live --help`。

已有归属检查点的持续SimNow管理，继续使用：

```bash
python -u -m scripts.integration.options.shared \
  --connect --enable-orders --confirm-simnow \
  --calendar-id china.cffex --hours-code MO \
  --trading-hours-database dfs://bomber_static \
  --trading-hours-table fut_trading_session --no-session-overrides \
  --state-file /实际路径/已有账户检查点.json \
  --index-poll-seconds 1 --max-session-orders 20 \
  --report-dir tests/results/gap08-shared-continuous --run-forever
```

保留原账户、信号检查点和策略参数。不能通过空状态或手改JSON接管已有仓位。公共日历控制交易窗口，共享执行支持同进程及不同进程布局；具体配置见[共享账户入口](../shared_account/README.md)。正常停止保留成交仓位，按一次Ctrl+C后等待撤单核验与保存完成。

08旧账本加入已有Hybrid共享账户前，可先执行只读合并预检：

```bash
python -u -m scripts.integration.shared_account.join_option \
  --hybrid-config demos/10_hybrid_transformer/config/shared_rb_p.json \
  --option-state /实际路径/原08归属检查点.json \
  --strategy-limits-only
```

该入口仅提供只读预检，`can_start_orders`始终为false。`--strategy-limits-only`只报告取消联合手数/名义限制的计划，不修改原配置或状态。实际注册与不同交易时段的worker启动见下一节。

关注`分钟行情汇总`、`分钟决策汇总`与心跳。迟到的新Bar可只更新健康，不回填旧决策；真实过期、断流或账户冲突仍停止。模拟现金结算不用于生成Live柜台事实。

### 独立账户服务与原生策略入口

当前只使用三个进程：独立账户服务、08的一个Vega实例、10同一进程内的RB/P实例。
账户运行目录`demos/shared_account/`只有`account.py`、`account.json`、`account.env.example`、`launch.yaml`和README。
连接、IPC、执行登记与恢复复用框架，策略装配由08/10各自的原生入口完成，不经过公共worker启动器。

账户JSON只描述账户，不读取08/10的模型、信号或启动JSON。其相对路径以账户JSON所在目录为基准：
默认env为`demos/shared_account/account.env`，账本为`demos/shared_account/results/account/state.json`。
08、10的YAML路径以项目根目录为基准；08使用`work1/env1`，10使用`work2/env2`，账户使用自己的env。
10实例配置为`config/instances_rb_p.json`；08业务参数沿用`live_simnow`及`vega_live.json`。

账户账本保留已登记策略ID、合约条款、执行路由/限额、公共市场时段及成交归属；不加载模型或策略工厂。
策略可在原产品及原限额内刷新空仓路由，非零持仓/目标、在途订单和未确认回报仍阻止刷新。
账户聚合手数及名义预算为null，共享TD每交易日额度为200笔；各策略自身限额继续生效。
原策略ID、模型、手数、批次、信号路径和检查点格式保持不变。

继续使用已有公共账户账本。若此前保存在其他目录，在账户JSON中指定实际已有文件的绝对路径。
同步代码和框架包后，在项目根目录分别打开三个终端。

**终端1：先启动账户。**

```bash
PYTHONPATH=. /workspace/worker/env/uv-nautilus/bin/python -u demos/shared_account/account.py \
  --config-file demos/shared_account/launch.yaml --config-id workers_account
```

**终端2：账户就绪后启动10。**

```bash
PYTHONPATH=.:/workspace/worker/pj/KiChaos IMPLUSE_VERSION=all \
  /workspace/worker/env/chs-live/bin/python -u -m demos.10_hybrid_transformer.run_shared \
  --config-file demos/10_hybrid_transformer/config/strategy.yaml --config-id workers_hybrid
```

**终端3：启动08。**

```bash
PYTHONPATH=. /workspace/worker/env/uv-nautilus/bin/python -u demos/08_option_vega/run_live.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id workers_option
```

三个程序默认常驻。10追加`--strategy-id hybrid-transformer-live`只运行RB，追加`--strategy-id hybrid-p-live`只运行P。
账户覆盖已登记公共市场时段的并集，各策略按自己的日历预热和启停；Hybrid保留休盘前30秒停止，08使用期权终点。
默认通过公共账本旁`service/current.json`发现服务，覆盖`--runtime-dir`时三个终端须一致。
退出时先停止策略，等待撤单、回报确认和保存完成，再停止账户，已成交仓位及使用额度继续保留。
完整说明见[公共账户运行](../shared_account/README.md)。

## 4. 自定义特征

所有特征职责统一放在[feature/](feature/README.md)：查询一次DolphinDB，同时导出原始指数与MA20；加载声明、读取和回测分钟帧也在该包内，不依赖`scripts`。底层使用现有特征注册/Provider。

`feature/generate.py`负责生成/导出，提供`generate_features`双文件接口和`generate_index_features`单独指数导出API，两者共用查询、导出校验与报告结构，双文件模式增加MA计算；`feature/__init__.py`负责`index_bundle`加载声明、`read_index_features`读取文件；`feature/backtest.py`负责`build_backtest_runner`驱动分钟帧决策。生成命令统一使用`feature.generate`。回测入口不隐式连接数据库、重复下载或覆盖数据。Live继续复用包内的声明接口。

### 从DolphinDB生成文件

在项目根目录运行，连接使用`.env`/环境中的`DDB_MARKET_*`（兼容旧`DDB_*`）：

```bash
python -u -m demos.08_option_vega.feature.generate \
  --connect --key 000852 --window 20 \
  --start '2026-09-01T00:00:00+08:00' \
  --end '2026-09-11T23:59:59+08:00' \
  --output-dir tests/results/features/index-000852-20260901-20260911
```

默认声明是本目录`feature/index.json`，读取`dfs://min_bar/index_1min`。输出`index.csv`与`index-ma20.csv`，各自带`.manifest.json`和`.dataset.json`，以及`summary.json`；成功需看到`status=passed`及两套`file_roundtrip=passed`。已有文件、数据为空或无法完成MA预热时失败。底层注册、查询、编码和摘要均复用公共API，接口和完整输出说明见[例子](feature/README.md)。

M5回测模板使用的`index_blend`由另一个DataFrame业务例子计算：

```bash
python -u -m demos.08_option_vega.feature.example_dolphindb \
  --connect \
  --config demos/08_option_vega/feature/index_close.json \
  --dataset index.close.minute --schema-version 1 --key 000852 \
  --start '2026-07-01T00:00:00+08:00' \
  --end '2026-08-24T23:59:59+08:00' \
  --output-dir demos/feature/index
```

此例生成`index-blend.csv`、同名manifest与dataset.json及summary.json，数据集为`research.index.ma20_ma60.minute`，字段为`close/ma20/ma60/index_blend`。公式为`(MA20+MA60)/2`，按实际输入行滚动，跨午休/跨日延续，前59行预热不输出，不等同于上一个连续分钟重置的单MA例子。输出目录已有文件时必须另选目录；需要起始日完整特征时，应查询更早数据作为预热。

切换Tinysoft等库表时，在来源声明中显式映射库、表、键、时间列和close列，并用`--config`选择；源代码若为SH000852，再传`--source-key SH000852`，导出键仍为000852。已提供`feature/index_tinysoft.json`，对应`dfs://JC_MKT_MIN/idx_1min_tiny`。close精简声明适用于这个DataFrame例子；`feature.generate`仍要求真实OHLCV和bar_projection，不能只改dataset名称混用入口。默认生成的组合均线具有下面的快照可见时间限制，不能因为生成命令成功就直接作为过去逐分钟可用的证据。

需要用当前历史快照进行研究回测时，显式传`--output-time-mode historical-research --assumed-delay-seconds 1`，假设完整分钟结束1秒后特征可用；来源声明仍保持observed。输出使用独立的计算版本，保留实际观测/导出时间并注明未验证历史发布/修订。完整Tinysoft生成及2026-01-05至2026-08-24回测命令见[特征包说明](feature/README.md#tinysoft历史研究回测)。该选项属于DataFrame生成示例，不改变策略公式、Live时间或公共可见性规则。

默认`observed`保留本次观测时间：能得到数据快照，不代表9月份当时已可见，不能直接用于9月份的时点回测。若数据源确认配置中的`updateTime`是该版本真实可用时刻，本例可显式加`--availability source-time`；如果只是后来补录的时间，仍不能提前使用。MA的可用时间仍是实际计算完成时间。先核对输出可见时间与实际`--frame-wait-seconds`，不要为了成交把时间改成Bar结束。

生成后将输出文件及相应声明传给`run_backtest.py --index-feature-file/--index-feature-config`，由`feature`包完成声明加载、文件校验和帧决策。引用的期权5分钟/期货行情导出不能替代一分钟指数输入，也不把M5补成M1。新计算公式属于本例业务逻辑，新增声明/映射仍使用已有底层框架。

### 修改自定义声明

1. 通过`--index-feature-config /实际路径/features.json`指定声明，`--index-dataset`与`--index-schema-version`选择数据集。
2. 08要求一分钟、EXACT对齐。默认使用真实OHLCV的Bar投影；回测可显式用`--index-value-field`选择声明中的非空数值字段，无需为MA等标量伪造OHLCV。自定义计算版本和映射写在声明中，不能只换名称而沿用错误指纹。
3. 回测使用标准导出的`--index-feature-file`；Live默认查询声明对应的DolphinDB来源。切换存储保留同一Schema、计算版本和时间语义。
4. 保留`ts_event,available_ns,received_ns,revision`。历史决策按真实可见时间封帧，不把今天观测到历史数据的时间改写成过去发布时间。

声明示例与导出方式见[特征框架](../../bomber/framework/dataprep/features/README.md)和[集成工具](../../scripts/integration/features/README.md)。自定义特征仍需满足当前策略的指数价格语义；若改变业务含义，应显式修改策略。

### 用MA20替换原始指数信号回测

这里的MA20是20根已完成的一分钟收盘价的均值，包含当前已收盘Bar。当前策略将指数信号用于`行权价 > 指数信号`的候选筛选；选择MA20会改变这个筛选基准。IV、Delta、Vega及退出计算继续使用真实期权价格和同月期货价格。MA20仍是价格量纲；收益率等无量纲特征不能直接套用这个比较。

[本目录MA例子](feature/generate.py)支持`--window 20`，生成`research.index.ma20.minute`，字段为`close/ma20/window`，同时保存CSV、`.manifest.json`与`.dataset.json`。按连续自然分钟计算，缺分钟、午休或跨日清空窗口；每段前19根预热，不输出不完整均值。不会自动向查询起点之前补取预热数据。

业务公式独立为`calculate_moving_average(frame, window)`，直接接收/返回DataFrame，默认以NumPy保留Decimal精度。`feature/dataframe.py`提供通用`dataframe_to_records`，其他业务特征算完DataFrame后也可直接转换；MA已复用它。`moving_average_records`负责MA来源、分段及依赖时间检查；可通过`calculator`传入其他Pandas/NumPy计算函数，配套修改输出Schema与计算版本。转换接口和组合均线示例见[说明](feature/README.md#业务dataframe转换接口)。

对于**已经具备历史可见时间的MA20标准文件**，在上面的完整回测命令中替换/添加以下参数：

```bash
--index-feature-file /实际路径/index-ma20.csv \
--index-feature-config /实际路径/index-ma20.csv.dataset.json \
--index-dataset research.index.ma20.minute \
--index-value-field ma20
```

同一文件改用`--index-value-field close`，可对比相同分钟、相同可见时间下的原始值与MA20；保持交易腿、日期、资金、风险及等待时间参数一致。报告`index_feature.value_field`和可用帧的`value_field`记录实际选用字段。新参数仅用于回测，Live仍沿用原投影路径。

注意`feature.generate`及DataFrame示例的默认模式是**当前计算的研究快照**，可用时间是本次计算完成时间。今天导出9月份的MA20，可以核验计算与读写，却不能直接参加9月份的时点回测；真实历史回放需要保留历史已发布MA记录，或按输入当时可见版本逐分钟计算。DataFrame示例可显式选择上面的历史研究假设，但不能将其当作真实历史发布时间。超过帧期限的MA不会进入已封闭决策；全部历史帧均无可用指数特征时，在原生回放前报错，避免长时间运行后才发现没有决策。

离线测试覆盖20条输入计算MA20、声明与标准文件读回、原策略候选/目标变化，以及预热、缺口和迟到拒绝；这些是夹具验证，不是收益表现或原生成交回测结果。

## 5. 参数参考

本节区分**未加载配置的CLI默认值**和**仓库模板值**。使用`--config-file`后，模板YAML/JSON会覆盖CLI默认；最终以报告`strategy_parameters.json`和来源身份为准。

### 5.1 配置选择和公共启动参数

| CLI参数 | YAML键/示例值 | 说明 |
| --- | --- | --- |
| `--config-file` | `config_file`，CLI通常传`config/strategy.yaml`完整相对路径 | YAML启动文件；相对路径按当前工作目录解析 |
| `--config-id` | `config_id`，如`m5_index_blend/live_recording` | 只加载一个`experiment_setups`条目；与文件参数成对提供 |
| `--strategy-config` | `strategy_config`，`vega_backtest.json`或`vega_live.json` | 策略/风险参数JSON，不接受账户授权、日期、路径等启动字段 |
| `--option-product` | `option_product: MO` | 期权品种，默认MO |
| `--future-product` | `future_product: IM` | 对应期货品种，默认IM；更换期权品种时同时匹配期货、指数和资料 |
| `--index-code` | `index_code: "000852"` | 指数特征业务键，Live须六位数字；YAML保留引号 |
| `--market-config` | `market_config` | 公共行情源JSON，Live模板为`config/market_dolphindb.json` |
| `--market-source` | 回测`file`；Live模板`dolphindb` | 回测只支持file；本策略Live支持ctp/dolphindb，虽然公共CLI列出bn-ws，国内合约会拒绝它 |
| `--index-feature-config` | `index_feature_config` | 指数数据集声明，定义Schema、字段和来源；不是策略JSON |
| `--index-dataset` | `index_dataset`，默认`index.minute` | 必须与所选声明/文件中的数据集ID一致 |
| `--index-schema-version` | `index_schema_version`，默认1 | 必须与声明版本一致；旧Tinysoft完整声明若仍为3，须显式传3 |
| `--frame-wait-seconds` | 回测模板5，Live模板20 | 未配置默认2秒，范围`[0,min(30,max_market_age_seconds)]`；按封帧期限接纳行情，超过期限不回填 |
| `--log-level` | 回测模板/Live模板`INFO` | 未配置回测WARNING、Live INFO；可选ERROR/WARNING/INFO/DEBUG |
| `--report-dir` | `report_dir` | 输出根目录；回测默认`demos/08_option_vega/results/backtest`，Live默认`.../results/live` |

`--config_file/--config_id`兼容下划线写法；业务选项CLI通常用连字符，YAML通常用下划线。`description`只作说明。优先级为`显式CLI > YAML > 策略JSON > CLI默认值`，`null`表示继承下一层；字段、类型、互斥或重复配置错误会停止启动。布尔值写YAML的`true/false`；只有声明了负向选项的开关才可用CLI关闭，例如`--no-run-forever`。不要自行拼接`--no-resume`或`--no-require-fills`，关闭它们需修改YAML对应值。

### 5.2 回测数据、周期和日历参数

| CLI参数 | 默认/模板 | 作用及约束 |
| --- | --- | --- |
| `--start-day`、`--end-day` | 必填，可由YAML提供 | `YYYY-MM-DD`；按完整交易日区间检查数据，不按现有文件缩短回测 |
| `--data-root` | 模板为部署示例路径 | 推导`kline/fut`、`kline/opt`、`role/fut_basic.feather`、`role/opt_basic.feather`；不从环境补路径 |
| `--fut-dir` | 未提供则由data_root推导 | 真实同月期货M1文件目录 |
| `--opt-dir` | M5必须显式提供 | 真正M5期权文件目录；M1忽略此值并固定读取data_root/kline/opt |
| `--fut-basic`、`--opt-basic` | 未提供则由data_root推导 | 历史合约基础资料；须覆盖行情合约及上市/到期日 |
| `--option-bar-minutes` | CLI 1，M5模板5 | 仅支持1或5；声明源文件周期，不聚合、不补齐 |
| `--bar-timestamp` | `end` | 交易腿源标签start/end；start按各自真实周期右移到完成时点 |
| `--options-bar-timestamp` | 继承bar_timestamp；M5模板end | 仅覆盖期权标签，M5起点标签右移5分钟 |
| `--option-ohlc-policy` | `reject` | `expand_range`显式扩展期权高低价并记录修整警告；原文件不变，可能影响撮合 |
| `--execution-timing` | CLI native，M5模板next_market | native保留原撮合；next_market等待本合约下一真实Bar，不承诺下一开盘价 |
| `--index-feature-file` | 必填，可由YAML提供 | 标准CSV/Parquet及同名manifest；业务日期、代码、Schema、可见时间均须匹配 |
| `--index-value-field` | CLI沿用Bar投影close；模板index_blend | 选择Schema内非空数值字段，可选close/ma20/ma60/index_blend等实际字段；仅回测支持 |
| `--index-precision` | 4 | 指数注册价格精度，范围0–12 |
| `--calendar-id` | 模板china.cffex | 使用公共NativeCalendarProvider，保留到维护末端的后续日期用于期限计算 |
| `--calendar` | 未指定 | `date/is_trading_day`日历文件，与calendar_id互斥；两者均省略才从行情日期推导 |

日期目录与文件名示例：`kline/opt/20260701/MO2609-C-6600_20260701.feather`，期货同理。扫描递归读取Feather，目录和文件日期须一致；合约代码需匹配基础资料。文件列为`datetime`或`timestamp`、`open/high/low/close/volume`，以及可核验的`symbol/trade_date`。价格需为有限正数，量非负且为整数，OHLC须满足高低价包围开收价；时间不得重复或偏离声明周期。M5文件用M1参数或反向声明均不是合法的周期转换。

### 5.3 回测资金、费用、结算和验收

| CLI参数 | CLI默认值 | 说明 |
| --- | --- | --- |
| `--starting-balance` | 40000000 | 模拟账户初始资金，独立于配置的策略nav |
| `--commission` | 1 | 固定每手费用配置；实际期货费用还取决于commission_source和基础资料 |
| `--commission-source` | auto | auto优先期货基础费用、缺失回退每手配置；metadata要求资料完整；fixed使用每手配置 |
| `--commission-multiplier` | 1 | 普通交易费用系数 |
| `--commission-product-multiplier PRODUCT=VALUE` | 空列表 | 按品种覆盖费用系数，可重复；YAML用列表 |
| `--commission-contract-multiplier CONTRACT=VALUE` | 空列表 | 按具体合约覆盖费用系数，可重复；YAML用列表 |
| `--delivery-fee-multiplier` | 1 | 公共交割费系数预留；普通成交不会因此产生交割费 |
| `--margin-init`、`--margin-maint` | 0.15、0.12 | 期货初始/维持保证金比例 |
| `--option-margin-init`、`--option-margin-maint` | 1、1 | 期权模拟保证金比例；不代表完整交易所卖方保证金模型 |
| `--option-settlements` | 未指定 | 官方最终结算文件或按到期日保存的目录；实际残仓需要终值时必须提供 |
| `--future-settlements` | 未指定 | IF/IH/IM期货官方最终交割结算文件或日行情目录；可与期权目录分别配置 |
| `--future-settlement-fee-per-contract` | 0 | 期货每手结算费用；逐行fee_per_contract优先，不重复收取普通交易费 |
| `--settlement-available-time` | 16:00 | 源结算记录未提供available_at时采用的本地可用时间 |
| `--exercise-fee-per-contract` | 0 | 默认每手现金结算费用，文件的逐合约fee_per_contract优先 |
| `--no-tearsheet` | false，模板true | 省略tearsheet输出，不关闭订单、成交或账户报告 |
| `--require-fills` | false，模板true | 本次回测至少有成交才通过验收；不会为满足条件强制开仓 |

若显式配置了`nav`，只修改starting_balance不会同步修改策略预算；比较不同资金规模时应分别核对两项。期权/期货最后交易时点、最终结算资料和回测结束日需配合，结算可用时间在区间之外时应延长回测范围，不能提前结算。

### 5.4 Live生命周期、账户和验收参数

| CLI参数 | CLI默认/模板 | 说明 |
| --- | --- | --- |
| `--connect` | false，Live模板true | 显式连接授权，缺失即停止；不等于发单授权 |
| `--mode` | recording | recording/model/simnow，需选择与配置ID、检查点一致的模式 |
| `--run-forever`、`--no-run-forever` | CLI false，Live模板true | 公共日历常驻；关闭后恢复定时模式 |
| `--seconds` | 900 | 仅定时会话的运行期限；常驻不以此到期退出 |
| `--expected-trading-day` | CLI无，模板null | 定时必填`YYYYMMDD`；常驻可选，仅核对首个窗口 |
| `--valuation-day` | 实时沿用交易日 | Replay沿用声明MD日；不能把历史行情改写到另一天 |
| `--ready-timeout` | 90秒 | 会话启动后等待健康行情/参考/执行；分钟源装配可提升到至少market_bar_max_age_seconds，常驻休市等待不是此倒计时 |
| `--state-file` | 未指定 | Model/SimNow必填；新建须不存在，恢复须原文件，Recording拒绝此参数 |
| `--resume` | false | 使用已有匹配检查点；后续常驻窗口由公共运行时按保存状态续接 |
| `--enable-orders`、`--confirm-simnow` | false，SimNow模板true | SimNow两项均必需；Recording和Model拒绝物理报单授权 |
| `--max-session-orders` | 20 | SimNow订单预算；常驻按交易日累计，包含午休前/重启前订单，耗尽后等待下一日 |
| `--query-timeout` | 30秒 | TD连接/查询超时，不是行情帧等待预算 |
| `--account-reconciliation` | SimNow strict；Model/Recording off | strict/observe/off；SimNow跨日自动恢复要求strict，不能靠改成off解决归属差异 |
| `--strategy-position-source` | Model model；其他fills | model仅随mode=model使用；真实账户持仓不能作为策略所有权推断来源 |
| `--flatten-day` | 未指定 | 指定策略主动清仓日YYYYMMDD；省略则停机保留仓位，不代表每天flatten_slot平仓 |
| `--require-fills` | false | 本次会话须收到归属成交；Recording拒绝。常驻会逐窗口验收，普通持续管理不要强制每窗口成交 |

### 5.5 Live行情、指数和条款参数

| CLI参数 | 默认/模板 | 说明 |
| --- | --- | --- |
| `--market-bar-table` | 模板stream_cffex_1min | DolphinDB共享分钟流表；不是DFS持久化表；可用DDB_OPTION_BAR_TABLE |
| `--market-bar-timestamp` | 模板end | 推送Bar的源时间标签，start/end |
| `--market-volume-mode` | 模板cumulative | per-bar为当分钟量，cumulative为累计量；按实际源口径声明 |
| `--market-bar-max-age-seconds` | 模板120秒 | 推送Bar源/接收健康阈值，范围`(60,min(120,max_market_age_seconds)]` |
| `--ctp-price-type` | last | CTP成交价聚合；mid为报价中间价Bar，零成交量，不证明可成交性 |
| `--instrument-max-age-seconds` | 30秒 | CTP逐合约行情健康/执行报价时效，须为正且不超过120秒 |
| `--index-source` | dolphindb-dfs | 默认特征Provider区间查询缓存；dolphindb为旧指数完成分钟流兼容入口 |
| `--index-database`、`--index-table` | 沿用特征声明 | 显式覆盖DFS来源，例如dfs://min_bar、index_1min |
| `--index-availability` | 沿用声明 | observed/source-time/update-time；update-time映射到source-time，只在源发布时间语义经确认后使用 |
| `--index-poll-seconds` | CLI 0.2，模板1秒 | DFS轮询间隔，范围`(0,30]`；不是每分钟仅查一次 |
| `--index-query-timeout` | 2秒 | 指数只读查询超时，范围1–30秒 |
| `--index-price-precision`、`--index-size-precision` | 4、4 | 指数精度配置/来源身份字段，范围0–9 |
| `--index-bar-table` | DDB_INDEX_BAR_TABLE或显式参数 | 旧指数推送流入口使用的共享表；默认DFS路径不使用此项 |
| `--index-bar-timestamp` | DFS沿用声明，旧流默认end | 指数Bar源标签；不等于发布/可见时间 |
| `--reference-source` | dolphindb | 合约条款来源；file仅用于显式测试 |
| `--reference-database` | 环境参考库配置 | 期权/期货基础资料库；与行情库、时段库分别配置 |
| `--reference-timeout` | 30秒 | 参考来源读取超时 |
| `--reference-refresh-seconds` | 5秒 | 条款观测刷新间隔，可为0 |
| `--reference-max-observation-seconds` | 30秒 | 条款最近观测有效时长，不等同于条款发布日期 |
| `--allow-file-reference-test` | false | 选择file来源还需显式开启，并同时提供opt-basic与fut-basic |
| `--opt-basic`、`--fut-basic` | 未指定 | Live文件测试条款路径；正式模板使用DolphinDB |

Live仍使用M1交易腿和可投影的原始指数声明；`--option-bar-minutes`与`--index-value-field`是回测参数，不能直接传给Live。

### 5.6 Live常驻会话日历参数

| CLI参数 | 默认/模板 | 说明 |
| --- | --- | --- |
| `--calendar-id` | china.cffex | 公共原生日期日历，与期权时段规则共同生成交易窗口 |
| `--hours-code` | 未指定时为option_product，模板MO | 使用期权自身MO/IO/HO规则，不能用IM/IF/IH时段代替 |
| `--session-timezone` | Asia/Shanghai | 会话时区 |
| `--trading-hours-database` | 模板dfs://bomber_static | 时段库；入口可回退DDB_TRADING_HOURS_DATABASE或默认静态库 |
| `--trading-hours-table` | 模板fut_trading_session | 时段表；表名虽含fut，规则键仍为期权品种 |
| `--trading-hours-file` | 未指定 | 文件时段来源测试入口；与数据库来源互斥 |
| `--session-overrides-table` | 未指定/环境例外表 | 按日期覆盖、替换或取消时段的规则表 |
| `--session-overrides-file` | 未指定 | 配合文件时段来源使用的例外文件 |
| `--no-session-overrides` | false，模板true | 显式声明没有日期例外；与例外来源互斥，有例外应修改YAML而不是忽略 |
| `--trading-calendar` | 不支持 | 虽由公共CLI注册，08 Live拒绝旧日历JSON入口 |

窗口以实际参考资料为准，不在策略中硬编码收盘时间；目前只支持期权当日日盘窗口。日历超出维护范围、规则缺失或不匹配时明确失败，不能用工作日猜测休市。

### 5.7 策略JSON参数对照

配置来源：[vega_backtest.json](config/vega_backtest.json)、[vega_live.json](config/vega_live.json)。JSON键与CLI对应关系为下划线换成连字符，例如`vega_budget`对应`--vega-budget`。`delta_targets/hedge_slots`在JSON中使用数组，在CLI中使用逗号字符串。

| JSON键 / CLI参数 | 无配置CLI默认（回测 / Live） | 回测JSON | Live JSON | 策略含义 |
| --- | --- | --- | --- | --- |
| `nav` / `--nav` | 未指定时用starting_balance / 40000000 | 40000000 | 40000000 | 固定配置本金，决定每日新增Vega预算，不自动按账户净值更新 |
| `vega_budget` / `--vega-budget` | 1.25 / 1.25 | 1.25 | 1.25 | `B=nav×vega_budget/100`，单位波动率现金敏感度尺度 |
| `delta_targets` / `--delta-targets` | `[0.2,0.25,0.3,0.35]` | 同左 | 同左 | 各档选择最近的多头认购Delta，允许重复选中同一合约 |
| `option_slot` / `--option-slot` | 13:58 / 13:58 | 14:00 | 14:00 | 每日选约、增仓及常规退出检查时点；M5非整5分钟时须配合latest |
| `entry_quote_policy` / `--entry-quote-policy` | synchronized / synchronized | 未配置，沿用默认 | 未配置，沿用默认 | synchronized三腿同帧；latest用当时已完成且未超龄的缓存报价 |
| `index_signal_minutes` / `--index-signal-minutes` | 1 / 1 | 未配置，沿用默认 | 未配置，沿用默认 | 选约指数close采样端点；5允许13:58使用13:55的指数值，M1时钟保留 |
| `hedge_slots` / `--hedge-slots` | `[10:00,11:00,13:30,14:00,14:55]` | 同左 | 同左 | 已成交期权的期货Delta对冲时点 |
| `flatten_slot` / `--flatten-slot` | 14:50 / 14:50 | 14:50 | 14:50 | 仅在final_day/flatten_day达到时生效；不是每日固定平仓 |
| `min_remaining_days` / `--min-remaining-days` | 5 / 5 | 5 | 5 | 新选合约的最小剩余交易日阈值 |
| `close_remaining_days` / `--close-remaining-days` | 2 / 2 | 2 | 2 | 旧检查点兼容字段，当前不用于到期前强制退出 |
| `rate` / `--rate` | 0.02 / 0.02 | 0.02 | 0.02 | 定价年化利率，小数口径 |
| `min_time_value` / `--min-time-value` | 5 / 5 | 5 | 5 | 新IV尝试要求`C-max(F-K,0)`不小于此值；不是退出阈值 |
| `max_market_age_seconds` / `--max-market-age-seconds` | 300 / 300 | 300 | 300 | 策略报价缓存相对估值时点的最大年龄，另受通道健康检查约束 |
| `max_iv_age_seconds` / `--max-iv-age-seconds` | 300 / 300 | 300 | 300 | 旧配置兼容字段，已不生效；IV缓存不限制年龄，报价时效仍单独检查 |
| `max_option_lots` / `--max-option-lots` | 100 / 1 | 100 | 1 | 单张期权空头目标绝对手数上限，也用于新增配仓截限；0不设限 |
| `max_total_option_lots` / `--max-total-option-lots` | 200 / 2 | 200 | 2 | 累计期权目标绝对手数总和上限；0不设限 |
| `max_future_lots` / `--max-future-lots` | 100 / 1 | 100 | 1 | 每张期货目标绝对手数上限；正数超限停止、不截限；0不设限 |
| `max_notional` / `--max-notional` | 100000000 / 2000000 | 100000000 | 2000000 | 转成公共逐合约委托/仓位名义金额限额，不是现金Vega或保证金预算 |
| `limit_offset_ticks` / `--limit-offset-ticks` | 回测无此CLI / 1 | 未配置 | 1 | Live CTP限价偏移跳数，非负整数；不是模拟滑点参数 |

`nav`、手数和金额须为正；Delta档须在`(0,1)`；利率有限、最小时间价值非负；时点为HH:MM且option_slot早于flatten_slot；兼容字段仍要求`0 <= close_remaining_days < min_remaining_days`。改单个配置前同时核对累计手数和所需对冲手数。执行限额还会约束每笔最大数量，当前转换为对应单腿手数上限的2倍，以容纳方向切换的差额。

### 5.8 Replay工程测试参数

`--simnow-environment`默认realtime；replay须声明`--replay-md-trading-day YYYYMMDD`，并使用CTP行情。可选`--replay-test-start-time HH:MM`和`--replay-test-source-time HH:MM`用于显式工程时间映射，要求CTP Replay、DFS指数及新测试会话；source-time须同时声明start-time。常驻模式只支持realtime，不重映射历史日期；Replay不是通过改日期发送已下架合约的授权。

## 6. 验证与诊断

### 部署优化版本检查

新环境可先单独复制`scripts/check_optimized_environment.py`，用实际回测Python执行。
脚本内置`e6c2ac4`参考提交的27个关键Python源文件SHA256，打印当前导入位置，
并独立核对08入口的参数注册、编译SDK标记/接口、YAML中的启用状态及prepared目录结构。
不会启动回测、行情或账户，不编译、不同步源码；只有显式`--output`会写入新的JSON报告。

```bash
cd /home/dev/workspace || exit 1
PYTHONPATH=. python3 scripts/check_optimized_environment.py \
  --project-root /home/dev/workspace \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --prepared-root /root/bbnt/data/prepared \
  --output "/tmp/vega-optimized-environment-$(date +%Y%m%d-%H%M%S).json"
```

`FAIL`表示缺少标记/接口或模块不可导入；`REVIEW`表示标记存在但源码与参考不同，
不能自动认定旧版或已验证版本。二者均返回非零退出码。`WARN`提示可选扩展或配置问题，
`SKIP`表示当前未声明该项。未使用replay输入时，Cython帧恢复和认证产物复用单独展示，
不作为普通prepared回测的必需项。配置检查仅针对YAML，不包含实际回测命令行覆盖。
prepared仅检查manifest/index/issues结构，不代替完整SHA256与原始数据对照；
SDK检查基于标记和接口，不证明整个二进制的源码身份，也不代替金融结果验收。

### 回测性能统计与默认日志

`m5_index_blend`示例使用`log_level: WARNING`，阶段耗时、交易日进度和性能统计仍直接输出。
启动方式不变；临时排查引擎细节时可以追加`--log-level INFO`。

每个回测结果目录新增`performance.json`，在运行器清理后写入最终统计；
`summary.json`的`performance_report`指向此文件。输入失败报告也包含已收集的性能统计。
所有时间都是本机墙钟耗时，不是模拟交易时间。嵌套计时包含子项，不能直接相加：

| 统计项 | 范围 |
| --- | --- |
| `phase:*`、`run_case` | 各入口阶段和本次运行总耗时 |
| `index_feature_file_read` | 特征文件读取、manifest及可见时间校验 |
| `feather_disk_read` | 实际Feather读取；另计文件数、行数和缓存命中 |
| `bar_read_normalize_validate` | 交易腿读取、标准化和校验，包含Feather读取及副本创建 |
| `replay_event_conversion` | 各回放来源的逐行转换、解析和订阅过滤，不含排序 |
| `replay_event_sort` | 按可用时间稳定排序并创建事件元组 |
| `feature_alignment` | 将指数特征按可见时间对齐分钟帧 |
| `market_binding_lookup` | 行情到模拟引擎的绑定匹配 |
| `simulation_engine_including_decisions` | 每根行情推进引擎；包含原生定时器内触发的策略决策 |
| `simulation_backend_prepare` | 生命周期/时间顺序检查、首次启动、订单行情门控 |
| `simulation_add_data` | 单根真实行情注册到内核 |
| `simulation_run_including_decisions` | 内核run推进，包含定时器内的策略决策 |
| `simulation_clear_data` | 内核已消费数据清理 |
| `strategy_decision` | 策略分钟决策回调；它是引擎推进耗时的子项 |
| `replay_dispatch_including_engine` | 回放分发总耗时，包含引擎及策略决策 |

`counters`记录期权/期货文件数、合约数、交易日、事件数、READY/SKIPPED帧数及订单/成交数。
Feather读取数包含基础资料等输入文件；`option_bar_files`和`future_bar_files`单独统计交易腿。
这些计数用于比较相同输入、相同参数的运行，不能用某个局部优化的耗时代表整段回测。

回放适配器按合约、数据类型索引绑定，不再为每根Bar扫描整个合约集合。
准备后的DataFrame按行迭代输出，避免一次创建全部行字典；08内部只读链路借用已校验的
DataFrame，省去准备结果和回放注册时的两次深拷贝。公共读取器默认仍返回独立副本，
其他调用方不受内部借用方式影响。逐根推进引擎、同刻事件顺序、接收期限、策略公式、
`next_market`成交时序和结算规则均沿用原逻辑。

### XY引擎推进优化验证

2026-11-10的第一轮优化继续逐根推进，不合并批次：公共Backend只在首次行情时启动，
每根行情仍执行生命周期/单调时钟检查和`next_market`门控。四项`simulation_*`细分计时
用于定位add/run/clear的开销，`simulation_run_including_decisions`包含策略决策，不能重复相加。

原生内核另有独立源码补丁：`add_data`用单个合约缓存索引校验身份，L1模式在深度数据
校验前跳过全合约遍历；L2/L3仍每批核验，不缓存校验结果。该部分必须重建并安装
XY对应Python/平台的Bomber内核wheel；只同步本目录和framework只能获得Python侧调整及细分计时。
新内核公开`STREAMING_VALIDATION_REVISION="l1-indexed-validation-v1"`作为部署证据。
启动日志、`summary.json`及最终`performance.json`的`engine_identity`记录实际扩展路径和此标记；
标记为null时，不把本轮运行当作原生优化版。

完整补丁、XY/DX验证步骤及本地测试限制见
[引擎推进优化交接](../../doc/HANDOFF/demos/HANDOFF_SIM_STREAMING_ENGINE_2026-11-10.md)。

### 行情加载校验优化

公共`dataprep/bars.py`在保留输入契约的前提下，批量转换时间和检查数值：

- 日期时间数组显式统一到纳秒，再读取整数值；不直接把微秒/秒存储的整数当成纳秒。
- 常见数值类型批量检查有限值，价格与数量仍保留原列类型；正数和整数成交量政策不变。
- 同类型NumPy OHLC列使用数组比较，混合/可空类型沿用原Pandas规则。
  `expand_range`仍先修整high，再基于已修整的high计算low，并保留原价和审计警告。
- 仅当可用时间和事件时间都已经递增时跳过排序；其他输入仍稳定排序，
  排序后事件时间倒退仍拒绝。非默认索引仍统一重置。

这轮只更新独立维护的Python framework，不需要重编译Bomber内核。
XY上一轮已安装新内核的基线为`run_case=789.960931s`、
`bar_read_normalize_validate=323.712959s`，订单1048、成交1060。
测试时保持该内核和相同输入配置，单独评估本轮加载变化。

本地真实合成Feather、独立输入会话、交替执行新旧代码并取三轮中位数：
300个48行M5文件由1.383s降到1.066s，100个240行M1文件由0.515s降到0.400s。
这是本地小文件准备基准，不代表XY完整回测的提速比例。
同步及验证见[行情准备优化交接](../../doc/HANDOFF/demos/HANDOFF_BAR_PREPARATION_VECTORIZE_2026-11-10.md)。

第二轮进一步减少每个小文件的Pandas列/Series创建：批量组装时间列，直接复用已标准化
的可用时间；普通有限数值列使用原类型数组检查，不重复转换或创建Series掩码。
混合、可空、非有限及特殊数值保持原兼容路径，列顺序、元数据和错误报告不变。
本地与上一版交替执行的小文件基准下降约33%。XY后续完整日志中加载细分统计为
`196.663552s`，此前为`252.148737s`；该次也启用了下面的prepared解析器，
整次回测的收益应分别归因，不能全部计入加载优化。
见[第二轮更新和Bar转换说明](../../doc/HANDOFF/demos/HANDOFF_BAR_PREPARATION_BULK_2026-11-10.md)。

Bar对象转换是加载校验之后的独立阶段：`feature/backtest.py:run_replay`调用
`FileReplayFeed.load_events`，由`PreparedFrameReader`迭代DataFrame，解析后经`make_bar`
构造原生对象并收集事件，`replay_event_sort`单独计量排序。该阶段尚未推进模拟时间。

08回测默认`--bar-parser prepared`：直接读取已标准化的7列整数时钟/OHLCV，复用每个来源的
合约元数据和BarType，仍调用原来的价格/数量构造函数并保留金融数值校验。
亚微秒事件时间整源回退通用解析，保持旧ISO路径的既有行为。
`prepared_parser_sources/rows`和`prepared_parser_fallback_sources/rows`记录实际使用情况。

追加`--bar-parser generic`可沿用`FixedInstrumentBarParser -> MappedBarParser`做同机对照。
XY实测通用路径`replay_event_conversion`约111.875s，prepared为55.198365s，
排序为1.077931s，1488480行均走prepared，45,839帧、179次选约、1048订单、1060成交保持一致。
该次`run_case=614.757041s`，进程总耗时633.492s，同时包含第二轮加载优化收益。
计数一致不等于完整金融结果等价；价格、费用、结算及最终权益仍须核对。
Python文件同步后无需重编译内核。
先在XY执行`python -m unittest tests.test_prepared_bar_parser_native -v`，需两项原生对象测试通过，
再运行相同数据/配置的回测；详见
[Bar转换优化与验证](../../doc/HANDOFF/demos/HANDOFF_PREPARED_BAR_PARSER_2026-11-10.md)。

### 每帧批量读取策略仓位和在途

`_frame`继续读取全部交易合约及其零数量，选约、退出、对冲、恢复等待、到期残仓和
末日清仓的判断及执行顺序不变。改变的是取数方式：原来每帧分别调用459次`position`
和459次`strategy_working_quantity`，现在通过`StrategyTemplate.position_quantities(keys)`
批量获取本帧的两个独立字典，不跨帧缓存，也不根据目标数量猜测已成交仓位。

公共Runner只在HISTORICAL模式、标准PositionManager和静态路由下使用批量路径：
在同一账本锁内读取逻辑归属仓位，并将活动冻结订单计划扫描一次，保留策略、目标键、
执行客户端及当前真实合约的在途归属范围。Live、自定义持仓提供器/PositionManager子类
以及无批量能力的旧上下文沿用原标量查询。动态路由仍保持原静态在途查询的拒绝规则。
返回的是本策略归属数量，不读取物理账户仓位，也不引入新的持久化状态或检查点版本。

本轮生产改动为五个Python文件：

- `demos/08_option_vega/strategy.py`
- `bomber/framework/trader/template.py`
- `bomber/framework/trader/runner.py`
- `bomber/framework/trader/portfolio.py`
- `bomber/framework/trader/execution/attribution.py`

本地226项离线回归（含8项新增）通过；600组原始`_frame`与新路径对照涵盖目标提交、
恢复等待、清仓、到期残仓和异常，输出/状态一致。AST检查确认查询语句之外的`_frame`
完全一致。459合约、1500个普通分钟帧的交替小样本基准，耗时下降约60%（无在途）和
67%（4个活动订单）；基准调用真实Python策略/Runner/账本，SDK实体为离线替身，
没有原生撮合或IV选约负载，不能按此比例推算XY完整策略收益。

只需同步这五个Python文件和新增测试，无需重新编译wheel。更新包不包含服务器YAML。
在服务器pro根目录使用实际回测Python执行：

```bash
tar -xzf doc/evidence/archives/STRATEGY_QUANTITIES_20261110.tar.gz
sha256sum -c doc/evidence/checksums/STRATEGY_QUANTITIES_20261110_SHA256.txt
PYTHONPATH=. python -m unittest tests.test_strategy_quantities -v
```

需要确认实际导入文件，而不只是项目目录中的副本：

```bash
PYTHONPATH=. python - <<'PY'
from pathlib import Path
from importlib import import_module
from hashlib import sha256
for name in ('bomber.framework.trader.template', 'bomber.framework.trader.runner',
             'bomber.framework.trader.portfolio', 'bomber.framework.trader.execution.attribution',
             'demos.08_option_vega.strategy'):
    actual = Path(import_module(name).__file__).resolve()
    expected = Path(name.replace('.', '/') + '.py').resolve()
    print(name, '->', actual)
    assert sha256(actual.read_bytes()).digest() == sha256(expected.read_bytes()).digest(), '实际加载了旧副本'
print('批量仓位查询代码核验通过')
PY
```

保持原数据、191个交易日、OHLC政策、prepared解析器和`l1-indexed-validation-v1`内核：

```bash
TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend --log-level WARNING
```

对比本轮前XY基线`strategy_decision=163.579214s`、`run_case=614.757041s`，
并核对订单/成交的方向、数量、价格、时间、费用、结算、最终仓位及权益，不只比较笔数。
本机没有可运行的Bomber编译内核，XY完整性能及金融结果验收仍待服务器执行。

引擎下一步可先评估保持逐根边界的优化：避免WARNING级别下仍构造批次INFO日志、
减少`run`入口的时间转换和迭代器准备，或增加严格等价的原生单事件推进接口。
当前扣除策略后`simulation_run_including_decisions`约100.97s，add/prepare/clear合计约24.91s。
`_run`在批次耗尽时处理定时器；直接按分钟或交易日合并事件会改变同刻回调边界，
必须单独对照同刻顺序、定时器、next_market和结算后才能采用。本轮尚未改动引擎。

### 离线准备Feather与原始路径对照

08新增`--data-mode {raw,prepared}`，默认raw，原配置可继续运行。prepared由公共数据层
读取已校验的日/品种/周期Feather分区，不重复执行时间解析、数值/OHLC标准化校验；
仍执行本次输入覆盖、开仓时刻、清仓时钟、基础条款和原生对象构造的既有检查。
策略文件、IV/配仓/对冲公式、模拟撮合内核及Live入口未因本轮改动而改变。

先在XY当前2024～2026测试环境验收，再部署DX。源码由用户通过GitHub提交并同步到XY，
本轮不提供同步包。日期、数据、OHLC政策、解析器、策略配置、
日历、指数特征和内核必须相同；不要把此前2026短区间或2022起点日志当成本轮基线。
准备快照记录真实起止日期；以下用2024-01-01开始，结束日沿用当前YAML。
若本轮日期不同，在raw、准备、prepared三处一致覆盖。

先同步公共`dataprep/prepared.py`、`dataprep/scenarios/option_chain.py`、08 `run_backtest.py`、
两个scripts和两个新增测试。本轮无需重编译wheel，不覆盖服务器的YAML。
若公共框架实际从site-packages导入，在项目pro根目录用实际回测Python执行下面的定向同步，
只更新本轮两个公共文件；使用本地overlay的环境会跳过相同路径：

```bash
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python

PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
from pathlib import Path
from importlib import import_module
import shutil
source = Path('bomber/framework/dataprep').resolve()
target = Path(import_module('bomber.framework.dataprep').__file__).resolve().parent
for name in ('prepared.py', 'scenarios/option_chain.py'):
    src, dst = source/name, target/name
    assert src.is_file(), src
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    print(name, '->', dst)
PY

PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_prepared_dataset -v
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_prepared_dataset_native -v
```

第二条原生验收须实际执行且通过，skipped表示缺少编译内核，不能当作撮合验收通过。
它使用临时数据验证raw/prepared的next_market、信号、费用、到期结算、账户和持仓报告，
排除每次运行生成的UUID身份字段，不排除价格、数量、状态和时间。

1. 原始模式基线，保留服务器当前其余配置：

```bash
TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2024-01-01 --data-mode raw --option-ohlc-policy expand_range \
  --bar-parser prepared --log-level WARNING --report-dir demos/08_option_vega/results/raw-input-check
```

2. 准备一次新版本。读取同一YAML的数据路径、日期、品种、周期及读取政策，CLI优先。
`option_bar_minutes: 5`只声明真实M5源，不能将M1文件自动重采样为M5。

```bash
export VEGA_PREPARED_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1

PYTHONPATH=. "$VEGA_PYTHON" -u scripts/prepare_market_data.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2024-01-01 --option-ohlc-policy expand_range --output "$VEGA_PREPARED_ROOT"
```

产物为manifest、index、issues及`fut/IM/1-MINUTE/日期.feather`、
`opt/MO/5-MINUTE/日期.feather`。字段或类型不同（例如部分合约需保留修整来源列）时，
当天会有带Schema后缀的额外分片，不强制提升数值类型。源文件和旧版本保持原样。
准备状态输出真实requested日期、来源数、行数及增量复用分区数；应先核对范围。

3. 完整核验产物，再按日进行原始/准备数据的逐字段对照，内存不同时持有两套全区间表：

```bash
PYTHONPATH=. "$VEGA_PYTHON" scripts/prepare_market_data.py --verify "$VEGA_PREPARED_ROOT"
PYTHONPATH=. "$VEGA_PYTHON" -u scripts/check_prepared_market_data.py \
  --prepared-root "$VEGA_PREPARED_ROOT"
```

4. 同区间prepared回测。普通计时使用metadata模式；完整分区SHA256已在上步核验，
要求每次重新校验分区内容时可加`--prepared-verify full`，相应I/O耗时也计入回测：

```bash
time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2024-01-01 --data-mode prepared --prepared-root "$VEGA_PREPARED_ROOT" \
  --option-ohlc-policy expand_range --bar-parser prepared --log-level WARNING \
  --report-dir demos/08_option_vega/results/prepared-input-check
```

可在原YAML加入`data_mode: prepared`和`prepared_root: 版本目录`。改成raw即可回退，
保留的prepared_root不参与raw读取。prepared模式不要求原分钟目录存在，但基础条款、
指数特征、日历和结算路径仍须提供。完整BarReadSpec政策不匹配时明确拒绝，不自动改政策。

`summary.json`记录data_mode、快照ID、manifest SHA256和核验模式；performance新增
`prepared_snapshot_open`（版本/索引打开）与`prepared_load`（分区读取/还原）等统计。
索引工作会出现在前面的配置阶段，比较时须同时看目录扫描、加载、整个准备过程及run_case，
不能只取加载阶段一项。Bar转换、特征对齐、逐根推进仍保留，不能将它们的耗时承诺为本轮收益。

新版本增量构建示例（沿用本轮日期和政策，只增加base-snapshot并换新输出目录）：

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u scripts/prepare_market_data.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2024-01-01 --option-ohlc-policy expand_range \
  --base-snapshot "$VEGA_PREPARED_ROOT" \
  --output /workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v2
```

增量准备仍读取源内容指纹并完整核验旧快照；只复用源集合、内容、文件版本及政策均未变的日分区。
准备成本单独记录。旧snapshot不会随raw修订而改变；须显式切换新版本。

### 原生批量Bar验证（先复用已有Cython接口）

新增显式选项`--bar-parser native_batch`，要求同时使用`--data-mode prepared`。
默认仍为`prepared`逐行路径。现有Feather快照、manifest、规范化规则及策略参数保持兼容，
无需重新准备已核验的2026数据。首轮批量转换没有新增Bar缓存或修改编译内核；
后续可选的前置产物见下一节。

新路径将每个逻辑来源保留为Arrow切片，按需为开仓同步检查读取单独时间列；回放直接提取
OHLCV和双时钟数组，调用安装内核已有的`Bar.from_raw_arrays_to_list()`，避免恢复整张
Pandas表和构造逐行字典/ParsedEvent。全局仍按原ts_init及来源顺序排序，逐事件推进引擎。

现有原生浮点构造与旧路径的字符串舍入口径不同，所以批量调用前仍保留Python定精度
格式化。普通精度0～8且定点整数范围可安全往返时使用批量路径；更大数值或更高精度回退
原解析器。亚微秒事件时钟保留旧通用解析器的行为。所有回退有独立计数，不静默计为批量成功。
BarType及合约精度随每次加载重新绑定。价格、成交量、OHLC及可用时间检查使用列数组执行。

通过GitHub同步本轮源码和测试后，在XY原pro目录执行：

```bash
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_PREPARED_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1

PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
from bomber.framework.market.replay.native_batch import Bar, require_native_batch
require_native_batch()
print('原生批量接口可用:', Bar.from_raw_arrays_to_list)
PY

PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_native_batch -v
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_native_batch_native -v
```

原生组的两项验收必须实际执行并通过。第一项对照价格、数量、精度、底层raw整数、双时钟
和舍入边界；第二项对照逐行/批量两次完整临时回测的订单、成交、信号、持仓、账户、
期权及期货结算。缺少批量API会明确失败，缺少整个编译SDK才会skipped，均不能算验收通过。

上述现有快照的实际范围为2026-01-01～2026-10-21，目录名不代表包含2024。
原生验收通过后，保持同一YAML、日期和10亿元名义金额上限，执行：

```bash
TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 \
  --data-mode prepared --prepared-root "$VEGA_PREPARED_ROOT" --prepared-verify metadata \
  --bar-parser native_batch --max-notional 1000000000 \
  --option-ohlc-policy expand_range --log-level WARNING \
  --report-dir demos/08_option_vega/results/native-batch-input-check
```

对照原逐行prepared基线`run_case=357.845440s`、转换55.682368s、表恢复47.233272s。
重复计时时将上面`native_batch`改为`prepared`并另选report-dir。上述Bash计时不依赖
XY缺少的`/usr/bin/time`；它不采集峰值RSS，需另有可用工具时再比较内存。
Arrow切片可能保留同分区未选行的缓冲区，减少Pandas对象不保证峰值内存同步下降。

新增计时`prepared_arrow_restore`、`native_batch_array_prepare`、`native_batch_rounding`、
`native_batch_construct`及异常路径`native_batch_fallback`。前者在prepared_load内，后四项
在replay_event_conversion内，嵌套计时不能相加。数量关注`prepared_arrow_sources`、
`native_batch_sources/rows`、`native_batch_fallback_sources/rows`及具体回退原因。
正常全量路径应看到批量行数与回放行数对应，且不再出现逐来源`prepared_frame_restore`；
若有回退，先核对原因，不能将其当作完整批量转换性能。

本机完成SDK实体替身下的Python路径验证。XY随后完成2026完整区间批量回测：
1488480条事件全部走批量路径、无回退计数，run_case为260.359606s，进程总耗时264.583s；
上一轮逐行prepared分别为357.845440s和368.138s。表/视图恢复47.233272s→1.203057s，
事件转换55.682368s→16.334059s，其中原生构造1.470816s、舍入7.625829s。
这是单轮实测，峰值RSS未采集；事件/帧/开仓/订单/成交数量一致，完整区间逐笔金融报表及
新增两项原生验收输出仍待核对，不能将计数一致登记为完整金融等价通过。

### 前置原生精度处理与分钟帧匹配

在已有prepared快照之外新增可选的只读产物，不覆盖原始Feather、现有manifest或规范化规则。
默认路径保持不变；不传`--replay-inputs`就继续使用上一节的批量转换和现场帧装配。
本轮只修改Python层，继续使用已安装的Cython批量接口，无需重编译内核。

这里的“旧规则”是`make_bar`按合约`price_precision/size_precision`对OHLCV执行的定精度
字符串舍入规则，以及之后原生Price/Quantity的定点表示；不是指是否包含衍生字段。
原生Bar仍包含OHLCV、BarType及双时钟，指数/MA等衍生值仍通过特征层提供。

| 工作 | 只在前置准备执行 | 后续回测执行 |
| --- | --- | --- |
| 精度与安全往返 | 按旧规则舍入，检查数值、OHLC、时钟及批量安全范围 | 读取已认证的float64 OHLCV和uint64双时钟，不重复逐值舍入/业务数据检查 |
| 原生一致性 | 每一条与旧逐行解析器对照BarType、双时钟、OHLCV底层raw值及精度；不等则不发布 | 绑定实际合约精度与产物证书，再调用原生批量构造器 |
| 分钟帧与特征 | 按原函数分组、封闭帧、匹配当时可见修订，保存READY/SKIPPED、期限与决策时钟 | 恢复帧和市场观察值，引用本次已核验特征文件中的原记录；不重跑特征匹配 |
| 撮合与策略 | 不推进市场事件、不运行策略 | 保持全局稳定排序、逐事件推进、定时回调和原策略 |

产物仍使用Feather，保存的是原生构造器输入数组及帧结果，不是pickle原生Bar对象。
按日合并已选来源，避免再次读取父快照的未选行及不同Schema分片：

```text
data/prepared/mo-im-2024-2026-v1/       # 已存在的父快照，保持原样
data/prepared/mo-im-2026-replay-v1/    # 新的派生产物，须与父目录并列
    manifest.json
    native-index.feather
    native/000001.feather
    frames.feather
    observations.feather
```

manifest绑定父快照ID及内容摘要、请求区间、精确来源集合、特征文件内容/Schema、帧等待期限、
最大年龄规则、转换及对齐代码版本、原生SDK二进制摘要。变化会明确拒绝复用，须选择新版本目录
重新准备；合约精度/Bar规格也逐来源核对。只调整名义金额、NAV、Vega预算等而未改变上述输入时
可以复用。准备时强制完整核验实际读取的父分区，独占临时目录并原子发布，失败不留下可用版本，
已有输出目录拒绝覆盖。当前编解码器限定08的一项EXACT指数需求。

在XY通过GitHub同步源码后，从pro根目录依次执行。当前父快照**实际只覆盖2026-01-01～2026-10-21**，
目录名中的2024不代表包含2024数据；以后扩展日期须先生成对应父快照和新的回放输入版本。

```bash
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_PREPARED_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1
export VEGA_REPLAY_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2026-replay-v1

# Python/Feather测试，以及真实SDK下的冷/热回测报表对照
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_replay_inputs -v
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_replay_inputs_native -v

# 一次性准备；其余参数原样交给08回测入口，不运行策略或推进撮合
PYTHONPATH=. "$VEGA_PYTHON" -u scripts/prepare_replay_inputs.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 --prepared-root "$VEGA_PREPARED_ROOT" \
  --max-notional 1000000000 --option-ohlc-policy expand_range --log-level WARNING \
  --output "$VEGA_REPLAY_ROOT"

# 单独完整核验派生产物内容，正式回测仍核对当前行情/特征/参数/SDK身份
PYTHONPATH=. "$VEGA_PYTHON" scripts/check_replay_inputs.py --replay-inputs "$VEGA_REPLAY_ROOT"

# 复用：保持10亿元名义金额上限及相同区间，使用Bash内置time
TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 \
  --data-mode prepared --prepared-root "$VEGA_PREPARED_ROOT" --prepared-verify metadata \
  --bar-parser native_batch --replay-inputs "$VEGA_REPLAY_ROOT" --max-notional 1000000000 \
  --option-ohlc-policy expand_range --log-level WARNING \
  --report-dir demos/08_option_vega/results/replay-ready-input-check
```

原生测试必须实际运行通过，skipped表示未验收。它验证next_market、M5/M1混合、期权及期货结算、
信号、账户及逐列财务报表一致，并断言准备阶段不推进引擎、复用阶段不重新舍入/检查或装配帧。
该临时夹具还验证回测不再依赖父分区行情文件，正式数据仍保留父快照以便追溯。
本机104项相关测试及55项特征回归通过；本机缺少编译SDK，原生组最初跳过。XY随后提供
新增原生验收1项通过（0.776s），临时撮合和报表等价通过；完整区间逐笔财务对照仍待核验。
既有226项离线集合的9项失败/错误与原入口对照相同，未登记为通过。

普通计时用metadata只核对版本/来源索引、文件大小、Schema和行数；独立检查脚本用full核验全部
文件SHA256。需要每次回测重验读取文件内容时用`--prepared-verify full`，相应I/O也计入耗时。
特征文件仍读取以校验内容及建立当前记录集合，SDK二进制摘要每进程计算一次，产物兼容性检查不省略。

复用后观察`native_ready_sources/rows`与回放来源/行数相等，`prepared_decision_frames`与帧数相等；
不应出现`native_batch_rounding`、`native_batch_array_prepare`及`prepared_partition_read`。
新增`replay_input_identity`、`replay_inputs_open`、`native_ready_load`、`native_ready_array_read`及
`prepared_frames_load`计时；后两项分别嵌套在`replay_event_conversion`与`feature_alignment`内。
`feature_alignment`此时表示恢复耗时，不能与`prepared_frames_load`相加。

目标是去掉本轮7.625829秒舍入中的重复计算，以及9.798951秒帧装配/匹配中的重复工作，
不保证这两段耗时全部归零：读取文件、转为原生API所需可写数组、构造Bar、恢复Decimal观察值及
帧对象仍有成本。以同机冷/热回测的`run_case`、转换、帧恢复和报告对照结果判断实际收益。

2026-11-21用户补充XY完整区间实测：前置准备run_case=114.579883s，其中逐条原生认证
65.349850s、帧准备10.026443s；1488480行和45839帧全部准备成功，独立完整核验3.096s通过。
产物package_id=`80a27ecec8144fd8976d92c557ea3a4f`，manifest SHA256为
`5bb3991807eb1c97b0ea58beb4c13d5d2907b9de1c595475346063aa32b7ce6b`。

| 同一2026区间/10亿元上限 | 普通native_batch | 复用回放输入 |
| --- | --- | --- |
| 行情加载校验阶段 | 22.195s | 12.081s |
| 事件转换 | 16.334059s | 5.774264s |
| 特征计算/帧恢复 | 9.798951s | 10.210747s |
| 模拟分发、引擎及策略 | 191.982026s | 192.786430s |
| run_case | 260.359606s | 239.061159s |
| 进程总耗时 | 264.583s | 243.482s |

单轮run_case节省21.298447s（8.18%），进程节省21.101s（7.98%）；按本轮差值约6次回测可
摊平一次性准备及独立核验成本。此处没有把首次父快照准备计入两者之一。
382个新分区只包含1488480条已选行情，原路径读取390个Schema分片、2817696条物理行。
原生数组读取1.787350s，构造1.434542s，不再出现重复舍入/业务检查计时。
45839帧、179次选约、1527订单、1546成交计数相同，不能仅凭计数认定完整财务等价。

分钟帧复用未显示提速：恢复10.203871s，包含文件读取、Arrow转Python集合、Decimal及
FrameObservation/FeatureSnapshot/StrategyFrame对象恢复；当前计时不能进一步归因。
下一步先用独立诊断拆分这些成本，再决定优化恢复表示。该轮实测记录未改运行代码。
模拟分发192.786430s约占run_case的80.64%，这一段未因输入前置而明显改变。

### 公共帧恢复分项诊断

分项计时位于公共DataHub/dataprep模块，08策略和信号源码未改；详细字段及后续Cython边界见
[公共服务说明](../../bomber/framework/datahub/README.md#公共帧恢复分项计时)。首轮先计时；后续可选Cython见下一节。
以下命令只恢复现有v1帧，不运行策略/撮合，不用重新导出数据，使用该产物对应的自定义特征声明：

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1

PYTHONPATH=. /workspace/worker/env/uv-nautilus/bin/python -u \
  scripts/profile_prepared_frames.py \
  --replay-inputs /workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2026-replay-v1 \
  --feature-config /workspace/worker/pj/Chrono/nautilus_trader_demo/pro/demos/feature/index-research-20260101-20261021-1794209274/index-blend.csv.dataset.json \
  --verify metadata --repeat 1 \
  --output demos/08_option_vega/results/frame-restore-profile.json
```

`runs[0].timings`拆出两个文件读取、两张Arrow表转Python、引用检查、Decimal转换、观察值装配和帧对象装配。
`runs[0].counters.prepared_observation_rows`给出真实观察值数量；`setup_performance`是特征输入等准备成本，
不计入10秒帧恢复。需要观察重复波动可改`--repeat 3`，这些重复会复用操作系统缓存。

计时版公共源码已变更，旧产物的`current_implementation_matches_artifact=false`为预期。
诊断只核验可读格式、文件和特征身份，不放宽正式回测的源码/SDK检查；正式回测会拒绝旧代码指纹。
本轮先用上面的独立诊断取得细项，无需为计时重建产物。以后在新源码下正式回测时，需要新建
`mo-im-2026-replay-v2`等回放输入版本，父prepared快照保持原样。

本地新增独立诊断测试5项通过，验证自定义标量特征、精确Decimal表示、修订选择、SKIPPED帧、
旧版本只读诊断、来源/Schema变化拒绝、损坏文件拒绝和产物写入保护；相关回归104项及公共特征回归40项通过。
真实SDK验收新增分项统计断言，本机缺少原生扩展跳过，须在XY独立进程重跑。

XY分项诊断随后通过：恢复45839帧、1488374个观察值，`prepared_frames_load=9.885198s`。
其中观察值Arrow转Python4.540992s、观察值对象装配3.315605s，两项合计7.856597s（79.48%）；
帧对象装配1.205315s、Decimal转换0.369760s、引用检查0.080643s、两份文件读取0.027955s。
下一步公共Cython方案优先消除观察值整表Python物化，再融合批量对象装配。此诊断没有跑策略和
撮合，不替代正式回测性能或财务验收，该次诊断尚未实施Cython后端。

### 公共Cython恢复后端验证

只加一个公共扩展；08策略、信号和撮合入口不改，旧Feather格式保持原样。默认有扩展则自动使用，
没有扩展则回退原Python路径；显式Cython诊断缺少扩展会失败，不会静默计为加速结果。
GitHub同步后在XY原pro目录执行，扩展需在目标机器本地编译，无需打包或重编译NT内核：

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_REPLAY_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2026-replay-v1
export VEGA_FEATURE_SCHEMA=/workspace/worker/pj/Chrono/nautilus_trader_demo/pro/demos/feature/index-research-20260101-20261021-1794209274/index-blend.csv.dataset.json

PYTHONPATH=. "$VEGA_PYTHON" bomber/framework/datahub/features/setup.py build_ext --inplace
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_feature_frame_cython -v
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_replay_inputs_native -v

PYTHONPATH=. "$VEGA_PYTHON" -u scripts/profile_prepared_frames.py \
  --replay-inputs "$VEGA_REPLAY_ROOT" --feature-config "$VEGA_FEATURE_SCHEMA" \
  --restore-backend python --verify metadata --repeat 1 \
  --output demos/08_option_vega/results/frame-restore-python.json

PYTHONPATH=. "$VEGA_PYTHON" -u scripts/profile_prepared_frames.py \
  --replay-inputs "$VEGA_REPLAY_ROOT" --feature-config "$VEGA_FEATURE_SCHEMA" \
  --restore-backend cython --verify metadata --repeat 1 \
  --output demos/08_option_vega/results/frame-restore-cython.json
```

构建依赖Cython、setuptools和C编译器；后端组6项需实际执行，原生SDK组1项也需通过，skipped不算验收。
比较两个报告的`runs[0].restore_backend`、`prepared_frames_load`、`prepared_observation_objects`及
`prepared_observations_columnar_prepare`，Cython的整表`prepared_observations_to_python`应为0。
两者的帧数/观察值数/READY/SKIPPED应相同；新计数给出真实合约、来源及原始价格字符串的唯一值数。
有波动可各改`--repeat 3`，重复会复用操作系统缓存。

本机155项相关测试通过，合成同规模样本的完整值摘要相同，解码2.95s→2.23s；这不是XY真实行情
或完整回测速度。现有v1可直接做以上诊断，正式回测需要重新准备新回放输入版本（如replay-v2），
保留父prepared不变，并在编译扩展后生成，以绑定实际源码与二进制指纹。

XY随后提供更新的原生SDK验收：1项通过（0.817s），65条行情、23帧、63个观察值、8订单/8成交。
`prepared_restore_cython_runs=1`、`prepared_observations_to_python=0`，确认真实回测使用Cython，
临时样本的特征帧及七类财务报告对照通过。该样本恢复仅0.002215s，不能外推为全量提速。
下一步直接对已有v1运行上面的Python/Cython诊断，比较真实1488374条观察值的恢复耗时。

XY随后提供同一v1真实数据两份诊断，均为45839帧、1488374个观察值、READY=45839、SKIPPED=0：

| 公共恢复阶段 | Python | Cython |
| --- | --- | --- |
| 观察值列转换/准备 | 4.497792s | 0.466093s |
| Decimal转换 | 0.374115s | 0.006099s |
| 观察值装配 | 3.199569s | 3.295052s |
| 帧对象装配 | 1.202106s | 0.737515s |
| 总恢复 | 9.723625s | 4.916075s |

单轮节省4.807550s（49.44%）。Cython计数为1，整表Python物化为0；459个合约、1个来源及
26942种原始价格字符串被共享。Cython对象装配还包含从整数数组取值时的Python整数装箱，
不能仅从3.20s→3.30s判断该循环的效率。真实数据逐值及全区间财务尚未比较，也尚无新版完整回测耗时。

### 当前Cython版完整区间回测

扩展已编译且小样本原生验收通过后，下面为当前源码生成新回放输入版本并运行2026完整区间。
父prepared快照不重做；输出目录必须是新版本。不要在发布后重新编译扩展再复用原指纹。

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_PREPARED_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1
export VEGA_REPLAY_ROOT=/workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2026-replay-v2

PYTHONPATH=. "$VEGA_PYTHON" -u scripts/prepare_replay_inputs.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 --prepared-root "$VEGA_PREPARED_ROOT" \
  --max-notional 1000000000 --option-ohlc-policy expand_range --log-level WARNING \
  --output "$VEGA_REPLAY_ROOT"

PYTHONPATH=. "$VEGA_PYTHON" scripts/check_replay_inputs.py --replay-inputs "$VEGA_REPLAY_ROOT"

TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 \
  --data-mode prepared --prepared-root "$VEGA_PREPARED_ROOT" --prepared-verify metadata \
  --bar-parser native_batch --replay-inputs "$VEGA_REPLAY_ROOT" --max-notional 1000000000 \
  --option-ohlc-policy expand_range --log-level WARNING \
  --report-dir demos/08_option_vega/results/replay-ready-cython-check
```

对照旧完整回测run_case=239.061159s、进程243.482s。单独帧恢复省约4.8s，不等于完整回测下降49.44%；
实际总收益、交易计数及逐笔财务以新完整报告为准。以上更新仅登记实测及命令，未再改变运行代码。

XY完整回测随后完成，报表为
`results/replay-ready-cython-check/MO/20260101-20261021/87fb9acd-e0e9-4891-9240-a509d00c664e`。
replay-v2的package_id=`fd404cc8e6e544498e0d877504e316d8`，manifest SHA256=
`11f3c8344e3add1a27852d963bfda5d9e02002e2edfee2107765aa16df0c1826`，独立full核验3.349s通过。
一次性准备run_case=114.374771s，不计入正式回测。正式结果：

| 阶段 | 上轮无Cython恢复 | 本轮Cython恢复 |
| --- | --- | --- |
| 行情加载校验阶段 | 12.081s | 12.303s |
| 行情事件转换 | 5.774264s | 5.749031s |
| 帧恢复 | 10.203871s | 4.889302s |
| 回放、引擎及策略 | 192.786430s | 194.843671s |
| run_case | 239.061159s | 235.985476s |
| 进程 | 243.482s | 240.516s |

run_case节省3.075683s（1.29%），进程节省2.966s（1.22%）。帧恢复节省5.31s，但回放段多出2.06s，
单轮尚不能归因其波动。事件1488480、帧45839、选约179、订单1527、成交1546均与基线一致，
`prepared_restore_cython_runs=1`、观察值1488374、整表Python物化为0；完整逐笔财务尚未对照。

按阶段日志，运行回测前26.610s，事件转换排序6.872s，帧恢复4.896s，约38.378s后推进模拟时间。
前置阶段中，输入打开9.311s包含父快照打开5.811976s与特征输入3.492817s；加载阶段12.303s包含
native_ready_load=6.489578s，清单/同月资格阶段3.420s。加载阶段其余成本尚未细分，不能把
已属于输入打开阶段的prepared_snapshot_open再计入其中。

194.843671s回放段占run_case约82.57%，可按已有互斥计时及差额拆为：engine.run 139.497787s、
add_data 16.220096s、clear_data 3.119689s、backend_prepare 6.006007s、绑定查找7.853638s、
其他回调/适配/统计等差额22.146454s。engine.run包含strategy_decision=33.701189s；
剩余105.796598s还含原生时钟/撮合/回报及其他回调，不能当作纯撮合时间。
strategy_position_snapshot=15.676806s跨多个回调，与这些父项重叠，不能另加。
下一轮框架研究应先拆分139.50s原生run，再评估逐事件add/run/clear及绑定分发；加载清单中
重复解析同一分区路径也是可计时确认的小优化候选。本次未新增运行代码，现有v2继续可用。

### 原生run内部计时（2026-11-21）

`--profile-engine-run`只开启公共原生内核的累计诊断，默认关闭；不合并Bar、不改动回放、
订单放行、撮合、特征帧截止或结算规则。启用后使用C数组累计墙钟时间及次数，结束时统一
输出`[内核计时]`，并写入本次`performance.json`的`engine_run_profile`。
旧编译内核缺少API时明确拒绝，不把已有的外层计时冒充内部统计。

维护的底层源码仓库为`/Users/kerry/work/bomber1/code/nt-bomber`，计时实现直接位于该仓库的
`bomber/backtest/engine.pyx`与`engine.pxd`，回归测试位于该仓库的
`tests/unit_tests/backtest/test_engine_run_profile_source.py`。此前误写到
`/Users/kerry/work/code1/nautilus_trader`的本轮计时代码已撤回，保留该目录原有修改。

同步本仓库与`nt-bomber`仓库后，在XY重建该Bomber源码。以下使用已确认的XY源码目录
`/workspace/worker/pj/Chrono/nautilus_trader_demo/code/bomber`；本机维护仓库叫`nt-bomber`，
与远程目录名不同。
当前版本按下节同步`nt-bomber`的完整改动后构建，无需再次应用最初的v1计时补丁。
`patch_engine_run_profile.py`仅保留给尚未升级的v1源码；它会拒绝新版不匹配的源码。
无需同步包或归档。部署变量：

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_CORE=/workspace/worker/pj/Chrono/nautilus_trader_demo/code/bomber
```

本次同时修改`engine.pyx`与`engine.pxd`中的类布局，必须完整重建Bomber wheel并安装到回测
Python环境，不能只替换单个`.so`。沿用该源码项目原有构建环境和精度设置。
XY使用uv管理的Python环境，无需安装pip；构建用`uv build`，安装用`uv pip install`：

```bash
VEGA_WHEELS=$(mktemp -d /tmp/vega-run-profile-wheel.XXXXXX)
env -u PYO3_ONLY -u PROFILE_MODE -u ANNOTATION_MODE BUILD_MODE=release \
  uv build "$VEGA_CORE" --wheel --python "$VEGA_PYTHON" --no-cache \
  --out-dir "$VEGA_WHEELS"

# 构建成功后再安装。
uv pip install --python "$VEGA_PYTHON" --no-deps --reinstall "$VEGA_WHEELS"/*.whl

PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
import sys
import bomber.backtest.engine as core
print('Python:', sys.executable)
print('Core:', core.__file__)
print('Run profile:', getattr(core, 'RUN_PROFILING_REVISION', None))
assert core.RUN_PROFILING_REVISION == 'run-phase-timing-v1'
assert hasattr(core.BacktestEngine, 'set_run_profiling')
assert hasattr(core.BacktestEngine, 'get_run_profile')
PY

PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_engine_run_profile_native -v
```

原生验收比较开关前后的信号、订单、成交、持仓、账户、手续费和两类到期结算；
必须实际通过，skipped不算原生验收。本机另执行实际`_run`控制流的开关对照与异常测试，
并用Cython 3.2.8完成整个`engine.pyx`到C++翻译；本机没有运行Linux原生撮合。

先使用现有prepared数据取得内部耗时，不需要重新导出行情：

```bash
cd /workspace/worker/pj/Chrono/nautilus_trader_demo/pro || exit 1
mkdir -p demos/08_option_vega/results/timing-logs
set -o pipefail
TIMEFORMAT='回测进程总耗时：%3R 秒'
time env PYTHONPATH=. /workspace/worker/env/uv-nautilus/bin/python -u \
  demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --start-day 2026-01-01 --end-day 2026-10-21 \
  --data-mode prepared \
  --prepared-root /workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1 \
  --prepared-verify metadata --bar-parser native_batch \
  --max-notional 1000000000 --option-ohlc-policy expand_range \
  --log-level WARNING --profile-engine-run \
  --report-dir demos/08_option_vega/results/engine-run-profile \
  2>&1 | tee demos/08_option_vega/results/timing-logs/engine-run-profile.log
```

这条命令省略`--replay-inputs`，准备阶段不与上一轮直接比较；内部`run`仍处理相同日期、
行情与参数。重建SDK后，原replay-v2可能因Bar/Price/Quantity二进制指纹变化而不能复用。
如需同时对照完整准备阶段，按原`prepare_replay_inputs.py`命令发布新版本，再带新的
`--replay-inputs`运行；不修改旧产物或绕过SDK指纹校验。

| 统计项 | 范围 |
| --- | --- |
| `engine_run_total` | `_run`累计总计，含下面子项；不含`add_data/clear_data/end` |
| `engine_run_validate/time_range/clock_setup` | 输入校验、时间范围转换、组件时钟设置 |
| `engine_run_bootstrap` | 首次启动账户与内核 |
| `engine_run_logging/iterator_setup` | 批次日志格式化、迭代器准备 |
| `engine_run_advance_time` | 推进时钟及期间触发的定时器/策略回调 |
| `engine_run_exchange` | 原生交易所行情处理，包含模块前置检查与撮合 |
| `engine_run_data_engine` | 数据引擎分发，包含网关行情回调 |
| `engine_run_settle` | 主循环中的订单消息、结算模块与到期处理 |
| `engine_run_event_tail` | 取下一条数据、同刻定时器回调及单事件收尾 |
| `engine_run_batch_tail` | 批次结束后的消息处理及定时器刷新 |
| `engine_run_idle_timers/loop_control` | 无数据定时器路径及循环检查 |

子项按调用位置互斥，但各自包含其触发的策略/成交回调。因此不能再加`strategy_decision`。
时钟推进内部触发的订单结算属于`advance_time`，不会重复计入主循环的`settle`。
`unattributed_seconds`是总计减去已完成子项，包含未覆盖控制路径、失败阶段及部分统计开销，
不能视为精确的计时成本并据此校正。启用计时的总耗时只用于定位，不代表优化收益。
同时对照`run_calls/data_events/data_timestamp_groups/clock_advances`，识别同刻行情重复推进。
`data_events`包括结束阶段注入的结算时钟，次数可能略多于`replay_events`。

### 同刻合批与时间、日志优化

XY优化前诊断：1488481次run、45841组接收时间；时间范围处理13.909585s、运行日志7.276173s。
以下实现尚待XY重新构建后的收益测量，不把调用次数减少比例当作整体加速比例。

默认`--replay-batch-mode event`保留逐条对照路径；`same_init`按相同`ts_init`（接收时钟）
合并原生行情，只执行一次`add_data/run/clear_data`，原有事件顺序不变。
首版明确限定L1交易场所，L2/L3继续使用`event`路径，保留逐流深度校验。
每条行情仍完成撮合、回报和同刻定时器收尾后，才通过原有Feed回调链发布；不预先填充整组
价格，不延迟成交回报到整组结束。未绑定/自定义数据所在的组回退到原逐条路径。
批次中途失败不再推进后续数据或在清理时补跑未消费数据。

第一版特意保留每条事件的订单消息/定时器收尾，先压缩进入内核、添加/清理和重复时钟推进。
因此`engine_run_batch_tail`仍可能调用约149万次，不表示合批失效。
`engine_run_publish`新增为逐事件Feed发布耗时；它在合批模式移入了原生run内部，
比较两条路径时以`replay_dispatch_including_engine`及整体耗时为主，不能只看run父项。

内核同时延迟创建非必要的Timestamp，并通过公共`is_logging_enabled`查询实际日志sink后
才格式化INFO/DEBUG消息。WARNING控制台配DEBUG文件日志仍保留文件输出；组件过滤继续
交由原Logger处理，PyO3路径保守保留原行为。纳秒边界校验、OHLC撮合、延迟根数、策略公式
和现金结算规则保持原有契约。

本次`nt-bomber`需要同步以下**全部七个生产文件**，不只两个engine文件：

```text
bomber/backtest/engine.pyx
bomber/backtest/engine.pxd
bomber/common/component.pyx
bomber/common/component.pxd
bomber/core/includes/common.h
bomber/core/rust/common.pxd
crates/common/src/ffi/logging.rs
```

还需同步`pro`本轮公共回放/Backend/Runtime及08入口、测试文件。prepared行情快照无需重导；
旧replay产物的实现指纹已变化，需要另建版本，下面先不使用`--replay-inputs`。

按已确认的XY路径重新完整构建并安装（沿用原精度设置；取消本次命令的不可用代理）：

```bash
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_PRO=/workspace/worker/pj/Chrono/nautilus_trader_demo/pro
export VEGA_CORE=/workspace/worker/pj/Chrono/nautilus_trader_demo/code/bomber
cd "$VEGA_CORE" || exit 1
VEGA_WHEELS=$(mktemp -d /tmp/vega-same-init-wheel.XXXXXX)
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY \
  -u http_proxy -u https_proxy -u all_proxy \
  -u PYO3_ONLY -u PROFILE_MODE -u ANNOTATION_MODE BUILD_MODE=release \
  uv build . --wheel --python "$VEGA_PYTHON" --out-dir "$VEGA_WHEELS"
# 构建成功后执行。
uv pip install --python "$VEGA_PYTHON" --no-deps --reinstall "$VEGA_WHEELS"/*.whl
cd "$VEGA_PRO" || exit 1
PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
import bomber.backtest.engine as core
from bomber.common.component import is_logging_enabled
print(core.__file__)
print(core.STREAMING_EXECUTION_REVISION)
assert core.STREAMING_EXECUTION_REVISION == 'lazy-logging-same-init-v1'
assert hasattr(core.BacktestEngine, 'set_data_callback')
PY
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_engine_run_profile_native -v
```

原生验收现在是两项：四种路径（event/same_init × 计时开/关）的全部帧时钟、特征修订、
交易、费用及结算报表对照；以及独立进程中的控制台/文件日志过滤检查。两项都须实际通过，
skipped不算验收。本机完成公共模块及内核源码执行对照、两个Cython模块翻译，
本机未安装Rust编译器或可运行的Bomber SDK，Rust构建与原生验收仍需在XY执行。

小样本通过后，同一终端对照完整区间，输出目录按本次运行单独创建：

```bash
cd "$VEGA_PRO" || exit 1
mkdir -p demos/08_option_vega/results/timing-logs
set -o pipefail
TIMEFORMAT='回测进程总耗时：%3R 秒'
export VEGA_AB_ROOT="demos/08_option_vega/results/streaming-optimized-$(date +%Y%m%d-%H%M%S)"
for VEGA_MODE in event same_init; do
  VEGA_LOG="demos/08_option_vega/results/timing-logs/$(basename "$VEGA_AB_ROOT")-$VEGA_MODE.log"
  {
    time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
      --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
      --start-day 2026-01-01 --end-day 2026-10-21 --data-mode prepared \
      --prepared-root /workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1 \
      --prepared-verify metadata --bar-parser native_batch --max-notional 1000000000 \
      --option-ohlc-policy expand_range --log-level WARNING --profile-engine-run \
      --replay-batch-mode "$VEGA_MODE" --report-dir "$VEGA_AB_ROOT/$VEGA_MODE"
  } 2>&1 | tee "$VEGA_LOG" || break
done
```

正式区间报表对照（仍在同一终端执行）：

```bash
PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
import json, os
from pathlib import Path
import pandas as pd
from tests.test_prepared_dataset_native import comparable_report
base = Path(os.environ['VEGA_AB_ROOT'])
outputs = []
for mode in ('event', 'same_init'):
    paths = list((base/mode/'MO'/'20260101-20261021').glob('*/summary.json'))
    assert len(paths) == 1, (mode, paths)
    outputs.append(paths[0].parent)
for name in ('orders.csv', 'fills.csv', 'positions.csv', 'account.csv', 'signals.csv',
             'settlements.csv', 'future_settlements.csv'):
    frames = [comparable_report(pd.read_csv(path/name, dtype=str, keep_default_na=False)) for path in outputs]
    pd.testing.assert_frame_equal(*frames, obj=name)
audits = [json.loads((path/'feature_frames.json').read_text()) for path in outputs]
assert audits[0] == audits[1], 'feature frame clocks/revisions differ'
print('通过：全部金融报表及分钟帧时钟/特征修订一致')
PY
```

### 现金结算模块空闲检查

公共`CashSettlementModule.process`仍先执行到期撤单检查，再利用`settled`是`expired`
子集的约束：两者数量相同时直接返回，省去空的集合差集和排序。后续月份到期、结算价
延迟发布、缺结算价但仍有仓位的报错、同步回报重入及reset均保留原有处理。
本轮只改这项公共Python逻辑，无需重新编译SDK或重新准备行情；其他内核优化留待DX
2022～2026完整回测后评估。

同步后先在服务器执行模块边界及原生验收，再用与之前相同的参数回测2026区间。
以下基线是本轮优化前已保存的`same_init`结果；保留它，不能只比较订单/成交数量。

```bash
export VEGA_PYTHON=/workspace/worker/env/uv-nautilus/bin/python
export VEGA_PRO=/workspace/worker/pj/Chrono/nautilus_trader_demo/pro
cd "$VEGA_PRO" || exit 1
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_option_expiry_module -v
PYTHONPATH=. "$VEGA_PYTHON" -m unittest tests.test_engine_run_profile_native -v
```

两组实际通过后，在同一终端执行：

```bash
export VEGA_BASELINE="$VEGA_PRO/demos/08_option_vega/results/streaming-optimized-20261121-063835/same_init/MO/20260101-20261021/3a690d84-5350-4787-8369-d42ae97ff040"
export VEGA_IDLE_ROOT="$VEGA_PRO/demos/08_option_vega/results/settlement-idle-check-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$VEGA_IDLE_ROOT"
set -o pipefail
TIMEFORMAT='回测进程总耗时：%3R 秒'
{
  time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
    --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_index_blend \
    --start-day 2026-01-01 --end-day 2026-10-21 --data-mode prepared \
    --prepared-root /workspace/data/temp_bomber1/dx1/data/prepared/mo-im-2024-2026-v1 \
    --prepared-verify metadata --bar-parser native_batch --max-notional 1000000000 \
    --option-ohlc-policy expand_range --log-level WARNING --profile-engine-run \
    --replay-batch-mode same_init --report-dir "$VEGA_IDLE_ROOT"
} 2>&1 | tee "$VEGA_IDLE_ROOT/run.log"
```

回测成功后比较全部金融报表、时钟及特征修订（沿用已有的随机标识归一化规则）：

```bash
PYTHONPATH=. "$VEGA_PYTHON" - <<'PY'
import json, os
from pathlib import Path
import pandas as pd
from tests.test_prepared_dataset_native import comparable_report
before = Path(os.environ['VEGA_BASELINE'])
assert (before/'summary.json').is_file(), f'缺少优化前基线: {before}'
paths = list((Path(os.environ['VEGA_IDLE_ROOT'])/'MO'/'20260101-20261021').glob('*/summary.json'))
assert len(paths) == 1, paths
after = paths[0].parent
for name in ('orders.csv', 'fills.csv', 'positions.csv', 'account.csv', 'signals.csv',
             'settlements.csv', 'future_settlements.csv'):
    frames = [comparable_report(pd.read_csv(path/name, dtype=str, keep_default_na=False))
              for path in (before, after)]
    pd.testing.assert_frame_equal(*frames, obj=name)
audits = [json.loads((path/'feature_frames.json').read_text()) for path in (before, after)]
assert audits[0] == audits[1], 'feature frame clocks/revisions differ'
print('通过：现金结算空闲优化前后全部金融报表、时钟及特征修订一致')
PY
```

本地模块事件对照不能替代上述服务器完整区间验收；性能收益以本轮新日志为准。

### 长区间回测进度与特征缓存

`Registered Strategy`后会先转换、排序全部文件Bar，再预处理特征帧，之后才推进模拟撮合。
回测入口输出`[回测进度]`区分这三个阶段：行情事件数、特征帧READY/SKIPPED数量及各阶段耗时；
模拟回放期间在交易日变化或每30秒输出模拟分钟、已封闭帧/总帧、策略帧、选约、提交及成交计数。
这些诊断不受引擎INFO日志过滤影响，也不会改变模拟时钟或额外触发决策。

公共FeatureStore采用增量原子发布及业务槽索引；EXACT只截取目标分钟的全部修订，WINDOW截取窗口，
ASOF查找最近可见槽。发布时间、接收时间、修订顺序、健康、质量及超时规则不变，缺失不前填。
这避免逐条发布复制全部缓存、每次EXACT查询扫描全部历史所造成的平方级开销。
升级须同时更新框架`datahub/features/store.py`、`alignment.py`及本策略`feature/backtest.py`。
框架从site-packages导入的环境需要更新实际安装包，只同步demos不会获得缓存优化。

同机离线特征帧样本：4000帧从约4.53秒降为0.066秒；优化后50000帧约1.26秒。
样本只衡量特征发布/对齐，不代表期权全链加载、原生撮合或完整回测耗时。
若仍长时间无日期进度，可在另一终端用`ps -eo pid,etime,pcpu,pmem,rss,args | grep '[r]un_backtest.py'`
及`free -h`查看资源；CPU占用不能单独证明模拟日期在前进。

```bash
python tests/run_option_vega_offline.py
python -m unittest tests.test_option_vega_native -v
python -m scripts.integration.options.check_backtest_data --help
python -m scripts.integration.options.recording --help
```

离线入口采用SDK/柜台夹具，原生测试须在安装真实Bomber扩展的独立进程运行。日志字段见[历史字段说明](../../doc/strategies/OPTION_VEGA_MINUTE_LOG_FIELDS.md)，历次报告与交付记录移至[历史文档](../../doc/strategies/OPTION_VEGA_HISTORY.md)，不作为当前启动指南。

### 当前分钟日志怎样判断

| 字段/状态 | 当前含义 |
| --- | --- |
| `分钟行情汇总.status=COMPLETE`、`missing_required=[]` | 本帧必需腿齐全；不表示全部候选都有行情或已经成交 |
| `same_minute=true` | 对应必需腿属于本次估值时点；receive_delay_seconds另外描述接收延迟 |
| `positions` | 本策略已成交净仓，负数为空头；以此判断当前自有持仓 |
| `option_goals/future_goals` | 当前业务目标，需与实际仓位及working一起看 |
| `WAIT_SLOT/ALREADY_SELECTED` | 未到当天选约时点/该日已处理，不表示停止持仓管理 |
| `NO_VALID_ENTRY/ZERO_ALLOCATION/RISK_LIMIT` | 没有有效候选/配仓为零/新增累加超限；仍可能退出旧仓或调整对冲 |
| `RESUME_WAIT` | 新场次依赖行情未齐，本帧提前返回 |
| `hedge=NOT_DUE/EVALUATED/WAIT_WORKING_ORDERS` | 未到时点/已评估/有期货在途，不与entry混为一个维度 |
| `NO_TARGET_CHANGE` | 本帧没有提交新目标，不代表没有持仓 |
| `TARGET_SUBMITTED`、`target_submissions_total` | 已交完整目标及其次数，不是订单或成交数 |
| `fills_received_total`、`order_updates_received_total` | 本会话收到的归属成交/订单状态回报数量，零值不否定恢复的旧仓 |
| `此前缺失`后`指数分钟查询投影完成` | 同一个待查分钟先未查到、后已查到，不表示前一分钟必定缺失；是否入帧仍看接收期限 |
| `HEALTH_ONLY_LATE` | 迟到新Bar只更新健康记录，不改已封闭帧、策略价格或历史决策 |

### 输入和启动错误的定位顺序

| 错误 | 检查对象 | 处理方式 |
| --- | --- | --- |
| `DolphinDB只读连接失败` | 实际Python、SDK、host/port/用户名/SSL、用途环境变量 | 尚未查询表；先核对连接，不能靠改字段映射解决 |
| `清单未声明该数据集/版本` | 配置schema与dataset/schema-version | 保持请求和声明一致，例如close精简声明不是旧index.minute版本3 |
| `manifest...校验失败` | 特征文件SHA256、Schema和时间规则 | 同步原始文件与manifest，保留LF/CRLF字节；不直接改摘要掩盖内容差异 |
| `MISSING_OPTION_CHAIN` | 文件目录、命名、历史基础资料与日期覆盖 | matched_option_files是与条款匹配后的数量，不等于磁盘文件总数；看input_issues.json |
| `MISSING_INDEX_FEATURE`或没有请求日期/代码记录 | 特征日期、键、版本、可见时间 | 文件中存在历史日期也不证明当时可用；按完整请求核对 |
| `INVALID_OHLC` | 错误文件的open/high/low/close原值 | 高价须包围开/低/收、低价须包围开/高/收；核对导出与精度，不用补值掩盖 |
| `option-slot...没有三腿同步行情` | 当日指定时点的期权、同月期货、指数 | 核对周期/标签/缺口；M5显式选择14:00等完成时点，不使用未来Bar |
| `必需行情失效` | 持仓及其同月期货/指数的源时点、接收时点、健康阈值 | 区分缺帧、迟到和真实断流；不通过清空原仓或关闭校验绕过 |
| 恢复身份、持仓或账户核验失败 | 原检查点、策略ID、条款、来源、真实归属与活动单 | 保留原文件，核对差异和权威回报，不手改JSON伪造恢复 |

准备失败明细在`<report-dir>/input_failed_*/input_issues.json`；运行后看本次summary中的failure及cleanup字段。`status=passed`表示该执行模式的验收通过，Recording通过不等于取得真实SimNow成交。


## 11月27日期初持仓与z01 Live对照

独立启动项`m5_live_compare_tick`仅运行08的离线Tick回测。MO信号保留M5，IM与原始指数
close使用M1；`vega_tick_live_compare.json`使用14:30选约、20秒帧等待及服务器z01的预算、
Delta档和风险参数。原`m5_index_blend`、`m5_index_blend_tick`和所有Live启动项保持原行为。

`config/tick_opening_20261127.json`记录11月26日Live报告确认的期初归属：5700、5800、5900、
6000认购各空3手，IM2612多2手。成本价格来自该日真实成交。装配同时接续中立账户、策略归属、
目标数量及原生NETTING头寸，不生成初始化委托或成交回调；日期、重复合约、数量/价格精度、
缺失路由等错误直接拒绝。快照文件及SHA256写入本次报告的`opening_positions.json`。

该对照启动项在12月1日结束时撤销未完成执行并核验原生/归属数量、无在途单，保留仓位，
不会为了回测收尾在14:50产生额外平仓。原回测仍按原规则主动清仓。
`starting_balance`是模拟账户期初现金；此快照不重建历史资金流水、手续费及结算，不能将本次
绩效当成Live累计收益。M5端点价格须与Live核对；历史断线、重启和算法版本差异另行分析。

在服务器项目根目录先执行离线回归和原生验收（不连接CTP/DolphinDB）：

```bash
PYTHONPATH=. /workspace/worker/env/chs-live/bin/python -B -m unittest \
  tests.test_option_tick_opening tests.test_option_tick_backtest \
  tests.test_option_vega_backtest_data -v
PYTHONPATH=. /workspace/worker/env/chs-live/bin/python -B tests/run_option_tick_opening_native.py
```

验收通过后运行真实历史数据：

```bash
/workspace/worker/env/chs-live/bin/python -u demos/08_option_vega/run_backtest.py \
  --config-file demos/08_option_vega/config/strategy.yaml --config-id m5_live_compare_tick
```

数据路径仍放在`config/strategy.yaml`，Tick固定字段采用`event`时间口径，MO M5/IM M1
读取现有prepared快照。需要这些历史合约在三日内的有效Tick报价，不以其他合约代替缺失报价。
结果写入`results/live_compare_tick/MO/20261127-20261201/<run-id>`；对比`signals.csv`、
`algorithm_events.jsonl`、`orders.csv`、`fills.csv`与`opening_positions.json`。

## 策略空仓后的维护

期权与Hybrid共用公共CTP空仓维护流程。期权入口为`python -m demos.08_option_vega.reconcile_flat`，
支持独立账户`--state-file`或共享账户`--config`及`--strategy-id`，并要求`--confirm-manual-flat`。
普通对齐要求同日且本地订单已终结；后续交易日旧未决平仓单必须显式追加`--archive-unknown-close`。
维护同时核验期权和期货对冲腿，保留选约日期、已处理对冲时点及其他策略/外部仓位，
不调整配置、不补造成交。成功后单独按原Live命令恢复。
完整流程、参数与备份说明见[公共CTP空仓维护](../../doc/functions/trader/CtpFlatMaintenance.md)。
