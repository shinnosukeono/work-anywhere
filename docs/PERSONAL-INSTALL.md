# Work Anywhere 个人版

把工作台装在平时运行 Agent 的 Linux 机器上。安装后可以从浏览器看会话，等原终端释放会话后再接着发消息。个人版独立运行，无需注册平台账号。团队共享、统一收件箱、推送和云端中转不在此版本内。

## 1. 准备

- 用自己平时运行 Agent 的 Linux 账号登录。不要用 root 或 sudo。
- 需要 Bash、常见 Linux 命令和 Python 3.10+，包含 sqlite3 和 zlib。安装器会自动查找可用版本。
- 在同一账号下确认 `codex`、`claude` 或 `agy` 至少有一个已经可以在终端使用。安装器检查可执行文件，不会替你登录或验证模型额度。
- 从可信来源取得 `workanywhere-install.sh` 并放到服务器主目录。如果拿到了配套校验文件，可以在该目录运行 `sha256sum -c workanywhere-install.sh.sha256`。请通过可信渠道核对发布者给出的摘要。

## 2. 在项目目录安装

```bash
bash ~/workanywhere-install.sh
```

也可以直接指定已有项目和本机端口。

```bash
bash ~/workanywhere-install.sh --project ~/my-project --port 19686
```

安装器会把程序写到 `~/.local/bin/workanywhere`，在后台启动工作台，打印发现的项目数、会话数和一次性登录链接。附加 `--no-start` 可仅安装和保存设置。首次启动可能需要一些时间读取历史。

默认项目只是起点。工作台还会发现当前账号主目录内受支持的 CLI 会话和 `~/workspace` 下的项目。登录者能查看对话和文件，也能用这个账号执行 Agent 任务。Codex 和 Claude Code 的个人版界面默认选择询问模式，Gemini 任务使用完全放权模式。仅在可信设备上登录，避免多人共用系统账号。

## 3. 打开工作台

**浏览器和 Agent 在同一台机器上**，直接打开终端中的链接。

**Agent 在远程服务器上**，在浏览器所在的设备建立 SSH 本地转发。把 `user@server` 换成日常使用的 SSH 目标。端口以安装器输出为准。

```bash
ssh -N -L 127.0.0.1:19686:127.0.0.1:19686 user@server
```

保持连接，在同一设备的浏览器打开终端打印的完整链接。手机可在支持本地端口转发的 SSH 客户端里，把本地 `127.0.0.1:19686` 转发到远端 `127.0.0.1:19686`。电脑上建立的转发仅供该电脑使用。

**已有私有 HTTPS 入口**，也可将专用域名的根路径代理至同机的 `http://127.0.0.1:19686`。代理需保留外部 Host 和浏览器的 Origin，支持事件流并关闭响应缓冲。用自己的地址替换示例，首次安装时执行

```bash
bash ~/workanywhere-install.sh --origin https://wa.example.com
```

该选项只设置允许的访问地址，不会创建域名、证书或隧道。服务始终绑定本机回环地址。不要把工作台暴露在公开网络上。

**登录链接一次有效，10 分钟过期。** 生成新链接后，之前未使用的链接立即失效。已登录浏览器的会话最长保留 30 天，重启服务后仍然有效。请勿把链接发给别人，或贴进工单、截图和聊天记录。

进入后，选择已安装的工具，在近期会话里打开一条熟悉的消息。没有历史时，点加号，在已有项目下新建会话。若提示原终端正在使用此会话，先让任务结束并退出原会话。在网页发送指令仍使用原 CLI 的账户和额度。

## 日常操作

| 需求 | 命令 |
| --- | --- |
| 查看运行状态 | `~/.local/bin/workanywhere status` |
| 生成新的一次性链接 | `~/.local/bin/workanywhere login` |
| 查看 Python、CLI 路径和服务状态 | `~/.local/bin/workanywhere doctor` |
| 停止服务并注销所有设备 | `~/.local/bin/workanywhere stop` |
| 主机重启后重新启动 | `~/.local/bin/workanywhere start` |
| 停服后改端口 | `~/.local/bin/workanywhere start --port 19700` |
| 停服后恢复本机访问 | `~/.local/bin/workanywhere start --origin ''` |
| 卸载程序并保留数据 | `~/.local/bin/workanywhere uninstall` |

同版本重复安装会保留默认项目和端口。升级或修改配置时，先停止服务，再运行新安装包。网页仍有运行中或排队中的任务时，停止和卸载会提示先处理这些任务。若新装了其他 CLI，停止后重新启动即可再次检测。

个人版把设置、会话索引、附件和运行日志保存在 `~/.local/share/workanywhere-personal/`，启动错误可查看其中的 `service.log`。卸载会保留这个目录和原 CLI 的文件。浏览器可能保存会话缓存，在弃用设备前请从设置中退出登录并清除该站点的数据。
