# Claude Monitor — Claude Code Hook 状态可视化监控插件设计方案 v1.2

> 设计文档 | 2026-06-12 | v1.1 → v1.2（二次修订）
>
> v1.2 变更概要：
> - 复核并修正 Hook 确认状态：`PermissionDenied`、`Notification`、`PostToolBatch`、`session_id`、`cwd` 改为"官方已确认"
> - 重写 Token 数据来源：从单一 Stop Hook 依赖改为四级优先级（transcript → usage 文件 → 工具返回 → unavailable）
> - 修正 SessionEnd 关闭流程：Hook 只写入 closing 状态立即返回，延迟关闭由 TUI 事件循环执行
> - 明确 Skill 与 Command 目录结构：采用 Command 优先方案
> - 细分错误状态：`recoverable_error` / `fatal_error` / `state_file_error` / `permission_denied`
> - 拆分 MVP 开发阶段：增加第 0 阶段（离线 TUI 验证），原阶段 1 拆为阶段 1+2

## 一、概述

Claude Monitor 是一个 Claude Code 插件，在独立终端窗口中渲染一个小型化 TUI 监控面板，通过 Claude Code Hook 机制实时采集状态，用**三色信号灯 + 工具活动指示 + Token/费用估算**的方式可视化 Claude Code 的工作状态。

**核心原则：**
- 文件桥接，零网络依赖 — Hook 更新 `state.json`，TUI 进程通过 `watchfiles` 监听并刷新
- 信号灯反映粗粒度状态（绿/黄/红），内部状态模型可更细
- Token/费用为**估算**，最终账单以服务商控制台为准
- 若某项数据无法可靠获取，面板显示 `unavailable`，不展示虚假数据

## 二、架构

```
Claude Code 主进程（多轮对话生命周期）
  │
  ├─ SessionStart ──→ scripts/launch_monitor.py → 启动 Textual TUI
  ├─ UserPromptSubmit → scripts/update_state.py → state.json（working）
  ├─ PreToolUse  ──→ scripts/update_state.py → state.json（工具计数+1）
  ├─ PostToolUse ──→ scripts/update_state.py → state.json（工具完成+1）
  ├─ PostToolUseFailure → scripts/update_state.py → state.json（工具失败+1）
  ├─ PermissionRequest → scripts/update_state.py → state.json（waiting_user）
  ├─ PermissionDenied → scripts/update_state.py → state.json（permission_denied）
  ├─ Notification ──→ scripts/update_state.py → state.json（waiting_user）
  ├─ PostToolBatch ──→ scripts/update_state.py → state.json（批量校准）
  ├─ Stop ──────────→ scripts/update_state.py → state.json（idle, 触发统计刷新）
  └─ SessionEnd ────→ scripts/write_closing_state.py → state.json（closing, 快速返回）
                            │
                    state.json（文件桥接）
                            │
                    watchfiles 监听（~100ms 延迟）
                            │
                    monitor/app.py（Textual TUI，独立终端窗口）
                            │
                    延迟关闭倒计时（TUI 事件循环内执行，不阻塞 Hook）
```

**说明：**
- `Stop` 表示一个 turn/轮次结束，**不是** Claude Code 整个会话退出。Stop 用于触发 Token 统计刷新，不假设 Stop 直接提供 Token 增量数据。
- `SessionEnd` 表示整个会话结束。Hook 只负责写入 closing 状态后立即返回，不阻塞等待 TUI 退出。
- `PostToolBatch` 用于并行工具批次结束后的批量校准（官方已确认存在）。

## 三、状态模型

### 3.1 内部状态列表

| 内部状态 | 含义 | 触发事件 | 信号灯颜色 |
|----------|------|----------|-----------|
| `starting` | 监控面板刚启动，等待首次事件 | SessionStart | 🟢 绿 |
| `idle` | 无任务，等待用户输入 | Stop（上一轮结束） | 🟢 绿 |
| `working` | Claude 正在处理用户请求 | UserPromptSubmit | 🔴 红 |
| `tool_running` | 有活跃工具调用在执行 | PreToolUse (active_tools > 0) | 🔴 红 |
| `waiting_user` | Claude 请求用户确认或交互 | PermissionRequest / Notification | 🟡 黄 |
| `permission_denied` | 用户拒绝了权限请求 | PermissionDenied | 🟡 黄 |
| `recoverable_error` | 可恢复错误（单次工具失败、Token 解析异常、状态文件短暂读取异常） | PostToolUseFailure, StopFailure | 🟡 黄 |
| `state_file_error` | 状态文件损坏或 JSON 解析失败，TUI 使用上次有效数据继续显示 | JSONDecodeError 捕获 | 🟡 黄 |
| `fatal_error` | 严重错误（TUI 无法启动、state.json 长期无法写入、Hook 脚本持续失败） | 启动失败、多次写入失败 | 🔴 红 |
| `closing` | 会话即将结束，TUI 在自身事件循环中倒计时关闭 | SessionEnd | 🟢 绿 |

