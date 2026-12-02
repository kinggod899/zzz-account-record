from one_dragon_qt.services.app_setting.app_setting_provider import (
    AppSettingProvider,
    SettingType,
)

from .const import APP_ID


class AccountRecordAppSetting(AppSettingProvider):
    """运行卡片齿轮上的设置入口：只有两项，用轻量弹窗。"""

    app_id: str = APP_ID
    setting_type: SettingType = SettingType.FLYOUT

    @staticmethod
    def get_setting_cls() -> type:
        """延迟加载 Qt 组件，避免导入应用时就拉起界面。"""
        from .setting_flyout import AccountRecordSettingFlyout

        return AccountRecordSettingFlyout
