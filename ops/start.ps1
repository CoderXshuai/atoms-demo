[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$CloudWorker,
    [switch]$Local
)
$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$env:PYTHONUTF8 = '1'
$env:UV_LINK_MODE = 'copy'
$env:VERCEL_TELEMETRY_DISABLED = '1'
$backend = Join-Path $repository 'backend'
$logdir = Join-Path $backend '.atoms'
New-Item -ItemType Directory -Path $logdir -Force | Out-Null
$python = Join-Path $backend '.venv\Scripts\python.exe'
function Invoke-AtomsChecked {
    param([string]$Executable, [string[]]$Parameters)
    & $Executable @Parameters
    if ($LASTEXITCODE -ne 0) { throw "$Executable failed with status $LASTEXITCODE" }
}
if ($Install) {
    Push-Location $backend
    try {
        Invoke-AtomsChecked 'uv' @('sync','--frozen','--python','3.12')
        Invoke-AtomsChecked $python @('..\ops\local_pg.py')
        Invoke-AtomsChecked $python @('..\ops\platform_pg.py')
        Invoke-AtomsChecked $python @('..\ops\prepare_linux.py')
        foreach ($folder in @('frontend','template','ops')) {
            Set-Location -LiteralPath (Join-Path $repository $folder)
            Invoke-AtomsChecked 'npm.cmd' @('ci','--no-audit','--no-fund')
        }
    } finally { Pop-Location }
}
function Start-AtomsProcess {
    param([string]$Name,[string]$Directory,[string]$File,[string[]]$Parameters)
    $pidPath = Join-Path $logdir "$Name.pid"
    if (Test-Path -LiteralPath $pidPath) {
        $previous=Get-Content -LiteralPath $pidPath -Raw
        if (Get-Process -Id ([int]$previous) -ErrorAction SilentlyContinue) {
            Write-Output "$Name is already running."
            return
        }
    }
    $process = Start-Process -FilePath $File -ArgumentList $Parameters -WorkingDirectory $Directory -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logdir "$Name.log") -RedirectStandardError (Join-Path $logdir "$Name-err.log")
    Set-Content -LiteralPath $pidPath $process.Id -Encoding ASCII
    Write-Output "$Name started ($($process.Id))"
}
if ($CloudWorker) {
    Start-AtomsProcess 'worker' $backend $python @('-m','app.worker')
}
if ($Local -or !$CloudWorker) {
    if (!$Install -and (Test-Path (Join-Path $logdir 'platform-pg.enabled'))) {
        Invoke-AtomsChecked $python @((Join-Path $PSScriptRoot 'local_pg.py'))
    }
    Start-AtomsProcess 'local' $backend $python @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8050')
    Start-AtomsProcess 'web' (Join-Path $repository 'frontend') (Get-Command node.exe).Source @('node_modules/vite/bin/vite.js','--strictPort')
    Write-Output 'http://127.0.0.1:5173/'
}
