# Work Anywhere 自助接入版

客户在自己的电脑或服务器上运行 Agent。网站负责账号、设备授权和请求中转。在「添加设备」里按 Agent 实际运行的位置选命令。Windows 原生版（试用）使用普通 PowerShell。Linux、WSL 和 macOS（试用）使用 Bash，需要 curl 和 Python 3.10+，包含 sqlite3、ssl 和 zlib。WSL 内只能直接发现该 Linux 用户的会话。通过 SSH 使用服务器上的 Agent 时，请在服务器里执行命令。

## 给客户的操作步骤

1. 在 Work Anywhere 自助接入站点选择「创建账户」，或直接打开该站点的 `/register`。填写邮箱并设置至少 10 个字符的密码。如果页面显示「发送验证码」，请先获取邮件中的 10 位验证码，10 分钟内有效，60 秒后可以重发。点击「创建账户」后会自动登录，在「我的设备」选择「添加设备」。
2. 在运行 Claude Code 或 Codex CLI 的电脑上，用已登录工具的同一系统账号进入常用项目目录，执行网站生成的命令。Windows、Linux 和 WSL 也支持 Antigravity CLI（agy）。无需 sudo、SSH 密钥或开放入站端口。检查下载域名和 `--server` 均属于刚才登录的网站。
3. 终端会显示六位设备绑定码。核对网页上的主机名和检测到的工具，在自己的网页输入这六位数字，点击「确认绑定」。无需扫码。绑定码不要发给别人。
4. 等终端提示已绑定，网页设备状态变成在线后点击「打开工作台」。如果勾选了「启用端到端加密」，还需要在每个浏览器上用电脑生成的密钥解锁。设备需保持运行和联网。
5. 首次测试优先打开一条已结束的会话。原终端仍占用会话时，请先完成和退出原会话。发送新消息会使用客户已有的模型账号、权限和额度。

每次点击「添加设备」会生成一个独立请求。每个账号同一时间保留一个待绑定请求，10 分钟内有效。命令里的 `--pair` 或 `-Pair` 只是请求编号，不能代替登录凭据或控制设备。一个请求只接受一次设备申领，连续输错五次确认码后作废。若命令已被别人执行、设备信息不符或安装中断，请取消并重新添加。

### 版本更新

支持更新的新客户端会从绑定站点检查正式稳定版本，下载后等待当前任务结束再安装。网页「设置 → 版本与更新」可查看状态或关闭自动安装。现有旧客户端仍需按下面的平台说明手动安装一次新版；无需重新绑定设备。详见 [自动更新说明](AUTOMATIC-UPDATES.md)。

### 端到端加密（试用）

Connect 的 Linux、WSL 和 macOS 客户端可以按设备选择端到端加密。已有设备保留原设置。Windows 原生安装包暂未提供此选项。主站的 SSH 桥接使用[独立的设备配对流程](HOSTED-E2EE.md)。

