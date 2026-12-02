"""月卡到期提醒窗口。

四条约束逐条对上（少一条就会出事）：

1. **不抢焦点** —— 无边框 + Tool + WindowDoesNotAcceptFocus，再开 WA_ShowWithoutActivating。
   还要在 nativeEvent 里对 WM_MOUSEACTIVATE 回 MA_NOACTIVATE：系统默认会拿第一下点击
   去激活这个不激活窗口并把那一下吞掉，× 就永远点不动。
2. **不吃点击** —— 默认整窗穿透，只有右上角 × 那块热区接收点击。不用 WS_EX_TRANSPARENT：
   它只作用于系统命中测试，直接 PostMessage 的点击照样会进来，且会连带子控件一起穿透。
   改成自己回答 WM_NCHITTEST：热区 HTCLIENT(1)，其余 HTTRANSPARENT(-1)。
3. **不进截图** —— SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)，否则窗口上的字会被
   一条龙的 OCR 当成游戏内文字。关闭时撤掉，避免同进程复用残留。
4. **跨进程** —— 本文件由 reminder_host.py 在一个脱离父进程的独立进程里跑，
   一条龙退出、游戏关掉都带不走它。
"""

from __future__ import annotations

import ctypes
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QApplication, QWidget

if TYPE_CHECKING:
    from collections.abc import Sequence

try:
    from one_dragon_qt.overlay.utils import win32_utils
except Exception:  # noqa: BLE001 - 脱离主程序单独运行时可能导入失败
    win32_utils = None

BACKDROP = QColor(16, 16, 18, 232)
BORDER = QColor(255, 82, 82, 240)
TEXT_COLOR = QColor(255, 96, 96)
ACCENT_WIDTH = 6

WIDTH_LIMIT = 780
TOP_OFFSET = 96
"""相对锚点（一般就是游戏窗口）顶部的下移量。"""

CLOSE_BTN_SIZE = 26
CLOSE_BTN_MARGIN = 6

WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
HTCLIENT = 1
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3


def to_qt_rect(anchor: Sequence[int] | None) -> QRect | None:
    """把父进程给的物理像素矩形换算成 Qt 逻辑坐标。"""
    if anchor is None or len(anchor) != 4:
        return None

    x, y, width, height = (int(v) for v in anchor)
    if width <= 0 or height <= 0:
        return None

    screen = QGuiApplication.screenAt(QPoint(x, y))
    if screen is None:
        return QRect(x, y, width, height)

    dpr: float = float(screen.devicePixelRatio() or 1.0)
    if dpr <= 1.01:
        return QRect(x, y, width, height)
    return QRect(round(x / dpr), round(y / dpr), round(width / dpr), round(height / dpr))


