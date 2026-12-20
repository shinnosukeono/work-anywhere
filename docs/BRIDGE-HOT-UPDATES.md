# Work Anywhere 在线更新

产品内的稳定版本自动更新见 [自动更新说明](AUTOMATIC-UPDATES.md)。本文描述管理员主动发布兼容热补丁的底层机制；它不会自行发现新版本。

## 适用范围

| 改动 | 生效时机 |
| --- | --- |
| 主站静态页面 | 原有发布流程只更新页面，下一次加载时生效 |
| Connect 的登录页、工作台、安装脚本 | 在运行中的服务所用的 static 目录内原子替换文件，下次请求读取新版，设备连接保留 |
| Linux 独立 Agent 的兼容补丁 | 已启动的任务沿用原版本，新任务在通过检查后领取并使用新版 |
| Agent 启动、状态迁移、常驻循环、更新器及其他模块 | 等任务空闲后重启 |
| Connect 服务端 Python、主站 API、桌面端、个人安装包中的内嵌 Agent | 继续使用各自原有的升级流程 |

第一次接入时，将 **bridge_updates.py 和 claude_bridge.py 一起**按空闲重启方式发布。Connect 首次发布 server.py 也要重启一次。以后只替换 Connect 静态资源时，先写同目录临时文件，校验后再 rename。已打开的网页在下次刷新时使用新版，下载的安装包只影响后续安装。

## 发布独立 Agent 补丁

使用运行 Agent 的同一 Linux 账号，在服务进程组外执行。每次发布使用独立的暂存目录，包含补丁文件和 manifest.json。下面的示例中，哈希占位符需替换为对应文件的 SHA-256，machine 应与设备配置的 device_name 一致。新增文件的 expected 值为 null。可在 expected 中列出补丁所依赖的其他线上模块。

~~~json
{
  "release": "example-001",
  "machine": "example",
  "label": "session-fix",
  "files": ["native_sessions.py"],
  "expected": {"native_sessions.py": "<old-sha256>"},
  "sha256": {"native_sessions.py": "<new-sha256>"}
}
~~~

~~~sh
python3 scripts/deploy_bridge_patch_when_idle.py /path/to/stage --mode auto
~~~

- auto 默认尝试热更新。旧版没有更新入口、补丁超出支持范围或启动代码有变化时，转入空闲重启。校验错误、更新连接异常或新版本健康检查失败会停止发布。
- hot 只允许热更新，无法切换时保留运行中的服务。
- idle 等待运行和排队任务清空，最长三小时。默认重启用户服务 workanywhere-claude.service。使用本地 restart-bridge.sh 管理的机器，可在清单中设置 "restart" 为 "script"。

主站加密扩展首次安装支持独立目录热切换。仅适用于尚未启用强制加密的设备，详情见[主站端到端加密](HOSTED-E2EE.md)。已有扩展同版本更新仍需空闲重启。

脚本成功后写入暂存目录的 result.json。核对 release、mode、backup 和健康检查结果。热更新还会回读文件哈希并核对进程 PID。失败时保留现场，先核对文件和实际进程，切勿用备份的 state.json 覆盖升级期间的新消息。需要撤回一次已成功的发布时，使用备份代码作为新补丁，按当前线上哈希重新制作清单。

## 兼容性与安全

热更新使用安装目录中的 .bridge-update.sock，仅允许本机同一用户连接。更新器只读取固定模块清单和本地暂存文件，网页和中继没有上传代码的入口。安装目录及相关模块应归当前用户所有，组和其他用户不可写。只发布经过审核的代码，模块与服务共享权限。

支持 claude_bridge.py 的非驻留函数和 HTTP 处理器，以及 native_sessions.py、question_replies.py、codex_native.py 和 codex_plan.py。启动代码与常驻函数通过语法树比对。发布者仍需确认任务、队列和运行句柄的数据格式与旧版兼容。涉及共享状态格式、新依赖、模块初始化副作用或跨版本协议变化时选用 idle。

每轮任务领取时绑定代码版本。队列、事件订阅、子进程句柄和状态文件只保留一份。升级先验证新版本能生成项目列表，再试运行新版、验证本机 HTTP 接口。试运行期间新任务留在队列里，已有任务可继续执行。健康检查失败或安装程序在提交前断开时，Agent 恢复原代码并继续消费队列。整机断电或 Agent 本身退出仍需检查文件和任务状态。

## 验证

~~~sh
python3 scripts/test_bridge_updates.py
python3 scripts/test_deploy_bridge_patch.py
python3 scripts/test_connect.py --ui
~~~

前两个脚本使用临时设备配置。热更新测试通过模拟 Claude 和 Codex CLI 验证真实进程、HTTP、事件流及连续两次更新。Connect 测试环境见 [自助接入部署说明](CONNECT.md)。
