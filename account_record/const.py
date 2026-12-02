"""账号资产记录的常量。

应用身份、画面与区域名集中放这里，代码里不散落字符串。
版本、作者、简介只写在 plugin.json。
"""

APP_ID = "account_record"
APP_NAME = "账号资产记录"
DEFAULT_GROUP = True
NEED_NOTIFY = False
"""推送由本应用自己拼内容后发出（带数值对比），不走框架的开始/结束通知，免得一次运行推两条。"""

SCREEN_INFO_DIR = 'screen_info'
"""插件自带的画面定义目录。"""

SCREEN_MENU: str = '资产-菜单主界面'
"""按 ESC 后的菜单画面（图一），右上角有丁尼和菲林。"""

SCREEN_PULL: str = '资产-调频界面'
"""按 F4 打开的调频画面（图四），右上角有母带。"""

SCREEN_STORE: str = '资产-信源清单'
"""从调频画面左下角点进来的兑换界面（图三）。"""

SCREEN_CARD: str = '资产-绳网会员'
"""信源清单里点「绳网会员」进入的月卡界面（图二）。"""

AREA_DINNY: str = '丁尼'
AREA_FILM: str = '菲林'
AREA_TAPE: str = '母带'
AREA_MONTHLY_DAYS: str = '剩余天数'
AREA_OPEN_STORE: str = '按钮-信源清单'
AREA_OPEN_CARD: str = '按钮-绳网会员'

DINNY_RANK_FROM_RIGHT: int = 1
"""窄框读空时，丁尼在货币栏里从右往左数第几个数（0 是最右）。"""

FILM_RANK_FROM_RIGHT: int = 0
"""窄框读空时，菲林在货币栏里从右往左数第几个数：贴着最右。"""

TAPE_RANK_FROM_RIGHT: int = 0
"""窄框读空时，母带在货币栏里从右往左数第几个数：也是贴着最右。"""

FILM_PER_PULL: int = 160
"""一次调频消耗的菲林数量，用来把菲林折算成抽数。"""

NOTICE_TITLE: str = '绝区零资产记录'
DESKTOP_WARNING_TEXT: str = '警告，月卡即将到期，请速速充值'
"""月卡低于阈值时的桌面弹窗文案。"""