**设计原则：**
- 内部状态比三色信号灯更细粒度，便于调试和未来扩展
- `permission_denied` 不归入普通 error，单独表示用户主动拒绝
- `state_file_error` 与 `recoverable_error` 分开，因为恢复路径不同
- `fatal_error` 映射为红灯，因为需要用户立即关注

### 3.2 状态流转图

```
                    SessionStart
                         │
                         ▼
                     starting ────────────────────────────────┐
                         │                                    │
                     UserPromptSubmit                         │
                         │                                    │
                         ▼                                    │
              ┌───→  working ──PreToolUse──→ tool_running     │
              │        │  │                      │   │        │
              │        │  │  ┌───────────────────┘   │        │
              │        │  │  │ PostToolUse           │        │
              │        │  │  └──→ (tool_finished++)   │        │
              │        │  │                           │        │
              │        │  │ PostToolUseFailure        │        │
              │        │  └──→ (tool_failed++,        │        │
              │        │       可能 → recoverable_error)       │
              │        │                              │        │
              │        ├──PermissionRequest──→ waiting_user     │
              │        │                              │        │
              │        ├──PermissionDenied──→ permission_denied │
              │        │                              │        │
              │        ├──Notification──────→ waiting_user      │
              │        │                              │        │
              │        └──StopFailure───────→ recoverable_error │
              │                                       │        │
              │        Stop (turn结束)                │        │
              │           │                           │        │
              │           ▼                           │        │
              └──────── idle ─────────────────────────┘        │
                         │                                     │
                    ┌────┼────┐                                │
                    │    │    │                                │
               JSONDecodeError │ SessionEnd                    │
                    │         │                                │
                    ▼         ▼                                │
           state_file_error  closing ──────────────────────────┘
                             (TUI 事件循环内倒计时退出)
```

### 3.3 三色信号灯映射

| 信号灯 | 内部状态 | UI 显示 |
|--------|---------|---------|
| 🟢 绿色 | `starting`, `idle`, `closing` | "就绪" / "空闲" / "会话结束中" |
| 🟡 黄色 | `waiting_user`, `permission_denied`, `recoverable_error`, `state_file_error` | "需确认" / "权限已拒绝" / "可恢复错误" / "状态文件异常" |
| 🔴 红色 | `working`, `tool_running`, `fatal_error` | "工作中" / "工具执行中" / "严重错误" |

## 四、目录结构（Command 优先）

```
claude-monitor/
├── .claude-plugin/
│   └── plugin.json                 # 插件声明（含 hooks 配置 + userConfig）
├── hooks/
│   └── hooks.json                  # Hook 注册文件
├── commands/
│   └── claude-monitor.md           # /claude-monitor 命令：查看/重启/关闭/重置监控
├── scripts/
│   ├── launch_monitor.py           # 平台适配：启动 Textual TUI
│   ├── update_state.py             # 状态更新核心：写 state.json（含文件锁）
│   └── write_closing_state.py      # SessionEnd 专用：快速写入 closing 状态
├── monitor/
│   ├── app.py                      # Textual TUI 主程序入口
│   ├── state.py                    # state.json 读写 + 文件锁
│   ├── pricing.py                  # 费用估算（可配置 provider/model/rate）
│   └── widgets/
│       ├── signal_light.py         # 三色信号灯组件
│       ├── tool_activity.py        # 工具活动指示 + 活动计数
│       └── token_stats.py          # Token 用量 + 费用统计（含 unavailable 状态）
├── requirements.txt                # textual, watchfiles, filelock 或 portalocker
└── README.md
```

**关键说明：**
- **Command 优先**：用户可通过 `/claude-monitor status`、`/claude-monitor restart`、`/claude-monitor stop`、`/claude-monitor reset` 手动操作监控面板。不再把根目录 `SKILL.md` 写成 `/claude-monitor` 命令。
- Hook 不是仅靠脚本文件名自动生效，必须通过 `hooks/hooks.json` 或 `.claude-plugin/plugin.json` 注册
- `marketplace.json` 属于后续发布阶段文件，v1.2 设计不包含
- Hook 命令中引用插件内部脚本路径时，建议使用 `${CLAUDE_PLUGIN_ROOT}` 或等价变量。`${CLAUDE_PLUGIN_ROOT}` 已在 Claude Code 插件 Hook 示例中使用。但 Windows 下路径引号、空格路径、反斜杠兼容性仍需实测；该问题属于插件化阶段（第 5 阶段），非第 0 阶段
- `scripts/` 下的 Python 脚本作为 Hook 的 `command` 执行，接收 stdin JSON 输入
- 若后续希望工作流自动化，可单独增加 `skills/claude-monitor/SKILL.md` 作为可选扩展，但不放入 v1.2 MVP

## 五、数据模型（state.json v1.2）

