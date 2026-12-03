"""提醒窗口的独立进程入口。

单独一个进程的目的只有一个：**一条龙退出、游戏关掉都不能把它带走**。
父进程用脱离式启动方式（见 launcher.py）拉起本文件，本进程有自己的 Qt 事件循环，
和一条龙没有任何句柄或线程关系。

命令行：
    pythonw host.py --message "警告，月卡即将到期，请速速充值"
    pythonw host.py --message "..." --anchor 100,50,1600,900
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _ensure_sys_path(extra_dirs: list[str] | None) -> None:
    """把本文件所在目录与外部传来的目录加入模块搜索路径。

    本目录排在前面：notice_window.py 就放在同级，避免被别处同名模块抢走。
    """
    here = Path(__file__).resolve().parent
    candidates: list[Path] = [here.parent, here]
    for raw in extra_dirs or []:
        if raw:
            candidates.append(Path(raw))
    for path in candidates:
        text = str(path)
        if path.is_dir() and text not in sys.path:
            sys.path.insert(0, text)


def _parse_anchor(raw: str | None) -> tuple[int, int, int, int] | None:
    """解析 --anchor，格式为 left,top,width,height（物理像素）。"""
    if not raw:
        return None
    parts = [item.strip() for item in raw.split(',')]
    if len(parts) != 4:
        return None
    try:
        left, top, width, height = (int(item) for item in parts)
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return left, top, width, height


def parse_args(argv: list[str]) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description='月卡到期提醒窗口（独立进程）')
    parser.add_argument('--message', required=True, help='提醒文案')
    parser.add_argument('--anchor', default=None, help='落点锚点 left,top,width,height（物理像素）')
    parser.add_argument('--auto-close', type=float, default=0.0, help='多少秒后自动关闭，0 表示常驻')
    parser.add_argument('--src-dir', action='append', default=[], help='额外加入 sys.path 的目录，可重复')
    parser.add_argument('--click-through', choices=('on', 'off'), default='on', help='on 整窗穿透，只能点 ×')
    return parser.parse_args(argv)


def _load_run_notice():
    """按文件路径加载同目录的 notice_window.py，不依赖模块名解析。

    这里刻意不写 `import notice_window`：本文件是被独立进程直接执行的脚本，
    没有包上下文，靠 sys.path 上恰好有本目录才能 import 成功 —— 换个启动方式
    或某个环境把 sys.path 改了就会失败。按文件路径显式加载，路径由
    `__file__` 推出来，装到哪都能找对。
    """
    module_path = Path(__file__).resolve().parent / 'notice_window.py'
    if not module_path.is_file():
        raise FileNotFoundError(f'提醒窗口模块缺失: {module_path}')

    import importlib.util

    spec = importlib.util.spec_from_file_location('account_record_notice_window', module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f'无法加载提醒窗口模块: {module_path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.run_notice


def main(argv: list[str] | None = None) -> int:
    """启动提醒窗口并阻塞到用户关闭。"""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    _ensure_sys_path(args.src_dir)

    run_notice = _load_run_notice()

    code = run_notice(
        message=args.message,
        anchor=_parse_anchor(args.anchor),
        auto_close_seconds=args.auto_close,
        click_through=args.click_through == 'on',
    )
    # 窗口关掉就等于这次提醒结束：直接终止，不留后台进程
    sys.stdout.flush()
    os._exit(code)


if __name__ == '__main__':
    raise SystemExit(main())
