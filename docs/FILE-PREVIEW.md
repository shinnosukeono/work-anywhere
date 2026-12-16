# 对话内文本文件预览

预览默认限于当前会话项目。对已明确授权的跨项目文件（例如仓库迁移后旧会话中引用新仓库的 Markdown），可在目标机器的 ~/.config/voice-ide/file-preview-roots.json 配置额外目录：

```json
{"roots": ["E:/projects/upstream-work-anywhere"]}
```

这是一份由本机用户维护的目录授权，不接受网页请求提供授权根目录，也不自动授权所有 Codex 项目。跨项目只接受绝对文件路径，相对路径仍限于原会话项目；路径规范化和符号链接解析后重新检查边界，敏感目录、非文本和过大文件仍拒绝读取。Git 忽略状态不影响合法文件读取。

配置在每次跨项目请求时读取，修改或撤销配置无需再次重启。首次升级 file_preview.py 及处理器仍需要按运行环境流程加载新版桥接。云端仅转发到所选机器，不读取其他机器上的文件。

运行测试：python scripts/test_file_preview.py。

## 项目内指向外部文件的软链接

在 Linux CLI 设备上，如果项目的输出目录是软链接，且只需要下载其中一份文件，可以在来源设备的同一配置中添加 `project_files`。保留原有的 `roots` 和其他授权。下例仅允许项目内的 `outputs/report.md` 指向指定的实际文件。

```json
{
  "roots": [],
  "project_files": [
    {
      "project": "/srv/example/project",
      "path": "outputs/report.md",
      "target": "/srv/example/storage/report.md"
    }
  ]
}
```

`project` 是会话工作目录解析软链接后的绝对路径，`path` 是从该目录访问文件的相对路径，`target` 是最终文件的真实绝对路径。三者必须同时匹配。授权不覆盖相邻文件、其他项目、含 `..` 的路径或转发操作。更换软链接目标或移除此条配置后，下次读取会重新检查。已有的项目路径和 `roots` 授权独立生效。

点击消息中的文件名，在预览页右上角选择“下载原文件”。下载上限为 20 MiB。无法预览的 Office 文件仍可在此下载。使用 Connect 时，中转服务与来源设备的客户端都需要支持下载路由。