class NoticeWindow(QWidget):
    """常驻提示窗口：默认整窗穿透，只有右上角 × 可点。"""

    closed = Signal()

    PADDING: int = 20

    def __init__(self, click_through: bool = True) -> None:
        """创建不抢焦点、常驻置顶的无边框窗口。"""
        super().__init__(None)
        self._click_through: bool = click_through

        self.setWindowTitle('月卡提醒')
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._message: str = ''
        self._font: QFont = QFont('Microsoft YaHei')
        self._font.setPixelSize(21)
        self._font.setBold(True)
        self._closing: bool = False
        self._hovered: bool = False

        self._hover_check: QTimer = QTimer(self)
        self._hover_check.setInterval(120)
        self._hover_check.timeout.connect(self._refresh_hover)

        self._auto_close_timer: QTimer = QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self.request_close)

    def show_message(self, message: str, anchor: QRect | None, auto_close_ms: int = 0) -> None:
        """更新文案、摆好位置并显示窗口。"""
        self._message = message
        self._closing = False
        self._resize_for_text()
        self._place(anchor)
        self.show()
        self.raise_()
        self._apply_windows_flags()

        self._auto_close_timer.stop()
        if auto_close_ms > 0:
            self._auto_close_timer.start(int(auto_close_ms))

        if self._click_through:
            self._hover_check.start()
        else:
            self._hover_check.stop()

    def request_close(self) -> None:
        """关闭窗口并通知外部；重复调用只生效一次。"""
        if self._closing:
            return
        self._closing = True
        self._auto_close_timer.stop()
        self._hover_check.stop()

        hwnd: int = int(self.winId())
        if hwnd != 0 and win32_utils is not None:
            win32_utils.set_window_display_affinity(hwnd, False)
        self.hide()
        self.closed.emit()

    def nativeEvent(self, event_type, message):  # noqa: ANN001 - Qt 固定签名
        """回答 WM_NCHITTEST：非按钮区域一律穿透给底下的窗口。"""
        if event_type != b'windows_generic_MSG':
            return super().nativeEvent(event_type, message)

        try:
            msg = ctypes.cast(int(message), ctypes.POINTER(ctypes.c_void_p * 8)).contents
            msg_id = int(msg[1]) & 0xFFFF
        except Exception:
            return super().nativeEvent(event_type, message)

        if msg_id == WM_MOUSEACTIVATE:
            return True, MA_NOACTIVATE

        if not self._click_through or msg_id != WM_NCHITTEST:
            return super().nativeEvent(event_type, message)

        lparam = int(msg[3])
        screen_x = ctypes.c_short(lparam & 0xFFFF).value
        screen_y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        local = self._to_local_point(screen_x, screen_y)

        if self._close_rect().contains(local):
            self._hovered = True
            self.update()
            return True, HTCLIENT

        if self._hovered:
            self._hovered = False
            self.update()
        return True, HTTRANSPARENT

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """左键点中窗口时判断该不该关。"""
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        if self._click_through and not self._close_rect().contains(event.position().toPoint()):
            event.ignore()
            return

        self.request_close()
        event.accept()

    def leaveEvent(self, event) -> None:
        """鼠标离开时取消悬停高亮。"""
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _refresh_hover(self) -> None:
        """穿透模式下轮询光标位置，维护 × 的悬停高亮。"""
        if not self.isVisible():
            return
        local = self.mapFromGlobal(self.cursor().pos())
        hovered = self._close_rect().contains(local)
        if hovered != self._hovered:
            self._hovered = hovered
            self.update()

    def _to_local_point(self, screen_x: int, screen_y: int) -> QPoint:
        """物理像素屏幕坐标 → 窗口内逻辑坐标。

        DPI 不感知的进程里 Windows 已经虚拟化过坐标，这时不能再除一遍 DPR。
        """
        dpr: float = 1.0
        if win32_utils is not None and win32_utils.is_process_dpi_aware():
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                dpr = float(screen.devicePixelRatio() or 1.0)
        return QPoint(
            round(screen_x / dpr) - self.x(),
            round(screen_y / dpr) - self.y(),
        )

    def _close_rect(self) -> QRect:
        """右上角 × 的点击热区（比图标略大，好点）。"""
        return QRect(
            self.width() - CLOSE_BTN_SIZE - CLOSE_BTN_MARGIN - 2,
            CLOSE_BTN_MARGIN - 2,
            CLOSE_BTN_SIZE + 4,
            CLOSE_BTN_SIZE + 4,
        )

    def _resize_for_text(self) -> None:
        """按文案宽度定窗口尺寸。"""
        metrics = QFontMetrics(self._font)
        text_width: int = metrics.horizontalAdvance(self._message)
        width: int = min(
            WIDTH_LIMIT,
            text_width + self.PADDING * 2 + ACCENT_WIDTH + CLOSE_BTN_SIZE + CLOSE_BTN_MARGIN,
        )
        height: int = metrics.height() + self.PADDING
        self.setFixedSize(width, height)

    def _place(self, anchor: QRect | None) -> None:
        """贴锚点顶部居中；没有锚点时贴主屏顶部居中。"""
        target: QRect = anchor if anchor is not None else self._primary_rect()
        x: int = target.x() + (target.width() - self.width()) // 2
        y: int = target.y() + TOP_OFFSET
        self.move(max(target.x(), x), max(target.y(), y))

    @staticmethod
    def _primary_rect() -> QRect:
        """主屏可用区域。"""
        screen = QGuiApplication.primaryScreen()
        return screen.geometry() if screen is not None else QRect(0, 0, 1920, 1080)

    def _apply_windows_flags(self) -> None:
        """Windows 侧补系统级效果：不进截图。"""
        if win32_utils is None:
            return
        hwnd: int = int(self.winId())
        if hwnd == 0:
            return
        win32_utils.set_window_display_affinity(hwnd, True)

    def paintEvent(self, event: QPaintEvent) -> None:
        """自绘圆角深底、左侧强调竖条、文案和右上角 ×。"""
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        body = QRect(0, 0, self.width(), self.height())
        painter.setPen(BORDER)
        painter.setBrush(BACKDROP)
        painter.drawRoundedRect(body.adjusted(1, 1, -1, -1), 10, 10)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(BORDER)
        painter.drawRoundedRect(
            QRect(ACCENT_WIDTH // 2, 10, ACCENT_WIDTH, max(1, self.height() - 20)),
            3,
            3,
        )

        painter.setPen(TEXT_COLOR)
        painter.setFont(self._font)
        text_rect = QRect(
            ACCENT_WIDTH + self.PADDING // 2,
            0,
            self.width() - ACCENT_WIDTH - self.PADDING - CLOSE_BTN_SIZE - CLOSE_BTN_MARGIN,
            self.height(),
        )
        metrics = QFontMetrics(self._font)
        elided: str = metrics.elidedText(
            self._message, Qt.TextElideMode.ElideRight, text_rect.width()
        )
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            elided,
        )

        close_rect = QRect(
            self.width() - CLOSE_BTN_SIZE - CLOSE_BTN_MARGIN,
            CLOSE_BTN_MARGIN,
            CLOSE_BTN_SIZE,
            CLOSE_BTN_SIZE,
        )
        if self._hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 46))
            painter.drawRoundedRect(close_rect, 5, 5)
        painter.setPen(QColor(255, 255, 255, 220 if self._hovered else 150))
        close_font = QFont('Microsoft YaHei')
        close_font.setPixelSize(17)
        close_font.setBold(True)
        painter.setFont(close_font)
        painter.drawText(close_rect, int(Qt.AlignmentFlag.AlignCenter), '×')


def run_notice(
    message: str,
    anchor: Sequence[int] | None = None,
    auto_close_seconds: float = 0.0,
    click_through: bool = True,
) -> int:
    """在调用进程里跑起提醒窗口，直到用户点击关闭才返回。"""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])

    window = NoticeWindow(click_through=click_through)
    # 排队退出：直接连 app.quit 时槽在 mousePressEvent 里同步跑，关窗动作有时被吞
    window.closed.connect(lambda: QTimer.singleShot(0, app.quit))
    window.show_message(message, to_qt_rect(anchor), int(max(0.0, auto_close_seconds) * 1000))

    code: int = app.exec()
    window.deleteLater()
    return code
