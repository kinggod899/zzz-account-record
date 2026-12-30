"""资产趋势的离线 HTML 报告。

生成一份自包含的 ``trend.html``：不依赖网络、不引外部脚本，内嵌 CSS 与 SVG，
深色/浅色主题随系统切换。默认落在插件数据目录 ``plugin_data/account_record/trend.html``，
每次记录完自动重写；侧栏「资产趋势」页的「打开趋势报告」按钮会重新生成并用默认浏览器打开。
"""

from __future__ import annotations

import datetime
import html
import math
from pathlib import Path
from typing import Any, Iterable

from . import trend
from .const import APP_ID

REPORT_FILE_NAME: str = 'trend.html'
MAX_TABLE_ROWS: int = 20
MAX_REPORT_POINTS: int = 120

TABLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ('dinny', '丁尼'),
    ('film', '菲林'),
    ('tape', '母带'),
    ('pulls', '可抽次数'),
    ('monthly_days', '月卡剩余天数'),
)

_METRIC_LABELS: dict[str, str] = {
    'pulls': '可抽次数',
    'film': '菲林',
    'tape': '母带',
    'dinny': '丁尼',
    'monthly_days': '月卡剩余天数',
}

_CHART_W: int = 960
_CHART_H: int = 340
_PAD_LEFT: int = 78
_PAD_RIGHT: int = 26
_PAD_TOP: int = 28
_PAD_BOTTOM: int = 44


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
    raw = (high - low) / 5
    magnitude = 10 ** math.floor(math.log10(raw))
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


