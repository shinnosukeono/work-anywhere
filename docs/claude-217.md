# 217 Claude、Codex、Gemini 接入

- 登录入口：`https://996.oridock.com`，账号 `jontyhuang`。密码只保存在 nginx 密码哈希文件中。
- 设备：`cil-ami-gpu1`，Tailscale 地址 `100.81.183.30`，Linux 用户 `jghuang`。
- 默认项目：`/home/jghuang/mat_llm`。按工具导入该 Linux 用户主目录内的原有项目和主会话；不导入子代理会话。
- Claude：`/home/jghuang/.npm-global/bin/claude`，沿用设备上已登录的订阅。
- 用户已明确授权项目修改、命令执行、桥接安装和自动启动。CLI 使用 `bypassPermissions`；这是授权模式，不是文件系统沙箱。

## 运行方式

217 上的用户服务 `workanywhere-claude.service` 运行 `~/.local/share/workanywhere/claude_bridge.py`，监听 `127.0.0.1:18998`。配置、独立令牌和持久会话记录在 `~/.config/workanywhere/`。该用户已启用 systemd linger，退出登录后服务继续运行。

云端 `workanywhere-jonty-tunnel.service` 经 Tailscale 和普通 SSH，将云端 `127.0.0.1:18998` 转发到设备同名端口。桥接 API 不开放公网监听。云端专用 SSH 私钥为 `/root/.ssh/workanywhere_jonty_217`，权限为 0600。

`/etc/voiceide-workspaces.json` 将 `jontyhuang` 映射至该端口；云端令牌文件为 `/etc/voiceide-jonty-token`。账号原名 `JONTY 黄` 已替换。原有管理员工作区仍连接自己的 18997 桥接。

## 会话行为

手机侧按 Codex、Gemini、Claude 图标切换，各自显示对应项目和会话。管理员也显示工具入口，尚未接入的工具禁用。

Claude 通过原有 JSONL 读取历史并使用 `--resume` 续聊。Codex 从本机数据库导入会话、从 rollout 读取历史，升级后通过[独立 CLI](CODEX-SHARED-SETTINGS.md) 的 `thread/resume` 续聊。归档的 Codex 主会话也展示，并标注已归档。

Gemini 沿用已登录的 `/home/jghuang/.gemini/bin/agy`（Antigravity CLI），使用 `--output-format stream-json` 和 `--conversation`。只接入 CLI 的会话，旧版共享文件仍检查占用状态。历史仅提取搜索索引中按字节偏移定位的用户和助手文本；桥接新执行的轮次另行持久保存。模型列表来自该设备实际返回的 Gemini 模型。配置中的 `gemini_enabled` 控制入口是否启用。

正在本机工具中运行的会话需完成后再续聊，避免两个进程同时写同一会话。此接入不提供对 IDE 正在执行的轮次实时插入指令。

Claude 模型列表每 15 分钟通过 CLI 的 `initialize` 控制请求同步，保留真实选择 ID，展示其返回的具体版本和默认模型。`claude_account.py` 在独立后台线程读取本机 OAuth 登录，访问 Claude 自身使用的 `/api/oauth/usage`，每分钟更新五小时、每周及模型专属额度；凭据不离开设备、不回传浏览器。读取失败会保留上次成功结果并标注过期。该额度接口不是本项目控制的公开稳定接口，升级 Claude 后应检查兼容性。前端按当前工具筛选额度。

设备上按顺序执行任务；同一会话运行时立即执行返回提示，排队执行会等待。手机可在任务运行时切换页面。会话和排队状态持久保存；桥接重启后，正在执行的任务标记失败，避免自动重复执行产生副作用。

## 验证与维护

- `python scripts/test_claude_bridge.py` 检查任务校验、排队、CLI 新建和续聊、失败状态。
- `python scripts/test_native_sessions.py` 检查原生历史解析及项目范围。
- `node scripts/test_mobile_providers.cjs` 检查工具切换、模型筛选及移动端布局。
- 用户服务：`systemctl --user status workanywhere-claude`。
- 云端隧道：`systemctl status workanywhere-jonty-tunnel`。
- 已实测：手机账号登录、新建会话、记忆续聊、服务重启后历史保留、只读 `pwd` 在项目目录执行。
- 已验证：朋友账号访问管理员会话返回 404，访问旧管理员任务 API 返回 403；管理员 Codex 接口仍正常。

部署回滚备份位于云端 `/opt/voice-ide-backups/`。令牌与密码不得提交到仓库。
