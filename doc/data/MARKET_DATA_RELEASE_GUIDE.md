# 期货期权数据全量与增量发布操作手册

适用于 `bomber-dev-r3`：项目位于 `/home/dev/workspace`，旧数据位于只读的 `/root/bbnt/data`。本流程导出分钟和日行情，生成新的 prepared 快照，校验后切换回测配置。准备及校验不需要编译 SDK。

示例发布完整区间为 **2022-07-22 至 2026-12-01**，旧版本截至 **2026-10-21**。期货 IM 使用真实 M1，期权 MO 使用真实 M5，时间标签采用结束时间。四个导出脚本可能导出其他品种，prepared 命令只选择 IM 和 MO。

## 1 日期和数据层次

| 操作 | 全量发布 | 增量发布 |
| --- | --- | --- |
| 原始行情导出日期 | 2022-07-22 至 2026-12-01 | 2026-10-22 至 2026-12-01 |
| prepared 准备日期 | 2022-07-22 至 2026-12-01 | 同样指定完整区间 |
| prepared 基础快照 | 不传 `--base-snapshot` | 传上一次已验证的快照 |
| prepared 文件完整性检查 | 全量 | 全量 |
| 原始数据逐字段对照 | 全量 | 历史已验证且没有历史修订时，只对照新增日期 |

增量准备的 `--base-snapshot` 只复用请求区间内符合条件的旧分区，不会自动补入区间外的历史。准备命令不能只从新增日期开始，否则新快照不包含更早历史。

此前导出从 2026-10-23 开始，而旧快照截至 2026-10-21。先核对 10 月 22 日是否已有数据；没有确认时从 10 月 22 日补导，避免留下日期空档。

| 数据层 | 用途 | 更新方式 |
| --- | --- | --- |
| `kline/fut`、`kline/opt` | 原始分钟行情 | 从数据源导出并归入完整原始目录 |
| `daily/fut`、`daily/opt` | 日行情及到期最终结算资料 | 保留 Feather，回测直接读取，不转成 prepared |
| `role/fut_basic.feather`、`role/opt_basic.feather` | 上市日、最后交易日、乘数和费率等条款 | 通过基础资料流程更新；四个行情导出脚本不更新它们 |
| prepared 快照 | 已标准化的行情及索引、诊断 | 发布到全新的目录，旧版本保持不变 |
| replay 输入产物 | 已认证原生数组及预先匹配的分钟帧 | 可选；与日期、父快照、特征、实现及 SDK 绑定 |

## 2 设置环境和发布版本

以下命令在 **Bash 的同一终端**按顺序执行。先激活导出和准备所需的 Python 环境。依赖包括 pandas、NumPy、PyArrow、python-dotenv、PyYAML；导出还需要 DolphinDB 客户端及既有连接配置。复制历史数据的分支使用 rsync。

服务器脚本对应关系如下。服务器编号文件是部署名称，仓库源文件在 `examples/opts2`；同步时保留完整脚本内容。

| 服务器 `demos/00_data` 下的名称 | 仓库源文件 |
| --- | --- |
| `1.1.export_tinysoft_futures_daily.py` | [期货日线导出](../../examples/opts2/export_tinysoft_futures_daily.py) |
| `1.2.export_tinysoft_futures_min.py` | [期货分钟导出](../../examples/opts2/export_tinysoft_futures_min.py) |
| `1.3.export_tinysoft_options_daily.py` | [期权日线导出](../../examples/opts2/export_tinysoft_options_daily.py) |
| `1.4.export_tinysoft_options_min.py` | [期权分钟导出](../../examples/opts2/export_tinysoft_options_min.py) |
| `1.5.prepare_market_data.py` | [prepared 准备脚本](../../scripts/prepare_market_data.py) |
| `check_prepared_market_data.py` | [逐字段校验脚本](../../scripts/check_prepared_market_data.py) |

```bash
cd /home/dev/workspace || exit 1

export VEGA_PRO=/home/dev/workspace
export VEGA_PYTHON="$(command -v python3)"
export VEGA_SCRIPTS="$VEGA_PRO/demos/00_data"
export VEGA_OLD_RAW=/root/bbnt/data
export VEGA_PREPARED_BASE=/root/bbnt/data/prepared
export VEGA_ALL_START=2022-07-22
export VEGA_END=2026-12-01
```