def _svg_chart(items: list[tuple[str, int]], key: str) -> str:
    """把一个指标的按日序列画成内联 SVG 折线图。"""
    width, height = _CHART_W, _CHART_H
    left = _PAD_LEFT
    right = width - _PAD_RIGHT
    top = _PAD_TOP
    bottom = height - _PAD_BOTTOM
    plot_w = right - left
    plot_h = bottom - top

    if not items:
        return (
            f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="暂无数据">'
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
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(_METRIC_LABELS.get(key, key))}趋势">'
    ]

    # 网格与 Y 轴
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
    max_labels = max(2, int(plot_w // 72))
    if count <= max_labels:
        label_indices = list(range(count))
    else:
        step = (count - 1) / (max_labels - 1)
        label_indices = sorted({int(round(step * i)) for i in range(max_labels)})
    for index in label_indices:
        day = items[index][0]
        short = day[5:] if len(day) >= 10 else day
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{bottom + 24}" text-anchor="middle" class="axis">'
            f'{html.escape(short)}</text>'
        )

    coords = [(x_at(i), y_at(value)) for i, (_, value) in enumerate(items)]

    if count >= 2:
        points = ' '.join(f'{x:.1f},{y:.1f}' for x, y in coords)
        area = f'{coords[0][0]:.1f},{bottom} {points} {coords[-1][0]:.1f},{bottom}'
        parts.append(
            f'<defs><linearGradient id="fill-{key}" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" style="stop-color:var(--line);stop-opacity:.28"/>'
            '<stop offset="1" style="stop-color:var(--line);stop-opacity:0"/>'
            '</linearGradient></defs>'
        )
        parts.append(f'<polygon points="{area}" fill="url(#fill-{key})"/>')
        parts.append(f'<polyline points="{points}" class="line"/>')

    radius = 3.4 if count <= 40 else 2.0
    for index, ((day, value), (x, y)) in enumerate(zip(items, coords)):
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" class="dot">'
            f'<title>{html.escape(day)}：{_fmt_value(value)}</title></circle>'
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


def _summary_card(key: str, series: list[tuple[str, int]]) -> str:
    label = _METRIC_LABELS.get(key, key)
    if not series:
        return (
            f'<div class="card"><div class="card-label">{html.escape(label)}</div>'
            '<div class="card-value">—</div><div class="card-delta flat">暂无记录</div></div>'
        )
    latest_day, latest_value = series[-1]
    delta_html = '<div class="card-delta flat">仅一天记录</div>'
    if len(series) >= 2:
        diff = latest_value - series[-2][1]
        if diff > 0:
            delta_html = f'<div class="card-delta up">较上次 +{_fmt_value(diff)}</div>'
        elif diff < 0:
            delta_html = f'<div class="card-delta down">较上次 {_fmt_value(diff)}</div>'
        else:
            delta_html = '<div class="card-delta flat">较上次 持平</div>'
    return (
        f'<div class="card"><div class="card-label">{html.escape(label)}</div>'
        f'<div class="card-value">{_fmt_value(latest_value)}</div>'
        f'{delta_html}<div class="card-day">{html.escape(latest_day)}</div></div>'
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


def generate_report_html(records: Iterable[dict[str, Any]]) -> str:
    """根据快照列表生成完整 HTML 报告字符串。"""
    record_list = [item for item in records if isinstance(item, dict)]
    series_by_key = {
        key: trend.daily_series(record_list, key)[-MAX_REPORT_POINTS:]
        for key in _METRIC_LABELS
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

    cards = ''.join(_summary_card(key, series_by_key[key]) for key in _METRIC_LABELS)

    inputs: list[str] = []
    labels: list[str] = []
    panels: list[str] = []
    for index, (key, label) in enumerate(_METRIC_LABELS.items()):
        checked = ' checked' if index == 0 else ''
        inputs.append(
            f'<input class="tab-input" type="radio" name="metric" id="tab-{key}"{checked}>'
        )
        labels.append(f'<label class="tab-label" for="tab-{key}">{html.escape(label)}</label>')
        panels.append(f'<section class="panel" id="panel-{key}">{_svg_chart(series_by_key[key], key)}</section>')

    tab_css = '\n'.join(
        f'#tab-{key}:checked ~ .tab-bar label[for="tab-{key}"] {{ background: var(--line); '
        f'border-color: var(--line); color: #fff; }}\n'
        f'#tab-{key}:checked ~ .panels #panel-{key} {{ display: block; }}'
        for key in _METRIC_LABELS
    )

    generated_at = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>绝区零 · 账号资产趋势</title>
<style>
:root {{
  --bg: #f4f5f7; --card: #ffffff; --border: #e2e4e8; --text: #1f2328;
  --muted: #6b7280; --grid: #e7e9ec; --line: #0f6cbd;
  --up: #cf222e; --down: #1a7f37;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #141414; --card: #1f1f1f; --border: #343434; --text: #ececec;
    --muted: #9d9d9d; --grid: #2f2f2f; --line: #60cdff;
    --up: #ff6b6b; --down: #3fb950;
  }}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 28px 16px 40px; background: var(--bg); color: var(--text);
  font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
}}
.wrap {{ max-width: 1020px; margin: 0 auto; }}
h1 {{ margin: 0 0 6px; font-size: 24px; font-weight: 650; }}
.meta {{ margin: 0 0 20px; color: var(--muted); font-size: 13px; }}
.cards {{
  display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
  gap: 12px; margin-bottom: 18px;
}}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px;
}}
.card-label {{ color: var(--muted); font-size: 12px; }}
.card-value {{ font-size: 24px; font-weight: 650; margin: 6px 0 2px; font-variant-numeric: tabular-nums; }}
.card-delta {{ font-size: 12px; }}
.card-delta.up {{ color: var(--up); }}
.card-delta.down {{ color: var(--down); }}
.card-delta.flat {{ color: var(--muted); }}
.card-day {{ color: var(--muted); font-size: 11px; margin-top: 4px; }}
.panel-card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px;
  padding: 16px 16px 12px;
}}
.tab-input {{ position: absolute; opacity: 0; pointer-events: none; }}
.tab-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
.tab-label {{
  cursor: pointer; user-select: none; padding: 6px 14px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--muted); font-size: 13px;
  transition: background .15s, color .15s, border-color .15s;
}}
.tab-label:hover {{ color: var(--text); border-color: var(--line); }}
.panels {{ position: relative; }}
.panel {{ display: none; }}
.panel svg {{ display: block; width: 100%; height: auto; }}
.panel svg text {{ font-family: inherit; }}
.axis {{ fill: var(--muted); font-size: 12px; }}
.latest {{ fill: var(--text); font-size: 13px; font-weight: 600; }}
.line {{ fill: none; stroke: var(--line); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }}
.dot {{ fill: var(--line); stroke: var(--card); stroke-width: 1.2; }}
.grid {{ stroke: var(--grid); stroke-width: 1; stroke-dasharray: 3 4; }}
.axis-line {{ stroke: var(--border); stroke-width: 1; }}
.details {{
  margin-top: 18px; background: var(--card); border: 1px solid var(--border);
  border-radius: 12px; padding: 12px 16px;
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
{tab_css}
</style>
</head>
<body>
<div class="wrap">
  <h1>绝区零 · 账号资产趋势</h1>
  <p class="meta">{meta}</p>
  <section class="cards">{cards}</section>
  <section class="panel-card">
    {''.join(inputs)}
    <div class="tab-bar">{''.join(labels)}</div>
    <div class="panels">{''.join(panels)}</div>
  </section>
  {_table_html(record_list)}
  <footer>由 zzz-account-record 生成 · {generated_at} · 数据来源 snapshots.json（同一天只取最后一次有效值）</footer>
</div>
</body>
</html>
"""


def write_report(ctx) -> Path | None:
    """读取当前账号的快照并写出 trend.html；失败返回 None（不抛异常打断主流程）。"""
    from one_dragon.utils.log_utils import log

    from . import history

    try:
        records = history.load_snapshots(ctx)
        html_text = generate_report_html(records)
        path = ctx.get_plugin_data_dir(APP_ID) / REPORT_FILE_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_text, encoding='utf-8')
        return path
    except Exception:
        log.error('资产趋势：生成 HTML 报告失败', exc_info=True)
        return None
