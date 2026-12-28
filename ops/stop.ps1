[CmdletBinding()]
param([switch]$CloudWorker,[switch]$Local)
$ErrorActionPreference='Stop'
$repository=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$logdir=Join-Path $repository 'backend\.atoms'
$targets=@{}
if ($CloudWorker) { $targets['worker']='-m app.worker' }
if ($Local -or !$CloudWorker) {
    $targets['web']='node_modules/vite/bin/vite.js --strictPort'
    $targets['local']='-m uvicorn app.main:app --host 127.0.0.1 --port 8050'
}
foreach ($name in $targets.Keys) {
    $record=Join-Path $logdir "$name.pid"
    if (!(Test-Path -LiteralPath $record)) { continue }
    $processId=[int](Get-Content -LiteralPath $record -Raw)
    $process=Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$processId"
    if ($process) {
        if (!$process.CommandLine.Contains($targets[$name])) { throw "Unrecognized process for $name." }
        $children=Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId=$processId"
        foreach ($child in $children) {
            if ($child.Name -eq 'python.exe' -and $child.CommandLine.Contains($targets[$name])) {
                Stop-Process -Id $child.ProcessId
            }
        }
        if (Get-Process -Id $processId -ErrorAction SilentlyContinue) { Stop-Process -Id $processId }
    }
    Remove-Item -LiteralPath $record
    Write-Output "$name stopped"
}
