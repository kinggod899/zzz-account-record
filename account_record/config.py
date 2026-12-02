from __future__ import annotations

from one_dragon.base.operation.application.application_config import ApplicationConfig

from .const import APP_ID

WARN_DAYS_MIN: int = 0
WARN_DAYS_MAX: int = 180
WARN_DAYS_DEFAULT: int = 15


class AccountRecordConfig(ApplicationConfig):
    """资产记录的设置：是否识别月卡、剩余多少天开始提醒。"""

    def __init__(self, instance_idx: int, group_id: str) -> None:
        """加载当前账号与应用组的配置。"""
        super().__init__(APP_ID, instance_idx, group_id)

    @property
    def check_monthly_card(self) -> bool:
        """是否识别月卡剩余天数；关掉时整条月卡流程都不跑。"""
        value = self.get('check_monthly_card', True)
        return True if value is None else bool(value)

    @check_monthly_card.setter
    def check_monthly_card(self, new_value: bool) -> None:
        """保存月卡识别开关。"""
        self.update('check_monthly_card', bool(new_value))

    @property
    def monthly_card_warn_days(self) -> int:
        """剩余天数低于等于这个值时额外提醒，取值 0-180。

        配置被手改成越界值或非数字时按默认值处理，不让旧配置把流程顶崩。
        """
        value = self.get('monthly_card_warn_days', WARN_DAYS_DEFAULT)
        try:
            days = int(value)
        except (TypeError, ValueError):
            return WARN_DAYS_DEFAULT
        if days < WARN_DAYS_MIN or days > WARN_DAYS_MAX:
            return WARN_DAYS_DEFAULT
        return days

    @monthly_card_warn_days.setter
    def monthly_card_warn_days(self, new_value: int) -> None:
        """保存提醒阈值，越界值夹到合法区间。"""
        days = max(WARN_DAYS_MIN, min(WARN_DAYS_MAX, int(new_value)))
        self.update('monthly_card_warn_days', days)

    @property
    def tail_enabled(self) -> bool:
        """小尾巴：开启后在通知末尾随机附一段话。默认关闭。"""
        value = self.get('tail_enabled', False)
        return False if value is None else bool(value)

    @tail_enabled.setter
    def tail_enabled(self, new_value: bool) -> None:
        """保存小尾巴开关。"""
        self.update('tail_enabled', bool(new_value))
