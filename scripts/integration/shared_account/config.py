"""共享SimNow入口的声明式配置；读取与校验不加载SDK、不连接网络。"""

from datetime import datetime
from decimal import Decimal
import json
import math
import re
from copy import deepcopy
from pathlib import Path
from contextlib import contextmanager
import os


def load_environment(path=None):
    """显式env覆盖同名变量，隔离DDB回退；未指定时保留旧根目录.env行为。"""
    from dotenv import load_dotenv
    selected = path or os.environ.get('BOMBER_EXECUTION_ENV_FILE')
    if selected is None:
        load_dotenv(Path(__file__).resolve().parents[3]/'.env')
        return
    selected = Path(selected).expanduser().resolve()
    if not selected.is_file():
        raise ValueError(f'指定的环境文件不存在: {selected}')
    # 防止08缺少某个DDB变量时，混入账户/Hybrid的另一组连接。
    for key in tuple(os.environ):
        if key.startswith('DDB_'):
            del os.environ[key]
    load_dotenv(selected, override=True)
    os.environ['BOMBER_EXECUTION_ENV_FILE'] = str(selected)


@contextmanager
def strategy_environment(config, strategy_id):
    """仅在控制线程构造输入时使用；Provider/Feed捕获自己的连接，运行期不切全局环境。"""
    path = config.get('strategy_env_files', {}).get(strategy_id)
    if path is None:
        yield
        return
    previous = dict(os.environ)
    try:
        load_environment(path)
        yield
    finally:
        os.environ.clear()
        os.environ.update(previous)


PROTECTED = frozenset(("--connect", "--mode", "--enable-orders", "--confirm-simnow", "--resume",
    "--state-file", "--expected-trading-day", "--seconds", "--account-reconciliation",
    "--strategy-position-source", "--run-forever", "--adopt-existing-position", "--expected-position",
    "--simnow-environment",
    "--replay-md-trading-day"))


def ctp_instrument_max_age_seconds(config):
    """会话级CTP运行时效；不改变策略身份、目标版本、路由及账本恢复身份。"""
    seconds = config.get("ctp_instrument_max_age_seconds", 10)
    if (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds) or not 0 < seconds <= 120):
        raise ValueError("ctp_instrument_max_age_seconds须为(0,120]内有限数")
    return seconds


def read_config(path):
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding="utf-8"))
    return resolve_config(config, path)


