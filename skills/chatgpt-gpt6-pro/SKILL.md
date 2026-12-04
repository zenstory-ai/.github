---
name: chatgpt-gpt6-pro
description: "通过 Chrome CDP（零 Runtime.evaluate，纯 Accessibility Tree 与 DOM）驱动 ChatGPT 网页端 GPT-6 Pro（Pro），自动校验对话标签与模型门禁、发送问题并取回回答，支持多 Chrome 实例并行提问。当用户需要用本地 Chrome 登录态向 ChatGPT 6 Pro 提问、批量并行对比回答或复用该自动化流程时使用。"
license: MIT
---

# ChatGPT GPT-6 Pro（Chrome CDP 通用版）

通过任意开启远程调试端口的本地 **Chrome / Chromium 浏览器**驱动 ChatGPT 网页端（`https://chatgpt.com`）上的 **GPT-6 Pro**（新版 UI 显示为 **Pro**），发问并稳定取回完整回答；支持启动多个独立 Chrome Profile 并行提问。

| 文件 | 何时读 / 何时跑 |
|---|---|
| `scripts/chatgpt_cdp.py` | 全程直接运行此脚本；不要临时手写一次性 CDP 客户端或编造点击坐标 |
| [references/cdp-protocol.md](references/cdp-protocol.md) | 排障、多语种控件对照、多实例并行约定或检查 CDP 协议细节时读 |

**硬规则**：
1. **只在 Chat / 对话 发送**，绝不在 Work / 工作 发送。
2. **严格模型门禁**：发送前必须核实模型选择按钮显示 `6 Pro` / `GPT-6 Pro` / `6Pro` / `Pro`；若脚本报 `model_ok: false` 或仍非 GPT-6 Pro，立刻停止并回报，绝不在 GPT-5 / Astra / Sol / 轻度档发送。订阅徽章与下拉菜单项不算当前模型证据。
3. **不靠截图识字**：全程通过 CDP `Page` / `Input` / `Accessibility` / `DOM` 读写（禁用 `Runtime.evaluate`），规避字体乱码与脚本注入限制。
4. **超时不重发**：GPT-6 Pro 深度思考常需 3–8 分钟；若 `ask` 超时且 `generating=true`，等待后用 `answer` 补采，严禁重复发送同一问题。

---

## 第一步：确认或拉起带 CDP 端口的 Chrome

依赖：`python3`（3.9+）与 `websockets`（`pip install websockets`；`list` / `launch` 仅需标准库）。用 `{skill_dir}` 表示本 skill 所在目录。

1. **先扫本机已开启调试端口的浏览器**：
   ```bash
   python3 "{skill_dir}/scripts/chatgpt_cdp.py" list
   ```
   已有一个打开 `chatgpt.com` 的端口时，后续命令会自动定位（也可显式传 `--port <PORT>` 或 `--cdp-url http://127.0.0.1:<PORT>`）。

2. **如果没有可用窗口，拉起独立调试 Chrome**（默认端口 `9222`，独立用户目录 `~/.chrome-chatgpt-9222` 持久化登录态，不干扰日常主浏览器）：
   ```bash
   python3 "{skill_dir}/scripts/chatgpt_cdp.py" launch --port 9222
   ```
   首次打开时请用户在弹出窗口中登录 `https://chatgpt.com`（如遇人机校验或登录验证，停下交由用户本人操作，不绕过）。

---

## 第二步：检查状态并确保处于 6 Pro

```bash
SCRIPT="{skill_dir}/scripts/chatgpt_cdp.py"

python3 "$SCRIPT" status --port 9222
python3 "$SCRIPT" ensure --port 9222
```

- `ensure` 会自动关闭首次弹窗（Meet ChatGPT Work）、切回 **Chat / 对话**、打开新对话（传 `--keep-chat` 可留在当前会话），并将模型切到 **GPT-6 + Pro 最高强度档**（使用键盘而非点击滑块中心）。
- 如果 `status` 显示 `has_composer: false`，先等几秒或运行一次 `ensure`；仍找不到输入框说明尚未登录，提示用户登录后重试。

---

## 第三步：提问与取回回答

长提示词优先用 `--question-file`（UTF-8），默认超时 `480` 秒（小问题才调小 `--timeout`）：

```bash
python3 "$SCRIPT" ask --port 9222 --question-file /tmp/q.txt
```

`ask` 自动完成：关弹窗 → 切对话标签 → 开新对话（除非 `--keep-chat`）→ 校验/切到 `6 Pro` → 聚焦输入并发送 → 等待生成与思考完全结束 → 仅按 DOM 顺序提取最新一条 assistant 回复 → 输出 JSON `{ok, port, cdp_url, tab, model, question, answer, generating}`。

**超时补采**（不要重发，先确认仍在生成或已停再取）：

```bash
python3 "$SCRIPT" answer --port 9222
```

若生成已停但提取为空，用 `python3 "$SCRIPT" inspect --port 9222 --dom` 排查页面 DOM 变更，不要盲目重试。

---

## 第四步：多实例并行提问（可选）

每个并发提问使用一个独立的 Chrome 端口与用户目录（绝不对同一端口同时运行两个 `ask`）：

```bash
SCRIPT="{skill_dir}/scripts/chatgpt_cdp.py"

python3 "$SCRIPT" launch --port 9222 --user-data-dir ~/.chrome-chatgpt-1
python3 "$SCRIPT" launch --port 9223 --user-data-dir ~/.chrome-chatgpt-2

python3 "$SCRIPT" ask --port 9222 --question-file /tmp/q1.txt &
python3 "$SCRIPT" ask --port 9223 --question-file /tmp/q2.txt &
wait
```

- 单个端口失败（未登录、模型不符）不得中断其他并行端口；回报结果时按端口分别标注 `port`、`model` 与 `answer`。
- 除非用户明确要求关闭，否则保持 Chrome 窗口运行以便复用登录态。