1. 在「添加设备」选择 Linux / macOS / WSL，勾选「启用端到端加密」，再复制安装命令。命令末尾会带上 \`--e2ee\`。需要支持 venv 的 Python 3.10+。如果当前解释器缺少依赖，安装程序会用 pip 在 \`~/.local/share/workanywhere-connect/e2ee-runtime\` 下创建独立运行环境。安装失败时请解决依赖问题后重试，保留加密参数。
2. 用六位数字确认设备归属。电脑上线后，在这台电脑的可信交互式终端执行 \`~/.local/bin/workanywhere-connect e2ee\`。终端会显示 43 位配对密钥，装有 qrcode 时同时显示包含该密钥的二维码。请避免录屏和终端日志，勿通过消息、邮件或工单传递密钥。
3. 在自己的浏览器里打开工作台。粘贴配对密钥，或用手机相机扫描终端里的二维码并将文本复制到解锁页。验证成功后，侧栏「我的设备」旁会出现锁形按钮。在「任务中心 → 全部会话」中，可按最后一条消息的时间合并查看当前设备及此浏览器已记住密钥的其他加密设备。未保存密钥的其他设备需要单独解锁。普通设备与加密设备分开显示。主站的加密转发和通知服务不适用于 Connect。
4. 默认只在当前页面保留密钥。勾选「在这台私人设备上记住密钥」后，会在本浏览器的 IndexedDB 保存不可导出的 CryptoKey。点击锁形按钮可忘记密钥并锁定当前页，账号退出也会清除本地记住的密钥。请关闭其他已打开的页面。遗失浏览器或怀疑密钥泄漏时，请立即在电脑上轮换密钥。

**给已绑定的设备开启加密**。先等待运行中的任务完成，关闭这台设备原先打开的工作台页面，执行下面的升级命令。用实际 Connect 站点地址替换示例域名及挂载前缀。升级无需重新绑定账号，后续升级请继续带上 \`--e2ee\`。

\`\`\`bash
~/.local/bin/workanywhere-connect stop
curl -fsS https://example.com/connect/install.sh | bash -s -- --e2ee
~/.local/bin/workanywhere-connect e2ee
\`\`\`

加密工作台仅在内存中缓存会话快照。新暂存的附件内容和文件名使用该设备的密钥加密，附件大小、类型等元数据仍保存在本地。忘记密钥会锁定本浏览器同一站点内该设备已打开的工作台，重新配对原密钥可读取保留的附件。轮换密钥前请先处理未发送的附件，新密钥无法读取旧密钥下的草稿。此前保存的明文数据不会自动全部清除。

**更换密钥**。以下操作会使该电脑的所有旧配对密钥失效。随后每个浏览器都需要重新解锁。已保存到终端设备上的内容不会被远程擦除。

\`\`\`bash
~/.local/bin/workanywhere-connect stop
~/.local/bin/workanywhere-connect e2ee --rotate
~/.local/bin/workanywhere-connect start
\`\`\`

### Windows 原生 CLI（试用）

1. 使用平时运行 Agent 的 Windows 账号，在项目目录打开普通 PowerShell 5.1 或更新版本。不要使用管理员窗口。确认 `claude --version`、`codex --version` 或 `agy --version` 至少有一条可用，并在终端完成对应 CLI 的登录。
2. 在「添加设备」选择「Windows」，复制整条命令到 PowerShell。手机上添加电脑时也可以手动切换系统。安装器通过 [Python 官方下载](https://www.python.org/downloads/release/python-31317/) 获取约 11 MB 的 x64 或 ARM64 嵌入包并核验 SHA-256。无需额外安装 Python，安装器不会改系统 PATH。网络需要能访问网站和 www.python.org。
3. 在网页核对设备和工具，输入 PowerShell 显示的六位绑定码。默认尝试用当前用户的登录启动项后台运行，去掉 `-Autostart` 可跳过。电脑需要保持开机、登录、联网且未睡眠。网络恢复后客户端会自动重连。
4. 首次在测试项目中打开一条已退出的 CLI 会话，先发送只读请求，确认原会话只增加一轮。Claude Code 和 Codex 会检查原会话占用。Antigravity 沿用现有 agy 完全放权模式，请仅发送可信任务。Windows 原生、WSL、IDE 和桌面应用的会话不能假定通用。

在 PowerShell 中管理本机客户端，每次选择需要的操作。

```powershell
$wa = "$env:LOCALAPPDATA\WorkAnywhereConnect\wa.cmd"
& $wa doctor
& $wa status
& $wa stop
& $wa start
& $wa uninstall
```

- 只查找独立 CLI 的可执行文件及受支持的 npm 包内原生程序。若只有脚本包装器、扩展或别名，`doctor` 可能找不到工具。请安装官方原生 CLI，重开终端后重试。
- 配置、会话索引和日志位于 `%LOCALAPPDATA%\WorkAnywhereConnect`。设备凭据还会用当前 Windows 账号的 DPAPI 加密。登录启动项只存程序启动命令。请勿共享该设备目录或绑定码。
- 更新客户端时先等任务完成，运行 `& $wa stop`，再执行下方命令。使用自建站点时请替换站点地址。不要重复绑定已经授权的设备。

```powershell
$site = 'https://996.oridock.com/connect'
& ([scriptblock]::Create((Invoke-RestMethod -UseBasicParsing -Uri "$site/install.ps1"))) -Server $site -Autostart
```

- 结束使用时，先在网页解绑，再运行 `& $wa uninstall`。这会移除本客户端程序、受管登录项和设备凭据，保留私有 Python 环境、会话索引和个人数据。重新安装前可继续使用原 CLI。

### Mac mini 和其他 Mac（试用）

- 在 Mac 上运行的项目请在本机终端绑定。如果通过 SSH 在另一台机器上运行 CLI，请在实际运行 CLI 的机器上绑定。
- 建议先用独立用户和测试项目。确认终端能运行 `python3 --version` 以及 `claude` 或 `codex`。如果缺少 Python，请先安装 Python 3.10 以上版本及 HTTPS 根证书。网站显示的命令可以直接粘贴到 zsh。
- 使用 `--autostart` 时，客户端尝试配置当前用户的 `~/Library/LaunchAgents/com.oridock.workanywhere.connect.plist`。首次请在已登录桌面的终端执行。若登录项不可用，安装器会尝试普通后台进程。可用 `~/.local/bin/workanywhere-connect start --autostart` 在停止后重新启用。请确认 macOS 允许应用在后台运行。
- 请保持 Mac 登录、联网且未睡眠。在线设备会显示系统和客户端版本。退出登录、重启后尚未登录或睡眠期间，工作台可能离线。唤醒后客户端会尝试重连。
- 原终端仍在使用目标会话时先退出原会话。Claude 进程无法对应到具体会话时，客户端会保守地暂停接续。Codex 使用本地写锁和原生接口，Mac 版不向运行中的终端投递排队消息。
- 首次验收请在手机发送一次只读任务，确认原 CLI 会话只增加一轮，测试下载、断网重连和登录自启。若终端可用而后台服务不可用，检查登录项、CLI 登录状态和项目目录的访问权限，不需要上传任何密钥。

### Linux、WSL 和 macOS 客户机管理

```bash
~/.local/bin/workanywhere-connect status
~/.local/bin/workanywhere-connect doctor
~/.local/bin/workanywhere-connect stop
~/.local/bin/workanywhere-connect start
~/.local/bin/workanywhere-connect uninstall
```

- `doctor` 检测命令路径和服务状态，不代替真实模型登录检查。安装新工具后重启客户端。检查 CLI 的默认用户目录和登录状态，特别注意通过 shell 临时导出的变量不会自动写入用户服务。
- Linux 和 WSL 默认命令包含 `--autostart`，会尝试启用 `workanywhere-connect.service` 用户服务。需要只在当前环境运行时，可先去掉该参数。没有可用的 systemd 用户服务时会使用独立后台进程，机器重启后需再运行 `start`。用户服务何时随系统启动取决于机器的登录和 lingering 设置。
- 使用 systemd 用户服务时查看 `journalctl --user -u workanywhere-connect.service`，macOS 或普通后台模式查看 `~/.local/share/workanywhere-connect/service.log`。不要向他人发送完整日志、绑定码、凭据文件或含客户内容的截图。
- 网页改名只改变显示名称。解绑会撤销服务器上的设备授权并断开中转，不会撤销已发送的操作，也不会自动终止已经在客户机运行的任务。网页有运行中或排队任务时，客户端会拒绝主动停止或卸载。
- 换账号或结束试用前，先确认任务已处理完，在网页解绑，再在设备上运行 `uninstall`。这会删除客户端、受管启动服务和本机设备凭据，保留 `~/.local/share/workanywhere-connect/` 内的索引、设置、草稿和附件，也会保留原 CLI 文件。更换使用者时请换独立系统用户。浏览器使用完请退出登录。

### 数据和权限

首次连接建议使用单独的普通系统用户和测试项目。工作台可发现该用户主目录内受支持的 CLI 会话及工作区项目，默认项目不构成沙箱。账号持有人可查看会话、读写文件和发起命令。Codex 和 Claude Code 的个人工作台界面默认选择询问模式，Gemini 的现有执行方式为完全放权。仅对信任的项目和设备授权。

模型登录凭据留在客户机。设备凭据以用户私有文件保存，服务器保存其摘要。浏览器经 HTTPS 访问网站，设备经 WSS 主动连接同一站点。普通模式下，VPS 会处理请求正文、会话内容、账号用量信息和附件。服务端数据库持久保存账号、登录状态和设备元数据等，不将中转的会话正文作为历史库保存。设备端与浏览器仍会缓存内容。中转掉线时不会自动重发提交请求，先检查原会话以免重复操作。

#### 加密范围与信任边界

- 加密模式下，浏览器与运行 Agent 的电脑在两端处理工作区 API 的方法、路径、查询、请求体、响应状态和内容，包括消息、历史、实时事件、文件、图片和工作区设置。中继可以观察设备标识、连接时间、流量大小、流式传输特征和失败情况。账户登录、设备名称、工具列表、平台、版本和账号头像仍由站点处理。
- 电脑生成独立的 256 位随机密钥，保存在仅当前用户可读写的设备凭据文件中。账号绑定码和中继访问凭据不参与内容加密。浏览器与设备使用 Web Crypto 和 Python cryptography。每个请求使用电脑的一次性挑战以及浏览器生成的随机数，经 HKDF-SHA-256 派生单次 AES-256-GCM 密钥。设备端挑战最多保留 90 秒，验证前即消费，断线重连后作废。请求、响应、流开始、按序的数据帧和结束标志均经过认证。篡改或校验失败会终止请求，任务提交不会自动重发。
- 已启用加密的设备拒绝明文操作。请先更新中继进程和整套网页资源，再升级设备。仅替换静态页面无法提供加密服务。老版本客户端无法使用加密凭据，如需撤销绑定请从「我的设备」解绑，再在电脑上执行卸载。更新中继前请安排维护窗口，重启会中断现有连接。
- 仍需信任浏览器实际加载的网页代码、安装程序、同源脚本和两端操作系统。能替换网页代码的站点可接触解密后的内容。浏览器缓存、本地 Agent 历史和发给模型提供商的请求不在此通道的保护范围内。这一版使用设备共享密钥，不提供前向保密，密钥泄漏可能影响此前被记录的流量。协议尚未经过独立安全审计。

## VPS 部署

可以复用已有 HTTPS 站点或使用独立域名。为服务分配单独的系统账号。自助版的数据库和账号体系独立于原有内测站，不会自动迁移内测账号。运行单个服务进程，活跃的设备连接位于进程内存中。不要在同一数据库上启动多个互不通信的进程或负载均衡副本。

### 构建和本地试跑

在源码仓库中使用 Python 3.11 构建。已拿到部署包时可直接从下方部署步骤开始。

```bash
python3.11 -m venv .venv-connect
.venv-connect/bin/python -m pip install -r services/connect/requirements.txt -r services/connect/requirements-e2ee.txt
.venv-connect/bin/python scripts/build_connect.py
.venv-connect/bin/python scripts/test_connect.py -v
.venv-connect/bin/python scripts/test_connect_windows.py -v
.venv-connect/bin/python dist/workanywhere-connect/server.py --demo
```

浏览器访问 `http://127.0.0.1:19770/register`。演示模式将邮箱验证码写入服务端当前用户的 `~/.local/share/wa-vps/test-mail.txt`，不发送邮件。该模式仅用于本机测试，不可挂到公网。添加设备的本机测试命令里包含回环地址，应在同一主机执行。要额外执行移动端和桌面浏览器验收，需能在 Node.js 中加载 Playwright 并安装 Chromium，可用 `CHROME_PATH` 指定浏览器，再运行 `scripts/test_connect.py -v --ui`。

