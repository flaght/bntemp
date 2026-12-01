"""显式启用的Tick算法仿真；复用Live NTAlgoRuntime，不连接CTP或写Live账本。"""
from dataclasses import replace
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from bomber.model.data import Bar, QuoteTick
from bomber.model.identifiers import ClientOrderId
from bomber.framework.trader.execution.contracts import OrderSide, OrderType
from bomber.framework.trader.execution.nt_algo import NativeNTHost, NTAlgoRuntime, TASK_KEY
from bomber.framework.trader.execution.planner import NetTargetOrderPlanner
from bomber.framework.trader.execution.risk import MarketReferencePriceStore, PreTradeRiskManager
from .backend import NautilusSimExecutionBackend
from .client import SimulationExecutionClient
from .gateway import NautilusOrderGateway, _PendingOrder


class HistoricalNTHost(NativeNTHost):
    def __init__(self, clock, pump):
        super().__init__(clock=clock)
        self._pump = pump

    def alarm(self, task_id, when_ns, callback):
        def fire():
            callback()
            self._pump()
        super().alarm(task_id, when_ns, fire)

    def close(self):
        # 使用引擎的唯一时钟；不能取消其他策略/结算模块的定时器。
        for task_id in tuple(self.primaries):
            self.cancel_alarm(task_id)
        if self.algorithm.is_running:
            self.algorithm.stop()


class AlgorithmGateway(NautilusOrderGateway):
    def __init__(self, *args, controller, market_gated, **kwargs):
        super().__init__(*args, **kwargs)
        self.controller, self._tick_gated = controller, market_gated

    def watch_market_event(self, event):
        if isinstance(event, QuoteTick):
            super().watch_market_event(event)
            self._market_gated = self._tick_gated

    def on_bar(self, bar):
        pass  # Bar既不能更新撮合盘口，也不能放行等待Tick的子单。

    def on_quote_tick(self, tick):
        # 回调位于引擎处理该Tick的边界之后；不能在推进历史时钟之前预读未来报价。
        self.controller.observe_quote(tick)
        super().on_quote_tick(tick)

    def _prepare(self, intent, after_ts):
        order = self._make_order(intent)
        self._intents[order.client_order_id] = intent
        self.controller.bind_order(str(order.client_order_id), intent)
        if self._market_gated:
            self._pending.append(_PendingOrder(intent, order, after_ts, 1, after_ts))
        else:
            self.submit_order(order)

    def cancel_one(self, identity):
        key = ClientOrderId(identity)
        for item in tuple(self._pending):
            if item.native_order.client_order_id == key:
                self._pending.remove(item)
                from bomber.framework.trader.execution.contracts import ExecutionReportType
                self._finish(key, self.clock.timestamp_ns(), ExecutionReportType.CANCELED,
                             'algorithm canceled pending child')
                return
        order = self.cache.order(key)
        if order is not None and order.is_open:
            self.cancel_order(order)


class TickAlgorithmBackend(NautilusSimExecutionBackend):
    """普通模拟Backend的可选子类，原Bar Backend和Live Driver均不变。"""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.controller = None
        self._quote_times = {}

    def _ensure_gateway(self):
        if self._gateway is None:
            if self.controller is None:
                raise RuntimeError('Tick算法Backend须先装配执行客户端')
            self._gateway = AlgorithmGateway(self.backend_id, self._receive_report,
                controller=self.controller, market_gated=self.execution_timing == 'next_market')
            self.engine.add_strategy(self._gateway)
        return self._gateway

    def submit_order(self, order):
        if TASK_KEY not in order.metadata:
            self.controller.runtime.submit(order)
        else:
            super().submit_order(order)

    def process_market_event(self, event):
        # native模式也订阅报价回调，以交接执行快照；Bar仅推进引擎时钟。
        try:
            if isinstance(event, QuoteTick):
                previous = self._quote_times.get(event.instrument_id, -1)
                if event.ts_event < previous:
                    raise ValueError('接收时间排序后同合约Tick事件时间倒退，拒绝用旧盘口撮合')
                self._quote_times[event.instrument_id] = event.ts_event
            self._ensure_gateway().watch_market_event(event)
            result = super().process_market_event(event)
            self.controller.pump()
            return result
        except BaseException:
            self._failed = True
            if self.controller is not None:
                self.controller.stopping = True
            raise

    def require_batch_support(self):
        pass  # Tick算法保留逐事件边界，不要求特定编译批量内核。

    def process_market_batch(self, events, publish):
        reports = []
        for event in events:
            current = self.process_market_event(event)
            reports.extend(current)
            publish(event, current)
        return tuple(reports)

    def finish(self):
        if self.controller is not None:
            self.controller.end_execution()
        return super().finish()


