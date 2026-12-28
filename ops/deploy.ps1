[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$cli=Join-Path $PSScriptRoot 'node_modules\.bin\vercel.cmd'
$env:VERCEL_TELEMETRY_DISABLED='1'
if (!(Test-Path -LiteralPath (Join-Path $root '.vercel\project.json'))) {
    throw 'Link the intended Vercel project first.'
}
$stage=Join-Path ([System.IO.Path]::GetTempPath()) ("atoms-build-"+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
Push-Location $root
try {
    $files=@(git ls-files -- api backend/app backend/checks backend/migrations backend/alembic.ini studio template frontend/src frontend/public frontend/index.html frontend/vite.config.ts frontend/package.json frontend/package-lock.json frontend/tsconfig.json requirements.txt vercel.json .python-version)
    if ($LASTEXITCODE -ne 0 -or $files.Count -lt 10) { throw 'Missing tracked sources' }
    foreach ($file in $files+@('.vercel/project.json')) {
        if ($file -match '(\.env|\.key|\.pem|\.atoms|\.sqlite|\.pyc|node_modules|(^|/)\.\./)') {
            throw 'Unexpected private file in deployment input.'
        }
        $dest=Join-Path $stage $file
        New-Item -ItemType Directory -Path (Split-Path $dest) -Force | Out-Null
        Copy-Item -LiteralPath $file -Destination $dest
    }
    Set-Location -LiteralPath $stage
    & $cli deploy --prod --yes
    if ($LASTEXITCODE -ne 0) { throw 'Deployment failed' }
} finally {
    Pop-Location
    $verified=(Resolve-Path -LiteralPath $stage).Path
    $parent=(Resolve-Path -LiteralPath ([System.IO.Path]::GetTempPath())).Path.TrimEnd('\')
    if ((Split-Path $verified) -eq $parent -and (Split-Path $verified -Leaf) -match '^atoms-build-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $verified -Recurse -Force
    }
}
