# gpt-gemini-workflow

一套面向 **ChatGPT** 用户的开源跨模型协作工作流模板：**安装一次（导入 `SKILL.md` 或粘贴全局指令），以后只要说「派给 Gemini」，记住你偏好的 ChatGPT 就会自动按固定契约派单给网页版 Gemini 执行，并通过 GitHub 隔离分支回收与独立验收，无需二次部署或改源码。**

> 零第三方依赖（仅用 Python 3 标准库），去除 Minis 绑定，不硬编码个人仓库，手机/电脑端 ChatGPT 均可直接使用。

## 你需要准备什么

1. **ChatGPT 账号**（网页版、App 或支持 `SKILL.md` 的 GPT 工具）。
2. **Google AI Pro 账号**（用于在 Antigravity 网页端运行 Gemini，复用现有订阅额度，无需另买 API Key）。
3. **你自己的 GitHub 仓库**（建议：如果任务内容涉及隐私，请使用**私有仓库**）。

## 2 种即装即用方式（二选一，无需二次部署）

### 方式 A：支持 Skill 的客户端（一键导入）
直接导入本仓库根目录的 [`SKILL.md`](./SKILL.md)，之后在对话里直接说 **“派给 Gemini：……”** 即可自动触发整套流程。

### 方式 B：普通 ChatGPT App / 网页版（全局记忆 / Project 指令）
1. Fork 本仓库到你自己的 GitHub（例如 `your-name/my-gemini-tasks`）。
2. 打开 [`GPT_INSTRUCTIONS.md`](./GPT_INSTRUCTIONS.md)，复制「复制区」内容，把其中的 `<你的GitHub用户名>/<你的仓库名>` 换成你自己的仓库，粘贴进 **ChatGPT → 设置 → 个性化（自定义指令 / 记忆）** 或 **ChatGPT Project 指令**。
3. 以后直接说 **“派给 Gemini：帮我做……”**（传原图/原视频时直接附上原文件）即可自动运行。

## 目录结构

```text
.
├── SKILL.md                 # 标准 Skill 文件（一键导入，说“派给 Gemini”自动触发）
├── GPT_INSTRUCTIONS.md      # 直接复制进 ChatGPT 全局指令/记忆的中文模板
├── WORKFLOW.md              # 完整契约规范、隔离分支规则与原图/原视频无损传输说明
├── bridge/
│   ├── workflow_cli.py      # 通用命令行工具（validate / prompt / pack-media / verify-result）
│   ├── bridge_media.py      # 原图/原视频无损分片打包模块（Python 3 标准库）
│   ├── task.example.json    # 通用任务契约示例
│   └── test_workflow.py     # 单元测试
├── LICENSE                  # MIT 开源协议
└── README.md
```

## 本地验证（可选）

```bash
python3 -m unittest discover -s bridge -p "test_*.py" -v
python3 bridge/workflow_cli.py validate --contract bridge/task.example.json
```

## 常见问题

- **等 Gemini 干活的时候，ChatGPT 会一直消耗额度吗？**
  不会。等待期间消耗的是你的 Google Pro 订阅额度；只有在 ChatGPT 派单、查进度或验收的那几次对话才会消耗 ChatGPT 额度。
- **为什么不直接把原图/原视频发到聊天框，还要用 `bridge_media.py` 打包？**
  普通聊天框上传经常会压缩画质或丢失视频音轨；分片成 ≤8 MiB 的 ZIP 放到项目资源后，Gemini 可以按字节无损重组并通过 SHA-256 回执证明收到了完整原件。

## License

[MIT](./LICENSE)