```json
{
  "schema_version": 1,
  "session_id": "abc123",
  "transcript_path": "/path/to/project/.claude/transcript.jsonl",
  "cwd": "/path/to/project",
  "status": "tool_running",
  "status_text": "正在执行工具 (2 active)",
  "error_level": null,
  "started_at": "2026-06-12T18:30:00+09:00",
  "updated_at": "2026-06-12T18:31:23+09:00",
  "turn": {
    "id": 12,
    "started_at": "2026-06-12T18:31:00+09:00",
    "tool_started": 5,
    "tool_finished": 3,
    "tool_failed": 0,
    "active_tools": 2,
    "last_tool_name": "Read"
  },
  "tokens": {
    "source": "transcript",
    "source_status": "available",
    "input": 12450,
    "output": 38200,
    "cache_creation_input": 0,
    "cache_read_input": 0,
    "total": 50650
  },
  "cost": {
    "provider": "deepseek",
    "model": "deepseek-v4-pro",
    "currency": "USD",
    "estimated": 0.038,
    "rate_source": "manual_config"
  },
  "last_error": {
    "type": "recoverable_error",
    "message": "PostToolUseFailure: tool Read timeout",
    "timestamp": "2026-06-12T18:31:20+09:00",
    "count": 1
  },
  "monitor": {
    "pid": 12345,
    "auto_close_delay": 30,
    "closing_started_at": null,
    "close_after_seconds": 30
  }
}
```

### 字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | int | 数据模型版本，便于未来兼容 |
| `session_id` | string | Claude Code session ID，从 SessionStart hook 输入中获取（官方已确认：SessionStart 提供 `session_id` 字段） |
| `transcript_path` | string | 对话记录文件路径。Claude Code Hook 通用输入字段，官方已确认。但 transcript 文件内部 JSONL 格式、usage 字段结构、token 字段嵌套层级仍需实测（属于第 4 阶段，非第 0 阶段） |
| `cwd` | string | 当前工作目录，从 SessionStart hook 输入中获取（官方已确认：SessionStart 提供 `cwd` 字段） |
| `status` | string | 当前内部状态，取值见 3.1 节 |
| `status_text` | string | 面向用户的友好状态文字 |
| `error_level` | string\|null | 如 status 为某类错误，标记严重程度：`recoverable` / `fatal` / `state_file` |
| `started_at` | ISO8601 | 会话开始时间 |
| `updated_at` | ISO8601 | 状态最后更新时间 |
| `turn.id` | int | 当前轮次编号（从 1 开始，每次 UserPromptSubmit +1） |
| `turn.started_at` | ISO8601 | 当前轮次开始时间 |
| `turn.tool_started` | int | 本轮已触发的工具调用总数 |
| `turn.tool_finished` | int | 本轮已完成的工具调用数 |
| `turn.tool_failed` | int | 本轮失败的工具调用数 |
| `turn.active_tools` | int | 当前正在执行的工具数（= started - finished - failed，最小 0） |
| `turn.last_tool_name` | string | 最近一次工具调用名称 |
| `tokens.source` | string | Token 数据来源：`transcript` / `usage_file` / `tool_output` / `unavailable` |
| `tokens.source_status` | string | 数据可用性：`available` / `partial` / `unavailable` |
| `tokens.*` | int | Token 累计值。值含义取决于 `source` 字段。`cache_creation_input` / `cache_read_input` 字段预留 |
| `cost.provider` | string | 计价服务商，用户可配置 |
| `cost.model` | string | 计价模型，用户可配置 |
| `cost.currency` | string | 币种，支持 `USD` / `CNY` |
| `cost.estimated` | float | 估算费用。当 `tokens.source_status == "unavailable"` 时，显示为 `null` |
| `cost.rate_source` | string | 价格来源：`manual_config`（用户手动配置）或 `embedded`（内置参考价） |
| `last_error.type` | string | 错误类型，取值见 3.1 节 error 子状态 |
| `last_error.message` | string | 错误描述 |
| `last_error.timestamp` | ISO8601 | 错误发生时间 |
| `last_error.count` | int | 同类错误连续计数，可用于实现降级策略（如连续 N 次后升级为 fatal） |
| `monitor.pid` | int | Textual TUI 进程 PID |
| `monitor.auto_close_delay` | int | SessionEnd 后 TUI 延迟关闭的秒数 |
| `monitor.closing_started_at` | ISO8601\|null | closing 状态开始时间，由 SessionEnd Hook 写入 |
| `monitor.close_after_seconds` | int | TUI 应在此秒数后退出，由 TUI 事件循环倒计时 |

**与 v1.1 的主要变化：**
- `last_error` 从简单 string 升级为 object，包含 type/message/timestamp/count
- 新增 `error_level` 顶层字段
- `tokens` 新增 `source` / `source_status` 字段，明确数据来源和可用性
- `monitor` 新增 `closing_started_at` / `close_after_seconds`，支持 TUI 自行倒计时关闭

## 六、状态文件读写安全

### 6.1 问题分析

