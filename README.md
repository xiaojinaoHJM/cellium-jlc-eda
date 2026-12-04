<p align="center">
  <img src="icon.png" alt="嘉立创 EDA" width="128" height="128">
</p>

# 嘉立创 EDA（Cellium 组件）

把 [嘉立创 EDA 专业版](https://pro.lceda.cn)（lceda-pro）的自动化能力接进 Cellium Agent：查连接、开会话、执行扩展 API 脚本、跑 DRC、导 BOM / 网表 / 截图。

> 组件本身不操作 PCB 文件，它是 `lceda-pro` CLI 的封装——由 CLI 连接到**本机正在运行的编辑器**，再用 JS 扩展 API 干活。

## 前置条件

| 项目 | 要求 |
|---|---|
| 系统 | Windows（lceda-pro.exe 只有 Windows 版） |
| 编辑器 | 嘉立创 EDA 专业版已安装，且**已打开并登录** |
| CLI 入 PATH | `lceda-pro` 能直接执行；否则自动在以下位置找：`F:\LCEDA\lceda-pro.exe`、`C:\Program Files\lceda-pro\lceda-pro.exe`、`C:\Program Files (x86)\lceda-pro\lceda-pro.exe` |

## 安装

```
component market_install slug=jlc-eda
```

或从组件市场页面点安装。

## 命令一览

| 命令 | 说明 | 主要参数 |
|---|---|---|
| `status` | 查 CLI 与编辑器连接状态 | - |
| `open` | 打开工程（可按路径） | `path`, `headless`, `auto_open_doc` |
| `sessions` | 列出当前会话 | - |
| `close` | 关会话 | `session`, `destroy` |
| `invoke` | 在编辑器里执行 JS 扩展 API | `session`, `code`, `args_json`, `ext_uuid`, `timeout_ms` |
| `api` | 查某个类的方法列表 | `class_name`, `method_name` |
| `format` | 查类的方法签名 | `class_name` |
| `project` | 工程操作（info / new） | `action`, `name`, `friendly_name`, `description`, `session` |
| `export` | 导出（bom / netlist / pcb / schematic） | `kind`, `output_dir`, `session` |
| `versions` | 查可用版本 | `count` |
| `install` | 下载安装指定版本 | `version`, `install_dir`, `download_only` |
| `netlist` | 导出并解析网表 | `session`, `fmt` |
| `drc` | 跑设计规则检查 | `session`, `strict` |
| `bom` | 导出并解析 BOM | `session`, `output_dir` |
| `shot` | 截图（原理图 / PCB） | `session`, `output`, `width`, `fmt` |
| `labels` | 批量调整丝印位号 | `session`, `action`, `x_min`, `x_max`, `y_min`, `y_max`, `dy` |
| `reload_doc` | 重载当前文档 | `session` |
| `help` | 帮助 | `topic` |

## 典型流程

```
# 1. 确认编辑器连上了
jlc_eda command=status

# 2. 拿会话（或直接用 session="current"）
jlc_eda command=sessions

# 3. 查一个类有哪些方法
jlc_eda command=api class_name=PCB_Document

# 4. 执行 JS 扩展 API
jlc_eda command=invoke code="return await eda.dmt_Project.getCurrentProjectInfo();"

# 5. 跑 DRC / 导 BOM
jlc_eda command=drc
jlc_eda command=bom
```

## 返回值

所有命令统一返回 JSON：

```json
{"success": true, "ok": true, "value": {...}, "error": null, "raw": "..."}
```

看最外层 `ok` / `success` 即可判断成败。

## 注意事项

- `invoke` 的 `code` 是 **async 函数体**，用 `return` 返回值，可以 `await`
- 文件写入限制在 `%USERPROFILE%\Documents\LCEDA-Pro` 目录内
- 路径统一用正斜杠 `/`
- 想让 AI 直接用整套能力（不走本组件）：`lceda-pro --mcp stdio`

## 许可证

MIT
