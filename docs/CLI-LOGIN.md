# 从网页登录编程工具

进入「设置 → 账号与订阅」，确认机器名称后，在工具旁选择「登录」。直接从会话里的登录提示进入也会定位到对应机器。只有设备所有者可以操作。重新授权可能影响这台机器上使用同一默认账号的其他会话。

- Codex 会显示一次性设备码。请在 [OpenAI 的设备授权页](https://auth.openai.com/codex/device) 输入自己刚刚发起的设备码。个人账号或工作区可能需要先开启[设备码登录](https://learn.chatgpt.com/docs/auth)。网页等待 Codex 返回匹配的完成通知，并重新读取账号状态。
- Gemini 使用 Antigravity CLI。通过 Google 页面授权后，回到原窗口粘贴一次性授权码。只粘贴授权码，不要粘贴地址、密码或令牌。设备需要支持 [agy login --no-browser 和 --status](https://antigravity.google/docs/install/)。
- Claude Code 显示本机登录状态和[官方登录说明](https://code.claude.com/docs/en/authentication)。遵循 [Anthropic 的凭据使用说明](https://code.claude.com/docs/en/legal-and-compliance)，网页不接收 Claude.ai 的凭据或授权码。

完成后回到会话即可继续。已有草稿保留，失败的指令不会自动重发。关闭面板或切换机器会尝试取消当前请求，已经在官方页面完成的授权不会被撤销。

## 部署与边界

需要一起升级网页、云端 API 和目标 Linux 设备桥接。个人安装包和 Connect 安装包由构建脚本收录新模块。旧桥接和 Windows 桌面桥接不展示网页登录按钮。CLI 需要预先安装，且设备服务运行在要登录的系统用户下。

网页使用同源 POST `/api/codex/account-login?machine=…` 发起、查询、提交或取消。云端需要已认证账号、匹配的 Origin 和明确指定的自有设备。每个工具最多有一个进行中的请求，空等授权最多 10 分钟。请求标识、设备码和授权链接仅在当前流程中使用。Google 一次性授权码经网页服务转发至设备的 agy 标准输入，可能经过配置的中转服务。不要在代理开启请求体或响应体日志。长期凭据由各自 CLI 保管。网页服务不代存密码、访问令牌或刷新令牌。

测试使用隔离的模拟 CLI 和浏览器。真实账号的最终授权必须由账号本人在官方页面完成。
