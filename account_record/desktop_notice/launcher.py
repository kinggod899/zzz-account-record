"""把提醒窗口拉成独立进程，并管住「只留一个」。

## 为什么必须独立进程

提醒要在一条龙退出、游戏关掉之后仍然在屏幕上。挂在主程序界面线程上做不到：
主程序一退，进程内控件跟着没了。

## 两个 Windows 细节

- CREATE_BREAKAWAY_FROM_JOB（0x01000000）：集成启动器把自己套在 Job Object 里并设了
  JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE，不脱离的话启动器一退，提醒会被系统一起杀掉。
  subprocess 没导出这个常量，写数字。
- DETACHED_PROCESS：脱离控制台与进程组。stdio 一律接 DEVNULL，否则 DETACHED 下
  拿不到控制台句柄会报错。

## 只留一个

反复触发不叠窗：启动前先看 pid 文件里的旧进程还活不活，活着就结束它，再起新的。
pid 文件放插件数据目录，用 psutil 校验命令行含脚本名，防 pid 复用误杀。
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path

from one_dragon.utils.log_utils import log

HOST_FILE_NAME = 'host.py'
PID_FILE_NAME = 'reminder_host.pid'
_ALWAYS_BREAKAWAY = 0x01000000


def _notice_dir() -> Path:
    """本文件所在的 desktop_notice 目录。"""
    return Path(__file__).resolve().parent


def _plugin_dir() -> Path:
    """插件根目录（desktop_notice 的上一级）。"""
    return _notice_dir().parent


def _repo_src_dir() -> Path:
    """主程序的 src 目录；插件放哪一层不固定，按父目录逐级往上找。"""
    for parent in _plugin_dir().parents:
        candidate = parent / 'src'
        if candidate.is_dir() and (candidate / 'one_dragon').is_dir():
            return candidate
    return _plugin_dir()


def resolve_pythonw(ctx) -> str:
    """找启动子进程用的解释器，优先 pythonw.exe 免得弹黑框。

    顺序：配置里 python 同目录的 pythonw → 当前解释器同目录的 pythonw → 当前解释器。
    打包成 exe 后 sys.executable 是启动器，所以优先用配置里的。
    """
    candidates: list[Path] = []

    python_path: str = ''
    if ctx is not None:
        env_config = getattr(ctx, 'env_config', None)
        python_path = str(getattr(env_config, 'python_path', '') or '')
    if python_path:
        configured = Path(python_path)
        candidates.append(configured.with_name('pythonw.exe'))
        candidates.append(configured)

    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / 'pythonw.exe')
    candidates.append(exe_dir / 'python.exe')

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def _pid_file(ctx, app_id: str) -> Path | None:
    """pid 文件路径；拿不到插件数据目录时返回 None。

    app_id 由调用方传进来，这样本模块不用相对导入插件的父级模块
    （desktop_notice 是子包，向上一层取 const 会破坏模块边界）。
    """
    if ctx is None or not app_id:
        return None
    getter = getattr(ctx, 'get_plugin_data_dir', None)
    if not callable(getter):
        return None

    try:
        return Path(getter(app_id)) / PID_FILE_NAME
    except Exception:
        log.warning('获取插件数据目录失败，提醒进程不做去重', exc_info=True)
        return None


def _kill_previous(pid_file: Path | None) -> None:
    """结束上一次留下的提醒进程（如果它还活着）。"""
    if pid_file is None or not pid_file.is_file():
        return
    try:
        pid = int(pid_file.read_text(encoding='utf-8').strip() or '0')
    except (OSError, ValueError):
        pid = 0
    if pid <= 0:
        with contextlib.suppress(OSError):
            pid_file.unlink()
        return

    if pid != os.getpid():
        try:
            import psutil

            if psutil.pid_exists(pid):
                process = psutil.Process(pid)
                if HOST_FILE_NAME in ' '.join(process.cmdline()):
                    process.kill()
                    process.wait(timeout=5)
        except Exception:
            log.debug('结束上一次的提醒进程失败，忽略', exc_info=True)

    with contextlib.suppress(OSError):
        pid_file.unlink()


def _creation_flags() -> int:
    """让子进程脱离当前 Job 与控制台。"""
    if sys.platform != 'win32':
        return 0
    flags: int = getattr(subprocess, 'DETACHED_PROCESS', 0x00000008)
    flags |= getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
    flags |= _ALWAYS_BREAKAWAY
    return flags


def _anchor_text(rect: object | None) -> str | None:
    """把 Rect 转成 host 需要的 left,top,width,height 文本。"""
    if rect is None:
        return None
    try:
        left = int(rect.x1)
        top = int(rect.y1)
        width = int(rect.width)
        height = int(rect.height)
    except (TypeError, ValueError, AttributeError):
        return None
    if width <= 0 or height <= 0:
        return None
    return f'{left},{top},{width},{height}'


def _spawn(command: list[str], env: dict[str, str]) -> subprocess.Popen | None:
    """按「先脱离、失败再降级」的顺序起子进程。"""
    attempts: list[int] = [_creation_flags(), getattr(subprocess, 'DETACHED_PROCESS', 0)]
    for flags in attempts:
        try:
            return subprocess.Popen(
                command,
                cwd=str(_notice_dir()),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                close_fds=True,
            )
        except OSError:
            log.debug('提醒进程启动失败，flags=%s，尝试降级', flags, exc_info=True)
    return None


def show_desktop_notice(
    ctx,
    message: str,
    anchor: object | None = None,
    auto_close_seconds: float = 0.0,
    click_through: bool = True,
    app_id: str = '',
) -> bool:
    """拉起（或替换）桌面提醒窗口进程。

    调用一次就返回，不等窗口关闭；窗口一直活到用户点击为止。

    Args:
        ctx: 一条龙上下文，用来说明器与插件数据目录；可以为 None。
        message: 要显示的文案。
        anchor: 落点锚点（通常是游戏窗口的 Rect），None 表示贴主屏顶部。
        auto_close_seconds: 自动关闭的秒数，0 表示常驻。
        click_through: True（默认）整窗点击穿透，只能点右上角 × 关闭。
        app_id: 插件标识，用来定位 pid 文件所在的插件数据目录。

    Returns:
        是否成功拉起进程。
    """
    host = _notice_dir() / HOST_FILE_NAME
    if not host.is_file():
        log.error('提醒宿主文件不存在：%s', host)
        return False

    pid_file = _pid_file(ctx, app_id)
    _kill_previous(pid_file)

    # 启动的不是外部程序：就是本插件 desktop_notice/host.py，用 Python 解释器跑它。
    # 解释器取一条龙配置里的 python（同目录的 pythonw，避免弹黑框），
    # 不启动任何用户没装的东西。
    command: list[str] = [
        resolve_pythonw(ctx),
        str(host),
        '--message',
        message,
        '--src-dir',
        str(_repo_src_dir()),
        '--src-dir',
        str(_plugin_dir()),
        '--click-through',
        'on' if click_through else 'off',
    ]
    anchor_text = _anchor_text(anchor)
    if anchor_text is not None:
        command += ['--anchor', anchor_text]
    if auto_close_seconds > 0:
        command += ['--auto-close', f'{auto_close_seconds:.3f}']

    env = os.environ.copy()
    # 换解释器时这两项可能还指着旧 venv，会让子进程启动失败
    for key in ('PYTHONHOME', 'PYTHONPATH'):
        env.pop(key, None)
    env['PYTHONIOENCODING'] = 'utf-8'

    process = _spawn(command, env)
    if process is None:
        log.error('拉起提醒进程失败')
        return False

    if pid_file is not None:
        with contextlib.suppress(OSError):
            pid_file.parent.mkdir(parents=True, exist_ok=True)
            pid_file.write_text(str(process.pid), encoding='utf-8')

    log.info('已拉起月卡提醒窗口进程 pid=%s', process.pid)
    return True
