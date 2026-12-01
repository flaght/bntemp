"""08可选执行Tick输入；信号Bar不经过这里，快照不推断逐笔成交。"""
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
import hashlib
import json
from numbers import Integral
from pathlib import Path
import re
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
DEFAULT_COLUMNS = dict(instrument='InstrumentID', day='TradingDay', action_day='ActionDay',
    time='UpdateTime', millis='UpdateMillisec', received='receivedTime',
    bid='BidPrice1', bid_size='BidVolume1', ask='AskPrice1', ask_size='AskVolume1', last='LastPrice')


def timestamp_ns(value):
    """接受Unix纳秒或有/无时区的ISO日期时间，未声明时区按上海解释。"""
    if isinstance(value, Integral):
        return int(value)
    remainder = 0
    if isinstance(value, datetime):
        stamp = value
    else:
        raw = str(value)
        if raw.isdigit() and len(raw) >= 15:
            return int(raw)
        stamp = datetime.fromisoformat(raw.replace('/', '-'))
        fraction = re.search(r'(?:T| )\d{2}:\d{2}:\d{2}\.(\d+)', raw)
        if fraction:
            remainder = int(fraction[1][6:9].ljust(3, '0'))
    stamp = stamp.replace(tzinfo=ZONE) if stamp.tzinfo is None else stamp
    # Feather的ns精度可能返回无时区pandas.Timestamp；先解释时区再取value。
    if hasattr(stamp, 'value') and isinstance(stamp.value, Integral):
        return int(stamp.value)
    return int(stamp.timestamp()) * 1_000_000_000 + stamp.microsecond * 1000 + remainder


def number(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and 0 < result < Decimal('1e100') else None
    except (InvalidOperation, TypeError, ValueError):
        return None


class SnapshotQuoteParser:
    """原始缺边用零数量表示；匹配端必须启用liquidity_consumption。

    零量侧的价格只用于原生QuoteTick序列化，不是有效报价。执行报价缓存
    将该侧还原为None；绝不生成Volume增量对应的虚构TradeTick。
    """
    def __init__(self, instruments, *, columns=None, availability, start_day, end_day):
        if availability not in {'received', 'event'}:
            raise ValueError('Tick availability须显式选择received或event')
        unknown = set(columns or ()) - DEFAULT_COLUMNS.keys()
        if unknown:
            raise ValueError(f'未知Tick列映射: {sorted(unknown)}')
        self.columns = {**DEFAULT_COLUMNS, **(columns or {})}
        self.instruments = {str(i).rsplit('.', 1)[0]: i for i in instruments}
        self.availability = availability
        self.start_day, self.end_day = start_day, end_day

    def reset(self):
        pass

    def parse(self, row, context):
        from bomber.framework.market.basic.base import DataType, Price, Quantity, QuoteTick
        from bomber.framework.market.replay.parsers.base import ParsedEvent
        c = self.columns
        symbol = str(row[c['instrument']]).rsplit('.', 1)[0]
        instrument = self.instruments.get(symbol)
        if instrument is None:
            return ()
        day = str(row[c['day']]).split(' ')[0].replace('.', '-').replace('/', '-')
        day = datetime.strptime(day, '%Y%m%d').date() if '-' not in day else datetime.fromisoformat(day).date()
        if not self.start_day <= day <= self.end_day:
            return ()
        action = row.get(c['action_day'])
        action = str(action).split(' ')[0].replace('.', '-').replace('/', '-') if action is not None else str(day)
        action = datetime.strptime(action, '%Y%m%d').date() if '-' not in action else datetime.fromisoformat(action).date()
        clock = row[c['time']]
        clock = clock if isinstance(clock, time) else time.fromisoformat(str(clock))
        raw_millis = Decimal(str(row.get(c['millis'], 0)))
        if not raw_millis.is_finite() or raw_millis != raw_millis.to_integral_value() or not 0 <= raw_millis <= 999:
            raise context.error('UpdateMillisec须在0..999之间')
        millis = int(raw_millis)
        event = timestamp_ns(datetime.combine(action, clock, ZONE).replace(microsecond=millis * 1000))
        received = timestamp_ns(row[c['received']]) if self.availability == 'received' else event
        if received < event:
            raise context.error('Tick接收时间早于行情事件时间')
        bid, ask, last = (number(row.get(c[key])) for key in ('bid', 'ask', 'last'))
        def size(key, price):
            value = Decimal(str(row.get(c[key], 0)))
            if not value.is_finite() or value < 0 or value != value.to_integral_value():
                raise context.error('Tick盘口量须为非负整数')
            return value if price is not None else Decimal(0)
        bid_size, ask_size = size('bid_size', bid), size('ask_size', ask)
        if bid is not None and ask is not None and bid > ask:
            raise context.error('Tick买一价大于卖一价')
        anchor = bid or ask or last
        if anchor is None:
            raise context.error('Tick两边和LastPrice均无有效价格，无法表示原生空盘口')
        meta = context.require_meta(instrument)
        increment = getattr(meta, 'price_increment', None)
        if increment and any(price is not None and price % Decimal(str(increment)) for price in (bid, ask)):
            raise context.error('Tick报价未对齐合约最小报价单位')
        quote = QuoteTick(instrument, Price(bid or anchor, meta.price_precision),
            Price(ask or anchor, meta.price_precision), Quantity(bid_size, meta.size_precision),
            Quantity(ask_size, meta.size_precision), event, received)
        return (ParsedEvent(DataType.QUOTE_TICK, instrument, quote),)


def register_tick_sources(feed, manifest_path, instruments, start_day, end_day):
    from bomber.framework.market.replay.readers.csv_reader import CsvReader
    from bomber.framework.market.replay.readers.feather_reader import FeatherReader
    path = Path(manifest_path).resolve()
    raw = path.read_bytes()
    doc = json.loads(raw)
    if doc.get('version') != 1 or set(doc) - {'version', 'availability', 'columns', 'sources'}:
        raise ValueError('Tick manifest须为version=1，仅接受availability/columns/sources')
    parser = SnapshotQuoteParser(instruments, columns=doc.get('columns'),
        availability=doc.get('availability'), start_day=start_day, end_day=end_day)
    sources = doc.get('sources')
    if not isinstance(sources, list) or not sources:
        raise ValueError('Tick manifest.sources须为非空文件路径列表')
    files, seen = [], set()
    for source in sources:
        if not isinstance(source, str):
            raise ValueError('Tick sources每项须为CSV或Feather路径')
        filename = Path(source)
        filename = (path.parent / filename).resolve() if not filename.is_absolute() else filename.resolve()
        if filename in seen or not filename.is_file():
            raise ValueError(f'Tick文件重复或不存在: {filename}')
        seen.add(filename)
        reader = {'.csv': CsvReader, '.feather': FeatherReader}.get(filename.suffix.lower())
        if reader is None:
            raise ValueError(f'Tick仅支持CSV/Feather: {filename}')
        feed.add_source(filename, reader(), parser, 'tick')
        stat = filename.stat()
        files.append(dict(path=str(filename), size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns))
    return dict(manifest=str(path), sha256=hashlib.sha256(raw).hexdigest(),
        availability=parser.availability, files=files, data='CTP_L1_SNAPSHOTS_QUOTE_ONLY')
