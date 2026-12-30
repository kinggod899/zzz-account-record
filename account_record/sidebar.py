"""把「资产趋势」页面挂到一条龙主窗口的侧栏上。

思路与任务看板插件一致：插件是在一条龙初始化上下文的后台线程里被导入的，
而创建控件、改导航栏必须在 GUI 主线程，所以用 ``run_in_main_thread`` 把安装
动作排队回主线程；一次没找到主窗口就隔一会儿重试几次，失败也不影响主流程。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QMetaObject, Qt, QTimer, Slot
from PySide6.QtWidgets import QApplication

from one_dragon.utils.log_utils import log

RETRY_DELAY_MS = 800
MAX_ATTEMPTS = 15


class _MainThreadRunner(QObject):
    """把任意可调用对象排队到 GUI 主线程执行。"""

    def __init__(self, func) -> None:
        super().__init__()
        self._func = func

    @Slot()
    def run(self) -> None:
        try:
            self._func()
        except Exception:
            log.error('资产趋势：主线程任务执行失败', exc_info=True)


_runners: list[_MainThreadRunner] = []
"""持有引用，防止排队中的调用对象被垃圾回收。"""


def run_in_main_thread(func) -> bool:
    """把 func 排队到 GUI 主线程；没有 QApplication 时返回 False。"""
    app = QApplication.instance()
    if app is None:
        return False

    runner = _MainThreadRunner(func)
    if runner.thread() is not app.thread():
        runner.moveToThread(app.thread())
    _runners.append(runner)
    QMetaObject.invokeMethod(runner, 'run', Qt.ConnectionType.QueuedConnection)
    return True


def _find_main_window(app: QApplication):
    try:
        from one_dragon_qt.windows.main_app_window_base import MainAppWindowBase
    except Exception:
        return None

    for widget in app.topLevelWidgets():
        if isinstance(widget, MainAppWindowBase):
            return widget
    return None


def install_sidebar(ctx=None, window=None) -> bool:
    """在主窗口侧栏添加「资产趋势」页面。必须在主线程调用。"""
    app = QApplication.instance()
    if app is None:
        return False

    if window is None:
        window = _find_main_window(app)
    if window is None:
        return False

    if ctx is None:
        ctx = getattr(window, 'ctx', None)
    if ctx is None:
        return False

    try:
        from .trend_ui import OBJECT_NAME, AssetTrendInterface

        if window.findChild(AssetTrendInterface, OBJECT_NAME) is not None:
            return True

        interface = AssetTrendInterface(ctx)
        window.add_sub_interface(interface)
        log.info('资产趋势：已添加到侧栏「%s」', interface.nav_text)
        return True
    except Exception:
        log.error('资产趋势：添加到侧栏失败', exc_info=True)
        return False


def _schedule(attempt: int = 1) -> None:
    ok = install_sidebar()
    if ok or attempt >= MAX_ATTEMPTS:
        if not ok:
            log.info('资产趋势：未找到一条龙主窗口，跳过侧栏入口')
        return
    QTimer.singleShot(RETRY_DELAY_MS, lambda: _schedule(attempt + 1))


def install_sidebar_async(ctx=None) -> bool:
    """从任意线程请求把页面挂到侧栏。"""
    return run_in_main_thread(lambda: _schedule())
