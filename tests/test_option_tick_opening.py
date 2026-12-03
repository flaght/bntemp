"""08对照期初快照：真实归属与差额规划，无网络或Live文件写入。"""
from datetime import date
from decimal import Decimal
from importlib import import_module
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from tests import test_execution_composition as fixture


class OpeningTests(unittest.TestCase):
    def setUp(self):
        fixture.ExecutionCompositionTests.setUp(self)
        self.support = import_module('demos.08_option_vega.tick_opening')
        self.args = NS(execution_model='tick', start_day=date(2026, 11, 27),
            comparison_retain_positions=True,
            comparison_initial_positions=fixture.ROOT/'demos/08_option_vega/config/tick_opening_20261127.json')
        self.opening = self.support.load_opening(self.args)

    def setup_opening(self):
        ids = {r['instrument_id'].split('.')[0]: fixture.Instrument(r['instrument_id']) for r in self.opening['positions']}
        native = NS(make_qty=lambda value: NS(as_decimal=lambda: value),
                    make_price=lambda value: NS(as_decimal=lambda: value))
        self.positions = self.portfolio.PositionManager()
        self.strategy = NS(strategy_id='option-vega', instruments=ids,
            contracts={k:None for k in ids if k.startswith('MO')},
            option_goals={k:Decimal(0) for k in ids if k.startswith('MO')},
            future_goals={'IM2612':Decimal(0)})
        self.backend = NS(engine=NS(cache=NS(instrument=lambda instrument: native)))
        self.execution = NS(positions=self.positions, client=NS(client_id='sim'))

    def test_adoption_preserves_account_attribution_goals_and_plans_only_difference(self):
        self.setup_opening()
        self.support.prepare_opening(self.backend,self.execution,self.strategy,self.opening)
        targets={fixture.Instrument(r['instrument_id']):Decimal(r['quantity']) for r in self.opening['positions']}
        for instrument, quantity in targets.items():
            self.assertEqual(self.positions.account_position('sim',instrument),quantity)
            self.assertEqual(self.positions.position('option-vega',str(instrument)),quantity)
            self.assertEqual(self.positions.attribution.unassigned('sim',instrument),0)
        self.assertEqual(set(self.strategy.option_goals.values()),{Decimal(-3)})
        self.assertEqual(self.strategy.future_goals['IM2612'],2)
        from bomber.framework.trader.contracts import ExecutionRequest
        planner=self.planner.NetTargetOrderPlanner(self.positions)
        request=ExecutionRequest('option-vega',1,'sim',1,targets,'DIRECT')
        self.assertEqual(planner.plan(request),())
        future=fixture.Instrument('IM2612.CFFEX')
        request=ExecutionRequest('option-vega',2,'sim',2,{**targets,future:Decimal(3)},'DIRECT')
        orders=planner.plan(request)
        self.assertEqual(len(orders),1)
        self.assertEqual(orders[0].quantity,1)
        self.assertEqual(orders[0].side.value,'BUY')
        with self.assertRaisesRegex(ValueError,'重复'):
            self.support.prepare_opening(self.backend,self.execution,self.strategy,self.opening)

    def test_missing_route_rejects_before_any_position_is_written(self):
        self.setup_opening()
        del self.strategy.instruments['IM2612']
        with self.assertRaisesRegex(ValueError,'路由'):
            self.support.prepare_opening(self.backend,self.execution,self.strategy,self.opening)
        self.assertFalse(self.positions.snapshot().account_positions)
        self.assertFalse(self.positions.attribution.state()['owned'])

    def test_invalid_snapshot_and_bar_or_wrong_day_are_rejected(self):
        with TemporaryDirectory() as folder:
            name=Path(folder)/'opening.json'
            data=json.loads(self.args.comparison_initial_positions.read_text())
            self.args.comparison_initial_positions=name
            for field,value in [('quantity','NaN'),('quantity','0'),('quantity','1.5'),('average_price','-1')]:
                candidate=json.loads(json.dumps(data))
                candidate['positions'][0][field]=value
                name.write_text(json.dumps(candidate))
                with self.subTest(field=field,value=value),self.assertRaises(ValueError):
                    self.support.load_opening(self.args)
            candidate=json.loads(json.dumps(data))
            candidate['positions'].append(candidate['positions'][0])
            name.write_text(json.dumps(candidate))
            with self.assertRaises(ValueError):self.support.load_opening(self.args)
            name.write_text(json.dumps(data))
            self.args.start_day=date(2026,11,26)
            with self.assertRaisesRegex(ValueError,'交易日'):self.support.load_opening(self.args)
            self.args.start_day=date(2026,11,27)
            self.args.execution_model='bar'
            with self.assertRaisesRegex(ValueError,'Tick'):self.support.load_opening(self.args)
        self.assertIsNone(self.support.load_opening(NS(execution_model='bar')))

    def test_closing_retains_positions_only_when_native_and_ledger_agree_and_no_working(self):
        self.setup_opening()
        self.support.prepare_opening(self.backend,self.execution,self.strategy,self.opening)
        self.backend.opening_installed=True
        self.backend._ensure_gateway=lambda:NS(id='gateway')
        values={r['instrument_id']:r['quantity'] for r in self.opening['positions']}
        self.backend.engine.cache.positions_open=lambda instrument_id,strategy_id:[NS(signed_qty=values[str(instrument_id)])]
        self.backend.engine.cache.orders_open=lambda:[]
        self.support.verify_closing(self.backend,self.positions,self.strategy.instruments,'sim')
        self.positions.set_working_quantity('sim',fixture.Instrument('IM2612.CFFEX'),1)
        with self.assertRaisesRegex(RuntimeError,'在途'):
            self.support.verify_closing(self.backend,self.positions,self.strategy.instruments,'sim')
        self.positions.set_working_quantity('sim',fixture.Instrument('IM2612.CFFEX'),0)
        values['IM2612.CFFEX']='0'
        with self.assertRaises(RuntimeError):
            self.support.verify_closing(self.backend,self.positions,self.strategy.instruments,'sim')
        values['IM2612.CFFEX']='2'
        self.positions.set_strategy_position('option-vega','IM2612.CFFEX',1)
        with self.assertRaises(RuntimeError):
            self.support.verify_closing(self.backend,self.positions,self.strategy.instruments,'sim')

    def test_opening_native_hook_runs_once_after_market_and_before_frame_publication(self):
        from tests.test_option_tick_backtest import TickAlgorithmTests
        sdk=TickAlgorithmTests()
        sdk.setUp()
        self.addCleanup(sdk.doCleanups)
        sdk.setup_client()
        algorithm=import_module('bomber.framework.trader.execution.simulation.algorithm')
        kind=self.support.backend_type()
        backend=kind.__new__(kind)
        backend.opening=self.opening
        backend.controller=NS(stopping=False)
        backend.opening_installed=False
        stages=[]
        def install(current):
            stages.append('install')
            current.opening_installed=True
        with patch.object(algorithm.TickAlgorithmBackend,'process_market_event',side_effect=lambda event:stages.append('market')), \
                patch.object(self.support,'install_native_opening',side_effect=install):
            backend.process_market_event(object())
            stages.append('frame')
            backend.process_market_event(object())
        self.assertEqual(stages,['market','install','frame','market'])
        backend.opening_installed=False
        with patch.object(algorithm.TickAlgorithmBackend,'process_market_event'), \
                patch.object(self.support,'install_native_opening',side_effect=RuntimeError('native mismatch')):
            with self.assertRaisesRegex(RuntimeError,'native mismatch'):
                backend.process_market_event(object())
        self.assertTrue(backend._failed)
        self.assertTrue(backend.controller.stopping)


