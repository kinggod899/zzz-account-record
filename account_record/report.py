"""资产趋势的离线 HTML 报告。

生成一份自包含的 ``trend.html``：不依赖网络、不引外部脚本（仅一段内联 JS 处理
指标拖动排序、隐藏/显示、样式调整与圆点点击读数），内嵌 CSS 与 SVG，深色/浅色主题随系统切换。
每个指标一张正方形卡片，按网格排列；可拖动标题栏左侧的 ``⠿`` 调整顺序、点「隐藏」
或在「样式」面板里取消勾选「显示指标」收起某项，点「样式」调整图表类型 / 主色 / 网格线 /
数据点 / 圆角 / 列数 / 报告主题；
改动记在浏览器 localStorage 里（「恢复默认」回到生成时的顺序、显隐与样式）。
默认落在插件数据目录 ``plugin_data/account_record/trend.html``，
每次记录完自动重写；侧栏「资产趋势」页的「打开趋势报告」按钮会重新生成并用默认浏览器打开。
"""

from __future__ import annotations

import datetime
import html
import json
import math
from pathlib import Path
from typing import Any, Iterable

from . import prefs, trend
from .const import APP_ID

REPORT_FILE_NAME: str = 'trend.html'
MAX_TABLE_ROWS: int = 20
MAX_REPORT_POINTS: int = 366
STORAGE_KEY: str = 'zzz-account-record-trend-prefs'

TABLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ('dinny', '丁尼'),
    ('film', '菲林'),
    ('tape', '母带'),
    ('pulls', '可抽次数'),
    ('monthly_days', '月卡剩余天数'),
)

_METRIC_LABELS: dict[str, str] = dict(trend.METRICS)

_CHART_W: int = 480
_CHART_H: int = 360
_PAD_LEFT: int = 64
_PAD_RIGHT: int = 26
_PAD_TOP: int = 26
_PAD_BOTTOM: int = 36

_OPTION_HTML: dict[str, str] = {
    'chart': ''.join(
        f'<option value="{key}">{html.escape(label)}</option>' for key, label in trend.CHART_TYPES
    ),
    'columns': ''.join(
        f'<option value="{value}">{html.escape(label)}</option>' for value, label in trend.COLUMN_CHOICES
    ),
    'theme': ''.join(
        f'<option value="{key}">{html.escape(label)}</option>' for key, label in trend.REPORT_THEMES
    ),
}


def _axis_label(value: float, key: str) -> str:
    """Y 轴刻度文字：丁尼用「万」，其余按数值大小取整或保留一位小数。"""
    if key == 'dinny':
        if abs(value) >= 10000:
            text = f'{value / 10000:.1f}'.rstrip('0').rstrip('.')
            return f'{text}万'
        return f'{value:,.0f}'
    if abs(value - round(value)) < 1e-9 or abs(value) >= 100:
        return f'{value:,.0f}'
    return f'{value:,.1f}'


def _fmt_value(value: int) -> str:
    return f'{value:,}'


