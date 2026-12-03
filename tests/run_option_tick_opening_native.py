"""08期初持仓原生验收：历史快照不计新成交，原生与归属仓位共同增减。"""
from datetime import date, datetime
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace as NS


def main():
    from bomber.backtest.config import BacktestEngineConfig
    from bomber.config import LoggingConfig
    from bomber.model import Venue, Price, Quantity
    from bomber.model.data import QuoteTick
    from bomber.framework.trader.execution.nt_algo import NTAlgoConfig
    from bomber.framework.trader.execution.risk import RiskLimits
    from bomber.framework.trader.execution.simulation.ctp import CtpFuturesBasicProfile
    from bomber.framework.trader.execution.simulation.algorithm import build_tick_algorithm_execution
    from bomber.framework.trader.contracts import ExecutionRequest
    from bomber.framework.trader.instrument_factory import make_option

    support=import_module('demos.08_option_vega.tick_opening')
    feature=import_module('demos.08_option_vega.vega_signal')
    tick=import_module('demos.08_option_vega.tick_backtest')
    args=NS(execution_model='tick',start_day=date(2026,11,27),comparison_retain_positions=True,
        comparison_initial_positions=Path(__file__).resolve().parents[1]/'demos/08_option_vega/config/tick_opening_20261127.json')
    opening=support.load_opening(args)
    stamp=int(datetime.fromisoformat('2026-11-27T09:31:00+08:00').timestamp())*10**9
    backend=support.backend_type()('option-opening-native',
        BacktestEngineConfig(logging=LoggingConfig(log_level='ERROR')),execution_timing='native')
    profile=CtpFuturesBasicProfile(venue=Venue('CFFEX'),starting_balance=Decimal('40000000'),commission_per_contract=Decimal(0))
    backend.add_profile(tick.TickVenueProfile(profile))
    contracts={}
    native={}
    for row in opening['positions']:
        symbol=row['instrument_id'].split('.')[0]
        if symbol.startswith('MO'):
            info=feature.Contract(symbol,'IM2612',float(symbol.rsplit('-',1)[-1]),Decimal(100),
                date(2026,8,1),date(2026,12,18),date(2026,12,18),Decimal('0.2'))
            instrument=make_option(info,Decimal('0.1'),Decimal('0.08'),'000852')
            contracts[symbol]=info
        else:
            instrument=profile.make_instrument(symbol,underlying='IM',price_precision=1,
                price_increment=Decimal('0.2'),multiplier=Decimal(200),
                activation_ns=stamp-86400*10**9,expiration_ns=stamp+30*86400*10**9,
                margin_init=Decimal('0.1'),margin_maint=Decimal('0.08'))
        native[symbol]=instrument
        backend.add_instrument(instrument)
    ids={key:instrument.id for key,instrument in native.items()}
    execution=build_tick_algorithm_execution(backend,
        instrument_limits={i:RiskLimits(max_order_quantity=20,max_abs_position=20,
            max_market_age_ns=120*10**9) for i in ids.values()},
        ticks={i:Decimal('0.2') for i in ids.values()},config=NTAlgoConfig(),max_tick_age_seconds=120)
    client=execution.client
    strategy=NS(strategy_id='option-vega',instruments=ids,contracts=contracts,
        option_goals={key:Decimal(0) for key in contracts},future_goals={'IM2612':Decimal(0)})
    support.prepare_opening(backend,execution,strategy,opening)
    quantities={ids[r['instrument_id'].split('.')[0]]:Decimal(r['quantity']) for r in opening['positions']}

    def quote(key,offset):
        instrument=native[key]
        value=Decimal('6000.0') if key=='IM2612' else Decimal('150.0')
        return QuoteTick(instrument.id,Price.from_str(str(value)),Price.from_str(str(value+Decimal('0.2'))),
            Quantity.from_int(20),Quantity.from_int(20),stamp+offset,stamp+offset)

    def submit(targets,revision):
        client.submit_targets(ExecutionRequest('option-vega',revision,backend.backend_id,
            backend.engine.kernel.clock.timestamp_ns(),targets,'DIRECT',
            logical_targets={str(i):q for i,q in targets.items()},metadata={'position_attribution':[
                dict(strategy_id='option-vega',target_key=str(i),instrument_id=str(i),quantity=str(q))
                for i,q in targets.items()]}))
    try:
        client.start()
        for index,key in enumerate(ids):backend.process_market_event(quote(key,index))
        assert backend.opening_installed
        support.verify_closing(backend,execution.positions,ids,client.client_id)
        assert backend.engine.trader.generate_orders_report().empty
        assert backend.engine.trader.generate_fills_report().empty
        submit(quantities,1)
        assert not client.audit and not backend.engine.cache.orders_open(), '首帧重复开仓或误平仓'
        changed={**quantities,ids['MO2612-C-5700']:Decimal(-2),ids['IM2612']:Decimal(0)}
        backend.engine.kernel.clock.set_time_alert_ns('opening-reduce',stamp+10,lambda event:submit(changed,2))
        backend.process_market_event(quote('MO2612-C-5700',11))
        backend.process_market_event(quote('IM2612',12))
        assert execution.positions.position('option-vega',str(ids['MO2612-C-5700'])) == -2
        assert execution.positions.position('option-vega',str(ids['IM2612'])) == 0
        backend.finish()
        support.verify_closing(backend,execution.positions,ids,client.client_id)
        orders=backend.engine.trader.generate_orders_report()
        fills=backend.engine.trader.generate_fills_report()
        assert len(orders)==2 and len(fills)==2, '期初快照混入当期委托/成交'
        assert not client.report_errors
        print('通过：五腿期初快照、无初始化订单/成交、相同目标不重开、期权/期货真实减仓、收尾保留及账本一致。')
    finally:
        client.stop()


if __name__=='__main__':main()
