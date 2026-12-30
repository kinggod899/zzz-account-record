"""资产趋势的纯数据处理：按天去重、迷你图、通知用的一行趋势。

不依赖 Qt / one_dragon，方便单独测试。
同一天跑了多次只取当天最后一条有效值，避免同日重复记录把趋势拉成锯齿。
"""

from __future__ import annotations

from typing import Any, Iterable

SPARK_CHARS: str = '▁▂▃▄▅▆▇█'
"""迷你柱状图用的 8 级方块，从低到高。"""

TREND_POINTS: int = 7
"""通知里趋势行最多显示最近几个有记录的日子。"""

TREND_KEY: str = 'pulls'
TREND_LABEL: str = '可抽次数'


def daily_series(records: Iterable[dict[str, Any]], key: str) -> list[tuple[str, int]]:
    """把快照按天聚合为 [(日期, 当天最后一条有效值)]，按日期升序。

    Args:
        records: 快照列表（任意顺序）。
        key: 取值字段，例如 pulls / film / dinny。

    Returns:
        只保留该字段是整数的记录；同一天多条时取最晚的一条有效值。
    """
    sorted_records = sorted(
        (item for item in records if isinstance(item, dict)),
        key=lambda item: str(item.get('time', '')),
    )
    by_day: dict[str, int] = {}
    for item in sorted_records:
        value = item.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            continue
        day = str(item.get('day') or str(item.get('time', ''))[:10])
        if not day:
            continue
        by_day[day] = value
    return sorted(by_day.items())


def sparkline(values: list[int]) -> str:
    """把一串数映射成 ▁▂▃▄▅▆▇█ 迷你图；全部相等时画成一条平线。"""
    if not values:
        return ''
    low = min(values)
    high = max(values)
    if high == low:
        return SPARK_CHARS[3] * len(values)
    span = high - low
    top = len(SPARK_CHARS) - 1
    return ''.join(
        SPARK_CHARS[int(round((value - low) / span * top))]
        for value in values
    )


def format_trend_line(
    records: Iterable[dict[str, Any]],
    key: str = TREND_KEY,
    label: str = TREND_LABEL,
    points: int = TREND_POINTS,
) -> str | None:
    """生成通知里的趋势行；不足两天的有效记录时返回 None。

    形如：``可抽次数趋势：▁▁▂▂▃▄▇（2 → 9 → 13 → 17 → 23 → 39 → 44）``
    """
    items = daily_series(records, key)[-points:]
    if len(items) < 2:
        return None
    values = [value for _, value in items]
    arrows = ' → '.join(str(value) for value in values)
    return f'{label}趋势：{sparkline(values)}（{arrows}）'