def _fmt_snapshot_value(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return f'{value:,}'
    return '—'


def _nice_axis(values: list[int], integer_only: bool) -> tuple[float, float, list[float]]:
    """算出一组好看的 Y 轴刻度：步长取 1/2/2.5/5×10^n，非丁尼指标至少为 1。"""
    low, high = float(min(values)), float(max(values))
    if high == low:
        delta = max(1.0, abs(high) * 0.1)
        low, high = low - delta, high + delta
    raw = (high - low) / 4
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    norm = raw / magnitude
    if norm <= 1:
        step = 1.0
    elif norm <= 2:
        step = 2.0
    elif norm <= 2.5:
        step = 2.5
    elif norm <= 5:
        step = 5.0
    else:
        step = 10.0
    step *= magnitude
    if integer_only:
        step = max(1.0, float(round(step)))
    y_min = math.floor(low / step) * step
    y_max = math.ceil(high / step) * step
    if y_min < 0 and min(values) >= 0:
        y_min = 0.0
    if y_max <= y_min:
        y_max = y_min + step
    ticks: list[float] = []
    value = y_min
    while value <= y_max + step * 0.001:
        ticks.append(round(value, 6))
        value += step
    if ticks[-1] < y_max - step * 0.001:
        ticks.append(y_max)
    return y_min, y_max, ticks


def _svg_chart(items: list[tuple[str, int]], key: str, variant: str) -> str:
    """把一个指标的按日序列画成内联 SVG（视口接近 4:3，适配正方形卡片）。

    Args:
        items: [(日期, 数值)]。
        key: 指标键。
        variant: ``line``（折线，同时带可切换显示的面积填充多边形）或 ``bar``（柱状）。
    """
    width, height = _CHART_W, _CHART_H
    left = _PAD_LEFT
    right = width - _PAD_RIGHT
    top = _PAD_TOP
    bottom = height - _PAD_BOTTOM
    plot_w = right - left
    plot_h = bottom - top

    if not items:
        return (
            f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet" '
            'role="img" aria-label="暂无数据">'
            f'<text x="{width // 2}" y="{height // 2}" text-anchor="middle" class="axis">暂无数据</text></svg>'
        )

    values = [value for _, value in items]
    y_min, y_max, tick_values = _nice_axis(values, integer_only=(key != 'dinny'))

    count = len(items)

    def x_at(index: int) -> float:
        if count == 1:
            return left + plot_w / 2
        return left + plot_w * index / (count - 1)

    def y_at(value: float) -> float:
        ratio = (value - y_min) / (y_max - y_min)
        return bottom - ratio * plot_h

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet" role="img" '
        f'aria-label="{html.escape(trend.metric_label(key))}趋势">'
    ]

    # 网格与 Y 轴（关掉网格时由 CSS 隐藏 .grid 线，只留上下基线）
    for index, tick in enumerate(tick_values):
        y = y_at(tick)
        edge = index in (0, len(tick_values) - 1)
        dash = ' class="axis-line"' if edge else ' class="grid"'
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}"{dash}/>')
        parts.append(
            f'<text x="{left - 10}" y="{y + 4:.1f}" text-anchor="end" class="axis">'
            f'{html.escape(_axis_label(tick, key))}</text>'
        )

    # X 轴日期标签：首尾必出，中间按宽度抽样
    max_labels = max(2, int(plot_w // 68))
    if count <= max_labels:
        label_indices = list(range(count))
    else:
        step_x = (count - 1) / (max_labels - 1)
        label_indices = sorted({int(round(step_x * i)) for i in range(max_labels)})
    for index in label_indices:
        day = items[index][0]
        short = day[5:] if len(day) >= 10 else day
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{bottom + 22}" text-anchor="middle" class="axis">'
            f'{html.escape(short)}</text>'
        )

    coords = [(x_at(i), y_at(value)) for i, (_, value) in enumerate(items)]

    if variant == 'bar':
        bar_w = max(2.0, min(20.0, plot_w / max(1, count) * 0.58))
        for x, y in coords:
            bar_h = max(1.0, bottom - y)
            bar_x = min(max(x - bar_w / 2, left), right - bar_w)
            parts.append(
                f'<rect x="{bar_x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
                'rx="2" class="bar"/>'
            )
    elif count >= 2:
        points = ' '.join(f'{x:.1f},{y:.1f}' for x, y in coords)
        area = f'{coords[0][0]:.1f},{bottom} {points} {coords[-1][0]:.1f},{bottom}'
        gradient_id = f'fill-{key}-{variant}'
        parts.append(
            f'<defs><linearGradient id="{gradient_id}" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" style="stop-color:var(--line);stop-opacity:.28"/>'
            '<stop offset="1" style="stop-color:var(--line);stop-opacity:0"/>'
            '</linearGradient></defs>'
        )
        parts.append(f'<polygon points="{area}" fill="url(#{gradient_id})" class="area-fill"/>')
        parts.append(f'<polyline points="{points}" class="line"/>')

    radius = 3.4 if count <= 40 else 2.0
    for (day, value), (x, y) in zip(items, coords):
        parts.append(
            f'<g class="pt" data-day="{html.escape(day)}" data-value="{value}">'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="12" class="hit"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" class="dot"/>'
            '</g>'
        )

    # 最新值标注
    latest_x, latest_y = coords[-1]
    label_x = min(max(latest_x, left + 36), right - 36)
    label_y = max(top + 12, latest_y - 14)
    parts.append(
        f'<text x="{label_x:.1f}" y="{label_y:.1f}" text-anchor="middle" class="latest">'
        f'{_fmt_value(values[-1])}</text>'
    )
    parts.append('</svg>')
    return ''.join(parts)


def _delta_info(series: list[tuple[str, int]]) -> tuple[str, str]:
    """返回 (较上次文案, CSS 类名)。"""
    if not series:
        return '暂无记录', 'flat'
    if len(series) < 2:
        return '仅一天记录', 'flat'
    diff = series[-1][1] - series[-2][1]
    if diff > 0:
        return f'较上次 +{_fmt_value(diff)}', 'up'
    if diff < 0:
        return f'较上次 {_fmt_value(diff)}', 'down'
    return '较上次 持平', 'flat'


def _summary_card(key: str, series: list[tuple[str, int]], hidden: bool = False) -> str:
    label = _METRIC_LABELS.get(key, key)
    hidden_class = ' is-hidden' if hidden else ''
    if not series:
        return (
            f'<div class="card{hidden_class}" data-key="{key}">'
            f'<div class="card-label">{html.escape(label)}</div>'
            '<div class="card-value">—</div><div class="card-delta flat">暂无记录</div></div>'
        )
    latest_day, latest_value = series[-1]
    delta_text, delta_class = _delta_info(series)
    return (
        f'<div class="card{hidden_class}" data-key="{key}">'
        f'<div class="card-label">{html.escape(label)}</div>'
        f'<div class="card-value">{_fmt_value(latest_value)}</div>'
        f'<div class="card-delta {delta_class}">{html.escape(delta_text)}</div>'
        f'<div class="card-day">{html.escape(latest_day)}</div></div>'
    )


def _chart_section(
    key: str,
    series: list[tuple[str, int]],
    hidden: bool = False,
    chart_type: str = 'area',
    size: float = 1.0,
) -> str:
    """单个指标的正方形图表卡片：拖动柄 + 标题 + 隐藏按钮 + 最新值 + 读数 + 折线/柱状 SVG。"""
    label = _METRIC_LABELS.get(key, key)
    hidden_class = ' is-hidden' if hidden else ''
    delta_text, delta_class = _delta_info(series)
    if series:
        latest_html = f'<span class="chart-latest">最新：{_fmt_value(series[-1][1])}</span>'
        readout = '点击图中圆点查看具体数值'
    else:
        latest_html = '<span class="chart-latest">—</span>'
        readout = '暂无数据'
    return (
        f'<section class="chart-card{hidden_class}" data-key="{key}" style="--scale: {size:.2f}">'
        '<div class="chart-head">'
        '<span class="drag-handle" title="按住拖动调整顺序">⠿</span>'
        f'<span class="chart-title">{html.escape(label)}</span>'
        '<button type="button" class="chart-hide" title="隐藏该指标">隐藏</button>'
        '</div>'
        f'<div class="chart-summary">{latest_html}'
        f'<span class="chart-delta {delta_class}">{html.escape(delta_text)}</span></div>'
        f'<div class="chart-readout">{html.escape(readout)}</div>'
        f'<div class="chart-variants" data-chart="{chart_type}">'
        f'<div class="chart-variant" data-variant="line">{_svg_chart(series, key, "line")}</div>'
        f'<div class="chart-variant" data-variant="bar">{_svg_chart(series, key, "bar")}</div>'
        '</div>'
        '</section>'
    )


def _table_html(records: list[dict[str, Any]]) -> str:
    if not records:
        return '<p class="empty">还没有快照记录。</p>'
    ordered = sorted(records, key=lambda item: str(item.get('time', '')), reverse=True)
    shown = ordered[:MAX_TABLE_ROWS]
    head = ''.join(f'<th>{html.escape(title)}</th>' for _, title in TABLE_COLUMNS)
    rows: list[str] = []
    for item in shown:
        stamp = html.escape(str(item.get('time') or item.get('day') or '—'))
        cells = ''.join(f'<td>{_fmt_snapshot_value(item.get(key))}</td>' for key, _ in TABLE_COLUMNS)
        rows.append(f'<tr><td class="time">{stamp}</td>{cells}</tr>')
    more = ''
    if len(ordered) > len(shown):
        more = f'<p class="empty">仅显示最近 {len(shown)} 条，共 {len(ordered)} 条。</p>'
    return (
        f'<details class="details"><summary>最近记录明细（{len(ordered)} 条）</summary>'
        f'<div class="table-wrap"><table><thead><tr><th>时间</th>{head}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>{more}</details>'
    )


def _swatches_html() -> str:
    items: list[str] = []
    for color, name in trend.PRESET_COLORS:
        items.append(
            f'<button type="button" class="swatch" data-color="{color}" '
            f'title="{html.escape(name)} {color}" aria-label="{html.escape(name)}" '
            f'style="background:{color}"></button>'
        )
    return '<span class="swatches" id="st-swatches">' + ''.join(items) + '</span>'


def _size_rows_html() -> str:
    rows: list[str] = []
    for key, label in trend.METRICS:
        rows.append(
            f'<label class="size-row"><span class="size-name">{html.escape(label)}</span>'
            f'<input type="range" data-size-key="{key}" min="60" max="200" step="5" value="100">'
            f'<span class="size-val" data-size-val="{key}">100%</span></label>'
        )
    return '<div class="size-panel">' + ''.join(rows) + '</div>'


def _show_rows_html() -> str:
    items: list[str] = []
    for key, label in trend.METRICS:
        items.append(
            f'<label class="check"><input type="checkbox" data-show-key="{key}" checked>'
            f'{html.escape(label)}</label>'
        )
    return '<span class="show-panel" id="st-show">' + ''.join(items) + '</span>'


def _style_panel_html() -> str:
    return (
        '<div class="style-panel" id="style-panel" hidden>'
        f'<label>图表类型<select id="st-chart">{_OPTION_HTML["chart"]}</select></label>'
        '<label>主题色<span class="color-wrap"><input type="color" id="st-color" value="#0f6cbd">'
        f'{_swatches_html()}'
        '<button type="button" class="ghost-btn" id="st-color-default">跟随主题</button></span></label>'
        '<label class="check"><input type="checkbox" id="st-grid">网格线</label>'
        '<label class="check"><input type="checkbox" id="st-dots">数据点</label>'
        '<label>卡片圆角<span class="range-wrap"><input type="range" id="st-radius" min="0" max="24" step="1">'
        '<span id="st-radius-val">10 px</span></span></label>'
        f'<label>每行列数<select id="st-columns">{_OPTION_HTML["columns"]}</select></label>'
        f'<label>报告主题<select id="st-theme">{_OPTION_HTML["theme"]}</select></label>'
        f'<span class="field-label">显示指标</span>{_show_rows_html()}'
        '<button type="button" class="ghost-btn" id="st-reset">重置样式</button>'
        f'{_size_rows_html()}'
        '</div>'
    )


def generate_report_html(
    records: Iterable[dict[str, Any]],
    order: Iterable[str] | None = None,
    hidden: Iterable[str] | None = None,
    style: dict[str, Any] | None = None,
) -> str:
    """根据快照列表生成完整 HTML 报告字符串。

    Args:
        records: 快照列表。
        order: 指标展示顺序（缺省用默认顺序，缺失指标自动补在末尾）。
        hidden: 默认隐藏的指标（页面里点「显示」可恢复）。
        style: 外观样式（见 ``trend.DEFAULT_STYLE``），缺省用默认样式。
    """
    record_list = [item for item in records if isinstance(item, dict)]
    order_keys = trend.normalize_order(order)
    hidden_list = trend.normalize_hidden(hidden)
    hidden_set = set(hidden_list)
    style_dict = trend.normalize_style(style)
    chart_type = style_dict['chart']
    radius = style_dict['radius']
    columns = style_dict['columns']
    days = int(style_dict['days'])
    sizes = style_dict['sizes']
    theme = style_dict['theme']
    custom_color = style_dict['color']

    series_by_key = {
        key: trend.recent_series(trend.daily_series(record_list, key), days)[-MAX_REPORT_POINTS:]
        for key in order_keys
    }

    all_days = sorted({
        str(item.get('day') or str(item.get('time', ''))[:10])
        for item in record_list
        if item.get('day') or item.get('time')
    })
    latest_stamp = max(
        (str(item.get('time', '')) for item in record_list),
        default='',
    )
    if all_days:
        meta = (
            f'数据更新至 {html.escape(latest_stamp or all_days[-1])} · '
            f'共 {len(all_days)} 天有记录（{html.escape(all_days[0])} ~ {html.escape(all_days[-1])}）'
        )
    else:
        meta = '还没有快照记录，运行一次「账号资产记录」后这里会出现趋势。'

    cards = ''.join(
        _summary_card(key, series_by_key[key], key in hidden_set)
        for key in order_keys
    )
    chart_sections = ''.join(
        _chart_section(
            key,
            series_by_key[key],
            key in hidden_set,
            chart_type,
            float(sizes.get(key, trend.SIZE_DEFAULT)),
        )
        for key in order_keys
    )

    embedded_order = json.dumps(order_keys, ensure_ascii=False)
    embedded_hidden = json.dumps(
        [key for key in order_keys if key in hidden_set],
        ensure_ascii=False,
    )
    embedded_labels = json.dumps(_METRIC_LABELS, ensure_ascii=False)
    embedded_style = json.dumps(style_dict, ensure_ascii=False)

    body_classes: list[str] = []
    if not style_dict['dots']:
        body_classes.append('no-dots')
    if not style_dict['grid']:
        body_classes.append('no-grid')
    body_class_attr = f' class="{" ".join(body_classes)}"' if body_classes else ''
    html_style_attr = f' style="--line: {custom_color}"' if custom_color else ''

    generated_at = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}"{html_style_attr}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>绝区零 · 账号资产趋势</title>
