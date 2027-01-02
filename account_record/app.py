"""账号资产记录应用。

一条流程走完四个画面，各读一个数：

1. 传送录像店 → 大世界（复用已有的 Transport，不自己写寻路）
2. 按 ESC → 菜单 → 读丁尼、菲林
3. 再按 ESC 回大世界 → 按 F4 → 调频 → 读母带
4. 调频界面左下角「信源清单」 → 点「绳网会员」 → 读剩余领取天数

## 每一次「画面变了」都要等界面坐稳再读

实测踩过的坑：按完 ESC 立刻截图，截到的是**过渡动画中间**的帧 ——
货币栏还没渲染出来，OCR 读到 0 个数，于是读空。更糟的是用户看到的现象：
流程一秒内连跳好几个画面，内容全是错的。

现在的做法固定为两步：

1. **等画面特征出现**（用框架自带画面判定），没出现就重按。
2. **再等界面坐稳 `SETTLE_SECONDS` 秒**才截图读值。

第 2 步是这次专门加的：画面判定命中只说明「切过去了」，不代表渲染完了。

## 按键必须按住 0.1 秒，且窗口要在前台

`btn_tap` 把按下与松开压在同一帧，游戏收不到；项目里打开菜单一律用
`btn_press(key, press_time=0.1)`。窗口不在前台时 pynput 的按键也不进游戏，
所以每次按键前先 `active_window()`。
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.utils.log_utils import log
from zzz_od.application.zzz_application import ZApplication
from zzz_od.operation.back_to_normal_world import BackToNormalWorld
from zzz_od.operation.transport import Transport

from . import const, diag, history, reader, report, tails, trend
from .desktop_notice.launcher import show_desktop_notice

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.geometry.rectangle import Rect
    from one_dragon.base.operation.application_run_record import AppRunRecord
    from one_dragon.base.operation.operation_base import OperationResult
    from zzz_od.context.zzz_context import ZContext

    from .config import AccountRecordConfig

SCREEN_MENU: str = '菜单'
"""框架已有的菜单画面（ESC 之后那个），用它判断菜单到底开没开。"""

SCREEN_WORLD: str = '大世界-普通'
"""框架已有的大世界画面，用它判断菜单关没关回去。"""

KEY_HOLD_SECONDS: float = 0.1
"""按键按住时长。项目里打开菜单一律这个值，压在同一帧的瞬时按下游戏收不到。"""

SETTLE_SECONDS: float = 1.0
"""画面特征出现后，再等界面渲染稳定才读值。

