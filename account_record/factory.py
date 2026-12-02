from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.application.application_factory import ApplicationFactory
from one_dragon.base.operation.application_base import Application

from . import const
from .app import AccountRecordApp
from .config import AccountRecordConfig

if TYPE_CHECKING:
    from zzz_od.context.zzz_context import ZContext


class AccountRecordFactory(ApplicationFactory):
    """由插件发现机制注册；进一条龙默认应用组，也可单独运行。"""

    def __init__(self, ctx: ZContext) -> None:
        """保存上下文，实例配置由工厂缓存管理。"""
        super().__init__(const)
        self.ctx: ZContext = ctx

    def create_application(self, instance_idx: int, group_id: str) -> Application:
        """按调用者指定的账号与应用组创建应用。

        运行记录用父类的每日记录（DEFAULT_GROUP=True 时按区服刷新点重置），
        当天成功过一条龙就跳过这个应用。
        """
        return AccountRecordApp(
            self.ctx,
            self.get_config(instance_idx, group_id),
            self.get_run_record(instance_idx),
        )

    def create_config(self, instance_idx: int, group_id: str) -> AccountRecordConfig:
        """创建应用配置。"""
        return AccountRecordConfig(instance_idx, group_id)
