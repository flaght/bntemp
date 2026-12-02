"""08混合回测回归：实际算法/风控/归属/状态机，只有SDK和撮合回报为替身。"""
from datetime import date
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace as NS
import json
import sys
import unittest
from unittest.mock import patch

from tests import test_execution_composition as fixture
from tests.test_nt_algo_ctp import ManualNTHost
from tests.test_simulation_market_timing import Host
from tests import test_option_feature_backtest as feature_tests


class Scalar:
    def __init__(self, value, precision=0):
        self.value = Decimal(str(value))
    def as_decimal(self):
        return self.value


class Quote:
    def __init__(self, instrument, bid, ask, bid_size, ask_size, event, received):
        self.instrument_id, self.bid_price, self.ask_price = instrument, bid, ask
        self.bid_size, self.ask_size = bid_size, ask_size
        self.ts_event, self.ts_init = event, received


class TickAlgorithmTests(unittest.TestCase):
    setUp = fixture.ExecutionCompositionTests.setUp

    def setup_client(self, **config):
        def module(name, **values):
            result = ModuleType(name)
            result.__dict__.update(values)
            return result
        simulation = module('bomber.framework.trader.execution.simulation')
        simulation.__path__ = [str(fixture.ROOT/'bomber/framework/trader/execution/simulation')]
        sdk = {
            simulation.__name__: simulation,
            'bomber.model.data': module('data', Bar=type('Bar', (), {}), QuoteTick=Quote, TradeTick=type('TradeTick', (), {})),
            'bomber.model.enums': module('enums', OrderSide=NS(BUY='BUY', SELL='SELL')),
            'bomber.model.events': module('events', **{key: object for key in ('OrderAccepted', 'OrderCanceled', 'OrderDenied', 'OrderExpired', 'OrderFilled', 'OrderRejected')}),
            'bomber.model.identifiers': module('ids', ClientOrderId=str),
            'bomber.trading.config': module('config', StrategyConfig=NS),
            'bomber.trading.strategy': module('strategy', Strategy=Host),
            'bomber.backtest.config': module('config', BacktestEngineConfig=NS),
            'bomber.backtest.engine': module('engine', BacktestEngine=object),
        }
        self.enterContext(patch.dict(sys.modules, sdk))
        algorithm = import_module('bomber.framework.trader.execution.simulation.algorithm')
        self.now = 1_790_000_000_000_000_000
        self.host = ManualNTHost()
        owner = self

        class Backend:
            backend_id = 'tick-sim'
            _option_last_trade_times, _future_last_trade_times = {}, {}
            def __init__(self):
                self.handlers, self.sent, self.canceled, self.orders, self.sequences = [], [], [], {}, {}
                self.engine = NS(kernel=NS(clock=NS(timestamp_ns=lambda: owner.now)))
                self._gateway = NS(cancel_one=self.cancel_one)
            def start(self): pass
            def stop(self): pass
            def register_report_handler(self, handler): self.handlers.append(handler)
            def submit_order(self, order):
                if 'nt_algo_task_id' not in order.metadata:
                    return self.controller.runtime.submit(order)
                identity = f'SIM-{len(self.sent)+1}'
                self.sent.append(order)
                self.orders[identity] = [order, Decimal(0)]
                self.controller.bind_order(identity, order)
                self.report(identity, 'ACCEPTED')
            def report(self, identity, kind, quantity=0):
                order, filled = self.orders[identity]
                self.sequences[identity] = self.sequences.get(identity, 0)+1
                event = owner.contracts.ExecutionReport(self.backend_id, identity, order.instrument_id, kind,
                    owner.now, filled_quantity=quantity, fill_price=order.price if quantity else None,
                    order_side=order.side, order_quantity=order.quantity, position_effect=order.position_effect,
                    report_id=f'{identity}-{self.sequences[identity]}', sequence=self.sequences[identity],
                    metadata={**order.metadata, 'strategy_id': order.strategy_id, 'trade_id': f'T-{identity}'})
                for handler in self.handlers: handler(event)
            def fill(self, identity, quantity):
                self.orders[identity][1] += Decimal(quantity)
                kind = 'FILLED' if self.orders[identity][1] == self.orders[identity][0].quantity else 'PARTIALLY_FILLED'
                self.report(identity, kind, quantity)
            def cancel_one(self, identity):
                self.canceled.append(identity)
                self.report(identity, 'CANCELED')
            def cancel_strategy(self, sid): pass

        self.backend = Backend()
        from bomber.framework.trader.execution.nt_algo import NTAlgoConfig
        self.positions = self.portfolio.PositionManager()
        self.prices = self.risk.MarketReferencePriceStore(clock_ns=lambda: self.now)
        self.prices.enable_tick_quotes((self.instrument,), max_age_ns=10_000_000_000)
        self.client = algorithm.TickAlgorithmClient(self.backend, self.positions, self.prices,
            {self.instrument: self.risk.RiskLimits(max_order_quantity=20, max_abs_position=20, max_market_age_ns=10_000_000_000)},
            {self.instrument: Decimal('0.2')}, NTAlgoConfig(**config), host_factory=lambda: self.host)
        self.backend.controller = self.client
        self.client.start()
        self.quote()
        return algorithm

    def quote(self, bid=100, ask=101, bid_size=10, ask_size=10):
        self.client.observe_quote(Quote(self.instrument, Scalar(bid), Scalar(ask),
            Scalar(bid_size), Scalar(ask_size), self.now, self.now))

    def submit(self, quantity, revision=1, deadline=None):
        request = self.request_type('option-vega', revision, self.backend.backend_id, self.now,
            {self.instrument: Decimal(quantity)}, 'DIRECT', deadline_ns=deadline,
            logical_targets={'leg': Decimal(quantity)}, metadata={'position_attribution': [dict(
                strategy_id='option-vega', target_key='leg', instrument_id=str(self.instrument), quantity=str(quantity))]})
        self.client.submit_targets(request)

    def advance(self, seconds):
        self.now += int(seconds*1e9)
        self.host.advance(self.now)
        self.client.pump()

    def test_partial_fill_retries_only_remaining_with_latest_opposite_quote(self):
        self.setup_client()
        self.submit(2)
        self.assertEqual(self.backend.sent[0].price, Decimal(101))
        self.backend.fill('SIM-1', 1)
        self.quote(bid=102, ask=103)
        self.advance(10)
        self.assertEqual(self.backend.canceled, ['SIM-1'])
        self.assertEqual(self.backend.sent[-1].quantity, 1)
        self.assertEqual(self.backend.sent[-1].price, Decimal('103.2'))
        self.backend.fill('SIM-2', 1)
        self.client.pump()
        self.assertEqual(self.positions.position('option-vega', 'leg'), 2)
        self.assertEqual(self.positions.working_quantity(self.backend.backend_id, self.instrument), 0)
        self.assertFalse(self.client.runtime.snapshot_state()['tasks'])
        self.assertFalse(self.client.report_errors)

    def test_third_cancel_cools_then_waits_for_fresh_quote(self):
        self.setup_client()
        self.submit(-2)
        for _ in range(3):
            self.quote(bid=100, ask=101)
            self.advance(10)
        task = next(iter(self.client.runtime.snapshot_state()['tasks'].values()))
        self.assertEqual(len(self.backend.sent), 3)
        self.assertEqual(task['cooldown_until_ns'], self.now + 180_000_000_000)
        self.advance(180)
        self.assertEqual(len(self.backend.sent), 3)  # 旧报价不能因冷却完成而重新有效。
        self.quote(bid=98, ask=99)
        self.assertEqual(len(self.backend.sent), 4)
        self.assertEqual(self.backend.sent[-1].price, Decimal('97.8'))
        self.assertEqual(self.positions.position('option-vega', 'leg'), 0)

    def test_same_target_during_cooldown_does_not_create_new_task(self):
        self.setup_client(max_attempts=1)
        self.submit(2)
        self.advance(10)
        self.submit(2, revision=2)
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(len(self.client.runtime.snapshot_state()['tasks']), 1)

    def test_changed_target_cancels_only_old_task_and_preserves_fill(self):
        self.setup_client()
        self.submit(2)
        self.backend.fill('SIM-1', 1)
        self.submit(1, revision=2)
        self.client.pump()
        self.assertEqual(self.backend.canceled, ['SIM-1'])
        self.assertFalse(self.client.runtime.snapshot_state()['tasks'])
        self.assertEqual(self.positions.position('option-vega', 'leg'), 1)
        self.assertEqual(len(self.backend.sent), 1)

    def test_hedge_target_update_keeps_option_partial_task_and_attempts(self):
        self.setup_client()
        self.submit(2)
        option_task = next(iter(self.client.runtime.snapshot_state()['tasks']))
        self.backend.fill('SIM-1', 1)
        future = fixture.Instrument('IM2612.CFFEX')
        self.client.limits[future] = self.risk.RiskLimits(max_order_quantity=20, max_abs_position=20)
        self.client.ticks[future] = Decimal('0.2')
        self.prices.enable_tick_quotes((future,), max_age_ns=10_000_000_000)
        self.client.observe_quote(Quote(future, Scalar(5000), Scalar(5001), Scalar(5), Scalar(5), self.now, self.now))
        targets = {self.instrument: Decimal(2), future: Decimal(1)}
        request = self.request_type('option-vega', 2, self.backend.backend_id, self.now, targets, 'DIRECT',
            logical_targets={str(i): q for i,q in targets.items()}, metadata={'position_attribution': [dict(
                strategy_id='option-vega', target_key='leg' if i==self.instrument else 'hedge',
                instrument_id=str(i), quantity=str(q)) for i,q in targets.items()]})
        self.client.submit_targets(request)
        tasks = self.client.runtime.snapshot_state()['tasks']
        self.assertEqual(len(tasks), 2)
        self.assertEqual(tasks[option_task]['attempts'], 1)
        self.assertEqual(tasks[option_task]['filled'], '1')
        self.assertFalse(self.backend.canceled)
        self.backend.fill('SIM-2', 1)
        self.client.pump()
        self.assertEqual(self.positions.position('option-vega', 'hedge'), 1)
        self.assertEqual(set(self.client.runtime.snapshot_state()['tasks']), {option_task})

    def test_missing_quote_waits_without_bar_fallback_or_false_fill(self):
        self.setup_client()
        self.quote(ask_size=0)
        self.prices.update(self.instrument, 200, self.now)
        self.submit(2)
        self.assertFalse(self.backend.sent)
        self.quote()
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.sent[0].price, 101)

    def test_retry_rechecks_risk_and_does_not_bypass_quantity_limit(self):
        self.setup_client()
        self.submit(2)
        with patch.object(self.client.risk_manager, 'check', side_effect=RuntimeError('risk blocked')):
            with self.assertRaisesRegex(RuntimeError, 'risk blocked'):
                self.advance(10)
        self.assertEqual(len(self.backend.sent), 1)

    def test_deadline_cancels_without_cooling_or_reopening(self):
        self.setup_client()
        self.submit(2, deadline=self.now+5_000_000_000)
        self.advance(5)
        self.assertEqual(self.backend.canceled, ['SIM-1'])
        self.assertFalse(self.client.runtime.snapshot_state()['tasks'])

    def test_end_during_cooldown_cannot_reopen(self):
        self.setup_client(max_attempts=1)
        self.submit(2)
        self.advance(10)
        self.client.end_execution()
        self.advance(180)
        self.quote()
        self.assertEqual(len(self.backend.sent), 1)
        self.assertFalse(self.client.runtime.snapshot_state()['tasks'])

    def test_gateway_bar_and_other_contract_cannot_release_tick_order(self):
        algorithm = self.setup_client()
        controller = NS(bind_order=lambda *a: None, observe_quote=lambda *a: None)
        gateway = algorithm.AlgorithmGateway('tick-sim', lambda event: None,
            controller=controller, market_gated=True)
        gateway.now = self.now
        quote = Quote(self.instrument, Scalar(100), Scalar(101), Scalar(5), Scalar(5), self.now, self.now)
        gateway.watch_market_event(quote)
        gateway.on_start()
        order = self.contracts.OrderIntent('one', 'tick-sim', self.instrument, 'BUY', 1,
                                           order_type='LIMIT', price=101)
        gateway.enqueue(order)
        gateway.on_bar(NS(ts_event=self.now+60_000_000_000))
        self.assertFalse(gateway.submissions)
        other = Quote(fixture.Instrument('OTHER.SHFE'), Scalar(100), Scalar(101), Scalar(5), Scalar(5), self.now+1, self.now+1)
        gateway.on_quote_tick(other)
        gateway.on_quote_tick(quote)
        self.assertFalse(gateway.submissions)
        gateway.now = self.now+1
        quote.ts_event = quote.ts_init = self.now+1
        gateway.on_quote_tick(quote)
        self.assertEqual(len(gateway.submissions), 1)

    def test_single_child_cancel_does_not_cancel_other_pending_order(self):
        algorithm = self.setup_client()
        reports = []
        gateway = algorithm.AlgorithmGateway('tick-sim', reports.append,
            controller=NS(bind_order=lambda *a: None), market_gated=True)
        gateway.now = self.now
        gateway._market_gated = True
        gateway.on_start()
        for side in ('BUY', 'SELL'):
            gateway.enqueue(self.contracts.OrderIntent('one', 'tick-sim', self.instrument, side, 1,
                                                       order_type='LIMIT', price=101))
        gateway.cancel_one('O-1')
        self.assertEqual([str(item.native_order.client_order_id) for item in gateway._pending], ['O-2'])
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0].client_order_id, 'O-1')
        self.assertEqual(reports[0].report_type.value, 'CANCELED')


