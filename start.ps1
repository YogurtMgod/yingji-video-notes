$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$dataDir = if ($env:YINGJI_DATA_DIR) { [IO.Path]::GetFullPath($env:YINGJI_DATA_DIR) } else { Join-Path $appRoot 'data' }
if (-not $env:YINGJI_DATA_DIR -and [IO.Path]::GetPathRoot($dataDir) -ne 'F:\') { throw 'Set YINGJI_DATA_DIR or run Yingji from drive F.' }
New-Item -ItemType Directory -Force -Path (Join-Path $dataDir 'logs'), (Join-Path $dataDir 'temp'), (Join-Path $dataDir 'browser-profile') | Out-Null
$env:TEMP = Join-Path $dataDir 'temp'
$env:TMP = $env:TEMP
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$appUrl = 'http://127.0.0.1:8765'
$running = $false
try {
    $health = Invoke-RestMethod -Uri "$appUrl/api/health" -TimeoutSec 2
    if ($health.app -eq 'yingji') { $running = $true } else { throw 'Port 8765 is used by another application.' }
} catch { }
if (-not $running) {
    $pythonPath = Join-Path $appRoot '.venv\Scripts\pythonw.exe'
    if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Local Python runtime is missing. See README.md.' }
    Start-Process -FilePath $pythonPath -ArgumentList @('-B', ('"' + (Join-Path $appRoot 'run.py') + '"')) -WorkingDirectory $appRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDir 'logs\server-output.log') -RedirectStandardError (Join-Path $dataDir 'logs\server-error.log')
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 300
        try { $health = Invoke-RestMethod -Uri "$appUrl/api/health" -TimeoutSec 1; if ($health.app -eq 'yingji') { $running = $true; break } } catch { }
    }
}
if (-not $running) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show('映记启动失败。请查看 F 盘应用 data\logs 文件夹中的日志，或检查 8765 端口是否被占用。', '映记') | Out-Null
    exit 1
}
$browserCandidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
    (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
)
$browserPath = $browserCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($browserPath) {
    $profileDefault = Join-Path $dataDir 'browser-profile\Default'
    $preferencesPath = Join-Path $profileDefault 'Preferences'
    if (-not (Test-Path -LiteralPath $preferencesPath)) {
        New-Item -ItemType Directory -Force -Path $profileDefault,(Join-Path $dataDir 'exports') | Out-Null
        $preferences = @{ download = @{ default_directory = (Join-Path $dataDir 'exports'); prompt_for_download = $false }; credentials_enable_service = $false; profile = @{ password_manager_enabled = $false } }
        [System.IO.File]::WriteAllText($preferencesPath, ($preferences | ConvertTo-Json -Depth 5), [System.Text.UTF8Encoding]::new($false))
    }
    $browserArgs = @(
        '--new-window'
        $appUrl
        ('--user-data-dir="' + (Join-Path $dataDir 'browser-profile') + '"')
        ('--disk-cache-dir="' + (Join-Path $dataDir 'browser-cache') + '"')
        '--no-first-run'
        '--no-default-browser-check'
        '--disable-background-mode'
        '--disable-crash-reporter'
    )
    # Open a regular Edge window with the app's F-drive profile and cache.
    Start-Process -FilePath $browserPath -ArgumentList $browserArgs -WorkingDirectory $appRoot
} else {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show('未检测到 Microsoft Edge，请安装 Edge 后再运行映记。手动访问地址：http://127.0.0.1:8765。', '映记') | Out-Null
}
