"""Join two reviewed, oldest-first visible screens at an unambiguous seam."""
from __future__ import annotations


_GAP = '未找到连续重叠。请调整原窗口，让新屏末尾保留原选段开头至少两条不同的消息。'
_REPEAT = '重叠消息重复，无法确定位置。请在原窗口多保留几条不同的连续消息。'
_UNCHANGED = '没有新增的更早消息。请在原窗口再向上翻一点，保留至少两条重叠消息。'
_ORDER = '消息时间倒序。请核对原窗口的顺序，稍微调整位置后重试。'
_MISSING = '消息信息不全。请调整原窗口，确保重叠消息完整可见。'


def _reject(reason):
    raise ValueError(reason + '已保留原选段。')


def _check_order(rows):
    # Minute-only rows have no known second. They constrain the minute,
    # but must neither reorder the screen nor mask a known seconds inversion.
    last_minute = last_exact = None
    for row in rows:
        if (not isinstance(row, dict) or type(row.get('timestamp')) is not int
                or row.get('precision') not in ('minute', 'second')
                or 'isSelf' not in row or (row['isSelf'] is not None and type(row['isSelf']) is not bool)
                or any(not isinstance(row.get(k), str) or not row[k] for k in ('time', 'sender', 'text'))):
            _reject(_MISSING)
        stamp = row['timestamp']
        minute = stamp // 60_000
        if last_minute is not None and minute < last_minute:
            _reject(_ORDER)
        last_minute = minute
        if row['precision'] == 'second':
            if last_exact is not None and stamp < last_exact:
                _reject(_ORDER)
            last_exact = stamp


def _prefix_lengths(rows):
    """KMP prefix function, comparing complete parsed rows, never just hashes."""
    lengths = [0] * len(rows)
    for i in range(1, len(rows)):
        length = lengths[i - 1]
        while length and rows[i] != rows[length]:
            length = lengths[length - 1]
        if rows[i] == rows[length]:
            length += 1
        lengths[i] = length
    return lengths


def prepend_visible(current: list[dict], earlier: list[dict]) -> tuple[list[dict], int]:
    """Prepend only the novel prefix. Inputs are parsed rows from the same chat."""
    if not isinstance(current, list) or not isinstance(earlier, list) or not current or not earlier:
        _reject(_GAP)
    _check_order(current)
    _check_order(earlier)
    # None cannot match a row. The last prefix length is exactly the longest
    # suffix of earlier that equals the beginning of current.
    lengths = _prefix_lengths([*current, None, *earlier])
    overlap = lengths[-1]
    if overlap == len(earlier):
        _reject(_UNCHANGED)
    if overlap < 2:
        _reject(_GAP)
    # A proper border gives a second possible join length. An earlier hit
    # anywhere in the prefix table locates the same block again in either view.
    if lengths[overlap - 1] >= 2 or max(lengths[:-1]) >= overlap:
        _reject(_REPEAT)
    first = current[0]
    if all(row['sender'] == first['sender'] and row['text'] == first['text']
           for row in current[1:overlap]):
        _reject(_REPEAT)

    merged = earlier[:-overlap] + current
    # A whole overlap can be minute-only, hiding an inversion between two
    # precise rows that never appeared together on either individual screen.
    _check_order(merged)
    return merged, overlap
