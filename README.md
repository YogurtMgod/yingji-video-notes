# 视频转文字助手

## 项目总结

时间太少，但又想不错过每条优质视频内容？不妨试试这个视频转文字助手。该项目把视频链接、音视频文件、SRT/VTT/JSON 字幕或纯文字稿整理成可回看、可追问的中文笔记。适合复习有讲解的课程和访谈。时间范围来自字幕或转写，画面里的板书、无旁白操作需要观看原视频核对。目前支持的主流平台有bilibili、抖音以及小红书。

[看一份实际导出的笔记](examples/demo-note.md) · [查看输入字幕](examples/mean.srt) · [试听原创测试音频](public/asr-test.wav)

## 一条笔记如何生成

1. FastAPI 接收分享文案、上传或粘贴。链接交给 yt-dlp 解析，优先读取现有字幕。上传音视频会经 FFmpeg 提取和切分音轨。
2. 缺少字幕时可用 CPU/int8 的 faster-whisper small，或在界面选择云端转写服务。无时间码的纯文本保留原文顺序。
3. Python 按时间和字数切分，逐段请求总结模型并保存结果，再合并生成总体总结。取消、配置缺失或模型出错时，任务状态和已有材料写入本机。
4. React 界面呈现原文、分段和总览。视频追问使用当前笔记的字幕与上下文，Markdown 可导出。SQLite 保存任务记录，音轨、字幕及导出按任务保存在数据目录。

## Windows 运行

部署需要 Python 3.12、Node.js 和 pnpm。演示使用 Node 24、pnpm 11。以下是我把环境和数据放在指定目录的代码，真实使用替换成自己的目录即可。该启动程序在 Conda 虚拟环境中运行。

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

实现入口为 [字幕解析](backend/transcript.py)、[任务处理与重试](backend/pipeline.py) 和 [本地转写](backend/local_asr.py)。链接提取与离线识别分别使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 和 [faster-whisper](https://github.com/SYSTRAN/faster-whisper)。
