# ChatGPT GPT-6 Pro（Chrome CDP）参考手册

## 允许使用的 CDP 方法

`scripts/chatgpt_cdp.py` 显式拦截所有 `Runtime.*` 调用，仅使用以下标准 Chromium CDP 接口：

- `Page.navigate`、`Page.getLayoutMetrics`、`Page.captureScreenshot`
- `Input.dispatchMouseEvent`、`Input.insertText`、`Input.dispatchKeyEvent`
- `Accessibility.enable`、`Accessibility.getFullAXTree`
- `DOM.enable`、`DOM.getDocument`、`DOM.getBoxModel`、`DOM.querySelectorAll`、`DOM.getOuterHTML`、`DOM.getAttributes`、`DOM.focus`

## 目标端口解析顺序

除 `list` 与 `launch` 外，所有子命令按以下顺序解析目标 CDP 端点：

1. `--cdp-url <URL>`（如 `http://127.0.0.1:9222` 或容器/远程映射地址）
2. `--port <PORT>`（连接 `http://127.0.0.1:<PORT>`）
3. 环境变量 `CHATGPT_CDP_URL` 或 `CHATGPT_CDP_PORT`
4. 自动发现：扫描本机带 `--remote-debugging-port=` 的浏览器进程（Windows 回退探测 `9222..9229`）：
   - 若恰好 1 个端口打开了 `chatgpt.com`，自动选中；
   - 若有多个端口打开了 `chatgpt.com`，报错并列出全部候选端口，要求显式传 `--port` 以防发错窗口；
   - 若没有任何端口打开 `chatgpt.com`，但仅有 1 个调试端口在运行，提示打开 `https://chatgpt.com` 或使用 `launch`。

## 模型门禁规则

- **放行**：在 Chat / 对话页且模型选择按钮（或其无障碍树后代 `StaticText`）精确显示 `6 Pro`、`GPT-6 Pro`、`6Pro`、`Pro`（兼容按钮文本被拆成 `("6", " ", "Pro")` 多个文本节点）。
- **拒绝并中止**：`GPT-5*`、`GPT-6 Astra`、`GPT-5.6 Sol`、`Terra`、`Luna`、`轻度`/`輕度`，或位于 `工作`/`Work` 标签页。
- **不作为模型证据**：侧边栏订阅徽章、回答正文中的 `Pro` 字样、以及未选中的下拉菜单项。
- **Power 强度切换**：新版 UI 将 `Pro` 作为 `GPT-6` 的最高强度档。`select_pro` 先在需要时切回 `GPT-6` 单选，再聚焦 `slider` 按 `End` 或聚焦 `强度`/`Power` 菜单项连按 `ArrowRight` 拉到满档，绝不点击 `强度` 行中心；结束后移开鼠标并聚焦输入框以消除 `Thinking effort` 悬停提示。

## 三语 UI 控件对照

脚本同时匹配简体中文（zh-CN）、繁体中文（zh-TW）与英文（en）；已有会话页常隐藏 Chat/Work 单选栏，此时只要检测到输入框即视作处于对话页。

| 控件 | zh-CN | zh-TW | en |
|---|---|---|---|
| 对话标签 | `对话` | `對話` | `Chat` |
| 工作标签（禁发） | `工作` | `工作` | `Work` |
| 新对话 | `新对话` | `新對話` | `New chat` |
| 输入框 | `与 ChatGPT 对话` / `问 ChatGPT` / `问问 ChatGPT` / `询问后续问题` / `跟进` | `與 ChatGPT 對話` / `問 ChatGPT` / `問問 ChatGPT` / `詢問後續問題` / `跟進` | `Chat with ChatGPT` / `Ask ChatGPT` / `Ask follow-up` |
| 模型选择按钮 | `选择 ChatGPT 模型` | `選擇 ChatGPT 模型` | `Select model` / `Choose model` / `Select ChatGPT model` / `Choose ChatGPT model` |
| 强度菜单 | `强度` | `強度` | `Power` / `Intensity` |
| 发送 | `发送` / `发送提示` | `傳送提示` / `傳送` | `Send prompt` / `Send` |
| 停止生成 | `停止` / `停止回答` / `停止回应` | `停止回應` / `停止` | `Stop` / `Stop streaming` / `Stop generating` / `Stop answering` |
| 思考状态 | `Pro 思考` / `思考中` | `Pro 思考` / `思考中` | `Pro thinking` / `Thinking` |

## 回答提取规则

- 通过 DOM 查询 `[data-message-author-role]`、`[data-markdown-text-style="assistant-message"]`、`[data-user-message-bubble="true"]`，严格按 DOM 顺序检查最后一条消息节点。
- 若最后一条是用户消息（回复尚未渲染），返回空串，绝不误返回上一轮旧回答。
- 经标准库 `HTMLParser` 保留段落与表格结构，忽略 `<script>` / `<style>`。

## 常见故障排查

| 现象 | 原因 | 处理方式 |
|---|---|---|
| `no Chrome CDP port found` | 未开启带远程调试端口的 Chrome | 运行 `chatgpt_cdp.py launch --port 9222` 或手动加 `--remote-debugging-port=9222` 启动 Chrome |
| `multiple ChatGPT Chrome ports found` | 开了多个调试窗口但未指定目标 | 显式传入 `--port <PORT>` |
| `no chatgpt.com page on ...` | 目标窗口未打开 ChatGPT 或仍在加载 | 在该窗口打开 `https://chatgpt.com` 或重新运行 `launch --port <PORT>` |
| `ChatGPT composer not found` | 未登录、被 Work 欢迎弹窗遮挡或页面加载中 | 先跑 `ensure`；若仍缺失，由用户在浏览器中完成登录 |
| `model is …, not GPT-6 Pro` | 处于工作标签或账号无 Pro 权限/切换失败 | 确认在对话页且账号有 Pro 权限后重跑 `ensure`；仍失败则中止 |
| `timed out waiting` 且 `generating=true` | 6 Pro 思考时间超过 `--timeout` | 等待后跑 `answer --port <PORT>`，切勿重发 `ask` |
| `generation stopped but assistant extraction is empty` | 页面 DOM 选择器变更 | 运行 `inspect --port <PORT> --dom` 检查对话区 HTML 结构 |

## 常用命令速查

```bash
SCRIPT="{skill_dir}/scripts/chatgpt_cdp.py"

python3 "$SCRIPT" list
python3 "$SCRIPT" launch --port 9222
python3 "$SCRIPT" discover --port 9222
python3 "$SCRIPT" status --port 9222
python3 "$SCRIPT" ensure --port 9222
python3 "$SCRIPT" ask --port 9222 --question-file /tmp/q.txt
python3 "$SCRIPT" answer --port 9222
python3 "$SCRIPT" inspect --port 9222 --dom
```
