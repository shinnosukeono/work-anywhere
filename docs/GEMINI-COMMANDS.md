# Gemini 原生快捷指令

这里的 Gemini 指连接设备上的 Antigravity CLI（`agy`）。在已升级的会话中输入 `/`，或用输入框「… → 原生快捷指令」选择；选中后仍需点击发送。

| 指令 | 行为 |
| --- | --- |
| `/compact` | 在原生会话中压缩上下文，显示执行状态和完成记录。 |
| `/compact 追加任务` | 先压缩，再继续执行追加任务；会使用模型额度。 |
| `/context` | 标记为终端专用，网页不执行。`agy 1.6.1` 的非交互模式明确拒绝此命令。 |
| `/usage` | 读取当前设备账号的 Gemini 额度，不接受追加消息。 |

`/compact` 是上下文压缩，不是 `agy conversations compact` 的磁盘数据库整理。两者用途不同，网页没有调用后者。参见 [原生 compact](https://antigravity.google/docs/commands/compact/) 与 [会话管理说明](https://antigravity.google/docs/cli/conversations/)。

## 接入方式

- `/compact` 通过原有 stream-json 会话协议发送，固定原生 conversation ID。必须同时看到原会话的 `checkpoint` 完成和成功结果，才报告压缩完成；没有回执不会按成功处理，也不会估算节省的 token 数。
- `/usage` 使用单独的 `--print` 查询进程，输出可读文本，沿用当前设备登录环境；[官方非交互协议](https://antigravity.google/docs/cli/headless/) 不允许把它塞进聊天消息流。
- `/context` 官方定义为[交互式上下文面板](https://antigravity.google/docs/cli/commands/context/)。实机使用 `--print /context` 返回退出码 2，错误明确写明不支持 print mode。网页和后端均拒绝执行，保留草稿并提示到设备终端查看；不会把它降级成发给模型的普通文本。
- 指令不附带附件或转发内容。运行中选择插入时转换为排队，执行前重新核对原生会话；原记录丢失或会话被切换时拒绝执行，不能自动新建会话代替。
- 命令运行前释放同一会话的空闲缓存进程，之后的对话重新载入更新后的原生上下文。普通对话的进程复用保留。
- 查询结果及压缩记录写入桥接会话。网页刷新可读取，状态和查询结果仍属于该会话。
- 菜单列出两个可执行指令和一个终端专用指令。拼错或尚未接入的命令明确提示，不作为普通模型请求发送。旧桥接未返回指令能力时，网页提示先升级。
- 菜单缓存按设备、工具、网页会话和 Gemini 原生会话标识隔离；首次对话生成原生会话后重新读取能力。保留手机换行和输入法行为，支持中文、英文、日文。

## 验证与发布边界

`scripts/test_gemini_commands.py` 验证原会话路由、查询独立进程、空回执/错误回执、跨会话回执、记录丢失、排队与编辑保护，以及实际 HTTP 命令列表和历史读取。原生压缩事件用隔离测试数据模拟，不消耗真实会话额度。

`scripts/test_mobile_gemini_commands.cjs` 验证指令入口、终端专用提示、显式发送、拼写错误、旧设备兼容、草稿保留、手机键盘和三种语言。现有 Claude/Codex 指令测试继续运行，发布检查已纳入新增用例。

本机 `agy 1.6.1` 的真实 `/usage` 查询已验证 JSON 与文本两种输出，`/context` 已实测确认原生限制；真实长会话压缩和 iPhone 真机尚未验收。

修改覆盖共享网页与 `claude_bridge.py` 及其打包安装器。传统 `desktop_bridge.py` / 独立 Gemini provider 没有增加新指令执行能力；网页会按设备能力提示。新增的 `gemini_commands.py` 必须随桥接一起发布。现有设备需审核源码差异并在允许重启的维护时间升级；网页更新本身不会补齐旧设备的执行能力。发布后需逐台确认设备的命令能力和执行结果。

本次稳定包版本为 `2026.12.20.2`（序号 `2026122002`）。后续发布须递增 `release_info.py` 的 `VERSION` 和 `SEQUENCE`，不能覆盖已发布的版本内容。
