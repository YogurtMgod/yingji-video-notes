# 映记 · 视频学习笔记

把视频链接、音视频文件、SRT/VTT/JSON 字幕或纯文字稿整理成可回看、可追问的中文笔记。适合复习有讲解的课程和访谈。时间范围来自字幕或转写，画面里的板书、无旁白操作需要观看原视频核对。

[看一份实际导出的笔记](examples/demo-note.md) · [查看输入字幕](examples/mean.srt) · [试听原创测试音频](public/asr-test.wav)

## 一条笔记如何生成

1. FastAPI 接收分享文案、上传或粘贴。链接交给 yt-dlp 解析，优先读取现有字幕。上传音视频会经 FFmpeg 提取和切分音轨。
2. 缺少字幕时可用 CPU/int8 的 faster-whisper small，或在界面选择云端转写服务。无时间码的纯文本保留原文顺序。
3. Python 按时间和字数切分，逐段请求总结模型并保存结果，再合并生成总体总结。取消、配置缺失或模型出错时，任务状态和已有材料写入本机。
4. React 界面呈现原文、分段和总览。视频追问使用当前笔记的字幕与上下文，Markdown 可导出。SQLite 保存任务记录，音轨、字幕及导出按任务保存在数据目录。

## Windows 运行

在仓库根目录操作。需要 Python 3.12、Node.js 和 pnpm。演示使用 Node 24、pnpm 11。以下命令把环境和数据放在指定 F 盘目录。已有 Conda 环境可从安装 Python 包开始。

```powershell
conda create -p "F:\Codex working places\envs\yingji" python=3.12
conda activate "F:\Codex working places\envs\yingji"
python -m pip install -r requirements-lock.txt
pnpm install --frozen-lockfile
pnpm run build
$env:YINGJI_DATA_DIR = "F:\Codex working places\yingji-data"
python -B run.py
```

浏览器打开 `http://127.0.0.1:8765`。先上传示例 SRT。没有总结模型时，任务会保存字幕并提示设置；在界面配置自己的模型后点击重试。本地 OpenAI 兼容服务可参考配置示例，模型名应换为服务已安装的生成模型。保存的远程服务密钥使用 Windows DPAPI。首次使用本地 Whisper 须在设置中下载模型。[配置示例](examples/settings.json)

## 复现验证

```powershell
python -B examples/reproduce_note.py --work-dir "F:\Codex working places\yingji-demo"
$testDir = Join-Path "F:\Codex working places" ([guid]::NewGuid().ToString())
python -B -m pytest tests -q --basetemp $testDir -p no:cacheprovider
```

演示经应用上传接口提交损坏字幕和正常字幕，检查错误提示、配置缺失后的重试、分段和导出的 Markdown。模型适配层回放两条固定 JSON，示例展示任务交付流程。真实模型效果另有一项独立验证：本机 Whisper small 对原创中文录音输出两段，内容为“今天學習平均數”和“二和四的平均數等於三”，时间范围分别为 0.00–2.04 秒和 2.56–5.12 秒。只测了一段清晰合成语音。

本轮修复了显式字幕文件发生时间码损坏时混入正文、部分字幕静默遗漏，以及 JSON 字段缺失或非有限时间值的报错。12 个预先固定的样例使用同一套判据，修改前通过 6 个，修改后通过 12 个。完整 Python 回归通过 164 项，有两条测试依赖弃用提示。另补充了可显式指定的数据目录，并修正前端锁定安装时的 esbuild 配置。在线平台下载、平台登录和商业模型的总结质量未纳入本轮评测。[12 个样例及预期结果](tests/transcript_cases.json)

实现入口为 [字幕解析](backend/transcript.py)、[任务处理与重试](backend/pipeline.py) 和 [本地转写](backend/local_asr.py)。链接提取与离线识别分别使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 和 [faster-whisper](https://github.com/SYSTRAN/faster-whisper)。
