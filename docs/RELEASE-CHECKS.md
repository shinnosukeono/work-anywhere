# 发布前回归

在普通 Linux 用户的干净工作区运行，避免 root 导致个人安装与 Connect 用例跳过。依赖包括 Python 3.10+、Node.js、Chromium/Playwright，以及用于 Nginx 集成的 Docker 与 openssl。Python 必须提供 sqlite3、ssl、zlib；在测试虚拟环境运行 `python3 -m pip install -r scripts/requirements-release.txt` 安装与本次检查对应的 Python 依赖。已有环境可通过 `--python` 和 `--connect-python` 分别指定后端与 Connect 解释器。

```sh
python3 scripts/check_release.py --suite all --output /tmp/wa-release-check-new
```

输出目录必须尚不存在，避免混入上次结果。Playwright 不在标准查找路径时设置 `PLAYWRIGHT_MODULE` 与 `NODE_PATH`；已安装的 Chromium 可通过 `CHROME_PATH` 指定。脚本为每组创建临时 HOME，移除生产配置与原生模型调用的环境开关，只运行本地测试。不要向测试环境提供真实模型或邮件凭据。

定向复验可加 `--match 'scripts/test_connect.py'` 或其他带引号的路径通配符。结果会记录筛选条件；筛选后的通过不能替代 `--suite all` 的完整检查。

可用范围：

| suite | 内容 |
|---|---|
| `backend` | scripts、API、runner 中可直接运行的 Python 测试，Connect 可选 UI 不运行 |
| `browser` | 固定 22 组关键浏览器回归：发送、队列、草稿、会话同步、分屏、预览、设备切换与设置等 |
| `integration` | 真实 Nginx 登录/公开更新入口，隔离验收实验室，以及 4 组 Connect 浏览器流程 |
| `all` | 上述组合；Connect 的后端和 UI 在同一次隔离测试中运行 |

`test_acceptance_lab.py` 需要已运行的本地实验室，统一由 `test_acceptance_deep.py` 传入环境文件，不再作为无参数脚本误执行。Connect 的 SVG 中转、个人版安装包、更新等待空闲和绑定保留等检查包含在 Python 组内。

每组日志、耗时、退出码及 `results.json` 会保存在输出目录。有失败或超时则命令非零退出。JSON 单列跳过的 unittest 用例；脚本成功退出不表示其中跳过的能力已验证。浏览器覆盖的是上述选定集合，不宣称囊括仓库全部 JS 测试。

[GitHub Actions 配置](../.github/workflows/release-checks.yml) 在 PR、main 推送和手动触发时调用同一入口，使用普通 Linux runner，不读取生产密钥、不发布产品。测试日志保留 14 天。配置采用官方 [checkout](https://github.com/actions/checkout)、[setup-python](https://github.com/actions/setup-python)、[setup-node](https://github.com/actions/setup-node) 与 [upload-artifact](https://github.com/actions/upload-artifact) 的 v7 接口。仓库设置仍需允许 Actions，分支保护是否要求该检查由仓库管理员配置；本地通过不等于远端 CI 已执行。

这些检查不能替代：真实 macOS/Windows/iPhone 与主屏应用验收、原生 Agent 实际服务调用、SMTP 真实收信、线上灰度、容量压测和数据库恢复演练。发布时须单独记录这些项目的实际结果。测试日志含临时账号、路径和样例，默认保存在私有位置；对外分享前检查内容。
