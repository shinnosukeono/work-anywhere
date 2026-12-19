# Antigravity 统一登录兼容

2026-12-19 在设备 217 的 agy 1.6.1 上确认：交互式 CLI 已成功登录，但只留下
`~/.gemini/antigravity-cli/antigravity-oauth-token-unified`，没有旧名
`antigravity-oauth-token`。后台的 `login --status`、`usage --json` 和流式启动曾同时返回未登录。
账户读取器也只识别旧文件。刷新网页不能修复文件读取差异。

218 的后续核验发现另一种情况：旧文件与新统一登录记录属于不同账号。CLI 已切换到新账号，
按文件名优先读取仍会显示旧账号。因此桥接现在通过配置中的 CLI 执行 `agy login --status`，
以它返回的当前账号为准；旧的额度失败缓存不会覆盖本次成功的登录检查。
状态命令失败时只报告读取失败，不回退到可能属于另一账号的旧文件；未知的成功输出格式不推测邮箱。
这一路径只查询，不切换账号，不复制或覆盖两份登录记录。

未配置 CLI 的兼容调用仍支持旧记录和统一记录，但它不用于当前桥接的账号判断。
Linux 无界面进程对两种文件登录都沿用现有环境设置，避免等待图形钥匙串解锁。

218 的 systemd 环境复查还确认：agy 1.6.1 根据 SSH 环境标记选择文件登录路径。
相同用户、同一二进制和登录记录，在 SSH 下成功、没有 SSH 标记的后台服务中失败；
仅关闭 DBus 不足以修复。对已有统一登录文件且没有图形会话和真实 SSH 标记的 Linux 子进程，
桥接使用 `SSH_CONNECTION=127.0.0.1 0 127.0.0.1 0` 选择该文件登录路径。
这是 CLI 1.6.1 的兼容标记，不会建立 SSH 连接；只传给 Gemini 子进程，保留父进程环境、
真实 SSH 信息及原始登录文件。账号读取、额度/模型查询和任务执行必须使用同一环境辅助函数。
部署预检必须复制实际服务的环境验证，不能只在 SSH shell 中检查。

后台还会检查两个登录文件的修改时间、大小和 inode。终端登录、换号或退出造成记录变化时，
下一轮后台检查重新读取额度和模型，不再等待五分钟的旧额度缓存到期。没有变化时保留原轮询频率；
检查不读取令牌内容。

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
`/usage` 中账号为 ready 且额度不是 stale。未升级进程的额度轮询最长约五分钟、账号缓存约一分钟，
无需为了刷新这些状态重启运行中的任务。后台日志和发布记录只保存状态，不保存原始 CLI 输出或凭据。

回滚时只移除仍指向 `antigravity-oauth-token-unified` 的兼容符号链接；如果该路径已变成普通文件或
指向其他位置，保留并重新检查。不要恢复旧的凭据、会话状态文件，也不要删除统一登录文件。

验证：`scripts/test_account_details.py`、`scripts/test_claude_account.py`、
`scripts/test_repair_gemini_login.py`。官方认证说明：
[Antigravity Authenticate](https://antigravity.google/docs/install/)。
