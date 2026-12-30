"""账号资产记录插件入口。

框架导入插件包时，延后把「资产趋势」页面挂到一条龙主窗口侧栏。
所有 Qt 相关操作都包在 try 里：没有图形界面（纯命令行/测试）时不影响应用本身。
"""

from __future__ import annotations

from one_dragon.utils.log_utils import log

try:
    from .sidebar import install_sidebar_async, run_in_main_thread

    def _install_sidebar() -> None:
        """等主窗口和上下文都就绪后再挂侧栏页面。"""
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1500, lambda: install_sidebar_async(None))

    run_in_main_thread(_install_sidebar)
except Exception:
    log.error('资产趋势：界面初始化失败', exc_info=True)
