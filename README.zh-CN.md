<p align="center">
  <img src="https://img.shields.io/badge/version-0.5.0-blue" alt="Version">
  <img src="https://img.shields.io/badge/hooks-12%2F12-brightgreen" alt="Hook Coverage">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey" alt="Platform">
</p>

<p align="center">
  <a href="./README.md"><em>English?</em></a> &nbsp;|&nbsp;
  <em>中文</em>
</p>

---

# Claude Lens（克劳德透镜）

**Claude Code 实时状态监控插件 — 三色信号灯 + 工具活动 + Token/费用估算，全部集成在底部状态栏。**

```
● 工作中          ████████░░░░░░  53%  |  12.4K/38.2K  |  ¥0.28
```

Claude Lens 直接集成到 [Claude Code](https://docs.anthropic.com/en/docs/claude-code) 的原生状态栏中。无需单独的终端窗口，零网络依赖——仅凭一行紧凑的状态文字，就能实时掌握 Claude 的工作状态。

## 功能亮点

- **三色信号灯** — 🟢 绿色（就绪/空闲）、🟡 黄色（等待/异常）、🔴 红色（工作中/工具执行中）
- **工具活动进度** — 实时显示当前轮次的工具启动数、完成数、失败数和活跃数
- **Token 与费用估算** — 输入/输出 Token 数量和按配置币种计算的估算费用
- **12/12 Hook 全覆盖** — 监控每一个 Claude Code 生命周期事件：`SessionStart`、`UserPromptSubmit`、`PreToolUse`、`PostToolUse`、`PermissionRequest`、`Stop`、`SessionEnd` 等
- **零网络依赖** — 文件桥接架构（`state.json` + `watchfiles`），所有数据纯本地流转
- **原生集成** — 使用 Claude Code 内置的 `statusLine` 功能，无需额外 TUI 进程
- **容错健壮** — JSON 损坏自动恢复、文件锁防并发、Token 数据不可用时优雅降级

## 快速开始

### 1. 安装

```bash
# 克隆仓库
git clone https://github.com/Junhaozhang-127/claude-lens.git
cd claude-lens

# 安装依赖
pip install -r requirements.txt
```

### 2. 注册为 Claude Code 插件

```bash
claude plugin add /path/to/claude-lens
```

或手动将 `.claude-plugin/plugin.json` 中的 hooks 配置合并到 `.claude/settings.local.json`。

### 3. 重启 Claude Code

下次启动 Claude Code 时，监控面板会自动出现在底部状态栏，每 2 秒刷新一次。

## 状态一览

| 状态 | 信号灯 | 含义 |
|--------|--------|---------|
| `idle` | 🟢 绿色 | 就绪，等待你的指令 |
| `working` | 🔴 红色 | Claude 正在处理你的请求 |
| `tool_running` | 🔴 红色 | 工具正在执行中 |
| `waiting_user` | 🟡 黄色 | 需要你的输入或确认 |
| `permission_denied` | 🟡 黄色 | 你拒绝了权限请求 |
| `recoverable_error` | 🟡 黄色 | 某个工具调用失败，但继续工作 |
| `fatal_error` | 🔴 红色 | 严重错误，需要关注 |
| `closing` | 🟢 绿色 | 会话即将结束，倒计时关闭中 |

### 状态栏格式

```
● 状态文字 | ████████░░ 工具进度% | 输入/输出 | ¥费用
```

示例：
```
● 工作中 | ████████░░ 80% | 12.4K/38.2K | ¥0.28
```

## 命令

| 命令 | 说明 |
|---------|-------------|
| `/claude-monitor status` | 查看详细会话状态（状态、工具、Token、费用、耗时） |
| `/claude-monitor reset` | 重置为默认空闲状态（调试用） |

## 配置项

所有配置可通过 `.claude-plugin/plugin.json` 或 `.claude/settings.local.json` 设置：

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|---------|-------------|
| `monitor_enabled` | boolean | `true` | 启用/禁用状态栏监控 |
| `auto_close_delay` | number | `30` | 会话结束后自动关闭的延迟秒数 |
| `token_source` | string | `"auto"` | Token 数据来源：`auto`、`transcript` 或 `off` |
| `pricing.provider` | string | `"deepseek"` | 费用估算的服务商 |
| `pricing.model` | string | `"deepseek-v4-pro"` | 费用估算的模型 |
| `pricing.currency` | string | `"CNY"` | 币种：`CNY` 或 `USD` |
| `pricing.rates.*` | number | — | 每百万 Token 费率（输入/输出/缓存） |

> **声明：** Token 和费用显示均为估算值，仅供参考。最终账单以服务商控制台数据为准。

## 架构设计

```
Claude Code 主进程（生命周期事件）
        │
        ├─ SessionStart  ──→ launch_monitor.py  → 初始化 state.json
        ├─ UserPromptSubmit → update_state.py   → status = working
        ├─ PreToolUse ──────→ update_state.py   → tool_started++
        ├─ PostToolUse ─────→ update_state.py   → tool_finished++
        ├─ PermissionRequest → update_state.py  → status = waiting_user
        ├─ ...（共计 12 个 Hook）
        └─ SessionEnd ──────→ write_closing_state.py → status = closing
                  │
          state.json（文件桥接）
                  │
        Claude Code statusLine ← status_line.py（每 2 秒刷新）
                  │
        ┌─────────────────────────┐
        │ ● 工作中 | ████░░ 80%   │
        │ 12.4K/38.2K | ¥0.28    │
        └─────────────────────────┘
              底部状态栏
```

**核心设计决策：**
- **文件桥接** — Hook 脚本写 `state.json`，status line 读取它。无需共享内存，无需网络端口。
- **原子写入** — `tmp + os.replace()` 确保读取方永远看不到半写入文件。
- **文件锁** — `filelock` 防止并发 Hook 触发时的竞态条件。
- **离线优先** — TUI（`monitor/app.py`）可脱离 Hook 独立运行，方便开发和测试。

## 项目结构

```
claude-lens/
├── .claude-plugin/
│   └── plugin.json              # 插件声明 + 12 个 Hook 注册
├── commands/
│   └── claude-monitor.md        # /claude-monitor 斜杠命令定义
├── monitor/
│   ├── app.py                   # 独立 Textual TUI（开发/测试用）
│   ├── state.py                 # 状态读写、校验、格式化
│   ├── pricing.py               # 费用估算逻辑
│   ├── transcript_parser.py     # Transcript JSONL 解析器
│   └── widgets/
│       ├── signal_light.py      # 三色信号灯组件
│       ├── tool_activity.py     # 工具活动进度条组件
│       └── token_stats.py       # Token/费用显示组件
├── scripts/
│   ├── launch_monitor.py        # SessionStart：初始化 state.json
│   ├── update_state.py          # 核心 Hook 处理器：更新 state.json
│   ├── write_closing_state.py   # SessionEnd：写入 closing 状态
│   ├── status_line.py           # 状态栏格式化器（零外部依赖，<50ms）
│   └── demo_update_state.py     # 离线演示：手动切换状态
├── requirements.txt
└── state.example.json
```

## 环境要求

- **Python** ≥ 3.8
- **Claude Code**（支持 Hook + statusLine 的版本）
- Python 包：`textual >= 0.50.0`、`watchfiles >= 0.20.0`、`filelock >= 3.13.0`

## 开发调试

```bash
# 独立运行 TUI（无需 Claude Code）
cd claude-lens
python monitor/app.py

# 在另一个终端中模拟状态切换：
python scripts/demo_update_state.py working
python scripts/demo_update_state.py tool_running
python scripts/demo_update_state.py waiting_user
python scripts/demo_update_state.py idle
```

TUI 会读取 `state.json`，通过 `watchfiles` 监听文件变化，实时渲染三行紧凑面板。按 `q` 键退出。

## 许可证

MIT © Junhaozhang-127

---

<p align="center">
  <sub>Token 和费用显示均为估算值，仅供参考。最终账单以服务商控制台数据为准。</sub>
</p>