选择下面一种模式，不要把两组设置都执行。

**全量发布**：

```bash
export VEGA_MODE=full
export VEGA_VERSION=mo-im-20220722-20261201-full-v1
export VEGA_EXPORT_START=2022-07-22
```

**增量发布**：

```bash
export VEGA_MODE=incremental
export VEGA_VERSION=mo-im-20220722-20261201-v2
export VEGA_EXPORT_START=2026-10-22
```

继续设置工作目录。每次发布换一个未使用的 prepared 版本名；原始工作目录则长期保留同一个路径。

```bash
export VEGA_EXPORT_ROOT="$VEGA_SCRIPTS/exports/$VEGA_VERSION"
export VEGA_RAW=/home/dev/market-data/raw
export VEGA_PREPARED_ROOT="/home/dev/prepared-data/$VEGA_VERSION"
export VEGA_EVIDENCE="$VEGA_PRO/demos/00_data/reports/$VEGA_VERSION"

mkdir -p "$VEGA_EXPORT_ROOT" "$VEGA_EVIDENCE" /home/dev/prepared-data
set -o pipefail
```

如果本轮四类数据已经导出到了原来的 `demos/00_data/temp_*`，改用下列设置，跳过第 3 节的重复导出；先确认导出日期包含本轮新增区间。

```bash
export VEGA_EXPORT_ROOT="$VEGA_SCRIPTS"
```

## 3 导出四类原始行情

导出脚本沿用当前数据源连接配置；在脚本部署位置核对 `.env`，不在命令或报告中记录密码。

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.4.export_tinysoft_options_min.py" \
  --start-day "$VEGA_EXPORT_START" --end-day "$VEGA_END" \
  --output-dir "$VEGA_EXPORT_ROOT/temp_min_opt" &&
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.2.export_tinysoft_futures_min.py" \
  --start-day "$VEGA_EXPORT_START" --end-day "$VEGA_END" \
  --output-dir "$VEGA_EXPORT_ROOT/temp_min_fut" &&
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.3.export_tinysoft_options_daily.py" \
  --start-day "$VEGA_EXPORT_START" --end-day "$VEGA_END" \
  --output-dir "$VEGA_EXPORT_ROOT/temp_daily_opt" &&
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.1.export_tinysoft_futures_daily.py" \
  --start-day "$VEGA_EXPORT_START" --end-day "$VEGA_END" \
  --output-dir "$VEGA_EXPORT_ROOT/temp_daily_fut"
