# 手机输入栏、逐条取消排队与会话重命名

## 用户操作

- 输入栏可用宽度不超过 480px 时，模型选择单独一行，额度、更多操作、停止和发送放在下一行。模型长名称可以换行；「…」打开「整理表达／撤销整理／清空输入」。宽屏保留原来的直接按钮。
- 首页普通会话输入栏采用相同的窄屏排版。触屏上的新操作入口、停止、发送、重命名和取消按钮采用至少 44px 的有效尺寸。
- Claude、Codex、Gemini 的网页排队指令均显示在输入框上方。每条右侧的 × 只取消这一条尚未开始的指令。当前运行任务、其他排队指令和正在编辑的草稿保留。
- 已开始执行的指令不接受「取消排队」，页面同步实际状态并说明未取消；任务仍可通过原有停止入口处理。
- 标题旁的铅笔可以修改会话名称。Claude 和 Gemini 继续使用网页别名。Linux 多工具桥接还会把 Codex 的自定义名称同步给本机 CLI。

## Codex 名称同步与终端接续（2026-12-13）

在网页给 Codex 会话命名后，第一条消息成功开启原生会话时才同步名称。已有会话改名、创建接续分支时也会同步。未命名会话沿用首条消息的预览。分支使用自己的原生 ID，保留原会话的名称和历史。

网页先保存名称，后台使用原生 ID 调用 `thread/name/set`。如果 CLI 暂时不可用，网页显示「名称待同步」，桥接保留请求并在约一分钟后重试。重启后会继续处理待同步的名称。终端用 `/rename` 改名后，网页在下一次原生扫描时更新。升级前已存在的网页别名若与本地不同，会保留原值。在网页重新保存该名称即可主动同步。

在空闲、未归档、已有本地记录的会话中，点击标题旁的「在终端继续」可以复制带项目目录和原生 ID 的命令。在对应机器上执行。如果原终端仍打开该会话，请先退出原窗口。手动查找时，`codex resume --all` 可以跨项目搜索，非交互式会话还需加 `--include-non-interactive`。

## 网页与本地 Codex 继续同一条会话

在 Linux 多工具桥接上，打开原会话后直接发送即可。页面根据电脑上的状态显示下面的操作。

- 原窗口已释放会话时，网页用 `thread/resume` 恢复原 ID。网页任务完成后，可以在同一台电脑的 VS Code 或终端打开这条记录。
- 原窗口还开着且支持原生队列时，页面显示「跟随本地」。发送使用原窗口的模型、速度和权限。需要审批、停止或撤回已交给 Codex 的消息时，请到原窗口操作。正在执行的任务会先跑完。点标题旁的分叉按钮才会另开独立分支。
- 本地 Codex 缺少队列能力时，可以关掉原窗口再刷新网页，或选择「在网页接续」另开分支。新分支保留已完成的历史，后续消息各自独立。

桥接用 `can_queue_codex` 告知页面是否可向原窗口排队。页面在原会话的 `/turns` 请求中传入 `codex_local: true` 和 `mode: queue`，不传网页执行参数。桥接通过 `thread/queue/add` 交给原进程，只读核对原生队列和历史中的会话 ID、消息回执与轮次。收到入队确认后，页面显示「等待本地处理」。桥接重启或回执丢失时只查状态，不自动重发。若原窗口在处理前退出，请重新打开原会话检查队列。

发布时先更新云端 `services/api/app.py` 和 `apps/mobile/index.html`，确保团队访客无法调用本地排队接口，也收不到宿主机的终端命令。再将配套的 `services/bridge/claude_bridge.py` 和 `services/bridge/native_sessions.py` 随兼容版本的桥接一起发布，在没有运行或等待任务时重启。无需手动编辑 Codex 数据库或会话文件。

## 实现边界

桥接在每条会话上报告 `can_rename` 和 `can_cancel_queued`。前端根据实际能力展示功能，旧桥接不会出现无法使用的取消按钮；原桌面桥接保留自身的重命名和队列操作。

- `POST /threads/<id>/rename` 校验 1–200 字的单行名称。Codex 在同步完成前保留 `title_override`，防止旧扫描结果覆盖刚保存的名称。
- `POST /jobs/<id>/cancel`：与 `claim_job()` 使用同一状态锁，只接受 waiting 状态；重复取消已撤回的指令幂等，运行中返回 409，未知指令返回 404。
- `/threads/<id>?queue=separate` 对三个工具返回独立的待执行队列；旧页面不带此参数时仍收到原来的等待消息。
- 其他页面创建的排队指令及刷新后恢复的队列也能逐条取消。响应丢失时只查询结果，不自动重发取消请求。错误信息和返回结果按原机器/会话归属处理。
- 云端已有 rename/cancel 转发路由，本次不更改云端 API 或登录逻辑。

