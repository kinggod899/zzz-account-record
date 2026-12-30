"""资产趋势的纯数据处理：按天去重、迷你图、通知用的一行趋势。

不依赖 Qt / one_dragon，方便单独测试。
同一天跑了多次只取当天最后一条有效值，避免同日重复记录把趋势拉成锯齿。
"""

from __future__ import annotations

import datetime
from typing import Any, Iterable

SPARK_CHARS: str = '▁▂▃▄▅▆▇█'
"""迷你柱状图用的 8 级方块，从低到高。"""

TREND_POINTS: int = 7
"""通知里趋势行最多显示最近几个有记录的日子。"""

TREND_KEY: str = 'pulls'
TREND_LABEL: str = '可抽次数'

METRICS: tuple[tuple[str, str], ...] = (
    ('pulls', '可抽次数'),
    ('film', '菲林'),
    ('tape', '母带'),
    ('dinny', '丁尼'),
    ('monthly_days', '月卡剩余天数'),
)
"""全部指标（键, 中文名），顺序即默认展示顺序。"""

DEFAULT_ORDER: tuple[str, ...] = tuple(key for key, _ in METRICS)

CHART_TYPES: tuple[tuple[str, str], ...] = (
    ('area', '面积折线'),
    ('line', '纯折线'),
    ('bar', '柱状图'),
)
"""图表样式：面积折线 / 纯折线 / 柱状图。"""

REPORT_THEMES: tuple[tuple[str, str], ...] = (
    ('auto', '跟随系统'),
    ('light', '浅色'),
    ('dark', '深色'),
)
"""离线报告主题。"""

COLUMN_CHOICES: tuple[tuple[int, str], ...] = (
    (0, '自动'),
    (1, '1 列'),
    (2, '2 列'),
    (3, '3 列'),
    (4, '4 列'),
)
"""方块网格每行列数，0 表示按窗口宽度自动。"""

STYLE_RADIUS_MIN: int = 0
STYLE_RADIUS_MAX: int = 24
STYLE_RADIUS_DEFAULT: int = 10

DAY_CHOICES: tuple[tuple[int, str], ...] = (
    (7, '近 7 天'),
    (14, '近 14 天'),
    (30, '近 30 天'),
    (60, '近 60 天'),
    (90, '近 90 天'),
    (120, '近 120 天'),
    (180, '近 180 天'),
    (365, '近 365 天'),
    (0, '全部'),
)
"""图表展示的时间范围：以最后一条记录那天为终点往前数天，0 表示全部。"""

DAY_DEFAULT: int = 90
"""默认展示最近 90 天。"""

SIZE_MIN: float = 0.6
SIZE_MAX: float = 2.0
SIZE_DEFAULT: float = 1.0
"""单个指标方块的边长倍率范围：0.6–2.0 倍（面积 0.36–4 倍），默认 1.0。"""

PRESET_COLORS: tuple[tuple[str, str], ...] = (
    ('#0f6cbd', '蓝'),
    ('#0284c7', '天蓝'),
    ('#06b6d4', '湖青'),
    ('#00a6a6', '青'),
    ('#0d9488', '松石'),
    ('#1a7f37', '绿'),
    ('#65a30d', '草绿'),
    ('#ca8a04', '金黄'),
    ('#d97706', '橙'),
    ('#ea580c', '橘红'),
    ('#cf222e', '红'),
    ('#e11d48', '玫红'),
    ('#d6409f', '粉'),
    ('#a855f7', '浅紫'),
    ('#8250df', '紫'),
    ('#6366f1', '靛蓝'),
    ('#8a5a2b', '棕'),
    ('#475569', '石墨'),
)
"""样式面板与离线报告共用的预设主色（色值, 中文名）；按色相从冷到暖再到中性排列。"""

DEFAULT_STYLE: dict[str, Any] = {
    'chart': 'area',
    'color': '',
    'grid': True,
    'dots': True,
    'radius': STYLE_RADIUS_DEFAULT,
    'columns': 0,
    'days': DAY_DEFAULT,
    'theme': 'auto',
}
"""趋势页与离线报告的外观样式默认值。

* ``chart``：``area`` / ``line`` / ``bar``；
* ``color``：主色 ``#rrggbb``，空字符串表示跟随主题默认蓝；
* ``grid`` / ``dots``：是否显示横向网格线 / 数据点；
* ``radius``：卡片圆角像素（0–24）；
* ``columns``：方块网格固定列数，0 为按宽度自动；
* ``days``：图表展示范围（近 7/14/30/60/90/120/180/365 天或 0=全部）；
* ``sizes``：每个指标的边长倍率（键 -> 0.6–2.0），见 ``normalize_sizes``；
* ``theme``：离线报告主题 ``auto`` / ``light`` / ``dark``。
"""

_HEX_DIGITS = set('0123456789abcdefABCDEF')


def default_sizes() -> dict[str, float]:
    """每个指标默认 1.0 倍。"""
    return {key: SIZE_DEFAULT for key, _ in METRICS}


