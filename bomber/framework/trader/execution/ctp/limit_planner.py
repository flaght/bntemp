"""CTP 今昨仓规划后的保护限价与分阶段反手。"""

from dataclasses import replace
from collections.abc import Mapping
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from bomber.framework.trader.execution.contracts import OrderSide, OrderType, PositionEffect
from bomber.framework.trader.execution.ctp.planner import CtpClosePlanner


class CtpLimitPlanner:
    """先平旧方向，确认成交后由后续目标推进开新方向。"""

    def __init__(self, ledger, positions, prices, tick_size, offset_ticks, *, generic_close_venues=()):
        ticks = ({key: Decimal(str(value)) for key, value in tick_size.items()}
                 if isinstance(tick_size, Mapping) else Decimal(str(tick_size)))
        values = tuple(ticks.values()) if isinstance(ticks, dict) else (ticks,)
        if not values or any(not value.is_finite() or value <= 0 for value in values):
            raise ValueError("CTP价格步长须为正且有限")
        if isinstance(offset_ticks, bool) or not isinstance(offset_ticks, int) or offset_ticks < 0:
            raise ValueError("CTP限价偏移须为非负整数")
        self._planner = CtpClosePlanner(ledger, close_today_first=True,
            generic_close_venues=frozenset(generic_close_venues))
        self._positions = positions
        self._prices = prices
        self._tick_size = ticks
        self._offset_ticks = offset_ticks

    def plan(self, request):
        planned = tuple(self._planner.plan(request))
        return self.price_orders(request, planned)

    def price_orders(self, request, planned):
        closing = {order.instrument_id for order in planned
                   if order.position_effect is not PositionEffect.OPEN}
        result = []
        for order in planned:
            if self._positions.working_quantity(request.client_id, order.instrument_id):
                continue
            if order.position_effect is PositionEffect.OPEN and order.instrument_id in closing:
                continue
            reference = self._prices.get_for_order(order.instrument_id, order.side)
            if reference is None:
                raise RuntimeError("CTP缺少行情参考价，拒绝报单")
            tick = (self._tick_size.get(order.instrument_id)
                    if isinstance(self._tick_size, dict) else self._tick_size)
            if tick is None:
                raise RuntimeError(f"CTP缺少合约价格步长: {order.instrument_id}")
            raw = reference.price + tick * self._offset_ticks * (
                1 if order.side is OrderSide.BUY else -1)
            rounding = ROUND_CEILING if order.side is OrderSide.BUY else ROUND_FLOOR
            price = (raw / tick).to_integral_value(rounding=rounding) * tick
            if not price.is_finite() or price <= 0:
                raise RuntimeError("CTP限价无效")
            # 留下本次计算实际使用的快照，日志不能重新读取可能已变化的行情。
            source = "bar_close"
            if self._prices.uses_tick_quotes(order.instrument_id):
                source = "ask" if order.side is OrderSide.BUY else "bid"
            pricing = dict(source=source, reference_price=str(reference.price),
                           offset_ticks=self._offset_ticks, tick_size=str(tick),
                           reference_ts_ns=reference.ts_event, reference_read_ns=reference.ts_read_ns)
            result.append(replace(order, order_type=OrderType.LIMIT, price=price,
                metadata={**order.metadata, "execution_pricing": pricing}))
        return tuple(result)


class IndependentCtpLimitPlanner:
    """按单来源归属规划开平；CFFEX通用平仓支持经权威核验的跨日总仓。"""

    def __init__(self, planner, positions):
        self.planner, self.positions = planner, positions

    def plan(self, request):
        from ..contracts import OrderIntent
        if request.metadata.get("shared_execution_mode") != "independent":
            raise ValueError("独立订单规划缺少执行模式")
        rows = request.metadata["position_attribution"]
        planned = []
        for instrument, target in request.targets.items():
            keys = [row["target_key"] for row in rows if row["instrument_id"] == str(instrument)]
            current = sum((self.positions.position(request.strategy_id, key) for key in keys), Decimal(0))
            delta = Decimal(target) - current
            if not delta:
                continue
            side = OrderSide.BUY if delta > 0 else OrderSide.SELL
            quantity = abs(delta)
            effect = PositionEffect.OPEN
            if current * delta < 0:
                quantity = min(quantity, abs(current))
                snapshot = self.planner._planner.ledger.snapshot(instrument)
                venue = str(instrument).rsplit(".", 1)[-1]
                generic = venue in self.planner._planner.generic_close_venues
                available = snapshot.short_total if delta > 0 else snapshot.long_total
                if available < abs(current):
                    raise RuntimeError("独立归属缺少已记账可平仓量；拒绝使用其他来源仓位")
                if generic:
                    effect = PositionEffect.CLOSE
                else:
                    today = snapshot.short_today if delta > 0 else snapshot.long_today
                    # 只分配系统账本的今昨桶；总量仍由发起策略的归属份额限制。
                    remaining = quantity
                    for effect, bucket in ((PositionEffect.CLOSE_TODAY, today),
                                           (PositionEffect.CLOSE_YESTERDAY, available-today)):
                        closing = min(remaining, bucket)
                        if closing:
                            planned.append(OrderIntent(request.strategy_id, request.client_id, instrument,
                                side, closing, position_effect=effect, reduce_only=True,
                                metadata={**request.metadata, "target": str(target), "owned_position": str(current),
                                          "request_revision": request.revision}))
                            remaining -= closing
                    continue
            planned.append(OrderIntent(request.strategy_id, request.client_id, instrument, side, quantity,
                position_effect=effect, reduce_only=effect is not PositionEffect.OPEN,
                metadata={**request.metadata, "target": str(target), "owned_position": str(current),
                          "request_revision": request.revision}))
        return self.planner.price_orders(request, planned)
