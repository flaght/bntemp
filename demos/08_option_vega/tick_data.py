"""08可选执行Tick输入；信号Bar不经过这里，快照不推断逐笔成交。"""
from datetime import date, datetime, time, timedelta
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


def _tick_date_roots(path, start_day, end_day):
    """固定根目录/YYYY/YYYYMMDD布局：只进入请求区间的交易日目录。"""
    if re.fullmatch(r'\d{8}', path.name):
        try:
            day = datetime.strptime(path.name, '%Y%m%d').date()
        except ValueError as error:
            raise ValueError(f'Tick交易日目录无效: {path}') from error
        if re.fullmatch(r'\d{4}', path.parent.name) and int(path.parent.name) != day.year:
            raise ValueError(f'Tick年份与交易日目录不一致: {path}')
        return (path,) if start_day <= day <= end_day else ()
    if re.fullmatch(r'\d{4}', path.name):
        years = (path,)
    else:
        years = tuple(child for child in path.iterdir()
                      if re.fullmatch(r'\d{4}', child.name) and child.is_dir())
        if not years:
            return (path,)  # 已有单文件夹输入继续可用，仍保留行内TradingDay过滤。
    selected = []
    for year_root in sorted(years):
        year = int(year_root.name)
        if not start_day.year <= year <= end_day.year:
            continue
        day = max(start_day, date(year, 1, 1))
        last_day = min(end_day, date(year, 12, 31))
        while day <= last_day:
            partition = year_root / day.strftime('%Y%m%d')
            if partition.is_dir():
                selected.append(partition)
            if day == last_day:
                break
            day += timedelta(days=1)
    return selected


def _tick_files(sources, base, start_day, end_day):
    if not isinstance(sources, (list, tuple)) or not sources:
        raise ValueError('tick_sources须为非空CSV/Feather文件或目录列表')
    if end_day < start_day:
        raise ValueError('Tick回测结束日期不能早于开始日期')
    files, seen = [], set()
    for source in sources:
        if not isinstance(source, (str, Path)) or not str(source).strip():
            raise ValueError('tick_sources每项须为CSV/Feather文件或目录路径')
        path = Path(source).expanduser()
        path = (base / path).resolve() if not path.is_absolute() else path.resolve()
        if path.is_dir():
            selected = sorted(p.resolve()
                              for partition in _tick_date_roots(path, start_day, end_day)
                              for p in partition.rglob('*')
                              if p.is_file() and p.suffix.lower() in {'.csv', '.feather'})
        elif path.is_file() and path.suffix.lower() in {'.csv', '.feather'}:
            partition = next((parent for parent in path.parents if re.fullmatch(r'\d{8}', parent.name)), None)
            if partition is not None and not _tick_date_roots(partition, start_day, end_day):
                continue
            selected = (path,)
        else:
            raise ValueError(f'Tick数据源不存在或不是CSV/Feather: {path}')
        for filename in selected:
            if filename not in seen:
                files.append(filename)
                seen.add(filename)
    if not files:
        raise ValueError(f'Tick数据源在回测区间{start_day}..{end_day}没有CSV/Feather文件')
    return files


def register_tick_sources(feed, manifest_path, instruments, start_day, end_day, *,
                          sources=None, availability='received'):
    from bomber.framework.market.replay.readers.csv_reader import CsvReader
    from bomber.framework.market.replay.readers.feather_reader import FeatherReader
    identity, columns, base = {}, None, Path.cwd()
    if manifest_path is not None:
        if sources:
            raise ValueError('tick_sources与旧tick_manifest不能同时配置')
        path = Path(manifest_path).expanduser().resolve()
        raw = path.read_bytes()
        doc = json.loads(raw)
        if doc.get('version') != 1 or set(doc) - {'version', 'availability', 'columns', 'sources'}:
            raise ValueError('Tick manifest须为version=1，仅接受availability/columns/sources')
        sources, availability, columns = doc.get('sources'), doc.get('availability'), doc.get('columns')
        base = path.parent
        identity = dict(manifest=str(path), sha256=hashlib.sha256(raw).hexdigest())
    parser = SnapshotQuoteParser(instruments, columns=columns,
        availability=availability, start_day=start_day, end_day=end_day)
    files = []
    for filename in _tick_files(sources, base, start_day, end_day):
        reader = {'.csv': CsvReader, '.feather': FeatherReader}[filename.suffix.lower()]
        feed.add_source(filename, reader(), parser, 'tick')
        stat = filename.stat()
        files.append(dict(path=str(filename), size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns))
    return dict(**identity, availability=parser.availability, columns=parser.columns,
        requested=[str(start_day), str(end_day)], files=files, data='CTP_L1_SNAPSHOTS_QUOTE_ONLY')
