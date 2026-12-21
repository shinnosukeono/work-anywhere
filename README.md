# Work Anywhere

[简体中文](README.md) · [English](README.en.md) · [日本語](README.ja.md)

在手机或电脑浏览器上打开自己服务器里的 Agent 会话，查看进度、回答问题，或接着发下一条指令。

在登录页或「设置 → 常用 → 界面语言」选择简体中文、English 或日本語。选择保存在当前浏览器，切换时会重新加载页面。项目名、会话标题、消息和代码保留原文。

## 网站注册与设备绑定

客户试用请使用 [Work Anywhere 自助接入版](docs/CONNECT.md)。在登录页点击「创建账户」或直接访问该站点的 `/register`。按页面提示注册并设置密码后，点击「添加设备」，在运行 Agent 的环境中执行网站生成的命令。Windows 原生版（试用）使用普通 PowerShell，Linux、WSL 和 macOS（试用）使用 Bash，再将终端显示的六位绑定码填回网页。设备会主动连接 VPS，无需开放客户机端口。手机和电脑都可以登录。

在仓库根目录构建并本机试跑，使用 Python 3.11 或更新版本。

```bash
python3.11 -m venv .venv-connect
.venv-connect/bin/python -m pip install -r services/connect/requirements.txt
.venv-connect/bin/python scripts/build_connect.py
.venv-connect/bin/python dist/workanywhere-connect/server.py --demo
```

用浏览器访问 `http://127.0.0.1:19770/register`。本地测试邮箱在 `~/.local/share/wa-vps/test-mail.txt`。正式版需要 HTTPS 和发信配置，可在已有网站的 `/connect/` 下部署并共用证书。部署包为 `dist/workanywhere-connect.tar.gz`，请勿将整个服务端目录当作静态网站发布。

## 版本更新

新版客户端在「设置 → 版本与更新」检查稳定版本、后台下载，并在当前任务完成后升级。旧设备需要先安装一次支持更新的客户端。发布、首次接入和恢复步骤见 [自动更新说明](docs/AUTOMATIC-UPDATES.md)。

## 发布前检查

发布范围和已知缺口见 [产品评估](docs/PRODUCT-READINESS-2026-12-20.md)。使用 [统一回归入口](docs/RELEASE-CHECKS.md) 运行本地测试并保存证据；发布操作遵循 [受控发布流程](docs/CLOUD-PUBLISH.md)。

## Linux 个人版快速安装

使用平时运行 Agent 的普通账号。需要 Python 3.10+，以及已登录的 Codex、Claude Code 或 Antigravity CLI（`agy`）中的至少一个。

**拿到单文件安装包**后，在服务器上的项目目录执行

```bash
bash ~/workanywhere-install.sh
```

**已有源码**时，可以在仓库根目录直接执行

```bash
bash install.sh --project ~/my-project
```

把 `~/my-project` 换成已有项目，省略时默认使用当前目录。安装完成后，打开终端打印的一次性登录链接。远程服务器需要先按提示建立 SSH 转发。个人版默认只监听本机，不用 sudo、Docker、平台账号或管理员分配端口。

登录后可访问该系统账号下支持的 CLI 会话，也能让 Agent 读写文件和执行命令。`--project` 仅指定默认项目。请使用自己的设备，勿分享链接。

[安装、手机访问、升级和卸载](docs/PERSONAL-INSTALL.md)

## 生成可分发的安装包

```bash
python3.11 scripts/build_installer.py
python3.11 scripts/test_personal_install.py -v
```

可换用其他 3.10+ 版本的 Python。构建生成 `dist/workanywhere-install.sh` 和 `dist/workanywhere-install.sh.sha256`。前者内置手机工作台、Linux 桥接代码和个人版服务，接收方无需访问仓库。它包含可读取的应用源码，请在对外分发前确认发布范围。根目录的 `install.sh` 依赖源码树。

把生成的文件放在受信任的 HTTPS 下载地址后，可用以下格式提供一行安装命令。这里的域名仅作示例。

```bash
curl -fsSL https://downloads.example.com/workanywhere-install.sh -o workanywhere-install.sh && bash workanywhere-install.sh
```

## 早期 Voice IDE 私人测试版

面向手机的语音项目工作台。选择项目，口述任务，核对转写和目标分支，点击确认后由 Codex 执行；在手机上查看进度、文件差异和测试结果，再决定下一步。

这是独立项目。叨咪 Daomee 的源码和心理支持对话保留在兄弟目录 `../knowyou`，线上仍运行于 `/opt/knowyou`。本项目私人测试版通过 `https://996.oridock.com` 访问。

## 项目边界

- 输入：语音转文字、编辑后的任务描述、项目和分支选择。
- 执行：受限工作区内的 Codex 任务；任务的启动、进度、取消、恢复和结果由本项目管理。
- 输出：屏幕文字、文件树、代码差异、测试结果和需要用户决定的事项。不做语音播报。
- 数据：独立账号、任务记录、凭据和运行目录。不得读取或复用叨咪的对话历史、体验口令或 API 密钥。

初版工作流和技术边界见 [docs/PRODUCT.md](docs/PRODUCT.md) 与 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 目录

- `apps/mobile/`：手机网页工作台。
- `apps/ios/`：可用 Xcode 打开并安装到 iPhone 的 Working 996 App 工程；安装步骤见 [apps/ios/README.md](apps/ios/README.md)。
- `services/api/`：私人测试版的项目、任务和事件接口。
- `services/runner/`：确认后运行的 Codex CLI 适配器；云端离线与真实任务验证通过。

本地目录：`C:\Users\wanli\Documents\ChatGPT\voice-ide`。云端源码目录：`/opt/voice-ide`。

## 许可证

本仓库的原创内容采用 [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)。第 2 条列出了 Anthropic, PBC 等被排除在授权范围之外的主体。第三方组件仍适用各自的许可证。