class AlgorithmTargetPlanner:
    def __init__(self, client):
        self.client = client
        self.base = NetTargetOrderPlanner(client.position_manager)

    def plan(self, request):
        client = self.client
        active = client.runtime.active_instruments()
        planned = self.base.plan(request)
        closing = {o.instrument_id for o in planned if o.position_effect.value != 'OPEN'}
        result = []
        for order in planned:
            if (str(order.instrument_id) in active
                    or client.position_manager.working_quantity(client.client_id, order.instrument_id)
                    or order.position_effect.value == 'OPEN' and order.instrument_id in closing):
                continue
            priced = client.reprice(order, step_ticks=client.initial_offset)
            if priced is None:
                client.waiting.add(order.instrument_id)
                continue
            client.waiting.discard(order.instrument_id)
            result.append(priced)
        return tuple(result)


class TickAlgorithmClient(SimulationExecutionClient):
    def __init__(self, backend, positions, prices, limits, ticks, config, *, host_factory=None):
        risk = PreTradeRiskManager(backend.backend_id, positions, prices, instrument_limits=limits)
        super().__init__(backend.backend_id, None, backend, positions, risk_manager=risk)
        self.prices, self.limits, self.ticks = prices, limits, ticks
        self.requests, self.waiting, self.audit = {}, set(), []
        self.stopping = self._pumping = self._reconcile_due = False
        self._transition = 0
        self._pump_alarm = f'tick-algorithm-pump-{id(self)}'
        self._pump_scheduled = False
        self.failure = None
        self.clock_ns = backend.engine.kernel.clock.timestamp_ns
        self.initial_offset = config.initial_offset_ticks or 0
        factory = host_factory or (lambda: HistoricalNTHost(backend.engine.kernel.clock, self.pump))
        self.runtime = NTAlgoRuntime(config, host_factory=factory, clock_ns=self.clock_ns)
        self.planner = AlgorithmTargetPlanner(self)
        backend.controller = self

    def start(self):
        super().start()
        self.runtime.bind(self)

    def stop(self):
        self.end_execution()
        try:
            self.runtime.close()
        finally:
            super().stop()

    def submit_targets(self, request):
        if self.stopping or self.failure:
            raise RuntimeError(self.failure or 'Tick算法仿真已停止')
        previous = self.requests.get(request.strategy_id)
        self.requests[request.strategy_id] = request
        if previous is not None:
            changed = {str(i) for i in set(previous.targets) | set(request.targets)
                       if previous.targets.get(i, Decimal(0)) != request.targets.get(i, Decimal(0))}
            if changed:
                self.waiting.difference_update({i for i in self.waiting if str(i) in changed})
                self._cancel_tasks(request.strategy_id, instruments=changed, reason='target_update')
        self._reconcile_due = True
        self.pump()

    def _current_request(self, order):
        request = self.requests.get(order.strategy_id)
        return request if request is not None and order.instrument_id in request.targets else None

    def can_execute(self, order):
        request = self._current_request(order)
        deadline = order.metadata.get('actual_send_deadline_ns')
        return bool(not self.stopping and not self.failure and not self.report_errors and request
            and Decimal(request.targets[order.instrument_id]) == Decimal(order.metadata['target'])
            and (deadline is None or self.clock_ns() < deadline))

    def reprice(self, order, *, step_ticks):
        now = self.clock_ns()
        reference = self.prices.get_for_order(order.instrument_id, order.side)
        limit = self.limits[order.instrument_id]
        if reference is None or not 0 <= now - reference.ts_event <= (limit.max_market_age_ns or 120_000_000_000):
            return None
        request = self._current_request(order)
        deadlines = [stamp for stamp in (request.deadline_ns if request else None,
            self.backend._option_last_trade_times.get(str(order.instrument_id)),
            self.backend._future_last_trade_times.get(str(order.instrument_id))) if stamp is not None]
        deadline = min(deadlines) if deadlines else None
        if deadline is not None and now >= deadline:
            return None
        tick = self.ticks[order.instrument_id]
        raw = reference.price + tick * step_ticks * (1 if order.side is OrderSide.BUY else -1)
        price = (raw / tick).to_integral_value(rounding=ROUND_CEILING if order.side is OrderSide.BUY else ROUND_FLOOR) * tick
        if price <= 0:
            raise ValueError('Tick算法限价须为正数')
        metadata = {**order.metadata, 'actual_send_ts_ns': now,
            'execution_pricing': dict(source='ask' if order.side is OrderSide.BUY else 'bid',
                reference_price=str(reference.price), offset_ticks=step_ticks, tick_size=str(tick),
                reference_ts_ns=reference.ts_event, reference_read_ns=reference.ts_read_ns)}
        if deadline is not None:
            metadata['actual_send_deadline_ns'] = deadline
        return replace(order, order_type=OrderType.LIMIT, price=price, metadata=metadata)

    def bind_order(self, identity, order):
        self._transition += 1
        self.position_manager.attribution.bind(identity, order)
        self.runtime.bind_order(identity, order)
        self.audit.append(dict(action='SEND', ts_ns=self.clock_ns(), order_id=identity,
            task=order.metadata[TASK_KEY], instrument=str(order.instrument_id), side=order.side.value,
            quantity=str(order.quantity), price=str(order.price),
            attempt=order.metadata['nt_algo_attempt'], pricing=order.metadata['execution_pricing']))

    def send_order(self, order, *, initial=False):
        if initial:
            self.backend.submit_order(order)
            return
        request = self._current_request(order)
        if request is None or not self.can_execute(order):
            raise RuntimeError('模拟算法目标已失效')
        rows = tuple(row for row in request.metadata.get('position_attribution', ())
                     if row['instrument_id'] == str(order.instrument_id))
        # 归属组件的Live墙钟期限不用于历史回测；期限已由同一模拟时钟检查。
        metadata = {k: v for k, v in request.metadata.items() if k != 'actual_send_deadline_ns'}
        if 'position_attribution' in metadata:
            metadata['position_attribution'] = rows
        scoped = replace(request, targets={order.instrument_id: request.targets[order.instrument_id]}, metadata=metadata)
        self.risk_manager.check((order,), now_ns=self.clock_ns())
        attributed = self.position_manager.attribution.prepare(scoped, (order,))
        if len(attributed) != 1 or attributed[0].quantity != order.quantity:
            raise RuntimeError('模拟算法重报数量与归属剩余需求不一致')
        order = attributed[0]
        self.position_manager.attribution.reserve(order)
        signed = order.quantity if order.side is OrderSide.BUY else -order.quantity
        self.position_manager.adjust_working_quantity(self.client_id, order.instrument_id, signed)
        try:
            self.backend.submit_order(order)
        except Exception:
            self.position_manager.adjust_working_quantity(self.client_id, order.instrument_id, -signed)
            self.position_manager.attribution.release_unsent(order)
            raise

    def cancel_order(self, identity, order):
        key = next((key for key, task in self.runtime.snapshot_state()['tasks'].items()
                    if task['active'] == identity), order.metadata.get(TASK_KEY))
        self.audit.append(dict(action='CANCEL_REQUEST', ts_ns=self.clock_ns(), order_id=identity,
                               task=key))
        self.backend._gateway.cancel_one(identity)

    def _cancel_tasks(self, strategy_id, *, instruments=None, reason='strategy_cancel'):
        from bomber.framework.trader.execution.nt_algo import decode_order
        tasks = [task for task in self.runtime.snapshot_state()['tasks'].values()
                 if task['order']['strategy_id'] == strategy_id and
                 (instruments is None or task['order']['instrument_id'] in instruments)]
        self.runtime.cancel_strategy(strategy_id, instruments=instruments, reason=reason)
        for task in tasks:
            if task['active'] is not None:
                self.cancel_order(task['active'], decode_order(task['order']))

    def _on_report(self, report):
        if TASK_KEY not in report.metadata:
            return super()._on_report(report)
        report = self.runtime.annotate_report(report)
        super()._on_report(report)
        self.runtime.on_report(report)
        self._transition += 1
        self.audit.append(dict(action=report.report_type.value, ts_ns=report.ts_event,
            order_id=report.client_order_id, task=report.metadata[TASK_KEY],
            filled=str(report.filled_quantity), cancel_reason=report.metadata.get('nt_algo_cancel_reason')))
        self._reconcile_due = True
        self.save()
        self._schedule_pump()

    def _schedule_pump(self):
        clock = self.backend.engine.kernel.clock
        if self.stopping or self._pump_scheduled or not hasattr(clock, 'set_time_alert_ns'):
            return
        self._pump_scheduled = True
        def fire(event):
            self._pump_scheduled = False
            self.pump()
        clock.set_time_alert_ns(self._pump_alarm, self.clock_ns()+1, fire, allow_past=True)

    def observe_quote(self, tick):
        self.prices.update_tick(tick.instrument_id, last_price=None,
            bid_price=tick.bid_price.as_decimal() if tick.bid_size.as_decimal() else None,
            ask_price=tick.ask_price.as_decimal() if tick.ask_size.as_decimal() else None,
            ts_event=tick.ts_event, received_ns=tick.ts_init)
        if tick.instrument_id in self.waiting:
            self._reconcile_due = True
        self.pump()

    def pump(self):
        if self._pumping or self.stopping:
            return
        self._pumping = True
        try:
            if self.failure:
                raise RuntimeError(self.failure)
            for _ in range(32):
                before = self._transition
                self.runtime.drain()
                if self._reconcile_due:
                    self._reconcile_due = False
                    for request in tuple(self.requests.values()):
                        if request.deadline_ns is not None and self.clock_ns() >= request.deadline_ns:
                            continue
                        metadata = {k: v for k, v in request.metadata.items() if k != 'actual_send_deadline_ns'}
                        super().submit_targets(replace(request, metadata=metadata))
                if self._transition == before:
                    break  # 无报价的重试仍在队列中，等待下一条真实Tick，不忙轮询。
            else:
                raise RuntimeError('模拟算法事件未收敛')
        finally:
            self._pumping = False

    def save(self):
        self.audit.append(dict(action='TASK_STATE', ts_ns=self.clock_ns(),
            tasks=self.runtime.snapshot_state()['tasks']))

    def execution_stopped(self, order, reason):
        if reason != 'deadline':
            self.failure = f'Tick算法执行终止: {order.instrument_id} {reason}'

    def cancel_strategy(self, strategy_id):
        self._cancel_tasks(strategy_id)
        self.requests.pop(strategy_id, None)
        self.runtime.drain()
        super().cancel_strategy(strategy_id)

    def end_execution(self):
        if self.stopping:
            return
        self.stopping = True
        clock = self.backend.engine.kernel.clock
        if self._pump_alarm in getattr(clock, 'timer_names', ()):
            clock.cancel_timer(self._pump_alarm)
        for sid in tuple(self.requests):
            self._cancel_tasks(sid)
        self.runtime.drain()


def build_tick_algorithm_execution(backend, *, instrument_limits, ticks, config, max_tick_age_seconds,
                                   positions=None, host_factory=None):
    from bomber.framework.trader.portfolio import PositionManager
    from bomber.framework.trader.execution.builders import ExecutionComponents
    positions = PositionManager() if positions is None else positions
    prices = MarketReferencePriceStore(clock_ns=backend.engine.kernel.clock.timestamp_ns)
    prices.enable_tick_quotes(instrument_limits, max_age_ns=int(max_tick_age_seconds * 1e9))
    client = TickAlgorithmClient(backend, positions, prices, instrument_limits, ticks, config,
                                 host_factory=host_factory)
    return ExecutionComponents(client, positions, prices, backend=backend)
