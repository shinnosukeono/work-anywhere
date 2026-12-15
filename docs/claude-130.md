# 130 Claude、Codex、Gemini 接入

- 设备：`hpc-boan-gpu1`，局域网地址 `10.96.184.130`，Linux 用户 `jianguo`（在 sudo 组，密码不在这里）。217 可用密钥免密 SSH 登录。Ubuntu 22.04，4×H100 NVL，多人共用（约 45 个登录），根分区已用 98%。
- 状态（2026-12-07）：桥接已安装并在本机验证通过；217 上的转发已建好，云端连接方式定为经 217 中转。等管理员做下面「方式二」的三步，网页上才会出现 130。

## 运行方式

和 217/218 不同，这台机器没有 D-Bus（`/run/dbus` 不存在），`systemctl --user`、`loginctl` 都连不上，也就不能用用户级 systemd 服务。修复要 root，而且是多人共用的机器，所以没动系统，改用 cron 守护：

- `~/.local/share/workanywhere/run-bridge.sh`：用 `flock` 保证只有一份，循环运行桥接，退出 3 秒后重启；日志 `bridge.log`（超过 10MB 轮转一次）。
- crontab：`@reboot` 和每 5 分钟各调用一次，已有的 resmon 任务保留不变。
- 重启桥接：`~/.local/share/workanywhere/restart-bridge.sh`（结束桥接进程，3 秒内自动重启）。只在没有运行或排队的网页任务时执行。和 systemd 的 `KillMode=control-group` 不同，它不会结束桥接启动的 AI 进程。
- Python：uv 安装的 3.12，`~/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12`。
- 桥接文件取自 main `05e3361`（与 217 当前一致），只监听 `127.0.0.1:18998`。配置、令牌、会话记录在 `~/.config/workanywhere/`（0700）；令牌是新生成的。
- Claude：`~/.local/bin/claude`（2.1.302，原生安装，机器上没有 node）。Codex 升级前需按[独立 CLI 安装说明](CODEX-SHARED-SETTINGS.md)准备 Linux x64 包，这台机器可以直接运行包中的二进制文件。Gemini：`~/.gemini/bin/agy`，**未登录**，需要在 130 的终端里运行一次 `~/.gemini/bin/agy` 登录，然后重启桥接。
- 默认项目：主目录 `/home/jianguo`，设备名 `130`。

## 已验证（2026-12-07）

- 不带令牌返回 403。`/projects`：设备 `130`，Claude、Codex 可用，Gemini 未登录；导入 19 个项目，Claude 36、Codex 23、Gemini 4 个会话。
- `/models`：Claude 14、Codex 9、Gemini 15。`/usage`：Claude 5 小时 51%、周 88%；Codex 周 26%；Gemini 提示未登录。
- 在主目录项目里用 Claude、Codex 各新建一个会话发送「只回复 ok」，都完成并回复 `ok`（两条测试会话保留）。

## 云端如何连到 130

不再需要管理员。2026-12-07 做了设置里的「内网设备」（设计见 `docs/superpowers/specs/2026-12-07-relay-devices-design.md`）：217 的桥接自己维护到 130 的 SSH 转发、保存 130 的令牌，云端把 `217/130` 的请求经现有的 217 隧道交给 217。

- 已添加（2026-12-08 06:46，经 217 的桥接 `POST /relays`）：217 的 `relays.json` 里有 130，转发在运行；经转发跑通了 `/usage`、一轮 Claude「只回复 ok」和实时事件。网页刷新后机器切换里出现「130」（云端在 217 回答项目列表时记下它）。
- 前提已满足：217 能免密登录 130，130 的桥接在运行（已带 `relays.py`）。
- 先前手工建的 217 用户服务 `workanywhere-130-relay`（19000 端口）已删除，Tailscale 共享邀请也不再需要。
- 云端 `app.py` 和网页已带这个功能（2026-12-07 22:26 起）。

## 维护

- 状态：`ssh jianguo@10.96.184.130 'pgrep -af workanywhere/claude_bridge.py; tail -5 ~/.local/share/workanywhere/bridge.log'`
- 更新桥接：把三个文件复制到 130 的 `~/.local/share/workanywhere/`（先在私有目录 `mktemp -d ~/.cache/wa-deploy-XXXX` 里检查语法），确认 `state.json` 没有运行或排队的任务，备份后执行 `restart-bridge.sh`。
- 中转：`systemctl --user status workanywhere-130-relay`（在 217 上）。