Claude Code 的 Hook 可能在短时间内连续触发（例如并行工具调用时同时触发多个 PreToolUse），甚至可能并行触发。如果 `update_state.py` 的多个实例同时读写 `state.json`，会导致数据竞争、状态丢失或文件损坏。

### 6.2 安全策略

1. **文件锁**：`update_state.py` 每次写入前必须获取文件锁。推荐依赖：
   - `filelock`（纯 Python，跨平台）
   - `portalocker`（Windows 兼容好，跨平台）
   - 最终选择待定，将在开发前实测后决定

2. **原子写入**：
   ```
   读 state.json → 修改 → 写 state.json.tmp → os.replace(tmp, target)
   ```
   `os.replace()` 在同一文件系统上为原子操作，确保不会读到半写文件。

3. **读取容错**：
   - `monitor/state.py` 在读取时遇到 `JSONDecodeError` 不应崩溃
   - 保留最后一次有效状态作为 fallback
   - 将 status 设置为 `state_file_error`，在 UI 中显示警告（例如 "状态文件读取异常，显示上次有效数据"）
   - `state_file_error` 在下次成功读取后自动恢复

4. **边界值保护**：
   - `active_tools` 最小值必须限制为 0，不允许负数
   - `tool_started`、`tool_finished`、`tool_failed` 等计数字段最小值均为 0
   - 状态机校验：仅允许合法状态值，非法值回退为 `unknown`

5. **锁超时**：文件锁获取超时设置（建议 5 秒），超时后记录错误日志，不影响 Claude Code 主流程

6. **错误降级**：`last_error.count` 用于跟踪同类错误连续发生次数。若连续 N 次（建议 N=5），升级为 `fatal_error` 并保持红灯，提示用户检查

### 6.3 `update_state.py` 伪码逻辑

```python
# 核心写流程（伪码）
from filelock import FileLock  # 或 portalocker

lock = FileLock("state.json.lock", timeout=5)

with lock:
    state = read_state()          # 读取当前 state.json（容错：失败则用 last_valid_state）
    event = parse_stdin_json()    # 解析 Hook 传入的 stdin JSON
    state = apply_event(state, event)  # 根据事件类型修改状态
    state = enforce_bounds(state)      # 边界值保护
    state["updated_at"] = now_iso()
    atomic_write(state)           # tmp + os.replace
```

## 七、启动与关闭流程

### 7.1 启动流程

1. **SessionStart hook 触发**
2. Hook 命令调用 `scripts/launch_monitor.py`
3. `launch_monitor.py` 执行以下逻辑：

   ```
   检测 state.json 是否存在（已有 lock 或 pid 文件则跳过，防重复启动）
   初始化 state.json（status=starting，新 session_id，cwd）
   根据平台选择启动方式：
     ├── Windows: 检测 wt.exe → 启动新 Windows Terminal 窗口运行 monitor/app.py
     │   └── wt.exe 不存在 → 尝试 start cmd /k → 记录错误到日志
     ├── Linux/macOS: 暂未支持（后续版本）
     └── 将 TUI 进程 PID 写入 state.json.monitor.pid
   ```

4. TUI 启动后，`monitor/app.py` 持续运行，`watchfiles` 监听 `state.json` 变更
5. 任何后续 Hook 事件通过 `scripts/update_state.py` 更新 `state.json`

### 7.2 关闭流程（关键修订）

**设计原则：SessionEnd Hook 必须快速返回，不做阻塞等待。**

1. **SessionEnd hook 触发**（官方已确认：SessionEnd 表示整个 Claude Code session 结束）
2. Hook 命令调用 `scripts/write_closing_state.py`，该脚本**仅负责**：
   - 获取文件锁
   - 写入 `state.json.status = "closing"`
   - 写入 `monitor.closing_started_at`（当前时间）
   - 写入 `monitor.close_after_seconds`（来自配置的 auto_close_delay）
   - 写入 `updated_at`
   - 释放锁，立即退出
   - **不在 Hook 中 sleep**
   - **不在 Hook 中等待 TUI 退出**
   - **不在 Hook 中 kill 进程**

3. **延迟关闭逻辑由 `monitor/app.py` 执行**：
   - TUI 监听到 `status = closing`
   - UI 显示 "会话结束中，N 秒后关闭"（N 倒计时递减）
   - 在 TUI 自身的 Textual 事件循环中执行倒计时
   - 倒计时结束后 TUI 调用 `self.exit()` 自行退出

4. **异常兜底方案**（若 SessionEnd 未正常触发）：
   - 在 `monitor/app.py` 中定期检查父进程是否存活
   - 若 Claude Code 进程已退出但 closing 状态未写入，TUI 自动设置 closing 状态并延迟关闭
   - 此为兜底机制，后续版本可增加父进程检测

5. **强制清理**：如需强制清理 TUI 进程的功能，作为后续版本（v1.3+），通过 `/claude-monitor stop --force` 命令提供

## 八、Hook 事件映射（v1.2 修订版）