### 安装服务

在 VPS 上准备 Python 3.11 或 3.12、venv、Nginx 和有效 TLS 证书。默认模式还需要可以发送验证码的 SMTP 账号。以下示例在 Debian 系的全新测试 VPS 上由管理员执行。已有同名用户或目录时请先确认归属。不要把状态目录、配置文件和服务端源码暴露为静态下载。

```bash
sha256sum -c workanywhere-connect.tar.gz.sha256
sudo useradd --system --user-group --home-dir /var/lib/workanywhere-connect --shell /usr/sbin/nologin workanywhere
sudo tar -xzf workanywhere-connect.tar.gz -C /opt
cd /opt/workanywhere-connect
sudo python3.11 -m venv .venv
sudo .venv/bin/python -m pip install -r requirements.txt
sudo install -m 0644 connect.service /etc/systemd/system/workanywhere-connect.service
sudo test -e /etc/workanywhere-connect.env || sudo install -m 0600 /dev/null /etc/workanywhere-connect.env
sudoedit /etc/workanywhere-connect.env
```

填写管理员私有配置文件，示例域名和占位值需要替换。不要把实际密码放入仓库。端口 465 使用 SMTP TLS，其他端口使用 STARTTLS。默认启用邮箱验证。

```ini
WA_ORIGIN=https://996.oridock.com
WA_BASE_PATH=/connect
WA_REQUIRE_EMAIL_CODE=1
WA_SMTP_HOST=smtp.example.com
WA_SMTP_PORT=465
WA_SMTP_USER=mailbox@example.com
WA_SMTP_PASSWORD=replace-this-value
WA_MAIL_FROM=mailbox@example.com
```

