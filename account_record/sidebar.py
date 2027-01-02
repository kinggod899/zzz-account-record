"""把「资产趋势」页面挂到一条龙主窗口的侧栏上。

思路与任务看板插件一致：插件是在一条龙初始化上下文的后台线程里被导入的，
而创建控件、改导航栏必须在 GUI 主线程，所以用 ``run_in_main_thread`` 把安装
动作排队回主线程；一次没找到主窗口就隔一会儿重试几次，失败也不影响主流程。
"""

from __future__ import annotations

from PySide6.QtCore import QMetaObject, QObject, Qt, QTimer, Slot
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


def install_sidebar(ctx=None, window=None, force: bool = False) -> bool:
    """在主窗口侧栏添加「资产趋势」页面。必须在主线程调用。

    Args:
        ctx: 一条龙上下文，缺省时从主窗口读取。
        window: 主窗口实例，缺省时自动查找。
        force: 为 True 时忽略持久化的关闭状态（供设置开关即时开启）。
    """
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

    if not force:
        from . import prefs

        if not prefs.load_sidebar_enabled(ctx):
            log.info('资产趋势：侧栏入口已按用户设置关闭，跳过挂载')
            return True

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


def uninstall_sidebar(window=None) -> bool:
    """从主窗口侧栏和页面栈移除「资产趋势」页面。必须在主线程调用。"""
    app = QApplication.instance()
    if app is None:
        return False

    if window is None:
        window = _find_main_window(app)
    if window is None:
        return False

    try:
        from .trend_ui import OBJECT_NAME, AssetTrendInterface

        interface = window.findChild(AssetTrendInterface, OBJECT_NAME)
        if interface is None:
            return True

        stacked = getattr(window, 'stackedWidget', None)
        if stacked is not None and stacked.currentWidget() is interface:
            for idx in range(stacked.count()):
                candidate = stacked.widget(idx)
                if candidate is not None and candidate is not interface:
                    stacked.setCurrentWidget(candidate)
                    break

        nav = getattr(window, 'navigationInterface', None)
        if nav is not None and hasattr(nav, 'removeWidget'):
            nav.removeWidget(OBJECT_NAME)

        if stacked is not None:
            stacked.removeWidget(interface)
        interface.setParent(None)
        interface.deleteLater()
        log.info('资产趋势：已从侧栏卸载')
        return True
    except Exception:
        log.error('资产趋势：从侧栏卸载失败', exc_info=True)
        return False


def set_sidebar_enabled(ctx, enabled: bool, window=None) -> bool:
    """保存侧栏开关并立即挂载或卸载「资产趋势」页面。"""
    from . import prefs

    flag = prefs.save_sidebar_enabled(ctx, enabled)
    if flag:
        return install_sidebar(ctx=ctx, window=window, force=True)
    return uninstall_sidebar(window=window)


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
