"""Opt-in LAN inbox: no access to settings, API keys, files, or result history."""
import hmac
import json
import os
import secrets
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .storage import ROOT

SERVER = None
PAIR_CODE = ''
FAILED = {}
LOCK = threading.Lock()
LAST_PAGE = None
LAST_SUBMISSION = None
NETWORK_CACHE = (0, [])


def network_addresses(refresh=False):
    global NETWORK_CACHE
    if not refresh and time.monotonic() - NETWORK_CACHE[0] < 25:
        return NETWORK_CACHE[1]
    entries = []
    if os.name == 'nt':
        # .NET adapter enumeration is read-only and works without Get-NetIPConfiguration's CIM privileges.
        script = """[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new();
$rows=@(foreach($nic in [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
 if($nic.OperationalStatus -ne 'Up'){continue}; $props=$nic.GetIPProperties();
 foreach($addr in $props.UnicastAddresses) {if($addr.Address.AddressFamily -eq 'InterNetwork') {
 [pscustomobject]@{ip=$addr.Address.ToString();name=$nic.Name;description=$nic.Description;kind=[int]$nic.NetworkInterfaceType;gateway=($props.GatewayAddresses.Count -gt 0)}
 }}}); ConvertTo-Json -InputObject $rows -Compress"""
        try:
            result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                                    capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0:
                entries = json.loads(result.stdout.decode('utf-8-sig'))
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
    if not entries:
        try:
            entries = [{'ip': a[4][0], 'name': '网络接口（名称未取得）', 'kind': 0, 'gateway': False} for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
        except OSError:
            entries = []
    return cache_addresses(entries)


def cache_addresses(entries):
    global NETWORK_CACHE
    unique = {}
    for entry in entries:
        ip = entry['ip']
        if ip.startswith(('127.', '169.254.', '0.')):
            continue
        label = (entry.get('name', '') + ' ' + entry.get('description', '')).lower()
        virtual = any(word in label for word in ('virtual', 'vmware', 'vethernet', 'vpn', 'tun', 'tap-', 'clash', 'wsl')) or entry.get('kind') == 131
        kind = '虚拟 / VPN' if virtual else 'Wi-Fi' if entry.get('kind') == 71 else '以太网' if entry.get('kind') == 6 else '网络接口'
        unique[ip] = {'url': f'http://{ip}:8766', 'name': entry['name'], 'kind': kind,
                      'has_gateway': bool(entry.get('gateway')), 'virtual': virtual}
    candidates = sorted(unique.values(), key=lambda e: (e['virtual'], not e['has_gateway'], e['kind'] != 'Wi-Fi', e['url']))
    NETWORK_CACHE = (time.monotonic(), candidates)
    return candidates


def info():
    candidates = network_addresses()
    return {'enabled': SERVER is not None, 'addresses': [c['url'] for c in candidates], 'interfaces': candidates,
            'code': PAIR_CODE if SERVER else '', 'port': 8766,
            'last_page': LAST_PAGE, 'last_submission': LAST_SUBMISSION}


def diagnose():
    import httpx
    network_addresses(refresh=True)
    result = info()
    result['local_ok'] = False
    if SERVER:
        try:
            with httpx.Client(timeout=3, trust_env=False) as client:
                response = client.get(f'http://127.0.0.1:{SERVER.server_port}/health')
                result['local_ok'] = response.status_code == 200 and response.json().get('app') == 'yingji-inbox'
        except (httpx.HTTPError, ValueError):
            pass
    result['checked_at'] = time.time()
    return result


class InboxHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, value, content_type='application/json; charset=utf-8'):
        body = value.encode('utf-8') if isinstance(value, str) else json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global LAST_PAGE
        if self.path.split('?')[0] == '/health':
            return self.respond(200, {'app': 'yingji-inbox'})
        if self.path.split('?')[0] != '/':
            return self.respond(404, {'error': '页面不存在'})
        if not self.client_address[0].startswith('127.'):
            LAST_PAGE = time.time()
        return self.respond(200, (ROOT / 'mobile.html').read_text('utf-8'), 'text/html; charset=utf-8')

    def do_POST(self):
        global LAST_SUBMISSION
        if self.path != '/submit':
            return self.respond(404, {'error': '接口不存在'})
        now, address = time.monotonic(), self.client_address[0]
        with LOCK:
            failures = [t for t in FAILED.get(address, []) if now - t < 60]
            FAILED[address] = failures
        if len(failures) >= 5:
            return self.respond(429, {'error': '配对失败次数过多，请 1 分钟后重试。'})
        if not PAIR_CODE or not hmac.compare_digest(self.headers.get('X-Pair-Code', ''), PAIR_CODE):
            with LOCK:
                FAILED[address].append(now)
            return self.respond(401, {'error': '配对码不正确，请重新扫描电脑上的二维码。'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 16000:
                return self.respond(413, {'error': '分享文案为空或过长。'})
            self.connection.settimeout(10)
            body = json.loads(self.rfile.read(size))
            text = body.get('text', '')
            if not isinstance(text, str):
                raise ValueError('分享文案格式错误。')
            from .pipeline import create_job
            job = create_job(text=text)
            if not address.startswith('127.'):
                LAST_SUBMISSION = time.time()
            self.respond(200, {'message': '已发送到电脑，打开映记即可查看处理进度。', 'id': job['id']})
        except (ValueError, TypeError):
            self.respond(400, {'error': '没有找到支持的视频链接，请粘贴“分享 → 复制链接”的完整文案。'})
        except Exception:
            self.respond(500, {'error': '提交未完成，请确认电脑端正常运行后再试。'})


def enable():
    global SERVER, PAIR_CODE, LAST_PAGE, LAST_SUBMISSION
    if SERVER:
        return info()
    PAIR_CODE = ''.join(secrets.choice('0123456789') for _ in range(8))
    LAST_PAGE = LAST_SUBMISSION = None
    try:
        SERVER = ThreadingHTTPServer(('0.0.0.0', 8766), InboxHandler)
    except OSError:
        PAIR_CODE = ''
        raise ValueError('手机接收端口 8766 无法启动，可能被占用。') from None
    threading.Thread(target=SERVER.serve_forever, daemon=True).start()
    return info()


def disable():
    global SERVER, PAIR_CODE
    if SERVER:
        SERVER.shutdown()
        SERVER.server_close()
        SERVER = None
    PAIR_CODE = ''
    FAILED.clear()
    return info()