class OpeningConfigTests(unittest.TestCase):
    def test_comparison_and_original_parsers_remain_isolated(self):
        from tests import test_option_tick_backtest
        from bomber.framework.cli import load_config
        entry=import_module('demos.08_option_vega.run_backtest')
        for key in ('m5_live_compare_tick','m5_index_blend_tick'):
            selected=load_config(fixture.ROOT/'demos/08_option_vega/config/strategy.yaml',key)
            with TemporaryDirectory() as folder:
                root=Path(folder);tick=root/'tick.csv';tick.touch()
                selected['tick_sources']=[str(tick)]
                config=root/'case.yaml';config.write_text(json.dumps({'experiment_setups':{'audit':selected}}))
                with patch.object(entry,'run_case') as run,patch('sys.argv',['run_backtest.py','--config-file',str(config),'--config-id','audit']):
                    entry.main()
                args=run.call_args.args[0]
            if key=='m5_live_compare_tick':
                self.assertEqual(args.option_bar_minutes,5)
                self.assertEqual(args.index_signal_minutes,1)
                self.assertEqual(args.index_value_field,'close')
                self.assertEqual(args.option_slot,'14:30')
                self.assertEqual(args.frame_wait_seconds,20)
                self.assertTrue(args.comparison_retain_positions)
                self.assertIsNotNone(args.comparison_initial_positions)
            else:
                self.assertEqual(args.index_signal_minutes,5)
                self.assertEqual(args.index_value_field,'index_blend')
                self.assertFalse(args.comparison_retain_positions)
                self.assertIsNone(args.comparison_initial_positions)


if __name__=='__main__':unittest.main()
