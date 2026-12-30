"""趋势页与离线报告的展示偏好（指标顺序、隐藏哪些指标）。

存在插件数据目录 ``plugin_data/account_record/trend_prefs.json``：

``{"order": ["pulls", "film", ...], "hidden": ["tape"]}``

文件缺失、损坏或含未知键时由 ``trend.normalize_order`` / ``trend.normalize_hidden`` 兜底。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from one_dragon.utils.log_utils import log

from . import trend
from .const import APP_ID

PREF_FILE_NAME: str = 'trend_prefs.json'


class PluginDataCtx(Protocol):
    """只用到「拿插件数据目录」这一个能力。"""

    def get_plugin_data_dir(self, app_id: str) -> Path: ...


def _pref_file(ctx: PluginDataCtx) -> Path:
    return ctx.get_plugin_data_dir(APP_ID) / PREF_FILE_NAME


def load_prefs(ctx: PluginDataCtx) -> tuple[list[str], list[str]]:
    """读取 (指标顺序, 隐藏指标列表)；缺失或损坏时返回默认值。"""
    path = _pref_file(ctx)
    if not path.is_file():
        return list(trend.DEFAULT_ORDER), []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        log.warning('趋势偏好文件读取失败，按默认值处理: %s', path, exc_info=True)
        return list(trend.DEFAULT_ORDER), []
    if not isinstance(data, dict):
        return list(trend.DEFAULT_ORDER), []
    order = trend.normalize_order(data.get('order'))
    hidden = trend.normalize_hidden(data.get('hidden'))
    return order, hidden


def save_prefs(ctx: PluginDataCtx, order: object, hidden: object) -> tuple[list[str], list[str]]:
    """保存整理后的顺序与隐藏项，返回实际落盘的值。"""
    normalized_order = trend.normalize_order(order)
    normalized_hidden = trend.normalize_hidden(hidden)
    path = _pref_file(ctx)
    payload = {'order': normalized_order, 'hidden': normalized_hidden}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError:
        log.error('趋势偏好写入失败: %s', path, exc_info=True)
    return normalized_order, normalized_hidden
