"""完整Bomber SDK的08 Tick算法原生验收；合成行情，无网络、无真实账户文件。"""
from datetime import datetime
from decimal import Decimal
from importlib import import_module


def main():
    from bomber.backtest.config import BacktestEngineConfig
    from bomber.backtest.models import LatencyModel
    from bomber.config import LoggingConfig
    from bomber.model import Price, Quantity, Venue
    from bomber.model.data import Bar, BarType, QuoteTick
    from bomber.framework.trader.contracts import ExecutionRequest
    from bomber.framework.trader.execution.nt_algo import NTAlgoConfig
    from bomber.framework.trader.execution.risk import RiskLimits
    from bomber.framework.trader.execution.simulation.ctp import CtpFuturesBasicProfile
    from bomber.framework.trader.execution.simulation.algorithm import (
        TickAlgorithmBackend, build_tick_algorithm_execution)

    start = int(datetime.fromisoformat('2026-12-01T13:58:00+08:00').timestamp()) * 1_000_000_000
    backend = TickAlgorithmBackend('option-tick-native',
        BacktestEngineConfig(logging=LoggingConfig(log_level='ERROR')), execution_timing='native')
    profile = CtpFuturesBasicProfile(venue=Venue('CFFEX'), starting_balance=Decimal('1000000'),
                                    commission_per_contract=Decimal(0))
    instrument = profile.make_instrument('IM2612', underlying='IM', price_precision=1,
        price_increment=Decimal('0.2'), multiplier=Decimal(200), activation_ns=start-86_400_000_000_000,
        expiration_ns=start+30*86_400_000_000_000, margin_init=Decimal('0.1'), margin_maint=Decimal('0.08'))
    backend.add_profile(import_module('demos.08_option_vega.tick_backtest').TickVenueProfile(profile,
        latency_model=LatencyModel(base_latency_nanos=0)))
    backend.add_instrument(instrument)
    execution = build_tick_algorithm_execution(backend,
        instrument_limits={instrument.id: RiskLimits(max_order_quantity=10, max_abs_position=10,
            max_market_age_ns=120_000_000_000, contract_multiplier=Decimal(200))},
        ticks={instrument.id: Decimal('0.2')}, config=NTAlgoConfig(), max_tick_age_seconds=120)
    client = execution.client

    def quote(seconds, bid, ask, bid_size, ask_size):
        stamp = start+int(seconds*1e9)
        return QuoteTick(instrument.id, Price.from_str(f'{bid:.1f}'), Price.from_str(f'{ask:.1f}'),
                         Quantity.from_int(bid_size), Quantity.from_int(ask_size), stamp, stamp)

    def bar(seconds):
        stamp = start+int(seconds*1e9)
        price = Price.from_str('50.0')
        return Bar(BarType.from_str('IM2612.CFFEX-1-MINUTE-LAST-EXTERNAL'),
                   price, price, price, price, Quantity.from_int(10000), stamp, stamp)

    def target(quantity, revision):
        client.submit_targets(ExecutionRequest('option-vega', revision, backend.backend_id,
            backend.engine.kernel.clock.timestamp_ns(), {instrument.id: Decimal(quantity)}, 'DIRECT',
            logical_targets={'leg': Decimal(quantity)}, metadata={'position_attribution': [dict(
                strategy_id='option-vega', target_key='leg', instrument_id=str(instrument.id), quantity=str(quantity))]}))

    try:
        client.start()
        backend.process_market_event(quote(0, 100, 101, 3, 1))
        backend.engine.kernel.clock.set_time_alert_ns('native-entry', start+1, lambda event: target(2, 1))
        backend.process_market_event(bar(0.000000002))
        assert execution.positions.position('option-vega', 'leg') == 1, '未按真实一档量部分成交，或Bar参与了撮合'
        backend.process_market_event(quote(9, 102, 103, 3, 2))
        backend.process_market_event(bar(11))
        assert execution.positions.position('option-vega', 'leg') == 2
        sends = [row for row in client.audit if row['action'] == 'SEND']
        assert len(sends) == 2 and sends[-1]['quantity'] == '1'
        assert Decimal(sends[-1]['price']) == Decimal('103.2'), sends
        assert sends[-1]['ts_ns'] < start+11_000_000_000, '撤单/追价没有在行情间隔内由TestClock执行'
        backend.engine.kernel.clock.set_time_alert_ns('native-flat', start+11_000_000_001,
                                                      lambda event: target(0, 2))
        backend.process_market_event(bar(12))
        assert execution.positions.position('option-vega', 'leg') == 0
        before = len([row for row in client.audit if row['action'] == 'SEND'])
        backend.process_market_event(quote(13, 110, 110, 3, 0))
        target(1, 3)
        backend.process_market_event(bar(14))
        assert len([row for row in client.audit if row['action'] == 'SEND']) == before
        assert execution.positions.position('option-vega', 'leg') == 0, '空卖盘或Bar造成了虚构成交'
        target(0, 4)
        backend.finish()
        assert not client.report_errors
        assert not client.runtime.snapshot_state()['tasks']
        print('通过：真实引擎L1部分成交、TestClock跨行情间隔撤单追价、剩余量、Bar不撮合及单边盘口阻止买入。')
    finally:
        client.stop()


if __name__ == '__main__':
    main()