| Hook 事件 | 触发时机 | 状态变化 | 确认状态 |
|-----------|----------|----------|----------|
| `SessionStart` | Claude Code 会话启动 | status → starting, 初始化 state.json, 启动 TUI | 官方已确认 |
| `UserPromptSubmit` | 用户提交 prompt | status → working, turn.id++, 重置 turn 计数 | 官方已确认 |
| `PreToolUse` | 工具调用前 | tool_started++, active_tools++, last_tool_name | 官方已确认 |
| `PostToolUse` | 工具调用成功完成 | tool_finished++, active_tools-- | 官方已确认 |
| `PostToolUseFailure` | 工具调用失败 | tool_failed++, active_tools--, last_error | 官方已确认 |
| `PostToolBatch` | 并行工具批次结束 | 刷新全部活跃计数（批量校准） | 官方已确认 |
| `PermissionRequest` | 权限弹窗弹出 | status → waiting_user | 官方已确认 |
| `PermissionDenied` | 用户拒绝权限 | status → permission_denied | 官方已确认 |
| `Notification` | Claude 向用户发通知 | status → waiting_user（如涉及用户关注） | 官方已确认 |
| `Stop` | 当前轮次/turn 处理结束 | status → idle, 触发 Token 统计刷新（见第十节） | 官方已确认 |
| `StopFailure` | 当前轮次因 API 错误中断 | status → recoverable_error, 记录 last_error | 官方已确认 |
| `SessionEnd` | 整个会话结束 | status → closing, TUI 自行倒计时关闭 | 官方已确认 |

**标注说明：**
- "官方已确认" = 该 Hook 在 Claude Code 官方 Hook 文档中明确列出，名称和语义均可确认
- "需官方文档复核" = 该 Hook 名称或语义无法 100% 确认，需查阅 Claude Code 最新 Hook 文档后确认或更正

**v1.1 → v1.2 确认状态变化：**
- `PermissionDenied`：需复核 → 官方已确认
- `Notification`：需复核 → 官方已确认
- `PostToolBatch`：需复核 → 官方已确认
- `SessionEnd`：官方已确认（SessionEnd 表示整个 Claude Code session 结束）

## 九、工具活动进度（非任务完成度）

### 9.1 语义澄清

Claude Code 在开始处理用户请求时无法预知完整的工具调用次数，因此进度条**不是"任务完成百分比"**，而是**"已触发工具调用中的完成比例"**。

### 9.2 计算方式

```
工具完成率 = tool_finished / max(tool_started, 1)
活跃工具数 = active_tools （= tool_started - tool_finished - tool_failed）
```

### 9.3 Panel 显示

```
工具活动：3/5 完成 | active 2
已触发完成率：60%
```

或精简版：

```
工具 3/5 | active 2 | 60%
```

**设计原则：**
- 同时显示已完成/已触发数量和活跃数，避免误导
- 百分比始终标注为"已触发完成率"或"工具活动"而非"任务进度"
- 当 `tool_started == 0` 时，进度条显示为 100%（无工具调用，视为"无待完成"）

## 十、Token 用量与费用估算（重写）

### 10.1 设计原则

- **估算性质**：Token 统计和费用计算均为估算，仅供用户参考。最终账单以服务商控制台数据为准
- **可配置**：provider、model、rate 均由用户配置，不写死任何具体价格
- **币种**：通过 `currency` 配置支持 USD / CNY，默认值由用户设定
- **宁可显示 unavailable，不做虚假数据**：如果所有数据来源都无法可靠获取 Token 数据，面板显示 `Token: unavailable` 而非伪造数据

### 10.2 数据来源（四级优先级）

**不再默认认为 Stop Hook 直接提供 token 用量数据。** Token 统计采用以下多来源策略：

#### 第 1 优先级：解析 transcript 文件

- 来源：`state.json.transcript_path` 指向的 transcript 文件（JSONL 格式）
- 触发时机：Stop 事件后，`update_state.py` 读取 transcript 最新行
- 提取逻辑：
  - 如果 transcript 中存在 `usage` / `token` 相关字段，解析并累计
  - 字段结构可能随 Claude Code 版本变化，解析器需容错（try/except，缺失字段置 0）
- 优点：数据最完整，不依赖单一 Hook 瞬时提供
- 缺点：依赖 transcript 文件存在且格式可解析

#### 第 2 优先级：Claude Code 可导出的本地 usage 信息

- 来源：`/usage` 命令输出、本地统计文件或其他官方可用方式
- 触发方式：目前无法通过 Hook 自动读取，列为后续扩展
- 在 v1.2 中仅作为预留方案记载，不实现自动读取

#### 第 3 优先级：工具返回中的 usage 信息

- 来源：某些 Agent 工具或子调用返回中可能包含 usage
- 该来源只能作为补充，不应假设能覆盖主线程总 Token
- 当 transcript 不可用时，尝试从最后一次工具调用返回中提取

#### 第 4 优先级：无法可靠获取时禁用 Token/费用显示