<style>
:root {{
  color-scheme: light dark; --radius: {radius}px; --line: var(--line-default);
}}
:root, :root[data-theme="light"] {{
  --bg: #f4f5f7; --card: #ffffff; --border: #e2e4e8; --text: #1f2328;
  --muted: #6b7280; --grid: #e7e9ec; --line-default: #0f6cbd;
  --up: #cf222e; --down: #1a7f37;
}}
:root[data-theme="dark"] {{
  --bg: #141414; --card: #1f1f1f; --border: #343434; --text: #ececec;
  --muted: #9d9d9d; --grid: #2f2f2f; --line-default: #60cdff;
  --up: #ff6b6b; --down: #3fb950;
}}
@media (prefers-color-scheme: dark) {{
  :root[data-theme="auto"] {{
    --bg: #141414; --card: #1f1f1f; --border: #343434; --text: #ececec;
    --muted: #9d9d9d; --grid: #2f2f2f; --line-default: #60cdff;
    --up: #ff6b6b; --down: #3fb950;
  }}
}}
* {{ box-sizing: border-box; }}
[hidden] {{ display: none !important; }}
body {{
  margin: 0; padding: 28px 16px 40px; background: var(--bg); color: var(--text);
  font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
}}
.wrap {{ max-width: 1020px; margin: 0 auto; }}
h1 {{ margin: 0 0 6px; font-size: 24px; font-weight: 650; }}
.meta {{ margin: 0 0 14px; color: var(--muted); font-size: 13px; }}
.is-hidden {{ display: none !important; }}
.order-bar {{
  display: flex; align-items: center; gap: 10px; margin: 0 0 12px;
  color: var(--muted); font-size: 12px;
}}
.ghost-btn {{
  border: 1px solid var(--border); background: var(--card); color: var(--text);
  border-radius: 999px; padding: 4px 12px; font-size: 12px; cursor: pointer;
}}
.ghost-btn:hover {{ border-color: var(--line); color: var(--line); }}
#reset-prefs {{ margin-left: auto; }}
.style-panel {{
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px;
  margin: 0 0 12px; padding: 12px 14px; background: var(--card);
  border: 1px solid var(--border); border-radius: var(--radius);
  color: var(--muted); font-size: 12px;
}}
.style-panel label {{ display: inline-flex; align-items: center; gap: 6px; color: var(--muted); }}
.style-panel select, .style-panel input[type="color"] {{
  font: inherit; color: var(--text); background: var(--card);
  border: 1px solid var(--border); border-radius: 6px; padding: 2px 6px;
}}
.style-panel input[type="color"] {{ width: 34px; height: 24px; padding: 1px; cursor: pointer; }}
.style-panel input[type="range"] {{ width: 110px; accent-color: var(--line); }}
.style-panel input[type="checkbox"] {{ accent-color: var(--line); }}
.color-wrap, .range-wrap {{ display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.swatches {{ display: inline-flex; flex-wrap: wrap; gap: 5px; align-items: center; }}
.swatch {{
  width: 18px; height: 18px; border-radius: 50%; padding: 0; cursor: pointer;
  border: 2px solid transparent; box-shadow: 0 0 0 1px var(--border);
}}
.swatch:hover {{ transform: scale(1.12); }}
.swatch.active {{ box-shadow: 0 0 0 2px var(--text); }}
.field-label {{ color: var(--muted); }}
.show-panel {{ display: inline-flex; flex-wrap: wrap; gap: 4px 12px; align-items: center; }}
.size-panel {{ flex: 1 1 100%; display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 6px 18px; padding-top: 4px; border-top: 1px dashed var(--border);
}}
.size-row {{ display: inline-flex; align-items: center; gap: 8px; color: var(--muted); }}
.size-name {{ min-width: 78px; }}
.size-row input[type="range"] {{ flex: 1 1 auto; min-width: 60px; }}
.size-val {{ min-width: 40px; text-align: right; font-variant-numeric: tabular-nums; }}
#st-radius-val {{ min-width: 40px; font-variant-numeric: tabular-nums; }}
.hidden-bar {{
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  margin: 0 0 12px; color: var(--muted); font-size: 12px;
}}
.hidden-chip {{
  border: 1px dashed var(--border); background: var(--card); color: var(--text);
  border-radius: 999px; padding: 4px 12px; font-size: 12px; cursor: pointer;
}}
.hidden-chip:hover {{ border-color: var(--line); color: var(--line); }}
.cards {{
  display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
  gap: 12px; margin-bottom: 18px;
}}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 14px 16px;
}}
.card-label {{ color: var(--muted); font-size: 12px; }}
.card-value {{ font-size: 24px; font-weight: 650; margin: 6px 0 2px; font-variant-numeric: tabular-nums; }}
.card-delta {{ font-size: 12px; }}
.card-delta.up, .chart-delta.up {{ color: var(--up); }}
.card-delta.down, .chart-delta.down {{ color: var(--down); }}
.card-delta.flat, .chart-delta.flat {{ color: var(--muted); }}
.card-day {{ color: var(--muted); font-size: 11px; margin-top: 4px; }}
.charts {{
  display: flex; flex-wrap: wrap; align-items: flex-start; gap: 14px;
  --unit: 320px; --gap: 14px;
}}
.chart-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 12px 14px 8px; display: flex; flex-direction: column;
  flex: 0 0 auto; min-width: 0; overflow: hidden;
  width: min(calc(var(--unit) * var(--scale, 1)), 100%);
  aspect-ratio: 1 / 1; height: auto;
  transition: box-shadow .15s, opacity .15s;
}}
.chart-card.dragging {{ opacity: .45; box-shadow: 0 0 0 2px var(--line) inset; }}
.chart-head {{ display: flex; align-items: center; gap: 6px; }}
.chart-summary {{ display: flex; align-items: baseline; gap: 8px; margin-top: 2px; }}
.chart-readout {{ font-size: 12px; color: var(--muted); margin-top: 2px; min-height: 16px; font-variant-numeric: tabular-nums; }}
.drag-handle {{
  cursor: grab; color: var(--muted); font-size: 15px; line-height: 1;
  padding: 2px 4px; border-radius: 4px; user-select: none;
}}
.drag-handle:hover {{ background: var(--grid); color: var(--text); }}
.drag-handle:active {{ cursor: grabbing; }}
.chart-title {{ font-size: 15px; font-weight: 600; }}
.chart-hide {{
  margin-left: auto; border: 1px solid transparent; background: transparent;
  color: var(--muted); font-size: 12px; border-radius: 999px;
  padding: 2px 8px; cursor: pointer;
}}
.chart-hide:hover {{ border-color: var(--border); color: var(--text); background: var(--grid); }}
.chart-latest {{ font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }}
.chart-delta {{ font-size: 12px; }}
.chart-variants {{ flex: 1 1 auto; min-height: 0; display: flex; margin-top: 4px; }}
.chart-variant {{ display: none; width: 100%; height: 100%; min-height: 0; }}
.chart-variants[data-chart="area"] .chart-variant[data-variant="line"],
.chart-variants[data-chart="line"] .chart-variant[data-variant="line"],
.chart-variants[data-chart="bar"] .chart-variant[data-variant="bar"] {{ display: block; }}
.chart-variants[data-chart="line"] .area-fill {{ display: none; }}
.chart-card svg {{ width: 100%; height: 100%; display: block; }}
.chart-card svg text {{ font-family: inherit; }}
.axis {{ fill: var(--muted); font-size: 12px; }}
.latest {{ fill: var(--text); font-size: 13px; font-weight: 600; }}
.line {{ fill: none; stroke: var(--line); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }}
.bar {{ fill: var(--line); opacity: .82; }}
.dot {{ fill: var(--line); stroke: var(--card); stroke-width: 1.2; }}
.pt {{ cursor: pointer; }}
.pt .hit {{ fill: transparent; }}
.pt:hover .dot {{ r: 4.6px; }}
.pt.selected .dot {{ fill: var(--text); stroke-width: 2; r: 5.4px; display: inline; }}
.no-dots .dot {{ display: none; }}
.grid {{ stroke: var(--grid); stroke-width: 1; stroke-dasharray: 3 4; }}
.axis-line {{ stroke: var(--border); stroke-width: 1; }}
.no-grid .grid {{ display: none; }}
.details {{
  margin-top: 18px; background: var(--card); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 12px 16px;
}}
.details summary {{ cursor: pointer; font-size: 14px; font-weight: 600; }}
.table-wrap {{ overflow-x: auto; margin-top: 10px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }}
th, td {{ padding: 7px 10px; text-align: right; border-bottom: 1px solid var(--border); white-space: nowrap; }}
th:first-child, td:first-child {{ text-align: left; }}
th {{ color: var(--muted); font-weight: 500; }}
td.time {{ color: var(--muted); }}
.empty {{ color: var(--muted); font-size: 12px; }}
footer {{ margin-top: 22px; color: var(--muted); font-size: 12px; text-align: center; }}
</style>
</head>
<body{body_class_attr}>
<div class="wrap">
  <h1>绝区零 · 账号资产趋势</h1>
  <p class="meta">{meta}</p>
  <div class="order-bar">
    <span>拖动图表卡片左上角的 ⠿ 可调整顺序；点卡片上的「隐藏」或在「样式」里取消勾选可收起指标；点「样式」可自定义外观；改动会记在这个浏览器里。</span>
    <button type="button" class="ghost-btn" id="toggle-style">样式</button>
    <button type="button" class="ghost-btn" id="reset-prefs" hidden>恢复默认</button>
  </div>
  {_style_panel_html()}
  <div class="hidden-bar" id="hidden-bar" hidden></div>
  <section class="cards">{cards}</section>
  <section class="charts" data-cols="{columns}">{chart_sections}</section>
  {_table_html(record_list)}
  <footer>由 zzz-account-record 生成 · {generated_at} · 数据来源 snapshots.json（同一天只取最后一次有效值）</footer>