### 临时免邮箱验证码

试用期间可在 `/etc/workanywhere-connect.env` 中设 `WA_REQUIRE_EMAIL_CODE=0`，保留 `WA_ORIGIN` 和 `WA_BASE_PATH`，省略 SMTP 配置。重启 `workanywhere-connect` 后，检查 `/connect/api/auth/session` 中的 `require_email_code` 和 `demo` 均为 `false`。独立域名省略 `/connect` 前缀。

用户直接用邮箱和密码注册。邮箱只用作登录名，设备绑定仍需六位码。此模式关闭邮件验证码和密码重置，同一来源每小时最多尝试注册 10 次。请提醒用户保存密码，并告知他们邮箱未经验证。

恢复邮件能力时配置 SMTP，将 `WA_REQUIRE_EMAIL_CODE` 改为 `1` 并重启。原免验证账号继续使用原密码登录，在「我的设备」展开「验证邮箱，开启密码找回」，填写原登录密码、发送验证码，再输入邮件中的验证码。验证保留原账号 ID、设备和任务归属，完成后才允许邮件重置或同名已验证 OAuth 登录。密码重置会撤销旧浏览器会话。

不能仅凭邮箱验证码接管原未验证账号。已忘记原密码、登录名邮箱填错或无法收信的老账号不能使用此迁移流程，需要另行核验归属；不要直接在数据库里把全部账号设为已验证。未启用邮件时，页面明确说明暂不支持找回，不提供无效的发送按钮。