- 当所有以上来源均不可用时，`tokens.source_status` = `"unavailable"`
- Panel 显示 `Token: unavailable` 或 `Token: not available in this version`
- 费用显示 `¥ --`
- **禁止展示硬编码示例数据作为真实统计**

### 10.3 Stop Hook 的角色

Stop Hook 在 Token 统计中的角色调整为：
- **触发统计刷新**：Stop 事件触发后，`update_state.py` 尝试从第 1 优先级来源读取最新 transcript
- **不是数据提供者**：不假设 Stop Hook 的 stdin JSON 中包含 token 字段
- 如果官方后续版本 Stop 确实提供了 token 数据，可作为附加校验（与 transcript 解析结果交叉验证）

### 10.4 定价配置示例（非官方价格，仅供参考）

```json
{
  "pricing": {
    "provider": "deepseek",
    "model": "deepseek-v4-pro",
    "currency": "CNY",
    "rates": {
      "input_per_1M": 2.00,
      "output_per_1M": 8.00,
      "cache_creation_per_1M": 0,
      "cache_read_per_1M": 0
    }
  }
}
```

**重要声明：**
- 上述价格为示例配置，不是永久官方定价
- 实际价格以 DeepSeek 官方页面为准
- 用户需自行维护 `rates` 配置值
- `cache_creation` / `cache_read` 费率如服务商不支持可设为 0

### 10.5 费用计算公式

```
cost = (input_tokens / 1,000,000) * rates.input_per_1M
     + (output_tokens / 1,000,000) * rates.output_per_1M
     + (cache_creation_input_tokens / 1,000,000) * rates.cache_creation_per_1M
     + (cache_read_input_tokens / 1,000,000) * rates.cache_read_per_1M
```

当 `tokens.source_status == "unavailable"` 时，`cost.estimated` 为 `null`。

## 十一、Panel 布局（修订版）

```
┌───────────────── Claude Monitor ──────────────────┐
│                                                     │
│   ● CLAUDE 工作中    ⏱ 01:23:45                    │
│   ████████████████░░░░░░░░░░  工具 3/5  active 2   │
│   📥 12.4K  📤 38.2K  📦 50.6K  ¥ 0.28           │
│                                                     │
└─────────────────────────────────────────────────────┘
```

| 行 | 内容 | 说明 |
|----|------|------|
| 1 | 信号灯 + 状态文字 + 会话耗时 | 信号灯为实际颜色渲染 |
| 2 | 进度条 + 工具完成数/触发数 + 活跃数 | 明确标注"工具"而非"任务" |
| 3 | Input / Output / Total tokens + 估算费用 | 费用币种由配置决定；Token 不可用时显示 "unavailable" |

**不同状态下的 Panel 示例：**

```
状态 = idle (空闲):
   ● 就绪                    ⏱ 00:12:08
   工具 5/5 完成 | active 0
   📥 12.4K  📤 38.2K  📦 50.6K  ¥ 0.28

状态 = waiting_user (需确认):
   ● 需要人工操作             ⏱ 00:05:22
   权限请求: Allow tool Read?  (y/n)
   📥 5.2K  📤 12.1K  📦 17.3K  ¥ 0.09

状态 = tool_running (工具执行中):
   ● 工具执行中               ⏱ 01:23:45
   工具 3/5 | active 2 | 60%
   📥 12.4K  📤 38.2K  📦 50.6K  ¥ 0.28

状态 = recoverable_error (可恢复错误):
   ● 工具调用异常             ⏱ 00:15:30
   工具 3/5 | active 1 | last: Read (timeout)
   📥 5.2K  📤 12.1K  📦 17.3K  ¥ 0.09

状态 = fatal_error (严重错误):
   ● 严重错误                 ⏱ 00:02:15
   TUI 无法连接 state.json
   Token: unavailable  ¥ --

状态 = token_unavailable (Token 不可用):
   ● 就绪                    ⏱ 00:30:00
   工具 5/5 完成 | active 0
   Token: unavailable  ¥ --
```

## 十二、技术选型

| 层 | 选型 | 理由 |
|----|------|------|
| TUI 框架 | Python Textual | 成熟终端 UI 框架，CSS 布局，内建动画和组件系统 |
| 文件监听 | watchfiles | Rust 内核，Windows/Linux/macOS 兼容，比 inotify 可移植 |
| 文件锁 | filelock 或 portalocker | 跨平台文件锁，将在开发前实测确认最终选择 |
| Hook 命令 | Python 脚本 | 平台兼容性优于 Bash/sh，避免 Windows 下 shell 依赖问题 |
| 状态更新 | Python（update_state.py） | 解析 Hook 传入的 stdin JSON，更新 state.json |
| 目标平台 | Windows Terminal (wt.exe) | 用户主环境；Linux/macOS 列为后续支持 |

## 十三、用户配置项

