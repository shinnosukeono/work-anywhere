# Codex 终端与网页共用一条会话

在装有 Work Anywhere Linux 桥接的服务器上，使用同一个系统账号和默认的 `~/.codex`。有多个项目时，先进入要工作的目录。安装版使用 `~/.local/bin/wa-codex`。从源码运行可改用仓库中的 `scripts/wa-codex`。

## 独立 CLI

Linux 桥接和共享终端都从服务的 `PATH` 或 `~/.local/bin/codex` 查找独立安装的 Codex CLI。升级前请在运行桥接的账号下确认 CLI 可用。无需启动 VS Code。只安装了扩展的服务器需要先安装独立 CLI，指向扩展目录的软链接也会被跳过。

有 npm 的 Linux x64 主机可以用以下命令准备测试过的独立包。目标没有 Node.js 时，将完整的 `x86_64-unknown-linux-musl` 目录复制到目标账号的 `~/.local/share/workanywhere-codex/0.177.4/` 下，在目标机执行最后三行。已安装独立 CLI 时可以直接使用已有版本，避免覆盖现有命令。

```sh
dest="$HOME/.local/share/workanywhere-codex/0.177.4"
npm install --prefix "$dest" --ignore-scripts --no-audit --no-fund --no-package-lock @openai/codex@0.177.4-linux-x64
cp -a "$dest/node_modules/@openai/codex/vendor/x86_64-unknown-linux-musl" "$dest/"
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/.local/share/workanywhere-codex/0.177.4/x86_64-unknown-linux-musl/bin/codex" "$HOME/.local/bin/codex"
"$HOME/.local/bin/codex" --version
```

只接入网页和独立 CLI 创建的会话。旧插件会话和队列会从 Work Anywhere 中清除。退出插件或在终端重新打开同一条记录，也不会改变其创建来源。服务器上的历史文件保留。需要继续工作时，请在同一项目里用网页或独立 CLI 新建会话。已有独立分支仍可使用。

## 连接原会话

如果其他程序仍在运行原会话，先等当前任务和队列处理完，再退出持有这条会话的窗口。无需删除会话或清理锁文件。

在项目目录中执行以下命令，选择原来的对话。

```sh
~/.local/bin/wa-codex resume
```

也可以在网页原会话顶部点终端按钮，复制共享终端命令，粘贴到对应机器的终端中。该命令使用本机 Codex 的原始会话 ID。普通终端命令仍可切换查看。新会话可直接运行 `~/.local/bin/wa-codex`。

打开网页上的同一台机器和会话。输入框下方会显示当前模型、推理强度、Fast 状态和执行权限。点击后可以修改这些设置、审批策略及审批人。选项来自当前终端支持的模型目录。Fast 可用时会增加额度消耗。

- 网页保存后会读回实际设置。已开始的请求继续执行，后续轮次使用新设置，包括尚未开始的排队消息。
- 终端原生界面的设置变更由网页读取。会话在前台时约每 5 秒检查一次。打开面板或切回网页也会读取。
- 变更执行权限、审批策略或审批人需要二次确认。完全访问可能允许修改项目目录以外的文件。确认仅对这条会话、这个版本和本次变更有效，90 秒内可用一次。
- 若保存过程中其他窗口已改动设置，请按终端回读结果核对并重选。连接异常时先重新读取，避免重复写入。
- 共享访客没有此入口。独立 CLI 持有会话且可确认身份时，网页可以排队，权限和审批由该终端控制。无法确认终端身份时，等原程序释放会话再发送。修改审批策略不会代替你处理已出现的审批请求。

## 从终端检查或调整

保留共享会话，在同一账号的另一终端运行。将 `SESSION_ID` 替换为原生会话 ID。具体可用参数可用 `settings --help` 查看。

```sh
~/.local/bin/wa-codex settings SESSION_ID
~/.local/bin/wa-codex settings SESSION_ID --effort xhigh --fast
~/.local/bin/wa-codex settings SESSION_ID --no-fast
~/.local/bin/wa-codex settings SESSION_ID --access read-only --approval untrusted
```

只有支持相应推理强度和速度的模型才能选择这些值。命令行修改权限时会列出差异，需在交互式终端输入 `yes`。网页与这个命令都不会改写全局 Codex 配置。

## 运行条件和发布

- 在 Linux 上使用支持 `--remote unix://PATH`、`app-server --listen`、原生消息队列和会话设置协议的 Codex。已在 0.177.4 验证。终端队列需要 Linux 上可读取当前用户的进程信息和文件锁。
- 同步更新网页 `apps/mobile/index.html`、云端 `services/api/app.py` 和本机桥接。桥接目录需同时安装 `claude_bridge.py`、`codex_shared.py`、`wa_codex.py` 以及原有依赖。仓库入口为 `scripts/wa-codex`。安装版网页会生成使用本机桥接 Python 的绝对路径命令。
- 桥接和启动器的 Python 环境需要 `websockets.sync.client`。如缺少，在相应虚拟环境从仓库根目录运行 `python3 -m pip install -r services/bridge/requirements-codex.txt`。缺少该库时原有桥接仍可使用。不要在有任务运行时重启桥接。
- 启动器复用当前系统账号的本机 Codex App Server，入口为 `~/.codex/workanywhere/cli.sock`。目录仅限本人，连接时检查所有者和文件权限。终端退出后服务可能继续持有会话，便于网页接续。回来时仍用同一启动器恢复。独立进程无法同时持有这条会话。
- 网页仅连接已加载的原会话，无法指定任意套接字或原生 ID。开启共享需要在终端显式启动。网页读写设置不会自动启动另一个执行进程，也不会创建分支。

## 验证

在仓库根目录运行下列命令。可选的原生测试使用独立临时目录、真实 Codex App Server 和本机模拟模型。浏览器测试需要 Playwright 和 Chromium。

```sh
python3 -m unittest discover -s scripts -p test_codex_shared_settings.py
WA_TEST_CODEX_BIN="$(command -v codex)" python3 -m unittest discover -s scripts -p test_codex_shared_settings.py
node scripts/test_mobile_codex_settings.cjs
```