class TickInputTests(unittest.TestCase):
    def test_nanosecond_received_time_uses_shanghai_for_naive_feather_and_csv(self):
        import pandas as pd
        timestamp = import_module('demos.08_option_vega.tick_data').timestamp_ns
        expected = 1796104681123456789
        for value in ('2026-12-01T13:58:01.123456789+08:00',
                      '2026-12-01 13:58:01.123456789',
                      pd.Timestamp('2026-12-01 13:58:01.123456789'),
                      pd.Timestamp('2026-12-01T05:58:01.123456789Z'),
                      expected, str(expected)):
            with self.subTest(value=value):
                self.assertEqual(timestamp(value), expected)

    def test_bar_default_and_explicit_tick_validation(self):
        import argparse
        support = import_module('demos.08_option_vega.tick_backtest')
        parser = argparse.ArgumentParser()
        support.add_arguments(parser)
        args = parser.parse_args([])
        support.validate_arguments(args)
        self.assertEqual(args.execution_model, 'bar')
        with self.assertRaisesRegex(ValueError, 'tick_sources'):
            support.validate_arguments(parser.parse_args(['--execution-model', 'tick']))

    def test_fixed_field_csv_directory_replays_without_manifest_and_deduplicates_sources(self):
        data = import_module('demos.08_option_vega.tick_data')
        base = ModuleType('bomber.framework.market.basic.base')
        base.DataType, base.Price, base.Quantity, base.QuoteTick = fixture.DataType, Scalar, Scalar, Quote
        parsers = ModuleType('bomber.framework.market.replay.parsers.base')
        parsers.ParsedEvent = lambda kind, instrument, payload: NS(data_type=kind, instrument_id=instrument, payload=payload)
        instruments = [fixture.Instrument('IM2612.CFFEX'), fixture.Instrument('MO2612-C-6000.CFFEX')]
        context = NS(require_meta=lambda _: NS(price_precision=1, size_precision=0,
            price_increment=Decimal('0.2')), error=ValueError)
        registered = []
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'options').mkdir()
            header = 'InstrumentID,TradingDay,ActionDay,UpdateTime,UpdateMillisec,receivedTime,BidPrice1,BidVolume1,AskPrice1,AskVolume1,LastPrice\n'
            files = (root/'future.csv', root/'options/option.csv')
            for filename, instrument in zip(files, instruments):
                code = str(instrument).split('.')[0]
                filename.write_text(header + f'{code},20261201,20261201,13:58:00,700,2026-12-01T13:58:00.800+08:00,100,2,100.2,3,100\n'
                    + f'{code},20261125,20261125,13:58:00,700,2026-11-25T13:58:00.800+08:00,100,2,100.2,3,100\n')
            with patch.dict(sys.modules, {base.__name__: base, parsers.__name__: parsers}):
                identity = data.register_tick_sources(NS(add_source=lambda *args: registered.append(args)),
                    None, instruments, date(2026,12,1), date(2026,12,1),
                    sources=[root, files[0]], availability='received')
                events = [event for filename, reader, parser, kind in registered
                          for _, row in reader.read(filename) for event in parser.parse(row, context)]
        self.assertEqual(len(registered), 2)
        self.assertEqual({event.instrument_id for event in events}, set(instruments))
        self.assertTrue(all(event.data_type == fixture.DataType.QUOTE_TICK for event in events))
        self.assertEqual({event.payload.ts_init-event.payload.ts_event for event in events}, {100000000})
        self.assertEqual(len(identity['files']), 2)
        self.assertNotIn('manifest', identity)

    def test_multi_day_tick_roots_never_scan_unselected_date_partitions(self):
        data = import_module('demos.08_option_vega.tick_data')
        selected_days = ('20261126', '20261127', '20261130', '20261201')
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            expected, allowed = set(), set()
            sources = [root/'fut', root/'opt']
            for source in sources:
                for label in ('20251231', '20260728', *selected_days, '20261202'):
                    partition = source/label[:4]/label
                    partition.mkdir(parents=True)
                    filename = partition/'ticks.csv'
                    filename.write_text('InstrumentID,TradingDay\nIM2612,'+label+'\n')
                    if label in selected_days:
                        expected.add(filename)
                        allowed.add(partition)
            visited = set()
            walk = Path.rglob
            def guarded_walk(path, pattern):
                self.assertIn(path, allowed, '只能进入区间内的交易日目录扫描Tick文件')
                visited.add(path)
                return walk(path, pattern)
            registered = []
            with patch.object(Path, 'rglob', guarded_walk):
                identity = data.register_tick_sources(NS(add_source=lambda *args: registered.append(args)),
                    None, [], date(2026,11,26), date(2026,12,1), sources=sources)
            self.assertEqual({row[0] for row in registered}, expected)
            self.assertEqual(visited, allowed)
            self.assertEqual(identity['requested'], ['2026-11-26', '2026-12-01'])
            # 实际Reader只接收已选文件，区间外文件没有注册到Feed。
            self.assertEqual(sum(len(tuple(reader.read(filename)))
                for filename, reader, _, _ in registered), 8)

    def test_tick_date_selection_crosses_year_and_deduplicates_explicit_sources(self):
        data = import_module('demos.08_option_vega.tick_data')
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            paths = {}
            for label in ('20251231', '20261230', '20261231', '20270101', '20270104', '20270105'):
                partition = root/label[:4]/label
                partition.mkdir(parents=True)
                paths[label] = partition/'ticks.feather'
                paths[label].touch()
            sources = [root, root/'2026', paths['20261231'].parent,
                       paths['20270104'], paths['20251231']]
            registered = []
            data.register_tick_sources(NS(add_source=lambda *args: registered.append(args)),
                None, [], date(2026,12,31), date(2027,1,4), sources=sources)
            self.assertEqual({row[0] for row in registered},
                {paths[label] for label in ('20261231', '20270101', '20270104')})
            self.assertEqual(len(registered), 3)

    def test_tick_root_without_dates_in_range_fails_without_reading_other_dates(self):
        data = import_module('demos.08_option_vega.tick_data')
        with TemporaryDirectory() as temp:
            root = Path(temp)
            partition = root/'2026/20260728'
            partition.mkdir(parents=True)
            (partition/'unrelated.csv').write_text('not valid tick data')
            registered = []
            with patch.object(Path, 'rglob', side_effect=AssertionError('不能扫描区间外分区')):
                with self.assertRaisesRegex(ValueError, '2026-11-26.*2026-12-01.*没有CSV/Feather'):
                    data.register_tick_sources(NS(add_source=lambda *args: registered.append(args)),
                        None, [], date(2026,11,26), date(2026,12,1), sources=[root])
            self.assertFalse(registered)

    def test_tick_partition_identity_and_reversed_range_fail_before_registration(self):
        data = import_module('demos.08_option_vega.tick_data')
        with TemporaryDirectory() as temp:
            root = Path(temp)
            partition = root/'2025/20261126'
            partition.mkdir(parents=True)
            filename = partition/'ticks.csv'
            filename.touch()
            registered = []
            feed = NS(add_source=lambda *args: registered.append(args))
            for source in (partition, filename):
                with self.subTest(source=source), self.assertRaisesRegex(ValueError, '年份与交易日目录不一致'):
                    data.register_tick_sources(feed, None, [], date(2026,11,26), date(2026,12,1), sources=[source])
            with self.assertRaisesRegex(ValueError, '结束日期不能早于'):
                data.register_tick_sources(feed, None, [], date(2026,12,1), date(2026,11,26), sources=[root])
            self.assertFalse(registered)

    def test_tick_yaml_short_command_needs_no_manifest_or_field_mapping(self):
        from bomber.framework.cli import load_config
        entry = import_module('demos.08_option_vega.run_backtest')
        selected = load_config(fixture.ROOT/'demos/08_option_vega/config/strategy.yaml', 'm5_index_blend_tick')
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'ticks.csv'
            source.touch()
            selected['tick_sources'] = [str(source)]
            config = root/'startup.yaml'
            config.write_text(json.dumps({'experiment_setups': {'tick': selected}}))
            with patch.object(entry, 'run_case') as run, patch('sys.argv', ['run_backtest.py',
                    '--config-file', str(config), '--config-id', 'tick']):
                entry.main()
            args = run.call_args.args[0]
        self.assertIsNone(args.tick_manifest)
        self.assertEqual(args.tick_sources, [source])
        self.assertEqual(args.tick_availability, selected['tick_availability'])
        self.assertEqual(args.execution_model, 'tick')
        self.assertEqual(args.strategy_config, Path('demos/08_option_vega/config/vega_backtest.json'))

    def test_empty_directory_or_invalid_file_rejected_before_source_registration(self):
        data = import_module('demos.08_option_vega.tick_data')
        with TemporaryDirectory() as temp:
            root = Path(temp)
            registered = []
            feed = NS(add_source=lambda *args: registered.append(args))
            with self.assertRaisesRegex(ValueError, '没有CSV/Feather'):
                data.register_tick_sources(feed, None, [], date.today(), date.today(), sources=[root])
            bad = root/'ticks.json'
            bad.write_text('{}')
            with self.assertRaisesRegex(ValueError, '不是CSV/Feather'):
                data.register_tick_sources(feed, None, [], date.today(), date.today(), sources=[bad])
            self.assertFalse(registered)

    def test_direct_tick_sources_reject_bar_mode_or_ambiguous_legacy_manifest(self):
        import argparse
        support = import_module('demos.08_option_vega.tick_backtest')
        parser = argparse.ArgumentParser()
        support.add_arguments(parser)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, 'execution-model=tick'):
                support.validate_arguments(parser.parse_args(['--tick-sources', str(root)]))
            with self.assertRaisesRegex(ValueError, '不能同时配置'):
                support.validate_arguments(parser.parse_args(['--execution-model', 'tick',
                    '--tick-sources', str(root), '--tick-manifest', str(root/'legacy.json')]))

    def test_tick_venue_changes_only_execution_flags(self):
        support = import_module('demos.08_option_vega.tick_backtest')
        original = dict(bar_execution=True, trade_execution=True, fee_model=object(), margin_model=object())
        profile = support.TickVenueProfile(NS(build_backend_config=lambda: original.copy()))
        result = profile.build_backend_config()
        self.assertFalse(result['bar_execution'])
        self.assertFalse(result['trade_execution'])
        self.assertTrue(result['liquidity_consumption'])
        self.assertIs(result['fee_model'], original['fee_model'])
        self.assertTrue(original['bar_execution'])

    def test_parser_preserves_received_time_and_does_not_infer_trades(self):
        data = import_module('demos.08_option_vega.tick_data')
        base = ModuleType('bomber.framework.market.basic.base')
        base.DataType, base.Price, base.Quantity, base.QuoteTick = fixture.DataType, Scalar, Scalar, Quote
        parsers = ModuleType('bomber.framework.market.replay.parsers.base')
        parsers.ParsedEvent = lambda kind, instrument, payload: NS(data_type=kind, instrument_id=instrument, payload=payload)
        instrument = fixture.Instrument('MO2612-C-6000.CFFEX')
        context = NS(require_meta=lambda _: NS(price_precision=1, size_precision=0), error=ValueError)
        row = dict(InstrumentID='MO2612-C-6000', TradingDay='20261201', ActionDay='20261201',
            UpdateTime='13:58:00', UpdateMillisec=700, receivedTime='2026-12-01T13:58:01.123456+08:00',
            BidPrice1='100', AskPrice1=None, BidVolume1=2, AskVolume1=0, LastPrice=100, Volume=10000)
        parser = data.SnapshotQuoteParser([instrument], availability='received', start_day=date(2026,12,1), end_day=date(2026,12,1))
        with patch.dict(sys.modules, {base.__name__: base, parsers.__name__: parsers}):
            events = tuple(parser.parse(row, context))
        self.assertEqual(len(events), 1)
        quote = events[0].payload
        self.assertEqual(quote.ask_size.as_decimal(), 0)
        self.assertEqual(quote.bid_size.as_decimal(), 2)
        self.assertEqual(quote.ts_init-quote.ts_event, 423456000)
        with self.assertRaisesRegex(ValueError, '显式选择'):
            data.SnapshotQuoteParser([instrument], availability=None, start_day=date.today(), end_day=date.today())

    def test_tick_runner_keeps_quotes_out_of_signal_frames_and_observers(self):
        support = import_module('demos.08_option_vega.tick_backtest')
        feature = import_module('demos.08_option_vega.feature.backtest')
        class Bar: pass
        class Runner:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)
                self.published = []
            def publish(self, feed_id, event): self.published.append(event)
            def run_replay(self): return 'finished'
        bar = Bar()
        quote = Quote(None, None, None, None, None, 1, 1)
        base = ModuleType('bomber.framework.market.basic.base')
        base.Bar, base.QuoteTick = Bar, Quote
        kwargs = dict(feed=NS(load_events=lambda: [quote, bar]), bundle=object(),
                      index_key='000852', wait_seconds=5)
        with patch.dict(sys.modules, {base.__name__: base}), \
                patch.object(feature, 'build_backtest_runner', side_effect=lambda **kw: Runner(**kw)), \
                patch.object(feature, 'prepare_feature_frames', return_value=('frames', 'deadlines')) as prepare:
            runner = support.build_runner(**kwargs)
            self.assertEqual(runner.replay_inputs.load_frames([], object()), ('frames', 'deadlines'))
            self.assertEqual(prepare.call_args.args[0], (bar,))
            runner.publish('mixed', quote)
            runner.publish('mixed', bar)
            self.assertEqual(runner.published, [bar])
            runner.strategy = NS(stopping=False)
            self.assertEqual(runner.run_replay(), 'finished')
            self.assertTrue(runner.strategy.stopping)

    def test_tick_manifest_rejects_bar_replay_cache(self):
        import argparse
        support = import_module('demos.08_option_vega.tick_backtest')
        parser = argparse.ArgumentParser()
        support.add_arguments(parser)
        with TemporaryDirectory() as temp:
            path = Path(temp)/'ticks.json'
            path.write_text('{}')
            args = parser.parse_args(['--execution-model', 'tick', '--tick-manifest', str(path)])
            args.replay_inputs = Path(temp)/'bar-artifact'
            with self.assertRaisesRegex(ValueError, '仅认证Bar'):
                support.validate_arguments(args)


