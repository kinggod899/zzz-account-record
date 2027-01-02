from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout

from one_dragon_qt.utils.config_utils import get_prop_adapter
from one_dragon_qt.widgets.app_setting.app_setting_flyout import AppSettingFlyout
from one_dragon_qt.widgets.setting_card.spin_box_setting_card import SpinBoxSettingCard
from one_dragon_qt.widgets.setting_card.switch_setting_card import SwitchSettingCard

from . import prefs, sidebar
from .config import WARN_DAYS_MAX, WARN_DAYS_MIN
from .const import APP_ID


class AccountRecordSettingFlyout(AppSettingFlyout):
    """配置项：月卡识别开关、剩余天数提醒阈值、小尾巴、侧栏资产趋势模块开关。"""

    def _setup_ui(self, layout: QVBoxLayout) -> None:
        """摆设置卡片。"""
        self.monthly_switch: SwitchSettingCard = SwitchSettingCard(
            icon='',
            title='识别月卡剩余天数',
            content='关闭后不进入月卡相关的两个画面，通知里也不会出现月卡信息',
            margins=self.card_margins,
        )
        layout.addWidget(self.monthly_switch)

        self.warn_days: SpinBoxSettingCard = SpinBoxSettingCard(
            icon='',
            title='剩余天数低于此值时提醒',
            content='可填 0-180。月卡剩余天数低于等于该值时，通知额外警告，并在桌面弹出提醒窗口',
            minimum=WARN_DAYS_MIN,
            maximum=WARN_DAYS_MAX,
            margins=self.card_margins,
        )
        layout.addWidget(self.warn_days)

        self.tail_switch: SwitchSettingCard = SwitchSettingCard(
            icon='',
            title='小尾巴',
            margins=self.card_margins,
        )
        layout.addWidget(self.tail_switch)

        self.sidebar_switch: SwitchSettingCard = SwitchSettingCard(
            icon='',
            title='显示资产趋势侧栏',
            content='关闭后立即移除左侧导航栏中的「资产趋势」入口，不影响资产记录与通知',
            margins=self.card_margins,
        )
        self.sidebar_switch.value_changed.connect(self._on_sidebar_toggled)
        layout.addWidget(self.sidebar_switch)

    def init_config(self) -> None:
        """从配置读出当前值。"""
        config = self.ctx.run_context.get_config(
            app_id=APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=self.group_id,
        )
        self.monthly_switch.init_with_adapter(get_prop_adapter(config, 'check_monthly_card'))
        self.warn_days.init_with_adapter(get_prop_adapter(config, 'monthly_card_warn_days'))
        self.tail_switch.init_with_adapter(get_prop_adapter(config, 'tail_enabled'))
        self.sidebar_switch.setValue(prefs.load_sidebar_enabled(self.ctx), emit_signal=False)

    def _on_sidebar_toggled(self, enabled: bool) -> None:
        """切换后立即持久化并装卸主窗口侧栏模块。"""
        sidebar.set_sidebar_enabled(self.ctx, enabled)