</div>
<script>
(function () {{
  var LABELS = {embedded_labels};
  var DEFAULT_ORDER = {embedded_order};
  var DEFAULT_HIDDEN = {embedded_hidden};
  var DEFAULT_STYLE = {embedded_style};
  var STORAGE_KEY = '{STORAGE_KEY}';
  var chartsEl = document.querySelector('.charts');
  var cardsEl = document.querySelector('.cards');
  var hiddenBar = document.getElementById('hidden-bar');
  var resetBtn = document.getElementById('reset-prefs');
  var stylePanel = document.getElementById('style-panel');
  var toggleStyleBtn = document.getElementById('toggle-style');
  var stChart = document.getElementById('st-chart');
  var stColor = document.getElementById('st-color');
  var stColorDefault = document.getElementById('st-color-default');
  var stSwatches = document.querySelectorAll('#st-swatches .swatch');
  var stGrid = document.getElementById('st-grid');
  var stDots = document.getElementById('st-dots');
  var stRadius = document.getElementById('st-radius');
  var stRadiusVal = document.getElementById('st-radius-val');
  var stColumns = document.getElementById('st-columns');
  var stTheme = document.getElementById('st-theme');
  var stReset = document.getElementById('st-reset');
  var sizeInputs = document.querySelectorAll('.size-panel input[data-size-key]');
  var sizeVals = document.querySelectorAll('.size-panel [data-size-val]');
  var showInputs = document.querySelectorAll('#st-show input[data-show-key]');
  var dragItem = null;

  function children(container) {{
    return Array.prototype.filter.call(container.children, function (el) {{
      return el.dataset && el.dataset.key;
    }});
  }}
  function panelEl(container, key) {{
    return container.querySelector('[data-key="' + key + '"]');
  }}
  function normalizeOrder(order) {{
    var result = [];
    if (Array.isArray(order)) {{
      order.forEach(function (key) {{
        if (Object.prototype.hasOwnProperty.call(LABELS, key) && result.indexOf(key) < 0) result.push(key);
      }});
    }}
    DEFAULT_ORDER.forEach(function (key) {{ if (result.indexOf(key) < 0) result.push(key); }});
    return result;
  }}
  function normalizeHidden(hidden) {{
    var result = [];
    if (Array.isArray(hidden)) {{
      hidden.forEach(function (key) {{
        if (Object.prototype.hasOwnProperty.call(LABELS, key) && result.indexOf(key) < 0) result.push(key);
      }});
    }}
    return result;
  }}
  function normalizeColor(value) {{
    return (typeof value === 'string' && /^#[0-9a-fA-F]{{6}}$/.test(value)) ? value.toLowerCase() : '';
  }}
  function normalizeStyle(style) {{
    var src = (style && typeof style === 'object') ? style : {{}};
    var result = {{}};
    result.chart = ['area', 'line', 'bar'].indexOf(src.chart) >= 0 ? src.chart : DEFAULT_STYLE.chart;
    result.color = normalizeColor(src.color);
    result.grid = typeof src.grid === 'boolean' ? src.grid : DEFAULT_STYLE.grid;
    result.dots = typeof src.dots === 'boolean' ? src.dots : DEFAULT_STYLE.dots;
    var radius = Number(src.radius);
    result.radius = isFinite(radius) ? Math.max(0, Math.min(24, Math.round(radius))) : DEFAULT_STYLE.radius;
    var columns = Number(src.columns);
    result.columns = [0, 1, 2, 3, 4].indexOf(columns) >= 0 ? columns : DEFAULT_STYLE.columns;
    var days = Number(src.days);
    result.days = src.days !== undefined && [7, 14, 30, 60, 90, 120, 180, 365, 0].indexOf(days) >= 0
      ? days : DEFAULT_STYLE.days;
    result.sizes = {{}};
    DEFAULT_ORDER.forEach(function (key) {{
      var fallback = (DEFAULT_STYLE.sizes && typeof DEFAULT_STYLE.sizes[key] === 'number')
        ? DEFAULT_STYLE.sizes[key] : 1;
      var raw = (src.sizes && typeof src.sizes === 'object') ? Number(src.sizes[key]) : NaN;
      result.sizes[key] = isFinite(raw) ? Math.max(0.6, Math.min(2, Math.round(raw * 100) / 100)) : fallback;
    }});
    result.theme = ['auto', 'light', 'dark'].indexOf(src.theme) >= 0 ? src.theme : DEFAULT_STYLE.theme;
    return result;
  }}
  function defaultState() {{
    return {{ order: DEFAULT_ORDER.slice(), hidden: DEFAULT_HIDDEN.slice(), style: normalizeStyle(DEFAULT_STYLE) }};
  }}
  function loadState() {{
    try {{
      var raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {{
        var parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {{
          return {{
            order: normalizeOrder(parsed.order),
            hidden: normalizeHidden(parsed.hidden),
            style: normalizeStyle(parsed.style)
          }};
        }}
      }}
    }} catch (e) {{}}
    return defaultState();
  }}
  var state = loadState();
  function saveState() {{
    try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); }} catch (e) {{}}
  }}

  function renderHiddenBar() {{
    hiddenBar.textContent = '';
    var hiddenKeys = state.order.filter(function (key) {{
      return state.hidden.indexOf(key) >= 0;
    }});
    hiddenBar.hidden = hiddenKeys.length === 0;
    if (!hiddenKeys.length) return;
    var label = document.createElement('span');
    label.textContent = '已隐藏：';
    hiddenBar.appendChild(label);
    hiddenKeys.forEach(function (key) {{
      var chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'hidden-chip';
      chip.textContent = '显示「' + LABELS[key] + '」';
      chip.addEventListener('click', function () {{
        state.hidden = state.hidden.filter(function (k) {{ return k !== key; }});
        applyState();
        saveState();
      }});
      hiddenBar.appendChild(chip);
    }});
  }}

  function updateReset() {{
    var changed = JSON.stringify(state) !== JSON.stringify(defaultState());
    resetBtn.hidden = !changed;
  }}

  function syncStyleControls() {{
    var style = state.style;
    stChart.value = style.chart;
    stGrid.checked = style.grid;
    stDots.checked = style.dots;
    stRadius.value = String(style.radius);
    stRadiusVal.textContent = style.radius + ' px';
    stColumns.value = String(style.columns);
    stTheme.value = style.theme;
    if (style.color) {{
      stColor.value = style.color;
    }} else {{
      var fallback = getComputedStyle(document.documentElement).getPropertyValue('--line-default').trim();
      stColor.value = /^#[0-9a-fA-F]{{6}}$/.test(fallback) ? fallback : '#0f6cbd';
    }}
    Array.prototype.forEach.call(stSwatches, function (btn) {{
      btn.classList.toggle('active', !!style.color && btn.dataset.color === style.color);
    }});
    Array.prototype.forEach.call(sizeInputs, function (input) {{
      var key = input.dataset.sizeKey;
      var pct = Math.round((Number(style.sizes[key]) || 1) * 100);
      input.value = String(pct);
    }});
    Array.prototype.forEach.call(sizeVals, function (el) {{
      var key = el.dataset.sizeVal;
      el.textContent = Math.round((Number(style.sizes[key]) || 1) * 100) + '%';
    }});
    Array.prototype.forEach.call(showInputs, function (input) {{
      input.checked = state.hidden.indexOf(input.dataset.showKey) < 0;
    }});
  }}

  function layoutCharts() {{
    var gap = 14;
    var width = chartsEl.clientWidth;
    if (!width) return;
    var visible = state.order.filter(function (key) {{
      return state.hidden.indexOf(key) < 0 && panelEl(chartsEl, key);
    }}).length || 1;
    var cols = Number(state.style.columns) || 0;
    if (cols > 0) {{
      cols = Math.min(cols, visible);
    }} else {{
      cols = Math.max(1, Math.floor((width + gap) / (300 + gap)));
      cols = Math.min(cols, visible);
    }}
    var unit = (width - gap * (cols - 1)) / cols;
    chartsEl.style.setProperty('--unit', Math.max(120, unit).toFixed(2) + 'px');
  }}

  function applyStyle() {{
    var style = state.style;
    var root = document.documentElement;
    root.dataset.theme = style.theme;
    root.style.colorScheme = style.theme === 'auto' ? 'light dark' : style.theme;
    if (style.color) {{
      root.style.setProperty('--line', style.color);
    }} else {{
      root.style.removeProperty('--line');
    }}
    root.style.setProperty('--radius', style.radius + 'px');
    document.body.classList.toggle('no-dots', !style.dots);
    document.body.classList.toggle('no-grid', !style.grid);
    chartsEl.dataset.cols = String(style.columns);
    Array.prototype.forEach.call(document.querySelectorAll('.chart-variants'), function (el) {{
      el.dataset.chart = style.chart;
    }});
    Array.prototype.forEach.call(document.querySelectorAll('.chart-card'), function (card) {{
      var key = card.dataset.key;
      var scale = Number(style.sizes[key]) || 1;
      card.style.setProperty('--scale', String(scale));
    }});
    layoutCharts();
    syncStyleControls();
    updateReset();
  }}

  function applyState() {{
    state.order.forEach(function (key) {{
      var card = panelEl(cardsEl, key);
      if (card) cardsEl.appendChild(card);
      var tile = panelEl(chartsEl, key);
      if (tile) chartsEl.appendChild(tile);
    }});
    state.order.forEach(function (key) {{
      var hidden = state.hidden.indexOf(key) >= 0;
      [cardsEl, chartsEl].forEach(function (container) {{
        var el = panelEl(container, key);
        if (el) el.classList.toggle('is-hidden', hidden);
      }});
    }});
    renderHiddenBar();
    applyStyle();
  }}

  Array.prototype.forEach.call(document.querySelectorAll('.chart-hide'), function (btn) {{
    btn.addEventListener('click', function () {{
      var card = btn.closest('.chart-card');
      if (!card) return;
      var key = card.dataset.key;
      if (state.hidden.indexOf(key) < 0) state.hidden.push(key);
      applyState();
      saveState();
    }});
  }});

  resetBtn.addEventListener('click', function () {{
    state = defaultState();
    applyState();
    try {{ localStorage.removeItem(STORAGE_KEY); }} catch (e) {{}}
  }});

  toggleStyleBtn.addEventListener('click', function () {{
    stylePanel.hidden = !stylePanel.hidden;
  }});

  stChart.addEventListener('change', function () {{
    state.style.chart = stChart.value;
    applyStyle();
    saveState();
  }});
  stColor.addEventListener('input', function () {{
    var color = normalizeColor(stColor.value);
    if (color) {{
      state.style.color = color;
      applyStyle();
      saveState();
    }}
  }});
  stColorDefault.addEventListener('click', function () {{
    state.style.color = '';
    applyStyle();
    saveState();
  }});
  Array.prototype.forEach.call(stSwatches, function (btn) {{
    btn.addEventListener('click', function () {{
      var color = normalizeColor(btn.dataset.color);
      if (!color) return;
      state.style.color = color;
      applyStyle();
      saveState();
    }});
  }});
  stGrid.addEventListener('change', function () {{
    state.style.grid = stGrid.checked;
    applyStyle();
    saveState();
  }});
  stDots.addEventListener('change', function () {{
    state.style.dots = stDots.checked;
    applyStyle();
    saveState();
  }});
  stRadius.addEventListener('input', function () {{
    state.style.radius = Math.max(0, Math.min(24, Number(stRadius.value) || 0));
    applyStyle();
    saveState();
  }});
  stColumns.addEventListener('change', function () {{
    state.style.columns = Number(stColumns.value) || 0;
    applyStyle();
    saveState();
  }});
  stTheme.addEventListener('change', function () {{
    state.style.theme = stTheme.value;
    applyStyle();
    saveState();
  }});
  stReset.addEventListener('click', function () {{
    state.style = normalizeStyle(DEFAULT_STYLE);
    applyStyle();
    saveState();
  }});
  Array.prototype.forEach.call(sizeInputs, function (input) {{
    input.addEventListener('input', function () {{
      var key = input.dataset.sizeKey;
      state.style.sizes[key] = Math.max(0.6, Math.min(2, Math.round(Number(input.value)) / 100));
      applyStyle();
      saveState();
    }});
  }});
  Array.prototype.forEach.call(showInputs, function (input) {{
    input.addEventListener('change', function () {{
      var key = input.dataset.showKey;
      if (input.checked) {{
        state.hidden = state.hidden.filter(function (k) {{ return k !== key; }});
      }} else if (state.hidden.indexOf(key) < 0) {{
        state.hidden.push(key);
      }}
      applyState();
      saveState();
    }});
  }});
  window.addEventListener('resize', layoutCharts);

  Array.prototype.forEach.call(document.querySelectorAll('.chart-card'), function (card) {{
    var handle = card.querySelector('.drag-handle');
    if (!handle) return;
    handle.addEventListener('mousedown', function () {{
      card.setAttribute('draggable', 'true');
    }});
    handle.addEventListener('mouseup', function () {{
      if (!dragItem) card.removeAttribute('draggable');
    }});
  }});

  function insertTarget(x, y) {{
    var els = children(chartsEl).filter(function (el) {{ return el !== dragItem; }});
    var best = null, bestDist = Infinity, after = false;
    els.forEach(function (el) {{
      var r = el.getBoundingClientRect();
      var cx = r.left + r.width / 2;
      var cy = r.top + r.height / 2;
      var dx = x - cx, dy = y - cy;
      var dist = dx * dx + dy * dy;
      if (dist < bestDist) {{
        bestDist = dist;
        best = el;
        after = (y > cy) || (Math.abs(y - cy) <= r.height / 3 && x > cx);
      }}
    }});
    return {{ el: best, after: after }};
  }}

  chartsEl.addEventListener('dragstart', function (ev) {{
    var card = ev.target.closest ? ev.target.closest('.chart-card') : null;
    if (!card) return;
    dragItem = card;
    card.classList.add('dragging');
    ev.dataTransfer.effectAllowed = 'move';
    try {{ ev.dataTransfer.setData('text/plain', card.dataset.key); }} catch (e) {{}}
  }});

  chartsEl.addEventListener('dragover', function (ev) {{
    if (!dragItem) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'move';
    var target = insertTarget(ev.clientX, ev.clientY);
    if (!target.el) return;
    if (target.after) {{
      if (target.el.nextElementSibling !== dragItem) {{
        chartsEl.insertBefore(dragItem, target.el.nextElementSibling);
      }}
    }} else if (target.el.previousElementSibling !== dragItem) {{
      chartsEl.insertBefore(dragItem, target.el);
    }}
  }});

  chartsEl.addEventListener('drop', function (ev) {{
    if (dragItem) ev.preventDefault();
  }});

  chartsEl.addEventListener('dragend', function (ev) {{
    var card = ev.target.closest ? ev.target.closest('.chart-card') : null;
    if (card) {{
      card.classList.remove('dragging');
      card.removeAttribute('draggable');
    }}
    if (!dragItem) return;
    dragItem = null;
    state.order = children(chartsEl).map(function (el) {{ return el.dataset.key; }});
    applyState();
    saveState();
  }});

  // 圆点点击读数（折线/柱状两套图各自绑定）
  Array.prototype.forEach.call(document.querySelectorAll('.chart-card'), function (card) {{
    var readout = card.querySelector('.chart-readout');
    if (!readout) return;
    Array.prototype.forEach.call(card.querySelectorAll('svg'), function (svg) {{
      svg.addEventListener('click', function (ev) {{
        var pt = ev.target.closest('.pt');
        if (!pt) return;
        Array.prototype.forEach.call(card.querySelectorAll('.pt.selected'), function (el) {{ el.classList.remove('selected'); }});
        pt.classList.add('selected');
        var value = Number(pt.dataset.value);
        readout.textContent = pt.dataset.day + '：' + value.toLocaleString('zh-CN');
      }});
    }});
  }});

  applyState();
}})();
</script>
</body>
</html>
"""


def write_report(ctx) -> Path | None:
    """读取当前账号的快照与展示偏好并写出 trend.html；失败返回 None（不抛异常打断主流程）。"""
    from one_dragon.utils.log_utils import log

    from . import history

    try:
        records = history.load_snapshots(ctx)
        order, hidden = prefs.load_prefs(ctx)
        style = prefs.load_style(ctx)
        html_text = generate_report_html(records, order, hidden, style)
        path = ctx.get_plugin_data_dir(APP_ID) / REPORT_FILE_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_text, encoding='utf-8')
        return path
    except Exception:
        log.error('资产趋势：生成 HTML 报告失败', exc_info=True)
        return None
