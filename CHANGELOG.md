# 更新日志

## v1.1.0

- 为规避枪毙风险，新增「显示资产趋势侧栏」开关（应用齿轮设置）：默认开启，关闭后立即移除左侧导航栏中的「资产趋势」入口并记忆状态，不影响资产记录与通知。
- 增强调频界面识别失败时的诊断日志：记录截图尺寸、`按钮-信源清单` OCR 文本与 `货币条` 识别结果，便于排查类似 [#3](https://github.com/kinggod899/zzz-account-record/issues/3) 的问题。

## v1.0.0

- 新增「资产趋势」：通知趋势行、侧栏「资产趋势」页（拖动排序 / 隐藏、样式自定义、方块大小）、离线 HTML 报告（`plugin_data/account_record/trend.html`），偏好存 `trend_prefs.json`。
- 月卡提醒窗口改为按文件路径加载 `notice_window.py`，不再依赖 `sys.path`。
- 感谢 @wr516516 贡献的 PR [#2](https://github.com/kinggod899/zzz-account-record/pull/2)。

## v0.1.1

- 提醒窗口按文件路径加载，不依赖 `sys.path` 模块名。

## v0.1.0

- 账号资产记录插件首个版本：每天记录丁尼、菲林、母带与可抽次数，可选记录月卡剩余天数并在桌面留下提醒窗口。
