# zzz-account-record

绝区零一条龙的第三方插件：每天记录丁尼、菲林、母带与可抽次数，可选记录月卡剩余天数。

插件本体在 [`account_record/`](account_record/)，安装、用法与设置见
[account_record/README.md](account_record/README.md)。

## 开发

```shell
# 本地校验插件结构
python scripts/validate_plugin.py --strict

# 打包
python scripts/package_plugin.py
```

## 发布

改 `account_record/plugin.json` 的 `version`（并递增 `versionCode`），然后：

```shell
git tag v0.1.0
git push origin v0.1.0
```

工作流会校验、打包 `account_record.zip` 并创建 Release。

## 许可

[MIT](LICENSE)