```

期权分钟脚本读取真实五分钟源，准备脚本的 `--option-bar-minutes 5` 只是声明周期，不会把 M1 重采样成 M5。确认当前源时间标签为结束时间。

导出日志中的跳过、异常和诊断文件也要检查；文件存在或进程结束不代表所有目标合约均已导出。现有脚本默认跳过已经存在的目标文件。重导修订数据时使用新的导出目录，或明确选择导出脚本的 `--overwrite`；不要因跳过旧文件而遗漏修订。

导出器与 prepared 的 OHLC 政策是两个阶段。prepared 的 `expand_range` 无法找回被导出器拒绝、未写出的合约；如果日志显示这类问题，先确认导出策略和源数据，再继续发布，不自动放宽政策。

## 4 将导出目录接到准备输入

**新增数据仅放在 `temp_min_*` 时，继续传入 `/root/bbnt/data/kline/*` 不会读取这些新增文件。** 准备器不自动搜索暂存目录，也不自动把多个原始根目录合并。

### 4.1 旧原始目录由上游更新时

如果数据管理方已把历史和新增文件统一发布到 `/root/bbnt/data`，直接使用：

```bash
export VEGA_RAW=/root/bbnt/data
```

核对新增文件确实存在后，跳到第 5 节。这个目录在当前环境为只读挂载，本机不要尝试向它复制文件；`chmod` 或 `sudo` 不能解决只读挂载问题。

### 4.2 旧目录只读且新数据仍在暂存目录时

维护一个可写的、包含历史与新增数据的完整原始目录。**第一次从旧目录迁移时**执行下面的历史复制；后续沿用这个可写目录，直接合入新一批数据即可。

```bash
export VEGA_RAW=/home/dev/market-data/raw

mkdir -p "$VEGA_RAW/kline/fut" "$VEGA_RAW/kline/opt" \
  "$VEGA_RAW/daily/fut" "$VEGA_RAW/daily/opt" "$VEGA_RAW/role"

rsync -a --ignore-existing "$VEGA_OLD_RAW/kline/fut/" "$VEGA_RAW/kline/fut/" &&
rsync -a --ignore-existing "$VEGA_OLD_RAW/kline/opt/" "$VEGA_RAW/kline/opt/" &&
rsync -a --ignore-existing "$VEGA_OLD_RAW/daily/fut/" "$VEGA_RAW/daily/fut/" &&
rsync -a --ignore-existing "$VEGA_OLD_RAW/daily/opt/" "$VEGA_RAW/daily/opt/" &&
rsync -a --ignore-existing "$VEGA_OLD_RAW/role/" "$VEGA_RAW/role/"
```

将本轮导出并入可写目录。以下命令不删除历史；同路径的本轮文件会更新可写副本，旧只读目录不变。历史修订先留存被替换文件及相应旧日行情，便于追溯。

```bash
rsync -a "$VEGA_EXPORT_ROOT/temp_min_fut/" "$VEGA_RAW/kline/fut/" &&
rsync -a "$VEGA_EXPORT_ROOT/temp_min_opt/" "$VEGA_RAW/kline/opt/" &&
rsync -a "$VEGA_EXPORT_ROOT/temp_daily_fut/" "$VEGA_RAW/daily/fut/" &&
rsync -a "$VEGA_EXPORT_ROOT/temp_daily_opt/" "$VEGA_RAW/daily/opt/"
```

准备输入此时为：

```text
/home/dev/market-data/raw/
    kline/fut/YYYYMMDD/合约_YYYYMMDD.feather
    kline/opt/YYYYMMDD/合约_YYYYMMDD.feather
    daily/fut/YYYY-MM-DD.feather
    daily/opt/YYYY-MM-DD.feather
    role/fut_basic.feather
    role/opt_basic.feather
```

基础资料副本还需更新到能覆盖新增合约的版本，不能只复制旧 `role` 就认为已经更新。开始准备及对照后，不再同时修改这批原始文件。

**首次迁移路径的复用限制**：当前增量准备比较源路径、大小、修改时间、内容 SHA256、源集合和读取政策。从 `/root/bbnt/data` 改为 `/home/dev/market-data/raw` 后，即使内容相同，源路径也不同，可能导致首轮旧分区重新标准化，`reused_partitions` 为 0。数据仍能正确生成；要稳定复用，后续保持这个原始路径，并以本轮成功的新快照作为下一次 `--base-snapshot`。首次迁移按全量逐字段验收。

## 5 生成新的 prepared 版本

全量与增量选择一条命令。输出目录必须不存在；如果该版本已准备成功，不再执行准备，直接进入校验。失败时先看错误，不删除仍被使用的旧快照。

### 5.1 全量准备

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.5.prepare_market_data.py" \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --data-root "$VEGA_RAW" \
  --fut-dir "$VEGA_RAW/kline/fut" \
  --opt-dir "$VEGA_RAW/kline/opt" \
  --future-product IM --option-product MO \
  --start-day "$VEGA_ALL_START" --end-day "$VEGA_END" \
  --option-bar-minutes 5 --bar-timestamp end --options-bar-timestamp end \
  --option-ohlc-policy expand_range \
  --output "$VEGA_PREPARED_ROOT"
```

### 5.2 增量准备

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.5.prepare_market_data.py" \
  --config-file demos/08_option_vega/config/strategy.yaml \
  --config-id m5_index_blend \
  --data-root "$VEGA_RAW" \
  --fut-dir "$VEGA_RAW/kline/fut" \
  --opt-dir "$VEGA_RAW/kline/opt" \
  --future-product IM --option-product MO \
  --start-day "$VEGA_ALL_START" --end-day "$VEGA_END" \
  --option-bar-minutes 5 --bar-timestamp end --options-bar-timestamp end \
  --option-ohlc-policy expand_range \
  --base-snapshot "$VEGA_PREPARED_BASE" \
  --output "$VEGA_PREPARED_ROOT"
```

准备器完整核验旧快照，并扫描请求区间的原始文件、计算指纹。符合条件的旧分区会复制到新版本，而不是全部重新标准化；新增或变化的分区重新处理。增量仍有扫描、哈希和复制成本，且新版本会占用完整分区空间。

成功输出中核对 `status: passed`、`requested`、`source_files`、`rows`、`partitions` 和 `reused_partitions`。`requested` 表示请求边界，不单独证明每个交易日都有行情，交易日及策略输入覆盖仍由后续回测检查。

产物包含 `manifest.json`、`index.feather`、`issues.feather`，以及 `fut/IM/1-MINUTE/`、`opt/MO/5-MINUTE/`。同一天有带 Schema 后缀的额外 Feather 分片属于正常结构，不要手工合并或删除。

## 6 文件核验和逐字段对照

### 6.1 每次都完整核验新快照

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/1.5.prepare_market_data.py" \
  --verify "$VEGA_PREPARED_ROOT"
```

这一步核对快照结构及分区文件 SHA256。它不重新标准化全部原始文件，不代替下一步逐字段对照。

### 6.2 全量逐字段对照

首次发布、首次更换原始源路径、规范化实现变化，或无法界定历史修订范围时执行：

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/check_prepared_market_data.py" \
  --prepared-root "$VEGA_PREPARED_ROOT" \
  --output "$VEGA_EVIDENCE/compare-full-$(date +%Y%m%d-%H%M%S).json"
```

### 6.3 只对照新增日期

只有在旧区间已验证、本轮没有历史修订、历史复用已核实的情况下，才选择此命令。历史修订日期也需纳入对照；当前脚本没有自动检测并只校验所有变化日期的模式。

```bash
PYTHONPATH=. "$VEGA_PYTHON" -u "$VEGA_SCRIPTS/check_prepared_market_data.py" \
  --prepared-root "$VEGA_PREPARED_ROOT" \
  --start-day "$VEGA_EXPORT_START" --end-day "$VEGA_END" \
  --output "$VEGA_EVIDENCE/compare-incremental-$(date +%Y%m%d-%H%M%S).json"
```

两种对照都检查原始文件 SHA256，并按快照相同政策重新标准化选中数据，严格比较数值、类型、行序、元数据和异常记录。日期筛选发生在读取分区之前；索引仍会打开，未选择的历史原始文件不重复读取。

正常执行会输出 `[校验]`、`[对照开始]`、`[对照进度]`，最后输出 `status: passed` 和 `equal: true`。范围对照的 `equal` 仅表示选定范围，不代表本次重新校验了全部历史。报告不能覆盖旧文件，也不能写入 prepared 快照目录。

## 7 核验 daily 和基础资料

daily 不经过 prepared 转换。确认新日文件按 `YYYY-MM-DD.feather` 保存，包含实际目标合约和正式 `settlePrice`；不使用最后一根分钟 close 代替最终结算价。回测只按基础资料指定的到期日读取相关结算记录，有到期残仓但没有终值时会报错。

四类行情导出完成不等于基础条款齐全。更新 `role` 中的期货、期权资料，使新增合约的代码、上市日、最后交易日、乘数、最小价位和交易所等字段完整。原始源缺失合约、导出跳过目标合约或缺交易日，仍需结合导出日志及回测覆盖检查处理。

## 8 切换回测配置并验收

以下示例适用于第 4.2 节的可写原始目录。只更新数据路径和日期，保留策略资金、手续费、时点及风险参数。若使用第 4.1 节，原始和 daily 路径继续指向 `/root/bbnt/data`。

```yaml
data_root: /home/dev/market-data/raw
opt_dir: /home/dev/market-data/raw/kline/opt
data_mode: prepared
prepared_root: /home/dev/prepared-data/mo-im-20220722-20261201-v2
prepared_verify: metadata
start_day: "2022-07-22"
end_day: "2026-12-01"
option_settlements: /home/dev/market-data/raw/daily/opt
future_settlements: /home/dev/market-data/raw/daily/fut
```

上述值位于 `strategy.yaml` 的 `experiment_setups.m5_index_blend` 下；若显式配置了 `opt_basic`、`fut_basic`，也要切到实际更新的资料路径。全量版本使用对应的 `full-v1` 路径，不能机械复制增量版本名称。

指数特征 CSV、dataset 声明和配套 manifest 也必须覆盖至 2026-12-01，并更新 `index_feature_file`、`index_feature_config`。这四个导出器及 prepared 脚本不会自动生成或扩展指数 MA 特征。

配置和特征就绪后执行：

```bash
cd "$VEGA_PRO" || exit 1
export VEGA_LOG="$VEGA_EVIDENCE/backtest-$(date +%Y%m%d-%H%M%S).log"
TIMEFORMAT='回测进程总耗时：%3R 秒'
{
  time env PYTHONPATH=. "$VEGA_PYTHON" -u demos/08_option_vega/run_backtest.py \
    --config-file demos/08_option_vega/config/strategy.yaml \
    --config-id m5_index_blend
} 2>&1 | tee "$VEGA_LOG"
```

保存本轮 prepared 清单、核验报告、逐字段对照报告及回测报表路径。新增区间会改变最终清仓日，完整回测的历史末尾交易不必与旧截止日回测逐笔相同，不能仅据此判为数据转换不等价。需要验证 prepared 与 raw 的执行等价时，使用同一完整日期区间、指数特征、条款、费用、SDK 和业务参数比较金融报表，不能只比订单数量。

如果使用 `replay_inputs`，旧 replay 包不会随 prepared 更新。需要用新父快照、当前区间和特征重新生成新包；当前准备器不支持在旧 `native/` 目录内追加文件。未启用 replay 包时，可继续使用 `prepared + native_batch + same_init`。

## 9 后续发布与回退

下一轮增量发布沿用 `VEGA_RAW` 的相同路径，将 `VEGA_PREPARED_BASE` 改为本轮通过验收的新快照，再设置新的截止日和版本名。导出、按日期对照从尚未发布的数据起点开始；准备仍从 `VEGA_ALL_START` 开始。

保留旧快照、对应配置、日结算资料和特征版本。需要回退时切回这一组旧路径及原截止日；只切回 prepared 而继续使用修订后的 daily 或新特征，不等于恢复原运行输入。

## 10 常见问题

| 现象 | 处理 |
| --- | --- |
| 创建 `.prepare.lock` 提示 `Read-only file system` | 新输出放在 `/home/dev/prepared-data` 等可写位置，旧数据继续只读使用 |
| 新数据导出后 prepared 仍到旧日期 | 检查准备命令的 `fut-dir`、`opt-dir` 是否实际包含暂存区的新文件；核对导出跳过和缺日情况 |
| 提示输出目录已存在 | 已成功则直接校验；要新建发布就换版本名，不覆盖或手改旧清单 |
| `reused_partitions` 很低或为 0 | 核对源路径、mtime、文件内容、源集合及读取政策；首次原始路径迁移会影响复用 |
| `PREPARED_VERSION_MISMATCH` | 规范化实现与旧快照不匹配；用当前代码不带旧基线重新生成新快照，不手改 manifest 绕过 |
| 校验直接返回且没有输出 | 检查是否同步完整脚本及 `main()` 入口；先执行 `--help`，再核对打印的实际脚本路径 |
| 校验仍遍历 2022 年 | 没有传日期筛选；满足历史复用条件后使用第 6.3 节。只读校验可 Ctrl+C 停止，不需要重新准备数据 |
| `Raw source changed since snapshot` | 原始文件在发布后有变化；确认修订，重新发布新快照，不把旧快照校验为通过 |
| 缺指数特征或最终结算资料 | 更新对应特征、daily 和 role；不以其他价格或前填数据绕过 |

## 源码参考

- [prepared 构建与复用规则](../../bomber/framework/dataprep/prepared.py)
- [prepared 准备命令](../../scripts/prepare_market_data.py)
- [逐字段对照及日期筛选](../../scripts/check_prepared_market_data.py)
- [回测配置与启动说明](../../demos/08_option_vega/README.md)

命令按上述脚本的现有参数编写；实际数据发布和金融验收以目标服务器输出为准。
