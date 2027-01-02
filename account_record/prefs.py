"""趋势页与离线报告的展示偏好（指标顺序、隐藏指标、外观样式）。

存在插件数据目录 ``plugin_data/account_record/trend_prefs.json``：

``{"order": ["pulls", "film", ...], "hidden": ["tape"], "style": {"chart": "area", ...}}``

文件缺失、损坏或含未知键时由 ``trend.normalize_order`` / ``trend.normalize_hidden`` /
``trend.normalize_style`` 兜底；未知的旧字段原样忽略。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from one_dragon.utils.log_utils import log

from . import trend
from .const import APP_ID

PREF_FILE_NAME: str = 'trend_prefs.json'


class PluginDataCtx(Protocol):
    """只用到「拿插件数据目录」这一个能力。"""

    def get_plugin_data_dir(self, app_id: str) -> Path: ...


def _pref_file(ctx: PluginDataCtx) -> Path:
    return ctx.get_plugin_data_dir(APP_ID) / PREF_FILE_NAME


def _read_raw(ctx: PluginDataCtx) -> dict[str, Any]:
    path = _pref_file(ctx)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        log.warning('趋势偏好文件读取失败，按默认值处理: %s', path, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def _write_raw(ctx: PluginDataCtx, data: dict[str, Any]) -> None:
    path = _pref_file(ctx)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError:
        log.error('趋势偏好写入失败: %s', path, exc_info=True)


def load_prefs(ctx: PluginDataCtx) -> tuple[list[str], list[str]]:
    """读取 (指标顺序, 隐藏指标列表)；缺失或损坏时返回默认值。"""
    data = _read_raw(ctx)
    return trend.normalize_order(data.get('order')), trend.normalize_hidden(data.get('hidden'))


def save_prefs(ctx: PluginDataCtx, order: object, hidden: object) -> tuple[list[str], list[str]]:
    """保存整理后的顺序与隐藏项（保留已存的样式），返回实际落盘的值。"""
    normalized_order = trend.normalize_order(order)
    normalized_hidden = trend.normalize_hidden(hidden)
    data = _read_raw(ctx)
    data['order'] = normalized_order
    data['hidden'] = normalized_hidden
    data.setdefault('style', trend.normalize_style(data.get('style')))
    _write_raw(ctx, data)
    return normalized_order, normalized_hidden


def load_style(ctx: PluginDataCtx) -> dict[str, Any]:
    """读取外观样式，缺失或损坏的字段用默认值补齐。"""
    return trend.normalize_style(_read_raw(ctx).get('style'))


def save_style(ctx: PluginDataCtx, style: object) -> dict[str, Any]:
    """保存整理后的样式（保留已存的顺序与显隐），返回实际落盘的值。"""
    normalized = trend.normalize_style(style)
    data = _read_raw(ctx)
    data['order'] = trend.normalize_order(data.get('order'))
    data['hidden'] = trend.normalize_hidden(data.get('hidden'))
    data['style'] = normalized
    _write_raw(ctx, data)
    return normalized


def load_sidebar_enabled(ctx: PluginDataCtx) -> bool:
    """读取是否挂载侧栏「资产趋势」入口，默认开启以兼容既有行为。"""
    value = _read_raw(ctx).get('sidebar_enabled', True)
    return True if value is None else bool(value)


def save_sidebar_enabled(ctx: PluginDataCtx, enabled: bool) -> bool:
    """保存侧栏「资产趋势」入口开关（保留既有偏好字段）。"""
    flag = bool(enabled)
    data = _read_raw(ctx)
    data['order'] = trend.normalize_order(data.get('order'))
    data['hidden'] = trend.normalize_hidden(data.get('hidden'))
    data.setdefault('style', trend.normalize_style(data.get('style')))
    data['sidebar_enabled'] = flag
    _write_raw(ctx, data)
    return flag