画面判定命中只说明「切过去了」，不代表渲染完了：按完 ESC 立刻截图会截到
过渡动画中间的帧，货币栏还没画出来，OCR 读到 0 个数。
"""

KEY_RETRY_TIMES: int = 3
"""一个画面切换最多重按几次。"""

READ_RETRY_TIMES: int = 3
"""数值读取节点的重试次数。"""


class AccountRecordApp(ZApplication):

    STATUS_MENU_OPENED: ClassVar[str] = '菜单已打开'
    STATUS_WORLD_OPENED: ClassVar[str] = '已回到大世界'
    STATUS_PULL_OPENED: ClassVar[str] = '调频已打开'
    STATUS_STORE_OPENED: ClassVar[str] = '信源清单已打开'
    STATUS_CARD_OPENED: ClassVar[str] = '已打开绳网会员'
    STATUS_SKIP_CARD: ClassVar[str] = '未开启月卡识别'
    STATUS_NO_DINNY: ClassVar[str] = '没读到丁尼'
    STATUS_NO_FILM: ClassVar[str] = '没读到菲林'
    STATUS_NO_TAPE: ClassVar[str] = '没读到母带'
    STATUS_NO_CARD_DAYS: ClassVar[str] = '没读到月卡剩余天数'

    def __init__(
        self,
        ctx: ZContext,
        config: AccountRecordConfig,
        record: AppRunRecord | None,
    ) -> None:
        """注入工厂对应账号、分组的配置与运行记录。"""
        super().__init__(
            ctx,
            app_id=const.APP_ID,
            op_name=const.APP_NAME,
            run_record=record,
        )
        self.config: AccountRecordConfig = config
        self.dinny: int | None = None
        self.film: int | None = None
        self.tape: int | None = None
        self.monthly_days: int | None = None
        self._menu_presses: int = 0
        self._world_presses: int = 0
        self._pull_presses: int = 0

    # ---------- 画面判定与按键 ----------

    def _at_screen(self, screen: MatLike | None, screen_name: str) -> bool:
        """当前截图是不是指定画面（用该画面的标识区域判定）。"""
        if screen is None:
            return False
        return screen_utils.is_target_screen(self.ctx, screen, screen_name=screen_name)

    def _describe_pull_mismatch(
        self,
        screen: MatLike | None,
        tokens: list[tuple[int, int]] | None = None,
    ) -> str:
        """汇总当前截图未被判为调频界面的诊断信息，仅在失败路径调用。"""
        if screen is None:
            return '截图为 None'
        shape = getattr(screen, 'shape', None)
        parts: list[str] = [f'shape={shape}']
        try:
            store_area = self.ctx.screen_loader.get_area(const.SCREEN_PULL, const.AREA_OPEN_STORE)
            if store_area is None:
                parts.append(f'{const.AREA_OPEN_STORE}=未配置')
            else:
                ocr_list = self.ctx.ocr_service.get_ocr_result_list(
                    image=screen,
                    rect=store_area.rect,
                    crop_first=True,
                )
                texts = [r.data for r in ocr_list] if ocr_list else []
                parts.append(f'{const.AREA_OPEN_STORE}OCR={texts}')
        except Exception as exc:
            parts.append(f'{const.AREA_OPEN_STORE}诊断异常={type(exc).__name__}:{exc}')
        if tokens is not None:
            parts.append(f'货币条={[(v, x) for v, x in tokens]}')
        return '，'.join(parts)

    def _at_pull_screen(self, screen: MatLike | None) -> bool:
        """当前是不是调频界面，判定放宽一点。

        为什么要放宽：卡池会在版本末消失，那时按 F4 进的是「热门卡司」常驻版，
        版式与原版不同（左侧竖排频段、中间电视机预览）。标识区域用的是左下角
        「信源清单」—— 两个版本都在原位，但它终究是一段文字 OCR，认错一个字
        就会判成「不在调频界面」，然后重按 3 次 F4、整条流程失败，
        连已经读到的丁尼菲林都白费。

        所以这里加一路兜底：只要顶部货币栏能读出至少 2 个数字，就说明已经离开
        大世界进了某个带货币栏的界面，可以继续往下点「信源清单」试；
        点不到自然会有后续节点去处理，不需要在这一步卡死。
        """
        if self._at_screen(screen, const.SCREEN_PULL):
            return True
        if screen is None:
            log.debug('调频界面判定失败：截图为 None')
            return False
        tokens = reader.read_bar(self.ctx, screen, const.SCREEN_PULL)
        if len(tokens) >= 2:
            log.warning(
                '调频界面标识未命中，但货币栏读到 %d 个数字 %s，按调频界面继续',
                len(tokens), [v for v, _ in tokens],
            )
            return True
        log.debug(
            '调频界面判定未命中（第 %d 次 F4 后）：%s',
            self._pull_presses, self._describe_pull_mismatch(screen, tokens),
        )
        return False

    def _press(self, key: str) -> None:
        """按键前先把游戏窗口拉到前台，再用「按住 0.1 秒」发出去。

        窗口不在前台时 pynput 的按键不进游戏；瞬时按下游戏也收不到。
        """
        try:
            self.ctx.controller.active_window()
        except Exception:
            log.warning('激活游戏窗口失败，继续按键', exc_info=True)
        self.ctx.controller.btn_press(key, press_time=KEY_HOLD_SECONDS)

    # ---------- 流程 ----------

    @operation_node(name='传送录像店', is_start_node=True)
    def transport_shop(self) -> OperationRoundResult:
        """传送到录像店房间，落地后等界面坐稳。"""
        op = Transport(self.ctx, '录像店', '房间')
        result = self.round_by_op_result(op.execute())
        if result.is_success:
            return self.round_success(result.status, wait=SETTLE_SECONDS)
        return result

    @node_from(from_name='传送录像店')
    @operation_node(name='打开菜单', node_max_retry_times=KEY_RETRY_TIMES)
    def open_menu(self) -> OperationRoundResult:
        """按 ESC 打开菜单：先确认画面切过去了，再等界面坐稳。"""
        if self._at_screen(self.last_screenshot, SCREEN_MENU):
            return self.round_success(self.STATUS_MENU_OPENED, wait=SETTLE_SECONDS)

        if self._menu_presses >= KEY_RETRY_TIMES:
            return self.round_fail(f'按了 {KEY_RETRY_TIMES} 次 ESC 仍未打开菜单')

        self._menu_presses += 1
        self._press('esc')
        log.info('资产记录：按 ESC 打开菜单（第 %d 次）', self._menu_presses)
        return self.round_wait(f'按 ESC（第 {self._menu_presses} 次）', wait=SETTLE_SECONDS)

    @node_from(from_name='打开菜单', status=STATUS_MENU_OPENED)
    @operation_node(name='读取丁尼菲林', node_max_retry_times=READ_RETRY_TIMES)
    def read_currency(self) -> OperationRoundResult:
        """读菜单右上角货币栏里的丁尼与菲林。

        丁尼是货币栏右数第 2 个，菲林是最右。两者来自同一次 OCR，
        按位次分，不再各自框窄矩形 —— 窄矩形框偏了会把丁尼的值当成菲林。
        """
        tokens = reader.read_bar(self.ctx, self.last_screenshot, const.SCREEN_MENU)
        if len(tokens) < 2:
            return self.round_retry('货币栏数字不足 2 个，界面可能还没渲染完', wait=SETTLE_SECONDS)

        self.dinny = reader.pick_from_right(tokens, const.DINNY_RANK_FROM_RIGHT)
        self.film = reader.pick_from_right(tokens, const.FILM_RANK_FROM_RIGHT)

        if self.dinny is None:
            return self.round_retry(self.STATUS_NO_DINNY, wait=SETTLE_SECONDS)
        if self.film is None:
            return self.round_retry(self.STATUS_NO_FILM, wait=SETTLE_SECONDS)

        log.info('资产记录：丁尼 %s，菲林 %s（货币栏：%s）',
                 self.dinny, self.film, [v for v, _ in tokens])
        return self.round_success()

    @node_from(from_name='读取丁尼菲林', success=False)
    @node_from(from_name='读取丁尼菲林')
    @operation_node(name='关闭菜单', node_max_retry_times=KEY_RETRY_TIMES)
    def close_menu(self) -> OperationRoundResult:
        """再按一次 ESC 回大世界，同样要确认真的回去了并等坐稳。"""
        if self._at_screen(self.last_screenshot, SCREEN_WORLD):
            return self.round_success(self.STATUS_WORLD_OPENED, wait=SETTLE_SECONDS)

        if self._world_presses >= KEY_RETRY_TIMES:
            return self.round_fail(f'按了 {KEY_RETRY_TIMES} 次 ESC 仍在菜单')

        self._world_presses += 1
        self._press('esc')
        log.info('资产记录：按 ESC 关闭菜单（第 %d 次）', self._world_presses)
        return self.round_wait(f'按 ESC（第 {self._world_presses} 次）', wait=SETTLE_SECONDS)

    @node_from(from_name='关闭菜单')
    @operation_node(name='打开调频', node_max_retry_times=KEY_RETRY_TIMES)
    def open_pull(self) -> OperationRoundResult:
        """按 F4 打开调频界面，确认切过去了并等坐稳。"""
        if self._at_pull_screen(self.last_screenshot):
            return self.round_success(self.STATUS_PULL_OPENED, wait=SETTLE_SECONDS)

        if self._pull_presses >= KEY_RETRY_TIMES:
            # 留一张诊断图再收场：调频界面版式变了（比如卡池消失）时，
            # 只有截图能说明当时到底是什么画面。
            detail = self._describe_pull_mismatch(self.last_screenshot)
            log.warning(
                '资产记录：按了 %d 次 F4 仍未识别为调频界面（%s）',
                KEY_RETRY_TIMES, detail,
            )
            store_area = self.ctx.screen_loader.get_area(const.SCREEN_PULL, const.AREA_OPEN_STORE)
            diag.dump_screen(
                self.ctx, self.last_screenshot, 'pull_not_opened',
                [store_area] if store_area is not None else [],
                extra=f'按了 {KEY_RETRY_TIMES} 次 F4 仍未识别为调频界面；{detail}',
            )
            return self.round_fail(f'按了 {KEY_RETRY_TIMES} 次 F4 仍未打开调频')

        self._pull_presses += 1
        self._press('f4')
        log.info('资产记录：按 F4 打开调频（第 %d 次）', self._pull_presses)
        return self.round_wait(f'按 F4（第 {self._pull_presses} 次）', wait=SETTLE_SECONDS)

    @node_from(from_name='打开调频', status=STATUS_PULL_OPENED)
    @operation_node(name='读取母带', node_max_retry_times=READ_RETRY_TIMES)
    def read_tape(self) -> OperationRoundResult:
        """读调频界面货币栏最右边那个数（加密母带）。"""
        tokens = reader.read_bar(self.ctx, self.last_screenshot, const.SCREEN_PULL)
        if not tokens:
            return self.round_retry('调频货币栏没读到数字，界面可能还没渲染完', wait=SETTLE_SECONDS)

        self.tape = reader.pick_from_right(tokens, const.TAPE_RANK_FROM_RIGHT)
        if self.tape is None:
            return self.round_retry(self.STATUS_NO_TAPE, wait=SETTLE_SECONDS)

        log.info('资产记录：母带 %s（货币栏：%s）', self.tape, [v for v, _ in tokens])
        return self.round_success()

    @node_from(from_name='读取母带', success=False)
    @node_from(from_name='读取母带')
    @operation_node(name='打开信源清单', node_max_retry_times=KEY_RETRY_TIMES)
    def open_store(self) -> OperationRoundResult:
        """点调频界面左下角「信源清单」，确认进图三并等坐稳。"""
        if self._at_screen(self.last_screenshot, const.SCREEN_STORE):
            return self.round_success(self.STATUS_STORE_OPENED, wait=SETTLE_SECONDS)

        result = self.round_by_find_and_click_area(
            self.last_screenshot,
            const.SCREEN_PULL,
            const.AREA_OPEN_STORE,
            retry_wait=1,
        )
        if result.is_success:
            return self.round_wait(result.status, wait=SETTLE_SECONDS)
        return result

    @node_from(from_name='打开信源清单', status=STATUS_STORE_OPENED)
    @node_from(from_name='打开信源清单', success=False)
    @operation_node(name='打开绳网会员', node_max_retry_times=KEY_RETRY_TIMES)
    def open_card(self) -> OperationRoundResult:
        """信源清单左侧点「绳网会员」，确认进图二并等坐稳。"""
        if not self.config.check_monthly_card:
            return self.round_success(status=self.STATUS_SKIP_CARD)

        if self._at_screen(self.last_screenshot, const.SCREEN_CARD):
            return self.round_success(self.STATUS_CARD_OPENED, wait=SETTLE_SECONDS)

        result = self.round_by_find_and_click_area(
            self.last_screenshot,
            const.SCREEN_STORE,
            const.AREA_OPEN_CARD,
            retry_wait=1,
        )
        if result.is_success:
            return self.round_wait(result.status, wait=SETTLE_SECONDS)
        return result

    @node_from(from_name='打开绳网会员', status=STATUS_CARD_OPENED)
    @operation_node(name='读取月卡天数', node_max_retry_times=READ_RETRY_TIMES)
    def read_monthly_card(self) -> OperationRoundResult:
        """读「剩余领取106天」里的天数。"""
        self.monthly_days = reader.read_monthly_days(
            self.ctx, self.last_screenshot, const.SCREEN_CARD, const.AREA_MONTHLY_DAYS,
            dump_prefix='card',
        )
        if self.monthly_days is None:
            return self.round_retry(self.STATUS_NO_CARD_DAYS, wait=SETTLE_SECONDS)

        log.info('资产记录：月卡剩余 %s 天', self.monthly_days)
        return self.round_success()

    @node_from(from_name='打开绳网会员', success=False)
    @node_from(from_name='打开绳网会员', status=STATUS_SKIP_CARD)
    @node_from(from_name='读取月卡天数', success=False)
    @node_from(from_name='读取月卡天数')
    @operation_node(name='返回大世界')
    def back_to_world(self) -> OperationRoundResult:
        """收尾：不管读没读到数，都把游戏留在可继续运行的状态。"""
        op = BackToNormalWorld(self.ctx)
        return self.round_by_op_result(op.execute())

    # ---------- 收尾 ----------

    def after_operation_done(self, result: OperationResult) -> None:
        """成功或失败都落一次盘：能读到几个数就记几个。"""
        ZApplication.after_operation_done(self, result)
        self._record_and_notify()

    def _game_day(self) -> str:
        """当前游戏日（按区服刷新点算），用作快照的键。"""
        offset = 0
        try:
            offset = int(self.ctx.game_account_config.game_refresh_hour_offset or 0)
        except Exception:
            offset = 0
        now = datetime.datetime.now() - datetime.timedelta(hours=offset)
        return now.strftime('%Y-%m-%d')

    def _record_and_notify(self) -> None:
        """写快照 → 拼通知 → 判断月卡告警。

        一个数都没读到时什么都不做：中途失败（比如传送没落地）不该在历史里留下
        一条全是「未识别」的记录，也不该推一条没信息量的通知。
        """
        if self.dinny is None and self.film is None and self.tape is None and self.monthly_days is None:
            log.warning('资产记录：本次运行没有读到任何数值，跳过落盘与通知')
            return

        day = self._game_day()
        stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        # 只和「严格更早」的那条比：同一次运行反复重试不会和自己比，
        # 同一天跑第二次也能看到相对上一次的变化。
        previous = history.previous_snapshot(self.ctx, stamp)

        snapshot: dict[str, object] = {
            'day': day,
            'time': stamp,
            'dinny': self.dinny,
            'film': self.film,
            'tape': self.tape,
            'pulls': (
                None
                if self.film is None and self.tape is None
                else reader.total_pulls(self.film, self.tape, const.FILM_PER_PULL)
            ),
        }
        if self.monthly_days is not None:
            snapshot['monthly_days'] = self.monthly_days
        history.save_snapshot(self.ctx, snapshot)
        report.write_report(self.ctx)

        self._push_notice(day, snapshot, previous)
        self._maybe_desktop_warning()

    def _push_notice(
        self,
        day: str,
        snapshot: dict[str, object],
        previous: dict[str, object] | None,
    ) -> None:
        """拼一条通知推出去。"""
        lines: list[str] = [f'日期：{day}']
        lines.append(self._value_line('丁尼', snapshot.get('dinny'), previous, 'dinny'))
        lines.append(self._value_line('菲林', snapshot.get('film'), previous, 'film'))
        lines.append(self._value_line('母带', snapshot.get('tape'), previous, 'tape'))
        lines.append(self._value_line('可抽次数', snapshot.get('pulls'), previous, 'pulls'))

        trend_line = trend.format_trend_line(history.load_snapshots(self.ctx))
        if trend_line:
            lines.append(trend_line)

        if self.monthly_days is not None:
            text = f'月卡剩余：{self.monthly_days} 天'
            if self.monthly_days <= self.config.monthly_card_warn_days:
                text += '（即将到期，请速速充值）'
            lines.append(text)

        if previous is None:
            lines.append('（首次记录，没有可对比的上次）')
        else:
            gap = history.format_gap(previous)
            if gap:
                lines.append(f'（对比的是 {gap}的那次记录）')

        if self.config.tail_enabled:
            lines.append('')
            lines.append(tails.pick_tail())

        self.ctx.push_service.push_async(
            title=const.NOTICE_TITLE,
            content='\n'.join(lines),
        )

    @staticmethod
    def _value_line(
        label: str,
        current: object,
        previous: dict[str, object] | None,
        key: str,
    ) -> str:
        """把一项数值写成「标签：值（较上次 +N）」。"""
        if current is None:
            return f'{label}：未识别'
        old = previous.get(key) if previous is not None else None
        if not isinstance(old, int):
            return f'{label}：{current}'
        return f'{label}：{current}（较上次 {history.format_delta(int(current), old)}）'

    def _maybe_desktop_warning(self) -> None:
        """月卡低于阈值时在桌面留一个提醒窗口。"""
        if self.monthly_days is None:
            return
        if self.monthly_days > self.config.monthly_card_warn_days:
            return

        show_desktop_notice(
            self.ctx,
            const.DESKTOP_WARNING_TEXT,
            self._game_window_rect(),
            app_id=const.APP_ID,
        )

    def _game_window_rect(self) -> Rect | None:
        """取游戏窗口矩形；拿不到时返回 None，窗口贴主屏顶部。

        先判窗口有效再读矩形：win_rect 在窗口最小化时会主动把游戏恢复出来，
        这里只是要个坐标，不该动游戏窗口。
        """
        controller = self.ctx.controller
        if controller is None:
            return None
        game_win = getattr(controller, 'game_win', None)
        if game_win is None or not game_win.is_win_valid:
            return None
        try:
            return game_win.win_rect
        except Exception:
            return None
