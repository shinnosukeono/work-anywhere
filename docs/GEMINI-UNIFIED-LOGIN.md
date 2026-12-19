# Antigravity 统一登录兼容

2026-12-19 在设备 217 的 agy 1.6.1 上确认：交互式 CLI 已成功登录，但只留下
`~/.gemini/antigravity-cli/antigravity-oauth-token-unified`，没有旧名
`antigravity-oauth-token`。后台的 `login --status`、`usage --json` 和流式启动曾同时返回未登录。
账户读取器也只识别旧文件。刷新网页不能修复文件读取差异。

账号读取器现在依次检查旧记录和统一登录记录。若后台仍报告未登录且只存在统一记录，账号接口返回
“已找到 Antigravity 统一登录记录，但后台 CLI 未通过登录检查”，不会把文件存在当成后台认证成功。
已有旧记录时保持 CLI 的账号优先级；不会因记录损坏而静默换到另一个账号。
Linux 无界面进程对两种文件登录都沿用现有环境设置，避免等待图形钥匙串解锁。

## 已安装设备的显式修复

使用运行桥接的同一 Linux 用户执行：

```sh
python3 scripts/repair_gemini_login.py
python3 scripts/repair_gemini_login.py --apply
```

第一条只检查。第二条在旧路径不存在、统一记录属于当前用户且权限为私有时，创建指向原文件的
相对符号链接，再通过官方 `agy login --status` 验证。没有额外的持久凭据副本，不改变令牌内容，
不覆盖已有登录记录；验证失败只删除自己创建的链接，不删除期间其他程序写入的新记录。
脚本不会由轮询自动调用，退出登录后也不会自动重建链接。

修复后检查 `agy usage --json` 和一轮最小任务，再检查桥接 `/projects` 中 Gemini 可用、
`/usage` 中账号为 ready 且额度不是 stale。原进程的额度轮询最长约五分钟、账号缓存约一分钟，
无需为了刷新这些状态重启运行中的任务。后台日志和发布记录只保存状态，不保存原始 CLI 输出或凭据。

回滚时只移除仍指向 `antigravity-oauth-token-unified` 的兼容符号链接；如果该路径已变成普通文件或
指向其他位置，保留并重新检查。不要恢复旧的凭据、会话状态文件，也不要删除统一登录文件。

验证：`scripts/test_account_details.py`、`scripts/test_claude_account.py`、
`scripts/test_repair_gemini_login.py`。官方认证说明：
[Antigravity Authenticate](https://antigravity.google/docs/install/)。
