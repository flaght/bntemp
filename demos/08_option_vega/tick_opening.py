"""08离线对照专用期初仓位；不导入Live检查点，不发送初始化订单。"""
import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def load_opening(args):
    filename = getattr(args, 'comparison_initial_positions', None)
    retain = getattr(args, 'comparison_retain_positions', False)
    if filename is None and not retain:
        return None
    if args.execution_model != 'tick' or filename is None or not retain:
        raise ValueError('期初接续仅用于Tick对照，须同时配置comparison_initial_positions和comparison_retain_positions')
    content = Path(filename).read_bytes()
    document = json.loads(content)
    if (not isinstance(document, dict) or type(document.get('format_version')) is not int or
            document['format_version'] != 1 or document.get('trading_day') != args.start_day.isoformat()):
        raise ValueError('期初持仓版本或交易日与回测开始日不一致')
    if not isinstance(document.get('positions'), list):
        raise ValueError('期初持仓positions须为列表')
    rows, seen = [], set()
    for row in document['positions']:
        try:
            instrument = row['instrument_id']
            quantity, price = Decimal(str(row['quantity'])), Decimal(str(row['average_price']))
        except (KeyError, TypeError, InvalidOperation) as error:
            raise ValueError('期初持仓行须含合约、数量和有效成本价格') from error
        if (not isinstance(instrument, str) or instrument in seen or not instrument.endswith('.CFFEX') or
                not quantity.is_finite() or not quantity or quantity != quantity.to_integral_value() or
                not price.is_finite() or price <= 0):
            raise ValueError('期初持仓合约重复、数量或成本价格无效')
        seen.add(instrument)
        rows.append(dict(instrument_id=instrument, quantity=str(quantity), average_price=str(price)))
    if not rows:
        raise ValueError('期初持仓不能为空')
    return dict(format_version=1, trading_day=document['trading_day'], positions=rows,
        source=document.get('source'), sha256=hashlib.sha256(content).hexdigest(),
        file=str(Path(filename).resolve()),
        accounting='starting_balance is opening cash; historical fees/cash movements are not reconstructed')


def prepare_opening(backend, execution, strategy, opening):
    """先校验全部合约，再接管中立账本；原生头寸在账户初始化后、首帧决策前装入。"""
    if opening is None:
        return
    if getattr(backend, 'opening', None) is not None:
        raise ValueError('期初持仓不能重复接续')
    routes = {str(instrument): (key, instrument) for key, instrument in strategy.instruments.items()}
    positions = execution.positions
    selected = []
    for row in opening['positions']:
        if row['instrument_id'] not in routes:
            raise ValueError('期初持仓缺少条款或行情路由: '+row['instrument_id'])
        key, instrument = routes[row['instrument_id']]
        if (positions.account_position(execution.client.client_id, instrument) or
                positions.position(strategy.strategy_id, str(instrument)) or
                positions.working_quantity(execution.client.client_id, instrument)):
            raise ValueError('期初接续要求新的空模拟账户')
        native = backend.engine.cache.instrument(instrument)
        quantity = Decimal(row['quantity'])
        if native is None:
            raise ValueError('期初持仓缺少原生合约: '+row['instrument_id'])
        # 原生精度校验必须在任何账本修改之前完成。
        if native.make_qty(abs(quantity)).as_decimal() != abs(quantity):
            raise ValueError('期初数量不符合合约精度')
        if native.make_price(Decimal(row['average_price'])).as_decimal() != Decimal(row['average_price']):
            raise ValueError('期初价格不符合合约精度')
        selected.append((key, instrument, quantity))
    for key, instrument, quantity in selected:
        positions.set_account_position(execution.client.client_id, instrument, quantity)
        positions.attribution.adopt(execution.client.client_id, instrument,
            strategy.strategy_id, str(instrument), quantity)
        goals = strategy.option_goals if key in strategy.contracts else strategy.future_goals
        goals[key] = quantity
    backend.opening = opening


