# 共享 Skills ｜ Shared skills

组织内多个仓库通用的 Agent skill。与具体业务耦合的 skill 放在它服务的那个仓库里，
只有跨仓库通用的才放这里。

Skills shared across ZenStory AI repositories. A skill coupled to one project
belongs in that project's own repository; only cross-repository skills live here.

| Skill | 用途 |
|---|---|
| [`release-writing`](release-writing/) | 组织统一的发布写作标准：CHANGELOG 条目、切版本、GitHub release notes |
| [`new-user-product-audit`](new-user-product-audit/) | 新用户产品诊断：扮演新用户操作真实浏览器试用产品，按内容类型完成真实创作，输出动线、指引、缺陷与成品质量诊断报告 |
| [`prose-gap-polish`](prose-gap-polish/) | 文案、方案与演示稿去 AI 味精修：拉开标题定性总结与正文完整说明区分度，守项目公认专名清自造黑话，零比喻与零套路句，补齐信息与逻辑断点 |
| [`skill-polish`](skill-polish/) | Skill 精简与重构：锁定字符预算并核对真实代码事实，重排单向动线与宿主中立边界，按前沿模型能力清退低信号噪音，清理黑话、反过拟合与模板污染，通过独立复核守住核心约束并校准门禁与测试 |
| [`chatgpt-gpt6-pro`](chatgpt-gpt6-pro/) | ChatGPT GPT-6 Pro（Chrome CDP 通用版）：通过标准 Chrome 远程调试端口（零 `Runtime.evaluate`，纯 Accessibility Tree 与 DOM）校验模型门禁、驱动 GPT-6 Pro 提问并取回回答，支持多 Chrome 实例并行 |
| [`gemini-web-bridge`](gemini-web-bridge/) | Gemini Web Bridge（零 CDP 浏览器桥接）：通过本地 Chrome MV3 扩展与回环 WebSocket 复用普通 Chrome 登录态驱动 Gemini 网页端，支持后台防遮挡无焦点提问、可选模型/思考深度/搜索参数化与多 Profile 并行 |
| [`jianying-macos`](jianying-macos/) | 剪映专业版（Mac）导出与还原：操作本机剪映导出并核验静帧、短视频和效果样张；从导出图量出调色、滤镜、锐化、文字和动画，用 ffmpeg 还原并逐像素验收 |
| [`story-archetype-miner`](story-archetype-miner/) | 故事原型提炼与成树：无损通读完结短篇或按行号满章批读千章长篇，聚合完整剧情单元并脱敏提纯为纯净具体故事原型，经同构归并、特色变体保留与自底向上聚枝持续维护故事原型树 |
| [`muse-ops`](muse-ops/) | Muse 运维与人设工程：核对账号/VM，经官方网关直连，人设 vault 与篡改自愈，分级审批与审计，自进化边界，以及向常开主机迁移控制面 |

## 安装 ｜ Install

ClawHub 发布后可以按需安装单个 skill，例如：

```bash
clawhub install @worldwonderer/prose-gap-polish --version 1.1.0
```

也可以克隆本仓库，按你使用的 Agent 工具链接到对应的 skills 目录，例如：

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/skills/release-writing" "${CODEX_HOME:-$HOME/.codex}/skills/release-writing"
```

五个已上 ClawHub 的共享 skill 的版本、文件清单和发布入口见 [`.clawhub/`](../.clawhub/)。
`jianying-macos`、`story-archetype-miner`、`gemini-web-bridge` 与 `muse-ops` 暂不上 ClawHub，请克隆本仓库安装。
