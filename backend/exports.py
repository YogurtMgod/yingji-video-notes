from .transcript import stamp


def markdown(job):
    lines = [f"# {job['title']}", '', f"- 平台：{job['platform']}", f"- 来源：{job.get('url') or '本地导入'}",
             f"- 内容依据：{job.get('source_label', '尚未读取')}", f"- 总结模型：{job.get('model', '未调用')}",
             f"- 状态：{job['status']}", '', '> 本笔记依据字幕/音频整理，未分析视频画面。模型可能误解原文，请结合原视频核对。', '']
    lines += ['> ' + warning for warning in job.get('warnings', [])]
    if job.get('original_title') and job['original_title'] != job['title']:
        lines.extend(['', '- 原视频标题：' + job['original_title']])
    lines.extend(['', '## 分段详解', ''])
    for section in job.get('sections', []):
        lines.extend([f"### {section['index']:02} · {section['title']}（{stamp(section['start'])}–{stamp(section['end'])}）", '', section['explanation'], ''])
        lines.extend('- ' + p for p in section['points'])
        if section['examples']:
            lines.extend(['', '**原文中的例子与步骤**', ''])
            lines.extend('- ' + p for p in section['examples'])
        lines.append('')
    summary = job.get('summary')
    if summary:
        lines.extend(['## 总体总结', '', summary['overview'], '', '### 关键收获', ''])
        lines.extend('- ' + p for p in summary['takeaways'])
        if summary['limitations']:
            lines.extend(['', '### 限制与待核对之处', ''])
            lines.extend('- ' + p for p in summary['limitations'])
    if job.get('error'):
        lines.extend(['', '## 未完成原因', job['error']])
    return '\n'.join(lines)