class HistoricalFrameContractTests(feature_tests.FeatureBacktestTests):
    """在SDK类型边界替身下复跑原Bar帧契约，使用真实UnifiedStrategyRunner。"""
    def setUp(self):
        fixture.ExecutionCompositionTests.setUp(self)
        base = sys.modules['bomber.framework.market.basic.base']
        base.MarketDataFeed = object
        stream = ModuleType('bomber.framework.market.stream')
        stream.__path__ = [str(fixture.ROOT/'bomber/framework/market/stream')]
        self.enterContext(patch.dict(sys.modules, {stream.__name__: stream}))
        runner = import_module('bomber.framework.trader.runner')
        framework = sys.modules['bomber.framework.trader']
        framework.UnifiedStrategyRunner = runner.UnifiedStrategyRunner
        framework.RuntimeMode = import_module('bomber.framework.trader.contracts').RuntimeMode
        feature_tests.FeatureBacktestTests.setUp(self)

    def test_mixed_tick_feed_keeps_original_frame_and_native_timer_boundary(self):
        base = sys.modules['bomber.framework.market.basic.base']
        first, last = base.Bar(), base.Bar()
        first.__dict__.update(self.bar().__dict__)
        last.__dict__.update(self.bar(feature_tests.END+feature_tests.M).__dict__)
        quote = base.QuoteTick()
        quote.ts_event = quote.ts_init = feature_tests.END+feature_tests.S
        timers, delivered = [], []
        runner = import_module('demos.08_option_vega.tick_backtest').build_runner(
            positions=None, feed=NS(load_events=lambda: (first, quote, last)),
            backend=NS(engine=NS(kernel=NS(clock=NS(set_time_alert_ns=lambda **kw: timers.append(kw))))),
            bundle=self.bundle, binding=self.binding, records=(), index_key='000852', wait_seconds=2)
        outcomes, runner.deadlines = runner.replay_inputs.load_frames([self.record()], self.binding)
        runner.outcomes = {row.event_ns: row for row in outcomes}
        runner.strategy = NS(on_market_frame=delivered.append)
        runner.publish('mixed', quote)
        self.assertFalse(timers)
        runner.publish('mixed', first)
        self.assertEqual(timers[0]['alert_time_ns'], feature_tests.END+2*feature_tests.S+1)
        timers[0]['callback'](NS(ts_event=timers[0]['alert_time_ns']))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0].observations['IM2610'].price, Decimal(6500))


if __name__ == '__main__':
    unittest.main()
