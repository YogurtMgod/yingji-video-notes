export async function api(path, options = {}) {
  const response = await fetch('/api' + path, {
    ...options,
    headers: options.body instanceof FormData ? options.headers : { 'Content-Type': 'application/json', ...options.headers },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map(x => `${x.loc?.at(-1)}：${x.msg}`).join('；') : '连接未完成，请确认本地服务正在运行。');
  }
  return body;
}
export const send = (path, body, method = 'POST') => api(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
export function stamp(value) {
  if (value == null) return '无时间码';
  const s = Math.max(0, Math.floor(value));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
  return (h ? `${h.toString().padStart(2, '0')}:` : '') + `${m.toString().padStart(2, '0')}:${(s % 60).toString().padStart(2, '0')}`;
}
export const active = j => j && !['completed', 'error', 'cancelled', 'needs_setup'].includes(j.status);
export const statusText = { queued: '排队中', extracting: '读取视频', transcribing: '转写中', summarizing: '总结中', completed: '已完成', error: '待处理', cancelled: '已取消', needs_setup: '待配置' };
