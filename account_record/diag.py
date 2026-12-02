"""读不到数时把当时的截图存下来，方便事后核对区域坐标。

## 为什么需要它

区域坐标是给人眼校准用的，但「读空」这条日志只能说明没读到，看不出到底是
框偏了、框小了、还是当时根本不在那个画面。与其让人复现一次再手动截图，
不如在读空的那一刻自己把截图存下来，连区域框一起画上去。

文件落在插件数据目录 `plugin_data/account_record/diag/` 下，
一张图配一个 txt 说明当时哪些区域读空、货币栏实际 OCR 到了什么。
"""

from __future__ import annotations

import contextlib
import datetime
import itertools
from typing import TYPE_CHECKING

import cv2

from one_dragon.utils.log_utils import log

if TYPE_CHECKING:
    from pathlib import Path

    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_area import ScreenArea
    from zzz_od.context.zzz_context import ZContext

DIAG_DIR_NAME: str = 'diag'
MAX_DIAG_FILES: int = 40
"""诊断图最多留这么多张，超了删最旧的，防止越积越多。"""

_SEQ: itertools.count = itertools.count(1)
"""同一次运行里可能连着存好几张（丁尼读空紧接着菲林也读空），
编号保证同一秒内也不会互相覆盖。"""

_BOX_COLOR: tuple[int, int, int] = (0, 0, 255)
"""区域框颜色（BGR 红），截图是 BGR 存的。"""
_BOX_THICKNESS: int = 2


def _diag_dir(ctx: ZContext) -> Path:
    """诊断目录，不存在时创建。"""
    target = ctx.get_plugin_data_dir('account_record') / DIAG_DIR_NAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def _prune(folder: Path) -> None:
    """只留最近的若干张，旧的删掉。"""
    try:
        files = sorted(folder.glob('*.png'), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for old in files[:-MAX_DIAG_FILES]:
        with contextlib.suppress(OSError):
            old.unlink()


def dump_screen(
    ctx: ZContext,
    screen: MatLike,
    prefix: str,
    areas: list[ScreenArea],
    extra: str = '',
) -> str | None:
    """把截图（画出关注区域）和一段说明写到诊断目录。

    Args:
        ctx: 一条龙上下文，用来定位插件数据目录。
        screen: 当时的游戏截图。
        prefix: 文件名前缀，用画面对应关系标明（如 `menu`）。
        areas: 要在图上画出来的区域，通常是刚刚读空的那几个。
        extra: 追加到 txt 里的额外信息，比如货币栏实际 OCR 到的数值。

    Returns:
        写出的图片路径；写失败时返回 None（诊断失败不能拖垮主流程）。
    """
    if screen is None:
        return None

    try:
        folder = _diag_dir(ctx)
        now = datetime.datetime.now()
        stamp = now.strftime('%Y-%m-%d %H:%M:%S')
        # 文件名带毫秒和序号：同一秒里连着存几张也不会互相覆盖
        name = f'{prefix}_{now.strftime("%Y%m%d_%H%M%S")}_{now.microsecond // 1000:03d}_{next(_SEQ)}'

        # 截图在内存里是 RGB，cv2.imwrite 要 BGR；框的颜色按 BGR 给
        canvas = cv2.cvtColor(screen, cv2.COLOR_RGB2BGR)
        for area in areas:
            rect = area.rect
            cv2.rectangle(
                canvas,
                (int(rect.x1), int(rect.y1)),
                (int(rect.x2), int(rect.y2)),
                _BOX_COLOR,
                _BOX_THICKNESS,
            )

        image_path = folder / f'{name}.png'
        cv2.imwrite(str(image_path), canvas)

        note_path = folder / f'{name}.txt'
        lines = [f'时间：{stamp}', f'画面：{prefix}']
        for area in areas:
            rect = area.rect
            lines.append(f'区域 {area.area_name}：矩形 ({rect.x1}, {rect.y1}, {rect.x2}, {rect.y2})')
        if extra:
            lines.append(extra)
        note_path.write_text('\n'.join(lines), encoding='utf-8')

        _prune(folder)
        log.warning('资产记录：读不到数，已保存诊断截图 %s', image_path)
        return str(image_path)
    except Exception:
        log.warning('保存诊断截图失败，忽略', exc_info=True)
        return None
