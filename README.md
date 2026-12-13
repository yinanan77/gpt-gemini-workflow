# gpt-gemini-workflow

一套面向 **ChatGPT** 用户的开源跨模型协作工作流模板：**节省 GPT Token、实现 GPT 统筹 + Gemini 干重活的分工合作，支持任意体积大视频一键压缩转发与 3 线程并行。**

> 零第三方 Python 依赖（标准库 + 可选 `ffmpeg`），无 Minis 绑定，不硬编码个人仓库。

## 核心架构：双路线 + 3 条并行转发线程

1. **优先路线 2（默认）：脚本压缩给 Gemini + 快速抽帧给 GPT**
   - 通过 [`bridge/video_prep.py`](./bridge/video_prep.py) 自动将任意体积的视频（500MB / 1GB+）压成保留完整音轨的轻量 MP4 交给 **Gemini** 干重活；
   - 同时均匀抽取少量小尺寸关键帧给 **GPT** 快速低耗看图分析，既保留 GPT 的统筹视角又极大节省 Token。
2. **备用路线 1（兜底）：GPT 直接分析 + 调用已装 Skill 拆重活**
   - 无 `ffmpeg` 或纯文本/代码任务时，由 **GPT** 直接分析并调用已安装 Skill，把拆解出的重活子任务派给 **Gemini** 执行。
3. **3 线程并行转发（`lane-1` / `lane-2` / `lane-3`）**
   - 支持最多 3 条转发线程并行预处理与派单，各线程走独立隔离分支，不串台、不碰 `main`。

## 即装即用（二选一）

- **支持 Skill 的客户端**：直接导入根目录 [`SKILL.md`](./SKILL.md)，对话里说 **“派给 Gemini”** 即触发。
- **普通 ChatGPT App / 网页版**：复制 [`GPT_INSTRUCTIONS.md`](./GPT_INSTRUCTIONS.md) 里的指令粘贴进 ChatGPT 全局记忆或 Project 指令，替换你自己的 GitHub 仓库名即可。

## 目录结构

```text
.
├── SKILL.md                 # 标准 Skill（说“派给 Gemini”自动触发）
├── GPT_INSTRUCTIONS.md      # ChatGPT 全局记忆 / Project 指令模板
├── WORKFLOW.md              # 契约与隔离分支规范
├── bridge/
│   ├── video_prep.py        # 双轨视频预处理（Gemini 轻量压缩 + GPT 快速抽帧 + 3 线程并行）
│   ├── workflow_cli.py      # 契约校验、派单提示词与结果校验 CLI
│   ├── bridge_media.py      # 可选：小文件无损分片打包模块
│   ├── task.example.json    # 通用任务契约示例
│   └── test_workflow.py     # 单元测试
└── LICENSE                  # MIT 协议
```

## License

[MIT](./LICENSE)