def install_native_opening(backend):
    """使用原生Position快照初始化；构造的历史fill仅属于Position，不进入订单/成交总线。"""
    from bomber.core.uuid import UUID4
    from bomber.model import Money
    from bomber.model.enums import LiquiditySide, OmsType, OrderSide, OrderType
    from bomber.model.events import OrderFilled
    from bomber.model.identifiers import ClientOrderId, PositionId, TradeId, Venue, VenueOrderId
    from bomber.model.position import Position
    engine, gateway = backend.engine, backend._ensure_gateway()
    account = engine.cache.account_for_venue(Venue('CFFEX'))
    if account is None:
        raise RuntimeError('期初接续前模拟账户尚未初始化')
    if engine.cache.positions_open() or engine.cache.orders():
        raise RuntimeError('原生期初接续要求无已有仓位和委托')
    timestamp = engine.kernel.clock.timestamp_ns() - 1
    built = []
    for index, row in enumerate(backend.opening['positions']):
        from bomber.model.identifiers import InstrumentId
        instrument = engine.cache.instrument(InstrumentId.from_str(row['instrument_id']))
        quantity = Decimal(row['quantity'])
        identity = f'OPENING-08-{index}'
        fill = OrderFilled(trader_id=gateway.trader_id, strategy_id=gateway.id,
            instrument_id=instrument.id, client_order_id=ClientOrderId(identity),
            venue_order_id=VenueOrderId(identity), account_id=account.id, trade_id=TradeId(identity),
            position_id=PositionId(f'{instrument.id}-{gateway.id}'),
            order_side=OrderSide.BUY if quantity > 0 else OrderSide.SELL,
            order_type=OrderType.LIMIT, last_qty=instrument.make_qty(abs(quantity)),
            last_px=instrument.make_price(Decimal(row['average_price'])), currency=instrument.quote_currency,
            commission=Money(0, instrument.quote_currency), liquidity_side=LiquiditySide.NO_LIQUIDITY_SIDE,
            event_id=UUID4(), ts_event=timestamp, ts_init=timestamp, reconciliation=True,
            info={'origin': '08_opening_snapshot_not_replay_fill'})
        built.append(Position(instrument, fill))
    for position in built:
        engine.cache.add_position(position, OmsType.NETTING)
    engine.portfolio.initialize_positions()
    backend.opening_installed = True


def backend_type():
    from bomber.framework.trader.execution.simulation.algorithm import TickAlgorithmBackend

    class OpeningBackend(TickAlgorithmBackend):
        opening = None
        opening_installed = False

        def process_market_event(self, event):
            try:
                result = super().process_market_event(event)
                if self.opening is not None and not self.opening_installed:
                    install_native_opening(self)
                return result
            except BaseException:
                self._failed = True
                self.controller.stopping = True
                raise

    return OpeningBackend


def verify_closing(backend, positions, instruments, client_id, strategy_id='option-vega'):
    """保留仓位只允许数量完整一致且无在途单，不能把未收尾当成功。"""
    if not backend.opening_installed:
        raise RuntimeError('期初原生仓位未接续')
    gateway = backend._ensure_gateway()
    for instrument in instruments.values():
        expected = positions.account_position(client_id, instrument)
        native = sum((Decimal(str(p.signed_qty)) for p in
            backend.engine.cache.positions_open(instrument_id=instrument, strategy_id=gateway.id)), Decimal(0))
        owned = positions.position(strategy_id, str(instrument))
        if (expected != native or expected != owned or positions.attribution.unassigned(client_id, instrument)
                or positions.working_quantity(client_id, instrument)):
            raise RuntimeError(f'对照回测收尾仓位/在途不一致: {instrument} ledger={expected} native={native}')
    if backend.engine.cache.orders_open():
        raise RuntimeError('对照回测结束仍有原生活动委托')