本次从 `8bf99cd` 创建独立分支 `improve-cli-mobile-controls`，网页/API 基线与发布前线上哈希一致。合入此前已在 217/218 部署的 `fix-gemini-native-import`，保留 Gemini 完整历史接续；该合并不改变当前线上 HTML。主工作目录原有未提交改动没有纳入本次发布。

## 验证

- Python：`python3 -m unittest discover -s scripts -p 'test_*.py'`，264 项通过。新增测试覆盖逐条取消、取消与启动的先后顺序、幂等与持久化、三个工具的独立队列，以及重命名校验和原生扫描保留名称。
- `test_mobile_cli_controls.cjs`：覆盖三个工具 × 两种工作区模式 × 320/390px，四套主题，输入栏可读性与点击区域，整理/撤销/清空、其他页面的队列、刷新、取消失败与响应丢失、已启动竞争、重复点击、跨机器操作结果隔离、重命名保存与失败。
- `test_mobile_codex_queue.cjs`：原 Codex 队列顺序、历史分离、调度、停止与插入回归。
- `test_mobile_gemini_desktop.cjs`：Gemini 原会话复用、完整导入、终端恢复和桌面运行中保护回归。
- `test_mobile_rewrite.cjs`：原整理表达异步结果、编辑/切换/发送期间的草稿保护，以及手机操作入口回归。
- 更新旧测试中因首页新输入栏、近期会话重复入口而过期的定位器。浏览器检查使用 Chromium，未进行 iPhone Safari / 主屏幕应用真机验收。

浏览器命令环境：`PLAYWRIGHT_MODULE=/tmp/workanywhere-browser-check/node_modules/playwright`、`CHROME_PATH=/home/jghuang/.cache/ms-playwright/chromium-1228/chrome-linux64/chrome`。截图保存在隔离工作区的 `artifacts/cli-controls/`。

## 部署

云端仅发布已提交的 `apps/mobile/index.html`。217/218 只替换 `claude_bridge.py`，另外两份 Gemini 模块哈希已与运行版本核对一致。`scripts/deploy_bridge_patch_when_idle.py` 在独立用户服务中运行，等待连续两次没有网页运行/排队任务后备份并更新；如果运行代码被其他发布改变则停止覆盖。健康检查失败恢复代码，保留最新任务状态。

### 2026-12-08 17:45 发布记录

- 功能提交：`14397b3`；发布集成版：`c03b6a6`，已推送 `main` 和 `improve-cli-mobile-controls`。集成版包含管理员随后提交的 `e70616f`（去掉运行状态的 15 秒延迟），没有覆盖该更新。
- 云端只更新 HTML，SHA256 `68491fe97dc6811226e511106135d884990535bb47637123de538ebdeeb99662`，发布后再次读取哈希与提交文件一致。API 哈希仍为 `6b85e62960645ba535aaad5a744fb70549d13fb679ecb36bbdf349ede47e38b1`。`/login` 发布前后均返回 200。
- 云端备份：`/opt/voice-ide-backups/jonty-20261208T174500-45a128/`。
- 218 已于 17:43:16 更新并通过鉴权健康检查，30 条会话均报告重命名、取消排队能力，6 条 Gemini 桌面记录仍报告完整导入能力。桥接 SHA256 为 `b91018be25d1296454304151fe9647c6fbd887433a0cc9ae1cf0252c882b160a`。
- 218 代码及状态备份：`~/.local/share/workanywhere/backup-20261208-174315-cli-controls-14397b38/`。
- 217 在 17:45 的检查中仍有 1 条网页任务运行、没有排队任务；桥接尚未替换，新能力暂未启用。`workanywhere-cli-controls-14397b3.service` 正在等待空闲，连续两次空闲检查后才更新，最多等待三小时；运行代码若发生其他变化会停止覆盖。
- 两台机器的暂存目录：`~/.local/share/workanywhere/deploy-cli-controls-14397b3/`。完成后写入 `result.json`，包含实际备份路径；查看日志用 `journalctl --user -u workanywhere-cli-controls-14397b3.service --no-pager`。
- 回滚只恢复备份中的代码并在空闲时重启桥接；不要用旧 `state.json` 覆盖已有的新任务。云端使用上述备份中的 HTML 通过发布通道恢复。