def resolve_config(config, path):
    """校验内存组合声明；相对路径仍以其声明文件为基准，不改写源配置。"""
    path = Path(path).resolve()
    config = deepcopy(config)
    allowed = {"version", "trading_day", "environment", "replay_md_trading_day", "seconds",
        "account_state_file", "report_dir", "account", "strategies", "position_scope", "execution_mode",
        "existing_position_policy", "ctp_instrument_max_age_seconds", "history_missing_policy",
        "strategy_history_minutes", "env_file", "account_env_file", "strategy_env_files",
        "execution_driver", "execution_algorithm", "nt_algo", "execution_tick_source"}
    if set(config) - allowed or config.get("version") != 1:
        raise ValueError("共享配置版本无效或存在未知字段")
    driver_kind = config.get('execution_driver', 'ctp')
    if driver_kind not in {'ctp', 'nt_algo_ctp'}:
        raise ValueError('execution_driver须为ctp或nt_algo_ctp')
    if driver_kind == 'nt_algo_ctp':
        algorithm = config.get('execution_algorithm', 'limit_reprice')
        if algorithm != 'limit_reprice':
            raise ValueError('execution_algorithm当前仅支持limit_reprice（限价超时撤单重报）')
        config['execution_algorithm'] = algorithm
        if config.get('execution_mode') != 'independent':
            raise ValueError('NT算法CTP首期仅支持independent模式')
        policy = config.get('nt_algo', {})
        if not isinstance(policy, dict) or set(policy) - {
                'wait_seconds', 'max_attempts', 'retry_step_ticks', 'initial_offset_ticks', 'cooldown_seconds'}:
            raise ValueError('nt_algo只接受wait_seconds、max_attempts、initial_offset_ticks、retry_step_ticks和cooldown_seconds')
        wait, attempts = policy.get('wait_seconds', 10), policy.get('max_attempts', 3)
        if isinstance(wait, bool) or not isinstance(wait, (int, float)) or not math.isfinite(wait) or wait <= 0:
            raise ValueError('nt_algo.wait_seconds须为有限正数')
        if type(attempts) is not int or not 1 <= attempts <= 1000:
            raise ValueError('nt_algo.max_attempts须为1至1000整数')
        step = policy.get('retry_step_ticks', 1)
        if type(step) is not int or step not in (0, 1):
            raise ValueError('nt_algo.retry_step_ticks须为0或1')
        initial = policy.get('initial_offset_ticks')
        if initial is not None and (type(initial) is not int or initial not in (0, 1)):
            raise ValueError('nt_algo.initial_offset_ticks须为0或1')
        cooldown = policy.get('cooldown_seconds', 180)
        if (isinstance(cooldown, bool) or not isinstance(cooldown, (int, float))
                or not math.isfinite(cooldown) or cooldown <= 0):
            raise ValueError('nt_algo.cooldown_seconds须为有限正数')
        if config.get('execution_tick_source') is not None:
            raise ValueError('请移除execution_tick_source，在策略market_dolphindb.json中配置tick_table')
    elif 'nt_algo' in config or 'execution_algorithm' in config or 'execution_tick_source' in config:
        raise ValueError('execution_algorithm及nt_algo参数仅用于nt_algo_ctp执行积木')
    paths_by_id = config.get('strategy_env_files', {})
    if not isinstance(paths_by_id, dict) or set(paths_by_id)-{r['strategy_id'] for r in config['strategies']}:
        raise ValueError('strategy_env_files须为已声明策略ID到env路径的映射')
    def env_path(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError('env路径须为非空字符串')
        return str((path.parent/Path(value).expanduser()).resolve())
    if config.get('env_file') is not None:
        config['env_file'] = env_path(config['env_file'])
        if config.get('account_env_file') is None:
            config['account_env_file'] = config['env_file']
        paths_by_id = {**{r['strategy_id']: config['env_file'] for r in config['strategies']}, **paths_by_id}
        config['strategy_env_files'] = paths_by_id
    if config.get('account_env_file') is not None:
        config['account_env_file'] = env_path(config['account_env_file'])
    if 'strategy_env_files' in config:
        config['strategy_env_files'] = {sid: env_path(value) for sid, value in paths_by_id.items()}
    ctp_instrument_max_age_seconds(config)
    if "history_missing_policy" in config and config["history_missing_policy"] not in ("fail", "allow"):
        raise ValueError("history_missing_policy须为fail或allow")
    history_minutes = config.get("strategy_history_minutes", {})
    if (not isinstance(history_minutes, dict) or any(type(v) is not int or not 1 <= v <= 10000
                                                    for v in history_minutes.values())):
        raise ValueError("strategy_history_minutes须为策略ID到1至10000整数分钟的映射")
    if set(history_minutes) - {r["strategy_id"] for r in config["strategies"]}:
        raise ValueError("strategy_history_minutes包含未声明的策略ID")
    if config.get("position_scope", "account") not in {"account", "strategy_instruments"}:
        raise ValueError("position_scope须为account或strategy_instruments")
    if config.get("execution_mode", "netted") not in {"netted", "independent"}:
        raise ValueError("execution_mode须为netted或independent")
    if config.get("existing_position_policy", "require_flat") not in {"require_flat", "preserve_external"}:
        raise ValueError("existing_position_policy须为require_flat或preserve_external")
    if config.get("existing_position_policy") == "preserve_external" and (
            config.get("execution_mode") != "independent" or config.get("position_scope") != "strategy_instruments"):
        raise ValueError("保留外部基线仅用于独立订单及明确策略合约范围")
    day = config["trading_day"]
    if datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") != day:
        raise ValueError("trading_day须为YYYYMMDD")
    environment = config.get("environment", "realtime")
    if environment not in {"realtime", "replay"}:
        raise ValueError("environment须为realtime或replay")
    replay = config.get("replay_md_trading_day")
    if environment == "replay":
        if not replay or datetime.strptime(replay, "%Y%m%d").strftime("%Y%m%d") != replay:
            raise ValueError("replay须声明原始MD交易日")
    elif replay:
        raise ValueError("原始MD交易日仅用于replay")
    seconds = float(config.get("seconds", 600))
    if not math.isfinite(seconds) or not 0 < seconds <= 86400:
        raise ValueError("共享会话时长须为(0,86400]秒")
    account = config["account"]
    if set(account) != {"client_id", "max_gross_quantity", "max_gross_notional", "max_session_orders", "limit_offset_ticks"}:
        raise ValueError("账户配置须完整声明身份、总量、名义预算及订单上限")
    if not isinstance(account["client_id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", account["client_id"]):
        raise ValueError("账户client_id不能为空")
    budget_keys = ("max_gross_quantity", "max_gross_notional")
    disabled = all(account[key] is None for key in budget_keys)
    if any(account[key] is None for key in budget_keys) and not disabled:
        raise ValueError("联合总量与名义预算须同时为null或有限正数")
    if disabled and config.get("execution_mode") != "independent":
        raise ValueError("仅按策略限制须使用independent独立归属订单")
    for key in (() if disabled else budget_keys):
        value = Decimal(str(account[key]))
        if not value.is_finite() or value <= 0:
            raise ValueError("账户预算须为有限正数")
    for key, minimum in (("max_session_orders", 1), ("limit_offset_ticks", 0)):
        if isinstance(account[key], bool) or not isinstance(account[key], int) or account[key] < minimum:
            raise ValueError("账户订单上限/跳价偏移无效")
    rows = config["strategies"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("至少配置一个策略")
    ids, paths = set(), {str((path.parent / config["account_state_file"]).resolve())}
    for row in rows:
        if not {"strategy_id", "kind", "state_file", "argv"} <= set(row) or set(row) - {
                "strategy_id", "kind", "state_file", "argv", "stop_after_seconds"}:
            raise ValueError("每个策略须声明ID、kind、信号文件和参数")
        sid = row["strategy_id"]
        if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid) or sid in ids:
            raise ValueError("策略ID为空或重复")
        ids.add(sid)
        stop_after = row.get("stop_after_seconds")
        if stop_after is not None and (not math.isfinite(float(stop_after)) or not 0 < float(stop_after) < seconds):
            raise ValueError("策略独立停止时间须在会话时长以内")
        if row["kind"] not in {"main_ema", "cross_section", "calendar_spread", "option_vega", "hybrid_transformer"}:
            raise ValueError("策略工厂支持main_ema、cross_section、calendar_spread、option_vega和hybrid_transformer")
        if row["kind"] == "hybrid_transformer" and (
                row["strategy_id"] in history_minutes or "history_missing_policy" in config):
            raise ValueError("Hybrid历史根数在本策略argv配置，缺失分钟沿用allow政策")
        if row["strategy_id"] in history_minutes and row["kind"] == "option_vega":
            raise ValueError("自定义历史预热数量仅支持01/03/04")
        if "history_missing_policy" in config and row["kind"] == "option_vega":
            raise ValueError("会话历史缺失政策仅支持01/03/04")
        if "ctp_instrument_max_age_seconds" in config and row["kind"] not in {"main_ema", "calendar_spread", "cross_section"}:
            raise ValueError("会话CTP逐合约时效仅支持01/03/04；其他通道使用原有时效配置")
        if not isinstance(row["argv"], list) or any(not isinstance(arg, str) for arg in row["argv"]):
            raise ValueError("策略argv须为字符串数组")
        if any(arg.split("=", 1)[0] in PROTECTED for arg in row["argv"]):
            raise ValueError("策略参数不能覆盖宿主执行、日期、授权或恢复政策")
        history_args = {"--history-minutes", "--history-file", "--history-config"}
        if row["kind"] not in {"main_ema", "calendar_spread", "cross_section", "hybrid_transformer"} and any(
                arg.split("=", 1)[0] in history_args for arg in row["argv"]):
            raise ValueError("共享历史预热仅支持01/03/04及Hybrid")
        argv = list(row["argv"])
        path_arguments = {"--history-file", "--history-config"}
        if row["kind"] == "hybrid_transformer":
            path_arguments.update({"--release-path", "--directions-file", "--signal-config", "--market-config", "--report-dir"})
        if row["kind"] == "option_vega":
            path_arguments.update({"--config-file", "--strategy-config", "--market-config",
                "--index-feature-config", "--opt-basic", "--fut-basic", "--report-dir"})
        for index, arg in enumerate(argv):
            key, separator, value = arg.partition("=")
            if key not in path_arguments:
                continue
            if not separator:
                if index + 1 >= len(argv) or argv[index + 1].startswith("--"):
                    raise ValueError(f"{key}缺少文件路径")
                value = argv[index + 1]
            resolved = str((path.parent / value).resolve())
            if separator:
                argv[index] = f"{key}={resolved}"
            else:
                argv[index + 1] = resolved
        row["argv"] = argv
        state_file = str((path.parent / row["state_file"]).resolve())
        if state_file in paths:
            raise ValueError("账户与各策略检查点文件必须不同")
        paths.add(state_file)
        row["state_file"] = state_file
    config.update(environment=environment, seconds=seconds,
        account_state_file=str((path.parent / config["account_state_file"]).resolve()),
        report_dir=str((path.parent / config.get("report_dir", "results")).resolve()))
    return config


def validate_budget_increase(original, updated):
    """显式迁移只允许账户总名义限额上调，其他身份/路径/参数必须相同。"""
    if any(config["account"][key] is None for config in (original, updated)
           for key in ("max_gross_quantity", "max_gross_notional")):
        raise ValueError("预算上调工具仅支持有限联合预算；策略限额模式须显式迁移账户身份")
    candidate = deepcopy(updated)
    candidate["account"]["max_gross_notional"] = original["account"]["max_gross_notional"]
    if candidate != original or Decimal(str(updated["account"]["max_gross_notional"])) <= Decimal(
            str(original["account"]["max_gross_notional"])):
        raise ValueError("预算迁移仅允许上调账户max_gross_notional，其他配置须保持一致")
    return dict(updated["account"])


def strategy_report_dir(row, config):
    """每策略显式报告目录优先，省略时沿用账户报告父目录。"""
    argv = row["argv"]
    selected = config["report_dir"]
    for index, arg in enumerate(argv):
        key, separator, value = arg.partition("=")
        if key == "--report-dir":
            selected = value if separator else argv[index + 1]
    return selected