def normalize_sizes(value: object) -> dict[str, float]:
    """把单个指标尺寸表整理成 ``{指标键: 倍率}``：缺省 1.0，越界收回 0.6–2.0。"""
    result = default_sizes()
    if not isinstance(value, dict):
        return result
    for key in result:
        raw = value.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        number = float(raw)
        if number != number:  # NaN
            continue
        result[key] = round(max(SIZE_MIN, min(SIZE_MAX, number)), 2)
    return result


def normalize_color(value: object) -> str:
    """把颜色整理成小写 ``#rrggbb``；非法或空值返回空字符串（跟随主题）。"""
    if not isinstance(value, str):
        return ''
    text = value.strip()
    if len(text) != 7 or not text.startswith('#'):
        return ''
    if any(ch not in _HEX_DIGITS for ch in text[1:]):
        return ''
    return text.lower()


def hex_to_rgb(color: str) -> tuple[int, int, int] | None:
    """``#rrggbb`` 转 ``(r, g, b)``；非法返回 None。"""
    normalized = normalize_color(color)
    if not normalized:
        return None
    return int(normalized[1:3], 16), int(normalized[3:5], 16), int(normalized[5:7], 16)


def normalize_style(style: object) -> dict[str, Any]:
    """把外部传入的样式字典整理成合法值：未知项丢弃、越界值收回默认。"""
    result = dict(DEFAULT_STYLE)
    result['sizes'] = default_sizes()
    if not isinstance(style, dict):
        return result

    chart = style.get('chart')
    if isinstance(chart, str) and any(key == chart for key, _ in CHART_TYPES):
        result['chart'] = chart

    result['color'] = normalize_color(style.get('color'))

    for flag in ('grid', 'dots'):
        value = style.get(flag)
        if isinstance(value, bool):
            result[flag] = value

    radius = style.get('radius')
    if isinstance(radius, int) and not isinstance(radius, bool):
        result['radius'] = max(STYLE_RADIUS_MIN, min(STYLE_RADIUS_MAX, radius))
    elif isinstance(radius, float) and radius == int(radius):
        result['radius'] = max(STYLE_RADIUS_MIN, min(STYLE_RADIUS_MAX, int(radius)))

    columns = style.get('columns')
    if isinstance(columns, int) and not isinstance(columns, bool):
        allowed = {choice for choice, _ in COLUMN_CHOICES}
        if columns in allowed:
            result['columns'] = columns

    theme = style.get('theme')
    if isinstance(theme, str) and any(key == theme for key, _ in REPORT_THEMES):
        result['theme'] = theme

    days = style.get('days')
    if isinstance(days, int) and not isinstance(days, bool):
        if any(choice == days for choice, _ in DAY_CHOICES):
            result['days'] = days

    result['sizes'] = normalize_sizes(style.get('sizes'))

    return result


def recent_series(series: list[tuple[str, int]], days: int) -> list[tuple[str, int]]:
    """按「近 N 天」（以最后一条日期为终点）截取按日序列；``days <= 0`` 表示全部。"""
    if days <= 0 or not series:
        return list(series)
    if len(series) <= 1:
        return list(series)
    last_day = series[-1][0]
    try:
        last = datetime.date.fromisoformat(last_day)
    except ValueError:
        return list(series[-days:])
    cutoff = (last - datetime.timedelta(days=days - 1)).isoformat()
    return [item for item in series if item[0] >= cutoff]


def metric_label(key: str) -> str:
    """取指标中文名；未知键原样返回。"""
    for metric_key, label in METRICS:
        if metric_key == key:
            return label
    return key


def normalize_order(order: object) -> list[str]:
    """把外部传入的指标顺序整理成合法列表。

    规则：只保留已知指标、去重、保持传入顺序；缺失的指标按默认顺序补在末尾。
    传入非列表（缺失/损坏的配置）时直接返回默认顺序。
    """
    result: list[str] = []
    if isinstance(order, (list, tuple)):
        for key in order:
            if isinstance(key, str) and key in DEFAULT_ORDER and key not in result:
                result.append(key)
    for key in DEFAULT_ORDER:
        if key not in result:
            result.append(key)
    return result


def normalize_hidden(hidden: object) -> list[str]:
    """把外部传入的隐藏指标列表整理成合法列表（只留已知指标、去重）。"""
    result: list[str] = []
    if isinstance(hidden, (list, tuple, set, frozenset)):
        for key in hidden:
            if isinstance(key, str) and key in DEFAULT_ORDER and key not in result:
                result.append(key)
    return result


def merge_visible_order(
    order: Iterable[str],
    hidden: Iterable[str],
    visible_order: Iterable[str],
) -> list[str]:
    """只调整可见指标的先后时，把它们重新填回原顺序里可见指标占的槽位。

    隐藏的指标保持原来的槽位不动；之后重新显示时还回到原来的位置附近。
    """
    hidden_set = set(hidden)
    visible_iter = iter(visible_order)
    merged: list[str] = []
    for key in order:
        if key in hidden_set:
            merged.append(key)
        else:
            merged.append(next(visible_iter, key))
    for key in visible_order:
        if key not in merged:
            merged.append(key)
    return normalize_order(merged)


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
