---
name: claude-monitor
description: 查看/控制 Claude Monitor 监控面板
---

# /claude-monitor

Claude Monitor 手动控制命令。

## 使用模式

Claude Monitor 已集成到 Claude Code 的底部状态栏（status bar）。
状态每 2 秒自动刷新，无需手动操作。状态栏显示格式：

```
● CLAUDE工作中 | ████████░░ 80% | 12.4K/38.2K | ¥0.28
```

- `●` — 三色信号灯（绿=就绪，黄=等待/异常，红=工作中）
- 状态文本 — 当前工作状态
- 进度条 — 工具完成/启动比例
- Token — 输入/输出 Token 数
- 费用 — 估算费用

此命令用于查看详细状态或诊断问题。

## 用法

### 查看详细状态

```bash
/claude-monitor status
```

显示当前 `state.json` 的完整内容摘要：信号灯状态、工具活动、Token 用量、会话时长、错误信息。

### 重置状态

```bash
/claude-monitor reset
```

删除 `state.json` 并重建为默认空闲状态。状态栏将显示 "monitor: initializing..."，直到下一个 Hook 事件刷新。

## 示例

```bash
/claude-monitor status
# 输出: status=idle, tools=5/5, tokens=50.6K, cost=¥0.28
```
