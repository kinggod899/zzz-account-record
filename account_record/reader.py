"""从截图里读数值。

## 为什么按「货币栏里从右往左第几个数」取，而不是框死一个窄矩形

实测踩过的坑：菜单里菲林的窄框 (1420-1560) 框住了丁尼的数字（真实 x≈1429），
于是把丁尼的值原样当成了菲林，通知里出现「丁尼：15277543 / 菲林：15277543」。
窄框一旦偏几像素就无声地读错，比读空更糟 —— 读空会去校准，读错没人发现。

改成只在**整条货币栏**上做一次 OCR，再按 x 坐标从左到右排好，用位次取值：
最右边是菲林/母带，右数第二个是丁尼。货币栏贴着屏幕右边缘，位置几乎不随 UI 变。

位次取值要求「数够」：要取右数第 1 个时，栏里至少得有 2 个数字，否则宁可返回 None。
这一条单独修掉了「菲林 = 丁尼」。

## 多次识别投票，只治随机抖动

OCR 对同一张图偶尔会给出不同结果（少认一位、把数字认成字母）。同一张截图
重复识别几次取出现次数最多的那一组，比只认一次稳。

**但它治不了系统性切边**：区域框把数字切掉一位时，每次都会切掉同一位，
投票结果照样是错的。实测就是这么翻的车 —— 货币条左边界收到 1450，
正好把 `15478543` 的首位 `1` 切在框外，三次识别都读成 `5478543`，
投票毫无作用。所以区域要留足余量，投票才有意义。

## 过滤规则

- 带 `/` 的（电量 `098/240`）不是余额，剔掉。
- 位数超过 10 的判为「两段数字被 OCR 粘成一串」，剔掉。
- 纯符号（`+`）剔掉。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log

from . import diag

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from zzz_od.context.zzz_context import ZContext

_DAYS_PATTERN: re.Pattern[str] = re.compile(r'剩余领取\s*(\d{1,4})\s*天')
"""月卡界面的「剩余领取106天」，天数夹在中间。"""

MAX_REASONABLE_DIGITS: int = 10
"""余额位数上限。超过它基本是两段数字被 OCR 粘在一起，不采信。"""

OCR_SAMPLES: int = 3
"""货币栏连续识别几次再投票。"""

SAMPLE_MIN_AGREEMENT: int = 2
"""至少这么多次结果一致才算有共识；只出现一次的读数不采信。"""

_ASCII_TAGS: dict[str, str] = {
    '丁尼': 'dinny',
    '菲林': 'film',
    '母带': 'tape',
    '剩余天数': 'days',
}
"""区域名 → 诊断文件名用的 ASCII 标签。"""


def _ascii_tag(area_name: str) -> str:
    """把区域名换成 ASCII 标签，诊断文件名只用 ASCII。"""
    tag = _ASCII_TAGS.get(area_name)
    if tag is not None:
        return tag
    return ''.join(ch if ch.isascii() and ch.isalnum() else '_' for ch in area_name) or 'area'


def to_int(text: str) -> int | None:
    """把 OCR 文本抽成整数；抽不出数字或明显不可信时返回 None。

    OCR 会把千位分隔符、空格、图标噪点一起吐出来，统一抽干成纯数字再转换。
    游戏里余额会补前导零显示（`000000497`），转成 int 正好去掉。

    带 `/` 的条目（电量那种 `098/240`）不是余额：直接在这里剔掉，
    不能只在某个调用点过滤 —— 一旦框到电量的位置，就会把 `098/240`
    抽成 `98240` 当成余额记进历史，这比读空危险得多。
    """
    raw = text or ''
    if '/' in raw:
        return None
    digits = str_utils.remove_not_digit(raw)
    if not digits:
        return None
    if len(digits) > MAX_REASONABLE_DIGITS:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def vote_samples(samples: list[list[tuple[int, int]]]) -> list[tuple[int, int]]:
    """把多次识别的结果投票合并。

    以「整组读数」为单位投票，而不是逐个数字：一次识别里各数字相互关联
    （要么整栏读对，要么整栏少了某一段），整组投票能保留下标位次关系。

    票数相同时取「位数之和更大」的那组 —— 位数少通常是漏读；仍打平取更晚的那次
    （更晚的采样更接近界面稳定的状态）。没有任何一组达到 SAMPLE_MIN_AGREEMENT 时，
    退化为取「位数之和最大」的那组，至少不丢位数。

    Args:
        samples: 每次识别的 (数值, x) 列表。

    Returns:
        票数最高的那一组 (数值, x)。
    """
    if not samples:
        return []

    keys: list[tuple[tuple[int, ...], tuple[int, ...]]] = [
        (tuple(v for v, _ in tokens), tuple(x for _, x in tokens)) for tokens in samples
    ]
    counts: dict[tuple[tuple[int, ...], tuple[int, ...]], int] = {}
    order: dict[tuple[tuple[int, ...], tuple[int, ...]], int] = {}
    for idx, key in enumerate(keys):
        counts[key] = counts.get(key, 0) + 1
        order[key] = idx

    def digits_sum(key: tuple[tuple[int, ...], tuple[int, ...]]) -> int:
        """这组读数的总位数，用来在票数打平时判断哪组更完整。"""
        return sum(len(str(v)) for v in key[0])

    best = max(counts, key=lambda k: (counts[k], digits_sum(k), order[k]))
    if counts[best] < SAMPLE_MIN_AGREEMENT:
        best = max(counts, key=lambda k: (digits_sum(k), order[k]))
        log.warning(
            '货币栏多次识别没有共识（各组票数 %s），退化为取位数最多的一组：%s',
            list(counts.values()), list(best[0]),
        )

    values, xs = best
    return list(zip(values, xs, strict=True))


def read_bar(
    ctx: ZContext,
    screen: MatLike,
    screen_name: str,
) -> list[tuple[int, int]]:
    """识别整条货币栏，返回按 x 从左到右排好的 (数值, x)。

    同一张截图连续识别 OCR_SAMPLES 次再投票。这是所有余额的唯一数据来源，
    不再各自框窄矩形。

    Args:
        ctx: 一条龙上下文。
        screen: 游戏截图。
        screen_name: 画面名称（取该画面的「货币条」区域）。

    Returns:
        按 x 升序的 (数值, x)；区域没配或读空时返回空列表。
    """
    area = ctx.screen_loader.get_area(screen_name, '货币条')
    if area is None:
        log.warning('画面区域未配置：%s.%s', screen_name, '货币条')
        return []

    samples: list[list[tuple[int, int]]] = []
    for _ in range(OCR_SAMPLES):
        results = ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.rect, crop_first=False,
        )
        tokens: list[tuple[int, int]] = []
        for result in results:
            value = to_int(result.data)
            if value is None:
                continue
            tokens.append((value, result.x))
        tokens.sort(key=lambda item: item[1])
        samples.append(tokens)

    for idx, tokens in enumerate(samples):
        log.debug('货币栏 OCR（%s）第 %d 次：%s',
                  screen_name, idx + 1, [f'{v}@{x}' for v, x in tokens])

    tokens = vote_samples(samples)
    log.debug('货币栏 OCR（%s）投票结果：%s', screen_name, [f'{v}@{x}' for v, x in tokens])
    return tokens


def pick_from_right(tokens: list[tuple[int, int]], rank: int) -> int | None:
    """从右往左取第 rank 个数；0 表示最右边那个。

    要取右数第 rank 个，栏里至少得有 rank+1 个数。凑不够时返回 None ——
    宁可不给值，也不把隔壁那个数当成它。这一条单独修掉了「菲林 = 丁尼」。
    """
    if rank < 0 or len(tokens) <= rank:
        return None
    return tokens[-1 - rank][0]


def read_number(
    ctx: ZContext,
    screen: MatLike,
    screen_name: str,
    area_name: str,
    rank_from_right: int,
    dump_prefix: str = '',
) -> int | None:
    """按「货币栏里从右往左第几个数」读一个余额。

    Args:
        ctx: 一条龙上下文。
        screen: 游戏截图。
        screen_name: 画面名称（取该画面的「货币条」区域）。
        area_name: 这个余额的区域名，只用于日志与诊断文件名。
        rank_from_right: 从右往左数第几个数（0 = 最右）。
        dump_prefix: 读不到时存诊断截图用的文件名前缀；空串表示不存。

    Returns:
        读到的数值；栏里数不够或读空时返回 None。
    """
    tokens = read_bar(ctx, screen, screen_name)
    value = pick_from_right(tokens, rank_from_right)
    if value is not None:
        return value

    bar = ctx.screen_loader.get_area(screen_name, '货币条')
    log.warning(
        '读不到 %s.%s：货币栏需要至少 %d 个数（取右数第 %d 个），实际读到 %d 个：%s',
        screen_name, area_name, rank_from_right + 1, rank_from_right, len(tokens),
        [v for v, _ in tokens],
    )

    if dump_prefix:
        diag.dump_screen(
            ctx, screen, f'{dump_prefix}_{_ascii_tag(area_name)}',
            [bar] if bar is not None else [],
            extra=f'货币栏 OCR：{[(v, x) for v, x in tokens]}',
        )
    return None


def read_monthly_days(
    ctx: ZContext,
    screen: MatLike,
    screen_name: str,
    area_name: str,
    dump_prefix: str = '',
) -> int | None:
    """读月卡剩余天数。

    先按「剩余领取106天」整句正则匹配；OCR 把整句拆成「剩余领取」和「106天」
    两段时，退到逐条抽数字（区域里有「剩余」或「领取」字样才这么兜，避免读到日期）。

    同样做多次识别投票：这个数字是三位数，抖动一次就整个错，值得多认几次。
    """
    area = ctx.screen_loader.get_area(screen_name, area_name)
    if area is None:
        log.warning('画面区域未配置：%s.%s', screen_name, area_name)
        return None

    found: list[int] = []
    for _ in range(OCR_SAMPLES):
        results = ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.rect, crop_first=False,
        )
        if not results:
            continue
        joined = ''.join(str_utils.remove_whitespace(result.data) for result in results)
        matched = _DAYS_PATTERN.search(joined)
        if matched is not None:
            found.append(int(matched.group(1)))
            continue
        if '剩余' in joined or '领取' in joined:
            for result in results:
                value = to_int(result.data)
                if value is not None:
                    found.append(value)
                    break

    if not found:
        log.warning(
            '月卡天数读空，请检查画面区域配置：%s.%s（矩形 (%d, %d, %d, %d)）',
            screen_name, area_name,
            area.rect.x1, area.rect.y1, area.rect.x2, area.rect.y2,
        )
        if dump_prefix:
            diag.dump_screen(ctx, screen, f'{dump_prefix}_{_ascii_tag(area_name)}', [area])
        return None

    # 出现次数最多的值；并列时取先出现的
    counts: dict[int, int] = {}
    first: dict[int, int] = {}
    for idx, value in enumerate(found):
        counts[value] = counts.get(value, 0) + 1
        first.setdefault(value, idx)
    days = max(counts, key=lambda v: (counts[v], -first[v]))

    if len(set(found)) > 1:
        log.warning('月卡天数多次识别结果不一致 %s，取出现最多的 %s', found, days)
    return days


def film_to_pulls(film: int | None, per_pull: int) -> int:
    """菲林折算成整抽数；菲林没读到就是 0。"""
    if film is None or per_pull <= 0:
        return 0
    return film // per_pull


def total_pulls(film: int | None, tape: int | None, per_pull: int) -> int:
    """可抽次数 = 菲林折算 + 母带；任一项没读到按 0 算。"""
    return film_to_pulls(film, per_pull) + (tape or 0)
