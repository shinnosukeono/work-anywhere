# 稳定版本自动更新

设置中的「版本与更新」按所选设备显示当前版本、最新版本、更新说明、最近检查时间和安装状态。默认自动安装稳定版本；关闭后仍检查并下载，但安装必须点击「空闲时更新」。网页不会强制刷新正在进行的聊天。

这是 Work Anywhere 客户端自身的升级，不会安装或升级 Claude、Codex、Antigravity 等外部 CLI。

## 本版范围

- Linux 独立 `claude_bridge.py`：用新的用户服务 supervisor 接管后支持自动更新。
- Connect 安装版：Linux、WSL、macOS 和 Windows 使用同一套版本协议，安装包内置 supervisor。原平台的 systemd、launchd 或 Windows 登录启动方式保留。
- Linux 个人安装版：同样支持自更新，受控升级会转交有效的浏览器登录会话；用户主动停止后登录仍按原规则失效。
- 旧的 `desktop_bridge.py` 自动化桥接、iOS 原生壳、云端 API/Connect Python 服务不在此次客户端自动更新范围。旧客户端显示需要首次接入，不会误显示“已是最新”。

Linux 已有真实进程和安装包回归；Windows/macOS 的代码路径有便携回归，但还需要相应系统的真机发布验收。

本版正式版本采用完整程序包、空闲切换。已纳入自动更新的设备如果另行应用单模块热补丁，会被识别为本地程序修改并暂停自动安装；管理员应把修复作为正式版本发布，避免两套发布方式相互覆盖。

## 更新流程

启动后约 60–90 秒首次检查，此后约 30–33 分钟检查一次；「检查更新」立即触发后台检查。只有发布者明确发布的 `stable.json` 才会触发更新，普通 Git 提交和推送不会发布版本。

1. 从安装时固定的发布站点获取清单，检查版本序号、系统、数据格式和更新器版本。
2. 用每台设备的固定分组标识决定是否进入本轮发布。后台下载后检查大小、完整摘要、包内文件和 Python 可运行性。
3. 停止领取新任务，允许当前任务继续执行、审批、取消和接收消息。排队任务持久保存。
4. 当前任务结束后重新确认此版本仍在发布范围，进入短暂切换期，等待已经接收的写请求完成。切换期的新请求返回可重试状态，网页保留输入草稿。
5. 独立 supervisor 关闭旧工作进程，备份并替换程序，再启动新工作进程；新进程暂不领取队列。
6. 验证新版本、服务响应、原会话和排队消息完整保留后恢复执行。失败只恢复旧版程序，不恢复旧的会话状态文件。

如果本次更新包含更新器自身的代码，新更新器会接管进程，并等待服务重新可用后显示完成；个人安装版的有效浏览器登录也会一并交接。

更新进程异常时有事务记录可恢复；未通过检查的新工作进程不会因等待超时自行执行队列。更新器重新启动后会通过本机握手接管遗留进程，等待任务完成，不依靠可能被复用的 PID 强制结束任务。磁盘空间不足、下载失败、版本回退、包不完整或本地代码被修改都会停止安装。

同一失败版本不会无限自动重试，可等待下一版或手动重试。数据格式迁移、需要更新安装器协议的版本会要求手动升级，本版不自动执行数据迁移。

## 发布正式版本

在 `services/bridge/release_info.py` 增加 `VERSION` 和单调递增的 `SEQUENCE`。代码测试并提交后，在干净工作区使用 Connect 构建环境（`websockets==15.0.1`）构建：

```bash
.venv-connect/bin/python scripts/build_agent_release.py \
  --output /tmp/wa-release \
  --notes-file /tmp/wa-release-notes.txt \
  --rollout 10
```

生成 `bridge/`、`connect/`、`personal/` 三类包和清单。初次发布默认覆盖 10% 的设备。先部署支持新接口的云端和首次客户端，再发布清单。确认小范围部署结果后，使用同一包扩大到 100%；不能替换同一发布序号的程序内容。

在发布服务器上显式发布已经审核的构建产物：

```bash
python scripts/publish_agent_release.py \
  --source /tmp/wa-release --destination /opt/voice-ide/releases --rollout 10

python scripts/publish_agent_release.py \
  --source /tmp/wa-release --destination /opt/voice-ide/releases --rollout 100
```

安装包先写入，再原子替换清单。可把同一版本的发布比例设为 0 暂停尚未开始的安装；已经完成的设备不会降级。需要撤回已安装的版本时，发布修复后的更高版本和序号。

主站默认从 `ROOT/releases` 读取，或设置 `VOICEIDE_UPDATE_RELEASES`。Connect 默认从 `static/releases` 读取，或设置 `WA_UPDATE_RELEASES`。服务器服务账号需能读取该目录；清单和安装包是公开下载资源，目录中不得放置设备配置或凭据。

- 主站：`https://站点/updates/bridge/stable.json`、`/updates/personal/stable.json`。
- Connect：绑定站点的 `/updates/connect/stable.json`，例如 `https://站点/connect/updates/connect/stable.json`。
- 自建个人安装版可在首次安装时通过 `--update-feed` 指定自己的 HTTPS 清单地址；网页不能改变更新来源。

发布来源的信任边界是安装时配置的 HTTPS 站点：使用系统证书验证，拒绝 HTTP 远程源、跳转和清单指定的外部下载地址，安装包用 SHA-256 校验完整性。本版没有独立的离线签名密钥体系，不应将下载摘要误认为独立签名。只有回环地址允许 HTTP 本地测试。

## 现有设备首次接入

**安装版**：先等任务结束，按现有安装流程停止并安装一次新版。保留原设备绑定、设置和用户数据；不要重新绑定同一设备。此后 supervisor 会自行检查和安装正式版本。

**Linux 独立桥接**：首次没有握手机制，需要安排一次维护窗口。先等运行和排队任务结束，在设备独立终端停止旧服务，安装已经校验的完整 bridge 稳定包（包括 `release.json`，只含程序文件），再接入 supervisor：

```bash
python scripts/install_agent_update_service.py \
  --program ~/.local/share/workanywhere \
  --config ~/.config/workanywhere/config.json \
  --feed https://996.oridock.com/updates/bridge/stable.json
```

上述命令只输出将使用的配置。核对后加 `--apply`，给现有用户服务写入专属 drop-in 并启动。首次服务尚在运行、仍有任务、包与安装信息不一致，或命令位于待更新服务进程组中时，脚本拒绝修改。非 systemd 的独立桥接需要先由管理员配置对应启动方式；Connect 安装版不需要这个脚本。

## 检查与恢复

更新资料保存在该设备状态目录的 `updates/` 中：`status.json` 是当前状态，`last-success.json` 是最近成功回执，`transaction.json` 是未完成事务，`backup-*` 保存最近两次程序备份。不要恢复旧 `state.json`，也不要删除尚未完成的事务来强制继续。

认证后的 `/api/codex/updates` 仅接受读取状态，以及 `automatic` 布尔值或 `action: check/install`。云端限制设备所有者管理，团队共享设备不能修改更新策略；Connect 沿用设备所有权检查。下载 URL、命令和安装路径不能由网页提交。

主要回归：`test_release_updates.py`（真实进程、忙碌等待、队列、回滚、孤立进程恢复、下载与文件保护），`test_personal_updates.py`（真实安装包、更新器接管、等待设置保存、登录保留），`test_connect.py Connect.test_relay`（通过 HTTPS 发布真实安装包，保留设备绑定、原会话和任务执行次数），`test_mobile_updates.cjs`（手机/桌面、设备隔离、轮询停止），以及现有桥接和安装器回归。
