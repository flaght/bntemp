"""08可选混合回测装配；原Bar运行器与Live入口保持独立。"""
from importlib import import_module
import math
from pathlib import Path


def add_arguments(parser):
    parser.add_argument('--comparison-initial-positions', type=Path,
        help='08 Tick对照专用期初快照；不读取Live检查点')
    parser.add_argument('--comparison-retain-positions', action='store_true',
        help='仅与对照期初快照同时使用；最后一天停止执行并保留持仓，不主动清仓')
    parser.add_argument('--execution-model', choices=('bar', 'tick'), default='bar',
        help='bar保留原回测；tick保持Bar信号并使用一档快照和Live限价算法')
    parser.add_argument('--tick-sources', type=Path, action='append',
        help='固定CTP字段的文件或根目录/YYYY/YYYYMMDD；按回测日期选择目录，YAML使用路径列表')
    parser.add_argument('--tick-availability', choices=('received', 'event'), default='received',
        help='received按真实接收时间可见；event假设事件时刻立即可见')
    parser.add_argument('--tick-manifest', type=Path,
        help='兼容旧Tick声明；新配置直接使用tick-sources，无需此文件')
    parser.add_argument('--tick-max-age-seconds', type=float, default=10)
    parser.add_argument('--tick-order-latency-ms', type=float, default=0,
        help='模拟报单到达延迟毫秒；默认显式零延迟基线')
    parser.add_argument('--tick-cancel-latency-ms', type=float, default=0,
        help='模拟撤单到达延迟毫秒')
    parser.add_argument('--algo-wait-seconds', type=float, default=10)
    parser.add_argument('--algo-max-attempts', type=int, default=3)
    parser.add_argument('--algo-cooldown-seconds', type=float, default=180)
    parser.add_argument('--algo-initial-offset-ticks', type=int, choices=(0, 1), default=0)
    parser.add_argument('--algo-retry-step-ticks', type=int, choices=(0, 1), default=1)


def validate_arguments(args):
    from .tick_opening import load_opening
    load_opening(args)
    sources = getattr(args, 'tick_sources', None)
    if args.execution_model == 'bar':
        if args.tick_manifest is not None or sources:
            raise ValueError('Tick数据源须配合execution-model=tick')
        return
    if args.tick_manifest is not None and sources:
        raise ValueError('tick-sources与旧tick-manifest不能同时配置')
    if args.tick_manifest is not None:
        if not args.tick_manifest.is_file():
            raise ValueError('旧tick-manifest文件不存在')
    elif not sources:
        raise ValueError('Tick算法回测须在tick_sources配置真实CSV/Feather文件或目录')
    else:
        for source in sources:
            if not source.expanduser().exists():
                raise ValueError(f'Tick数据源不存在: {source}')
    if getattr(args, 'replay_inputs', None) or getattr(args, 'prepare_replay_inputs', None):
        raise ValueError('Tick模式不能复用或生成仅认证Bar的replay-inputs产物')
    for name in ('tick_max_age_seconds', 'algo_wait_seconds', 'algo_cooldown_seconds'):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f'{name}须为有限正数')
    if args.tick_max_age_seconds > 120 or not 1 <= args.algo_max_attempts <= 1000:
        raise ValueError('Tick报价有效期须不超过120秒，每轮报单次数须在1..1000之间')
    for name in ('tick_order_latency_ms', 'tick_cancel_latency_ms'):
        if not math.isfinite(getattr(args, name)) or getattr(args, name) < 0:
            raise ValueError(f'{name}须为有限非负数')


class TickVenueProfile:
    """沿用原费用、保证金及现金结算，仅改变此回测的盘口处理开关。"""
    def __init__(self, original, *, latency_model=None):
        self.original, self.latency_model = original, latency_model

    def __getattr__(self, name):
        return getattr(self.original, name)

    def build_backend_config(self):
        config = dict(self.original.build_backend_config())
        config.update(bar_execution=False, trade_execution=False, liquidity_consumption=True,
                      queue_position=False)
        if self.latency_model is not None:
            config['latency_model'] = self.latency_model
        return config


def venue_profile(original, args):
    from bomber.backtest.models import LatencyModel
    return TickVenueProfile(original, latency_model=LatencyModel(base_latency_nanos=0,
        insert_latency_nanos=int(args.tick_order_latency_ms * 1e6),
        cancel_latency_nanos=int(args.tick_cancel_latency_ms * 1e6)))


def build_execution(backend, args, limits, prices_by_instrument):
    from bomber.framework.trader.execution.nt_algo import NTAlgoConfig
    from bomber.framework.trader.execution.simulation.algorithm import build_tick_algorithm_execution
    config = NTAlgoConfig(wait_seconds=args.algo_wait_seconds, max_attempts=args.algo_max_attempts,
        cooldown_seconds=args.algo_cooldown_seconds, initial_offset_ticks=args.algo_initial_offset_ticks,
        retry_step_ticks=args.algo_retry_step_ticks)
    return build_tick_algorithm_execution(backend, instrument_limits=limits,
        ticks=prices_by_instrument, config=config, max_tick_age_seconds=args.tick_max_age_seconds)


def build_runner(**kwargs):
    """复用原分钟帧算法，Tick只走执行流，不能参与Bar帧分组或触发帧封闭。"""
    from bomber.framework.market.basic.base import Bar, QuoteTick
    feature = import_module('demos.08_option_vega.feature.backtest')
    original_type = type(feature.build_backtest_runner(**kwargs))

    class BarFrames:
        def load_frames(self, records, binding):
            events = kwargs['feed'].load_events()
            if not any(isinstance(event, QuoteTick) for event in events):
                raise ValueError('指定回测区间及合约没有执行Tick，拒绝回退Bar撮合')
            bars = tuple(event for event in events if isinstance(event, Bar))
            return feature.prepare_feature_frames(bars, kwargs['bundle'], binding, records,
                kwargs['index_key'], int(kwargs['wait_seconds'] * 1e9),
                int(kwargs.get('max_market_age_seconds', 300) * 1e9))

    class TickFeatureRunner(original_type):
        def run_replay(self):
            try:
                return super().run_replay()
            finally:
                # 随后的Backend.finish会撤销尾部子单；先使用08既有停机标志，
                # 防止把正常收尾取消当作外部撤单异常或在迟到成交后重开任务。
                if self.strategy is not None:
                    self.strategy.stopping = True

        def publish(self, feed_id, event):
            if isinstance(event, Bar):
                super().publish(feed_id, event)

    return TickFeatureRunner(**{**kwargs, 'replay_inputs': BarFrames()})