```json
{
  "monitor_enabled": {
    "type": "boolean",
    "default": true,
    "description": "是否启用监控面板"
  },
  "auto_close_delay": {
    "type": "number",
    "default": 30,
    "description": "会话结束后监控面板自动关闭的延迟秒数。由 TUI 内部倒计时执行，不阻塞 Hook。"
  },
  "token_source": {
    "type": "string",
    "default": "auto",
    "enum": ["auto", "transcript", "off"],
    "description": "Token 数据来源：auto=自动选择优先级最高的可用来源, transcript=仅从 transcript 文件解析, off=禁用 Token 统计"
  },
  "pricing": {
    "type": "object",
    "default": {
      "provider": "deepseek",
      "model": "deepseek-v4-pro",
      "currency": "CNY",
      "rates": {
        "input_per_1M": 2.00,
        "output_per_1M": 8.00,
        "cache_creation_per_1M": 0,
        "cache_read_per_1M": 0
      }
    },
    "description": "费用估算配置。rates 值需根据服务商实际价格自行维护。最终账单以服务商控制台为准。"
  }
}
```

## 十四、开发阶段建议（v1.2 收缩版）

### 第 0 阶段：离线 TUI 验证（零 Hook 依赖）

**目标：** 在没有任何 Claude Code Hook 接入的情况下，验证 TUI 面板能否正常工作。

- 手动运行 `python monitor/app.py`
- 手动创建/编辑 `state.json` 文件，模拟各种状态值
- 验证项：
  - Textual App 正常启动和渲染
  - watchfiles 能检测到 `state.json` 变化并自动刷新
  - 三色信号灯切换正常（绿/黄/红）
  - 进度条和工具计数显示正确
  - Token 数据和费用显示正确（含 unavailable 状态）
  - 延迟关闭倒计时功能正常
  - Windows Terminal 下颜色和 Unicode 图标显示正常
- **不接入任何 Claude Code Hook**

**产出物：**
- `monitor/app.py`
- `monitor/state.py`
- `monitor/widgets/signal_light.py`
- `monitor/widgets/tool_activity.py`
- `monitor/widgets/token_stats.py`

### 第 1 阶段：最小 Hook 接入（只做状态灯）

**目标：** 接入最核心的 4 个 Hook，TUI 显示状态文字和三色灯，不做工具统计和 Token。

| Hook | 操作 |
|------|------|
| `SessionStart` | 启动 Textual TUI，初始化 state.json |
| `UserPromptSubmit` | status → working |
| `Stop` | status → idle |
| `SessionEnd` | status → closing（如 Hook 不存在则用备选方案） |

**产出物：**
- `scripts/launch_monitor.py`
- `scripts/update_state.py`
- `scripts/write_closing_state.py`
- `hooks/hooks.json` — 4 个 Hook 注册

**验证标准：** 用户提交 prompt 后信号灯变红，Claude 回答完变绿。会话结束后面板显示 closing 并倒计时退出。

### 第 2 阶段：权限与用户等待状态

**目标：** 覆盖黄灯有关的全部 Hook。

| Hook | 操作 |
|------|------|
| `PermissionRequest` | status → waiting_user |
| `PermissionDenied` | status → permission_denied |
| `Notification` | status → waiting_user |

**产出物：**
- 更新 `hooks/hooks.json` — 增加 3 个 Hook
- 更新 `monitor/widgets/signal_light.py` — 完善黄灯状态文案

**验证标准：** Claude 请求权限时面板亮黄灯，拒绝后显示权限已拒绝，Notification 触发时亮黄灯。

### 第 3 阶段：工具活动统计

**目标：** 追踪工具调用活动，显示工具完成率和活跃数。

| Hook | 操作 |
|------|------|
| `PreToolUse` | tool_started++, active_tools++, last_tool_name |
| `PostToolUse` | tool_finished++, active_tools-- |
| `PostToolUseFailure` | tool_failed++, active_tools--, last_error |
| `PostToolBatch` | 批量校准 active_tools（如可用） |

**产出物：**
- 更新 `monitor/widgets/tool_activity.py`
- 更新 `hooks/hooks.json` — 增加 4 个 Hook
- `state.json` turn 子结构完善

### 第 4 阶段：Token/费用估算

**目标：** 累计 Token 用量并展示估算费用。

- 实现第 1 优先级：解析 transcript 文件提取 usage 信息
- 实现 `monitor/pricing.py` — 可配置费用计算
- 如果 transcript 中的 usage 字段无法可靠解析，面板显示 `Token: unavailable`，不做虚假数据
- 新增用户配置项 `token_source`

**产出物：**
- 更新 `update_state.py` — 增加 transcript 解析逻辑
- `monitor/pricing.py`
- 更新 `monitor/widgets/token_stats.py` — 增加 unavailable 显示状态

**验证标准：** 一轮对话结束后 Token 统计正确更新，费用计算正确。手动删除 transcript 后 Token 显示 unavailable。

### 第 5 阶段：插件化整理与发布

**目标：** 完整的插件包，可安装可运行。

