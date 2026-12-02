"""资产快照的落盘与对比。

## 为什么要留多条，而不是一天一条

一开始按「游戏日」去重，一天只留最后一条。结果同一天跑第二次时：
先读出上一次的记录 → 把它删掉 → 写入新的 → 再查「上一条」时已经找不到，
于是通知里永远写「首次记录，没有可对比的上次」。跑几次就「首次」几次。

现在改为**按运行时刻追加**：每次运行留一条，靠 `time` 排序取上一条。
这样同一天跑两次也能看到变化，跨游戏日的历史也完整保留。

对比只用**比当前这条更早**的那一条；同一次运行反复重试不会和自己比。

文件在插件数据目录 `plugin_data/account_record/` 下，与插件代码放哪无关。
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any, Protocol

from one_dragon.utils.log_utils import log

from .const import APP_ID


class PluginDataCtx(Protocol):
    """只用到「拿插件数据目录」这一个能力，测试里可以用桩对象顶上。"""

    def get_plugin_data_dir(self, app_id: str) -> Path: ...


SNAPSHOT_FILE_NAME: str = 'snapshots.json'
KEEP_RECORDS: int = 500
"""最多保留多少条快照，防止文件无限增长。"""


def _snapshot_file(ctx: PluginDataCtx) -> Path:
    """快照文件路径。"""
    return ctx.get_plugin_data_dir(APP_ID) / SNAPSHOT_FILE_NAME


def load_snapshots(ctx: PluginDataCtx) -> list[dict[str, Any]]:
    """读全部快照，按时间升序；文件缺失或损坏时返回空列表。"""
    path = _snapshot_file(ctx)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        log.warning('资产快照文件读取失败，按空历史处理: %s', path, exc_info=True)
        return []
    if not isinstance(data, list):
        return []
    records = [item for item in data if isinstance(item, dict)]
    records.sort(key=lambda item: str(item.get('time', '')))
    return records


def previous_snapshot(
    ctx: PluginDataCtx,
    current_time: str,
) -> dict[str, Any] | None:
    """取比指定时刻更早的最近一条快照；没有历史时返回 None。

    Args:
        ctx: 一条龙上下文。
        current_time: 本次运行的时刻（`YYYY-MM-DD HH:MM:SS`）。
            只取严格更早的记录，避免同一次运行反复重试时和自己比。
    """
    earlier = [item for item in load_snapshots(ctx) if str(item.get('time', '')) < current_time]
    if not earlier:
        return None
    return earlier[-1]


def save_snapshot(ctx: PluginDataCtx, snapshot: dict[str, Any]) -> None:
    """追加一条快照。

    同一时刻（同一次运行里重试后收尾）已有记录时覆盖它，不重复追加；
    其它情况一律追加，同一天跑多次就有多条。
    """
    stamp = str(snapshot.get('time', ''))
    if not stamp:
        log.warning('资产快照缺少时间，跳过写入')
        return

    records = [item for item in load_snapshots(ctx) if str(item.get('time', '')) != stamp]
    records.append(snapshot)
    records.sort(key=lambda item: str(item.get('time', '')))
    records = records[-KEEP_RECORDS:]

    path = _snapshot_file(ctx)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
    except OSError:
        log.error('资产快照写入失败: %s', path, exc_info=True)


def format_delta(current: int | None, previous: int | None) -> str:
    """把「今天 - 上次」写成 +123 / -45 / 持平；缺一边时返回空串。"""
    if current is None or previous is None:
        return ''
    diff = current - previous
    if diff > 0:
        return f'+{diff}'
    if diff < 0:
        return str(diff)
    return '持平'


def format_gap(previous: dict[str, Any] | None) -> str:
    """上次记录距今多久，写进通知让人知道比对的是什么时候的数。"""
    if previous is None:
        return ''
    raw = str(previous.get('time', ''))
    try:
        then = datetime.datetime.strptime(raw, '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return ''
    delta = datetime.datetime.now() - then
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return '刚刚'
    if minutes < 60:
        return f'{minutes} 分钟前'
    hours = minutes // 60
    if hours < 24:
        return f'{hours} 小时前'
    return f'{hours // 24} 天前'
