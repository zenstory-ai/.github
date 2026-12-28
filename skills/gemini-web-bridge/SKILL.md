---
name: gemini-web-bridge
description: "通过零 CDP 的本地 Chrome MV3 扩展 + 回环 WebSocket 桥接驱动 Gemini 网页端（gemini.google.com），支持正常 Chrome 登录态后台无焦点提问、可选模型与思考深度校验、可选 Search Google 开关，以及多 Chrome Profile 并行调用。当用户需要复用普通 Chrome 登录态自动化调用 Gemini 网页端且不开启远程调试端口时使用。"
license: MIT
---

# Gemini Web Bridge（零 CDP 浏览器桥接）

通过轻量级本地 Chrome MV3 扩展 + 回环 WebSocket 守护进程驱动 `https://gemini.google.com`，无需开启 `--remote-debugging-port`、无需修改浏览器，直接复用日常 Chrome Profile 登录态并支持多账号并行。

| 文件 / 目录 | 用途 |
|---|---|
| [`extension/manifest.json`](extension/manifest.json) | MV3 扩展清单（`tabs`、`alarms`、`storage` 与 `127.0.0.1` / `gemini.google.com` 权限） |
| [`extension/background.js`](extension/background.js) | MV3 Service Worker：维护到本机 `ws://127.0.0.1:18765/ws` 的回环长连接并路由 RPC |
| [`extension/content-main.js`](extension/content-main.js) | `MAIN` 世界脚本：被动监听流式请求、无焦点写入 Quill 2 编辑器并触发发送 |
| [`extension/content.js`](extension/content.js) | `ISOLATED` 世界脚本：执行 `status` / `ensure` / `ask` / `answer` / `inspect` 与模型/搜索开关切换 |
| `scripts/gemini_bridge.py` | 本机回环 WebSocket 服务端与 CLI（`serve` / `list` / `status` / `ensure` / `ask` / `answer` / `inspect` / `navigate` / `set_alias` / `reload_ext`） |
| `scripts/launch_gemini_chrome.sh` | 带防遮挡、防后台节流参数的 Chrome 启动脚本（支持多 Profile 参数化） |

## 零 CDP 原理

1. **普通浏览器 + 回环通信**：每个已登录 Gemini 的 Chrome Profile 加载 `extension/` 后，MV3 Service Worker（`background.js`）通过 `ws://127.0.0.1:18765/ws`（端口可用 `GEMINI_BRIDGE_PORT` 覆写）主动连向本机 `gemini_bridge.py serve`，CLI 再通过权限为 `0600` 的本机 UNIX Socket 下发 RPC。
2. **后台无焦点写入与发送**：`content-main.js` 运行在页面 `MAIN` 世界，被动监听 `StreamGenerate` / `BardFrontendService` 网络请求（只读传感，不篡改响应），通过发现 Quill 2 实例无焦点写入长提示词，并通过按钮点击 + Angular `__ngContext__` 回退触发发送。
3. **后台标签不卡顿**：当 Chrome 窗口被遮挡或退居后台时，页面内的 `setTimeout` 与 `requestAnimationFrame` 会被浏览器节流。`content.js` 将等待与隐藏帧刷新中继到不受可见性节流的 MV3 Service Worker；搭配 `launch_gemini_chrome.sh` 的防遮挡启动参数，后台多窗可稳定完成长思考与流式输出。

**硬规则**：
- **不绕过登录与人机校验**：若 `status` 返回 `has_composer: false` 或页面出现登录/验证提示，停下交由用户本人在 Chrome 中完成，不尝试绕过。
- **超时不重发**：长思考可能耗时数分钟；若 `ask` 超时且 `generating: true`，等待后用 `answer` 补采，不要重复发送同一问题。
- **单 Profile 不并发多条 `ask`**：需要并行提问时，为每个并发任务分配独立的 Chrome Profile。
- **按需启用模型门禁**：未传 `--model` / `--thinking` 时保持页面当前模型；一旦传入，发送前会严格校验当前模式标签，不匹配则拒绝发送。

---

## 第一步：在 Chrome 加载未打包扩展

用 `{skill_dir}` 表示本 skill 所在目录。在每个需要使用 Gemini 的 Chrome Profile 中执行一次：

1. 打开 `chrome://extensions`。
2. 打开右上角 **开发者模式（Developer mode）**。
3. 点击 **加载已解压的扩展程序（Load unpacked）**，选择 `{skill_dir}/extension`。
4. 打开 `https://gemini.google.com/app` 并确认已登录。

如需自定义本机端口或别名，可在扩展 Service Worker 控制台的 `chrome.storage.local` 中设置 `wsUrl`（默认 `ws://127.0.0.1:18765/ws`，仅允许 `127.0.0.1` / `localhost`）或通过 `gemini_bridge.py set_alias` 写入 `profileAlias`。

---

## 第二步：启动防遮挡 Chrome（macOS 推荐）

macOS 会自动挂起被其他窗口遮挡的 Chrome 渲染进程。首次启动 Chrome 时建议用 `scripts/launch_gemini_chrome.sh` 注入防遮挡参数（`--disable-backgrounding-occluded-windows`、`--disable-background-timer-throttling`、`--disable-renderer-backgrounding`）：

