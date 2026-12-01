$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$listener = netstat -ano -p tcp | Select-String '127\.0\.0\.1:8765\s+.*LISTENING' | Select-Object -First 1
if (-not $listener) { exit 0 }
$serviceId = [int](($listener.Line.Trim() -split '\s+')[-1])
$serviceProcess = Get-Process -Id $serviceId
$allowedPaths = @((Join-Path $appRoot '.runtime\python\pythonw.exe'), (Join-Path $appRoot '.venv\Scripts\pythonw.exe'), (Join-Path $appRoot '.runtime\python\python.exe'), (Join-Path $appRoot '.venv\Scripts\python.exe'))
if ($serviceProcess.Path -notin $allowedPaths) { throw 'Refusing to stop an unrelated application.' }
try {
    $jobs = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/jobs' -TimeoutSec 3
    $activeJobs = @($jobs | Where-Object { $_.status -in 'queued','extracting','transcribing','summarizing' })
    if ($activeJobs.Count -gt 0) {
        Add-Type -AssemblyName PresentationFramework
        $answer = [System.Windows.MessageBox]::Show('仍有任务正在处理。退出会中断当前分段，已完成的分段会保留，可在下次启动后重试。是否退出？', '映记', 'YesNo', 'Question')
        if ($answer -ne 'Yes') { exit 0 }
    }
} catch { }
taskkill.exe /PID $serviceId /T /F | Out-Null