管理员启用后应使用自有测试账号验收真实收信、验证码有效期、原密码校验、重置后旧浏览器退出，以及原设备仍归原账号。测试模式的本地邮件文件不能替代真实 SMTP 验收。普通主站 htpasswd 账号与 Connect 自助账号相互独立，此流程只适用于 Connect。

### 复用 996.oridock.com

在上面的同域配置下，`WA_ORIGIN` 只写协议和主机名。`WA_BASE_PATH=/connect` 是固定挂载路径。原工作区保留 `/`、`/login` 和 `/api/`，个人账户使用 `/connect/login` 和 `/connect/api/`。客户直接打开 `https://996.oridock.com/register` 时，Nginx 将其引导至 `/connect/register`。无需新增 DNS 记录或申请另一张证书。

1. 在 VPS 启动文末的 systemd 服务。检查 `curl -fsS -H 'Host: 996.oridock.com' http://127.0.0.1:19770/connect/api/auth/session` 的 `demo` 为 `false`。
2. 管理员备份当前站点的活动配置和发布模板。在两份文件已有的 996 HTTPS `server` 块各添加一行 `include /opt/workanywhere-connect/connect-996.nginx;`。保留原来的登录、授权和其他站点配置。仅使用同域片段，不要把独立站点的 `nginx.conf` 加入原站。执行 `nginx -t`，通过后重新加载 Nginx。
3. 检查 `/register`、`/connect/install.sh` 和 `/connect/api/auth/session`。匿名访问 `/connect/api/devices` 应返回 401。按所选注册模式完成注册、设备和原站登录验收。
4. 在原站 API 的 systemd 环境设置 `WORKANYWHERE_CONNECT_ORIGIN=/connect`，重启原站 API。此时 `/login` 才显示「创建账户」和「个人账户登录」。请勿把 SMTP 密钥放入原站配置。
5. 回退时先撤销原站入口的环境配置并重启原站 API。再从两处 Nginx 配置撤销这行 include，通过 `nginx -t` 后 reload。停用中转服务前先确认没有设备任务，保留状态目录和发信配置。