- 完成 `.claude-plugin/plugin.json`
- 完成 `hooks/hooks.json`
- 完成 `commands/claude-monitor.md`（`/claude-monitor status|restart|stop|reset`）
- 撰写 `README.md`
- 补充 Windows 使用说明与常见问题
- `marketplace.json`（如需要自建市场分发，此为后续阶段，不纳入 v1.2 MVP）

## 十五、开发前核验项汇总

### A. 官方已确认项

以下内容已通过 Claude Code 官方 Hook 文档核实，开发时可直接使用：

| # | 已确认内容 | 依据 |
|---|-----------|------|
| 1 | `SessionStart` Hook 存在，输入包含 `session_id`、`cwd`、`source` 字段 | 官方 Hook 文档 |
| 2 | `UserPromptSubmit` Hook 存在 | 官方 Hook 文档 |
| 3 | `PreToolUse` / `PostToolUse` Hook 存在 | 官方 Hook 文档 |
| 4 | `PostToolUseFailure` Hook 存在 | 官方 Hook 文档 |
| 5 | `PostToolBatch` Hook 存在 | 官方 Hook 文档 |
| 6 | `PermissionRequest` / `PermissionDenied` Hook 存在 | 官方 Hook 文档 |
| 7 | `Notification` Hook 存在 | 官方 Hook 文档 |
| 8 | `Stop` / `StopFailure` Hook 存在 | 官方 Hook 文档 |
| 9 | `SessionEnd` Hook 存在，表示整个 Claude Code session 结束 | 官方 Hook 文档 |
| 10 | Hook 可通过 `hooks/hooks.json` 或 `plugin.json` 注册 | 官方插件文档 |
| 11 | `transcript_path` 是 Claude Code Hook 通用输入字段 | 官方 Hook 文档 |
| 12 | `${CLAUDE_PLUGIN_ROOT}` 已在 Claude Code 插件 Hook 示例中使用 | 官方插件文档 |

### B. 仍需开发前实测项

以下内容无法仅通过文档确认，必须在开发环境中实测验证：

| # | 待实测内容 | 影响范围 | 测试方法 |
|---|-----------|----------|----------|
| 1 | Hook 在当前 Claude Code 版本中的实际触发顺序（特别是 PreToolUse/PostToolUse/PostToolBatch/Stop/SessionEnd 的先后关系） | 状态机、工具统计 | 记录所有 Hook 的触发时间戳和顺序 |
| 2 | 并行工具调用时 Hook 是否可能并发执行？并发度有多大？ | 并发安全、文件锁方案 | 一次触发多个并行工具调用，检查是否有竞态 |
| 3 | `transcript_path` 指向的 transcript 文件内部 JSONL 格式和 usage 字段结构（字段名、嵌套层级、是否随版本变化） | Token 统计（第 4 阶段） | 读取实际 transcript 文件，记录 JSONL 每行的 usage 字段结构 |
| 4 | Windows 下 `${CLAUDE_PLUGIN_ROOT}` 路径引号、空格路径、反斜杠兼容性 | Hook 命令路径（第 5 阶段） | 在 plugin.json 中使用变量引用脚本，测试是否能正确执行 |
| 5 | `wt.exe` 启动新窗口后能否正确获取 TUI 进程 PID？关闭主窗口后 TUI 窗口是否自动关闭？ | 启动流程、关闭流程 | 启动 Claude Code 后检查 TUI 进程是否存在、PID 是否正确 |
| 6 | Textual 在 Windows Terminal 中的颜色渲染和 Unicode 图标（●、⏱、📥、📤、📦）显示是否正常 | UI 渲染 | 运行 monitor/app.py，截图对比预期效果 |
| 7 | `watchfiles` 在 Windows 下监听 state.json 替换写入（tmp + os.replace）是否稳定触发变更事件 | 文件监听 | 反复写入 state.json，观察 watchfiles 是否每次都触发 |
| 8 | 文件锁方案最终选择 `filelock` 还是 `portalocker`（在 Windows 下的实际表现） | 并发安全 | 分别在并发场景下测试两种锁的获取/释放行为 |
| 9 | SessionEnd 异常兜底：若 SessionEnd 未正常触发，父进程检测备选方案是否可靠？ | 关闭流程 | 强制关闭 Claude Code 进程，观察 TUI 是否自动退出 |

## 十六、版本记录

| 版本 | 日期 | 变更 |
|------|------|------|
| v1.0 | 2026-06-12 | 初版，确立核心方向 |
| v1.1 | 2026-06-12 | 修正 Hook 生命周期语义、扩展状态模型、增加并发安全设计、重写 Token/Pricing、新增开发阶段计划 |
| v1.2 | 2026-06-12 | 复核 Hook 确认状态（PermissionDenied/Notification/PostToolBatch/session_id/cwd→官方已确认）、重写 Token 数据来源（四级优先级）、修正 SessionEnd 关闭流程（非阻塞）、Command 优先目录结构、细分错误状态（4 种子类型）、拆分 MVP 为 0-5 阶段、重组核验项为 A/B 两类 |