```bash
# 单 Profile（默认 Default）
"{skill_dir}/scripts/launch_gemini_chrome.sh"

# 多 Profile 并行（按本机实际 Profile 目录名传入）
"{skill_dir}/scripts/launch_gemini_chrome.sh" "Profile 1" "Profile 2"

# 或通过环境变量传入，并自定义日志与独立用户目录
GEMINI_CHROME_PROFILES="Profile 1,Profile 2" \
GEMINI_CHROME_LOG="/tmp/my-gemini-chrome.log" \
"{skill_dir}/scripts/launch_gemini_chrome.sh" --user-data-dir "$HOME/.chrome-gemini"
```

注意：上述三个防遮挡参数只在 Chrome **主进程首次冷启动**时生效；如果普通 Chrome 已在运行，需先完全退出后再用该脚本启动。

---

## 第三步：启动本机桥接服务（`serve`）

依赖：`python3`（3.9+），仅 `serve` 需要 `websockets`（`pip install websockets`），其余 CLI 子命令仅依赖标准库。

```bash
SCRIPT="{skill_dir}/scripts/gemini_bridge.py"

# 前台或后台启动桥接服务
python3 "$SCRIPT" serve
```

**Profile 名称解析顺序**（无任何硬编码账号）：
1. 扩展 `chrome.storage.local` 中保存的 `profileAlias`（可用 `set_alias` 设置）；
2. 本地 JSON 映射文件（`--profiles-file` 或 `GEMINI_BRIDGE_PROFILES_FILE`，默认检查 `~/.config/gemini-web-bridge/profiles.json`，格式 `{"alice@example.com": "work"}`）或环境变量 `GEMINI_BRIDGE_PROFILES`（JSON 对象或 `email1=alias1,email2=alias2`）；
3. 自动回退为当前登录邮箱的 `@` 前缀，未识别到邮箱时回退为扩展 `client_id`。

可用环境变量：`GEMINI_BRIDGE_PORT`（默认 `18765`）、`GEMINI_BRIDGE_SOCK`（默认系统临时目录下的 `gemini-web-bridge.sock`）、`GEMINI_BRIDGE_PROFILES_FILE`、`GEMINI_BRIDGE_PROFILES`。

---

## 第四步：查看状态、准备环境与提问

仅连接了一个 Profile 时，所有命令的 `--profile` 均可省略；连接了多个 Profile 时必须显式传 `--profile <别名|邮箱|client_id>`。

### 1. 列出已连接 Profile 与检查状态

```bash
SCRIPT="{skill_dir}/scripts/gemini_bridge.py"

python3 "$SCRIPT" list
python3 "$SCRIPT" status --profile work
# 也可顺带检查是否匹配指定模型与思考深度
python3 "$SCRIPT" status --profile work --model "Pro" --thinking high
```

### 2. 准备会话与按需切换模型 / 搜索开关（`ensure`）

```bash
# 打开新对话，保持当前模型与搜索开关不变
python3 "$SCRIPT" ensure --profile work

# 留在当前对话，切到指定模型与思考深度，并开启 Search Google
python3 "$SCRIPT" ensure --profile work --keep-chat --model "Thinking" --thinking high --search

# 显式关闭 Search Google
python3 "$SCRIPT" ensure --profile work --no-search
```

### 3. 提问并等待完整回答（`ask`）

长提示词优先用 `--question-file`（UTF-8），默认超时 `900` 秒：

```bash
python3 "$SCRIPT" ask --profile work --question-file /tmp/prompt.md

# 指定模型、思考深度、关闭联网搜索并设超时为 300 秒
python3 "$SCRIPT" ask --profile work \
  --question-file /tmp/prompt.md \
  --model "Pro" \
  --thinking high \
  --no-search \
  --timeout 300
```

成功时输出 JSON：`{ok: true, profile, email, model, model_ok, search_google, answer, compose_method, submit_method, ...}`。

### 4. 超时补采与排障（`answer` / `inspect` / `navigate` / `set_alias`）

```bash
# 超时后若 generating=true，等待完成再补采（勿重发）
python3 "$SCRIPT" answer --profile work

# 查看页面文本或 <main> DOM 排查 UI 变更
python3 "$SCRIPT" inspect --profile work --dom

# 打开或跳转到指定 Gemini 页面
python3 "$SCRIPT" navigate --profile work --url https://gemini.google.com/app

# 为当前 Profile 持久化自定义别名（存入 chrome.storage.local）
python3 "$SCRIPT" set_alias --profile ext_ab12cd34 --alias work
```

---

## 第五步：多 Profile 并行提问（可选）

每个 Profile 对应一个独立的 Chrome 窗口，各自持有独立的登录态与标签页：

```bash
SCRIPT="{skill_dir}/scripts/gemini_bridge.py"

python3 "$SCRIPT" ask --profile acct1 --question-file /tmp/q1.md > /tmp/a1.json &
python3 "$SCRIPT" ask --profile acct2 --question-file /tmp/q2.md > /tmp/a2.json &
wait
```

单个 Profile 失败（未登录、模型不符或网络波动）不会影响其他并行任务；汇总结果时按 `profile`、`model` 与 `answer` 分别记录。