同域部署下，共用浏览器源。个人账户使用专用 Cookie 名及 `/connect/` 路径。反向代理只转发自助站点需要的 Cookie，个人账户退出只清理自己的浏览器缓存。路径和 Cookie 作用域不能提供跨源安全隔离，只在两个应用属于同一信任范围时使用此方案。可选的 GitHub、Google 回调为 `https://996.oridock.com/connect/oauth/github/callback` 和 `https://996.oridock.com/connect/oauth/google/callback`。

### 独立域名部署（可选）

独立站点将 `WA_ORIGIN` 设为独立域名的完整 HTTPS 地址，删除 `WA_BASE_PATH`。仅在此方案使用下面的示例域名、回调和 Nginx 片段。

按需配置 `WA_GITHUB_ID`、`WA_GITHUB_SECRET` 或 `WA_GOOGLE_ID`、`WA_GOOGLE_SECRET`。每组 ID 和密钥都存在时才显示相应登录按钮。回调分别为 `https://work.example.com/oauth/github/callback` 和 `https://work.example.com/oauth/google/callback`。本站通过已验证邮箱匹配同一账号。授权配置可参考 [GitHub OAuth 应用授权](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps)、[GitHub 邮箱权限](https://docs.github.com/en/rest/users/emails) 和 [Google Web OAuth](https://developers.google.com/identity/protocols/oauth2/web-server)。

将包内 `nginx.conf` 作为片段放入对应域名已有的 HTTPS `server` 块。该片段保留 Host，覆盖客户端来源地址，为 `/link/socket` 启用 WebSocket 升级，并支持工作台事件流。请确保域名与 `WA_ORIGIN` 一致，不带结尾斜杠。只需对外提供 HTTPS 站点，后端固定监听回环地址。避免上游代理记录授权头、OAuth 回调参数和请求正文。

### 启动服务

```bash
sudo chmod 600 /etc/workanywhere-connect.env
sudo systemctl daemon-reload
sudo systemctl enable --now workanywhere-connect.service
sudo systemctl status workanywhere-connect.service
sudo nginx -t
sudo systemctl reload nginx
```

服务状态目录为 `/var/lib/workanywhere-connect`，由 systemd 创建并限制为服务账号访问。升级前备份 SQLite 数据及关联的 WAL 文件，停止服务后再换部署包，保留独立配置和状态目录。回退可恢复之前的部署包及对应数据库备份。不要在客户设备上重复执行安装命令来修复 VPS 侧配置。

独立域名首次部署也可以采用包内的 `site.nginx.example` 独立站点模板。先设置 DNS 和签发证书，将模板中的示例域名、证书及 ACME 路径换成实际值，并确认 Nginx 加载该配置。保留现有工作区站点及其发布模板。正式站点应只运行一个后端实例，切勿使用 `--demo`。通过反向代理检查 `/api/auth/session` 的 `demo` 为 `false`，匿名访问 `/api/devices` 应返回 401。检查注册页和安装脚本属于本次发布版本，再验证真实邮箱收信。

### 从原工作区登录页引导至独立域名

先在自助接入站点验证 `/register` 创建账户、退出和 `/login` 重新登录。可以直接发送自助接入站点的 `/register` 链接给客户。已登录的用户再次访问该链接会回到自己的设备列表。

如需在原工作区的 `/login` 显示「创建账户」和「个人账户登录」，另行发布仓库内的 `services/api/login_page.py` 和 `services/api/web_auth.py`，在原工作区 API 服务环境设置 `WORKANYWHERE_CONNECT_ORIGIN` 为与上方 `WA_ORIGIN` 一致的独立 HTTPS 站点地址，重启该 API 服务。留空可关闭这两个入口。自助接入部署包不包含原工作区 API。个人账户只管理自行绑定的设备，无法凭注册邮箱取得原工作区权限。

### 客户试用前验收

- 用独立邮箱测试注册、登录和退出。启用邮件验证时检查收信和密码重置。免验证时检查页面不再要求验证码，重置请求被拒绝。配置第三方登录后再分别完成一次真实授权。
- 从另一台授权的测试设备运行网页命令，确认主机名、工具和绑定码。用第二个账号确认无法读取或解绑第一台设备。
- 用手机移动网络打开已有会话，核对标题和最后一条消息。经设备所有人同意后，在测试项目发一条低风险指令，核对是否出现在原会话。
- 断网恢复后确认设备重新上线，检查没有重复投递。最后在网页解绑，确认旧链接无法继续访问，并在测试机卸载。
