[CmdletBinding()]
param([switch]$PreviewOnly)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$cli=Join-Path $PSScriptRoot 'node_modules\.bin\vercel.cmd'
$env:VERCEL_TELEMETRY_DISABLED='1'
if (!(Test-Path -LiteralPath (Join-Path $root '.vercel\project.json'))) {
    throw 'Link the intended Vercel project first.'
}
# Stage only committed files inside the repository. The CLI must see the real author.
$parent=Join-Path $root 'backend\.atoms\work'
New-Item -ItemType Directory -Path $parent -Force | Out-Null
$stage=Join-Path $parent ("atoms-build-"+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
Push-Location $root
try {
    $owner=(& $cli api /v2/user 2>$null | ConvertFrom-Json).user
    $project=Get-Content -LiteralPath '.vercel/project.json' -Raw | ConvertFrom-Json
    $team=& $cli api ("/v2/teams/"+$project.orgId) 2>$null | ConvertFrom-Json
    if (!$owner.email -or !$team.membership) {throw 'Vercel identity unavailable'}
    if ($team.billing.plan -eq 'hobby' -and ($team.membership.role -ne 'OWNER' -or (git log -1 --format=%ae) -ne $owner.email)) {
        throw 'Commit with your verified Vercel owner email in this repository before deploying.'
    }
    $revision=git rev-parse HEAD
    $files=@(git ls-tree -r --name-only HEAD -- api backend/app backend/checks backend/migrations backend/alembic.ini studio template frontend/src frontend/public frontend/index.html frontend/vite.config.ts frontend/package.json frontend/package-lock.json frontend/tsconfig.json requirements.txt vercel.json .python-version)
    if ($LASTEXITCODE -ne 0 -or $files.Count -lt 10) { throw 'Missing tracked sources' }
    foreach ($file in $files) {
        if ($file -match '(\.env|\.key|\.pem|\.atoms|\.sqlite|\.pyc|node_modules|(^|/)\.\./)') {
            throw 'Unexpected private file in deployment input.'
        }
    }
    $archive=Join-Path $stage 'build-input.zip'
    git archive --format=zip --output=$archive $revision -- $files
    if ($LASTEXITCODE -ne 0) {throw 'Could not extract the release'}
    [IO.Compression.ZipFile]::ExtractToDirectory($archive,$stage)
    Remove-Item -LiteralPath $archive
    New-Item -ItemType Directory -Path (Join-Path $stage '.vercel') | Out-Null
    Copy-Item -LiteralPath '.vercel/project.json' -Destination (Join-Path $stage '.vercel/project.json')
    Set-Location -LiteralPath $stage
    if ((git rev-parse HEAD) -ne $revision) {throw 'HEAD changed during packaging'}
    $flags=@('deploy','--prod','--yes')
    if ($PreviewOnly) { $flags+='--skip-domain' }
    & $cli @flags
    if ($LASTEXITCODE -ne 0) { throw 'Deployment failed' }
} finally {
    Pop-Location
    $verified=(Resolve-Path -LiteralPath $stage).Path
    $parent=(Resolve-Path -LiteralPath $parent).Path.TrimEnd('\')
    if ((Split-Path $verified) -eq $parent -and (Split-Path $verified -Leaf) -match '^atoms-build-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $verified -Recurse -Force
    }
}
