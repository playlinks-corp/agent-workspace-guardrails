#Requires -Version 5.1
<#
.SYNOPSIS
Fetch a release, verify its checksum, and install the guardrails in one step.

.DESCRIPTION
Windows counterpart to install.sh. The Git hooks the bundle installs are bash
scripts, so this script also checks for the bash that ships with Git for
Windows and warns when it is missing.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File install.ps1 -Project C:\src\my-repo

.EXAMPLE
powershell -ExecutionPolicy Bypass -File install.ps1 -From .\agent-workspace-guardrails-0.2.0.tar.gz -InstallerFlags '--adopt-compatible'
#>
[CmdletBinding()]
param(
    [string]$Version = '',
    [string]$Project = $PWD.Path,
    [string]$Source = 'auto',
    [string]$From = '',
    [switch]$Keep,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$InstallerFlags = @()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Package = 'agent-workspace-guardrails'
# Public mirror: tried first and needs no token, so this is the default path.
$GitHubRepo = 'playlinks-corp/agent-workspace-guardrails'
$GitHubClone = "https://github.com/$GitHubRepo.git"
# A private mirror is opt-in through the environment, so no internal host is
# baked into a public file.
$GitLabHost = [Environment]::GetEnvironmentVariable('AGENT_GUARDRAILS_GITLAB_HOST')
$GitLabProjectId = [Environment]::GetEnvironmentVariable('AGENT_GUARDRAILS_GITLAB_PROJECT_ID')
$GitLabPath = [Environment]::GetEnvironmentVariable('AGENT_GUARDRAILS_GITLAB_PATH')
$GitLabSsh = ''
if ($GitLabHost -and $GitLabPath) { $GitLabSsh = "git@${GitLabHost}:${GitLabPath}.git" }

function Write-Note([string]$Message) {
    Write-Host "install.ps1: $Message"
}

function Stop-WithError([string]$Message) {
    throw "install.ps1: $Message"
}

function Resolve-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $candidates += , @('py', @('-3'))
    }
    foreach ($name in 'python3', 'python') {
        if (Get-Command $name -ErrorAction SilentlyContinue) {
            $candidates += , @($name, @())
        }
    }
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $prefix = $candidate[1]
        $probe = @($prefix) + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)')
        & $exe @probe 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            return [pscustomobject]@{ Exe = $exe; Prefix = $prefix }
        }
    }
    Stop-WithError 'Python 3.11 or newer is required; install it from python.org and re-run'
}

function Invoke-Python($Python, [string[]]$Arguments) {
    $all = @($Python.Prefix) + $Arguments
    # Out-Host keeps the child's output off the pipeline so the function
    # returns only the exit code.
    & $Python.Exe @all | Out-Host
    return $LASTEXITCODE
}

function Test-GitBash {
    $sh = Get-Command sh.exe -ErrorAction SilentlyContinue
    if ($sh) { return $sh.Source }
    foreach ($candidate in @(
            "$env:ProgramFiles\Git\bin\sh.exe",
            "${env:ProgramFiles(x86)}\Git\bin\sh.exe",
            "$env:LOCALAPPDATA\Programs\Git\bin\sh.exe")) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    return $null
}

function Get-GitLabToken {
    foreach ($name in 'AGENT_GUARDRAILS_TOKEN', 'GITLAB_TOKEN', 'CI_JOB_TOKEN') {
        $value = [Environment]::GetEnvironmentVariable($name)
        if ($value) { return $value }
    }
    return $null
}

function Get-RegistryUri([string]$ReleaseVersion, [string]$FileName) {
    return "https://$GitLabHost/api/v4/projects/$GitLabProjectId/packages/generic/$Package/$ReleaseVersion/$FileName"
}

function Save-Uri([string]$Uri, [string]$OutFile, [hashtable]$Headers) {
    try {
        $parameters = @{ Uri = $Uri; OutFile = $OutFile; UseBasicParsing = $true }
        if ($Headers) { $parameters.Headers = $Headers }
        Invoke-WebRequest @parameters | Out-Null
        return (Test-Path $OutFile) -and ((Get-Item $OutFile).Length -gt 0)
    } catch {
        if (Test-Path $OutFile) { Remove-Item $OutFile -Force -ErrorAction SilentlyContinue }
        return $false
    }
}

function Get-Json([string]$Uri, [hashtable]$Headers) {
    try {
        $parameters = @{ Uri = $Uri; UseBasicParsing = $true }
        if ($Headers) { $parameters.Headers = $Headers }
        return (Invoke-WebRequest @parameters).Content | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Test-Checksum([string]$FilePath, [string]$ManifestPath) {
    $name = Split-Path $FilePath -Leaf
    $expected = $null
    foreach ($line in Get-Content $ManifestPath) {
        $parts = -split $line
        if ($parts.Count -eq 2 -and $parts[1].TrimStart('*') -eq $name) {
            $expected = $parts[0]
            break
        }
    }
    if (-not $expected) { Stop-WithError "checksum manifest has no entry for $name" }
    $actual = (Get-FileHash -Path $FilePath -Algorithm SHA256).Hash.ToLower()
    if ($expected.ToLower() -ne $actual) {
        Stop-WithError "checksum mismatch for ${name}: expected $expected, got $actual"
    }
    Write-Note "checksum OK $name"
}

function Resolve-Source([string]$FetchedFrom) {
    switch ($Source) {
        'auto' {
            if ($FetchedFrom -in @('registry', 'gitlab') -and $GitLabSsh) { return $GitLabSsh }
            return $GitHubClone
        }
        'gitlab' {
            if (-not $GitLabSsh) {
                Stop-WithError '-Source gitlab needs AGENT_GUARDRAILS_GITLAB_HOST and _PATH'
            }
            return $GitLabSsh
        }
        'github' {
            if (-not $GitHubRepo) { Stop-WithError '-Source github is not available in this release' }
            return "https://github.com/$GitHubRepo.git"
        }
        default { return $Source }
    }
}

$python = Resolve-Python
Write-Note "using $($python.Exe) $($python.Prefix -join ' ')".Trim()

$bash = Test-GitBash
if ($bash) {
    Write-Note "found bash at $bash"
} else {
    Write-Warning 'install.ps1: bash was not found. The installed Git hooks need the bash that ships with Git for Windows; install Git for Windows before committing.'
}

$workdir = Join-Path ([System.IO.Path]::GetTempPath()) ("agent-guardrails-install-" + [System.Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $workdir | Out-Null

try {
    $resolvedSource = $null
    $distribution = $null

    if ($From) {
        if (-not (Test-Path $From)) { Stop-WithError "no such tarball: $From" }
        $From = (Resolve-Path $From).Path
        $tarball = Join-Path $workdir (Split-Path $From -Leaf)
        Copy-Item $From $tarball
        $manifest = $From -replace '\.tar\.gz$', '.sha256'
        if (Test-Path $manifest) {
            Test-Checksum $tarball $manifest
        } else {
            Write-Note "no checksum manifest beside $From; skipping verification"
        }
        if (-not $Version) {
            $leaf = Split-Path $From -Leaf
            $Version = $leaf -replace "^$Package-", '' -replace '\.tar\.gz$', ''
        }
        $resolvedSource = Resolve-Source 'local'
        Write-Note "using local tarball $From"
    } else {
        $token = Get-GitLabToken
        $tokenHeaders = $null
        if ($token) { $tokenHeaders = @{ 'PRIVATE-TOKEN' = $token } }

        if (-not $Version) {
            Write-Note 'resolving the latest version'
            if ($GitHubRepo) {
                $release = Get-Json "https://api.github.com/repos/$GitHubRepo/releases/latest" $null
                if ($release -and $release.PSObject.Properties['tag_name']) {
                    $Version = ([string]$release.tag_name).TrimStart('v')
                }
            }
            if (-not $Version -and $tokenHeaders -and $GitLabHost -and $GitLabProjectId) {
                $uri = "https://$GitLabHost/api/v4/projects/$GitLabProjectId/packages" +
                    "?package_type=generic&package_name=$Package&order_by=version&sort=desc&per_page=1"
                $packages = @(Get-Json $uri $tokenHeaders)
                if ($packages.Count -gt 0 -and $packages[0].PSObject.Properties['version']) {
                    $Version = [string]$packages[0].version
                }
            }
            if (-not $Version) {
                Stop-WithError 'cannot resolve the latest version; pass -Version explicitly'
            }
            Write-Note "latest version is $Version"
        }
        $Version = $Version.TrimStart('v')
        $tarball = Join-Path $workdir "$Package-$Version.tar.gz"
        $manifest = Join-Path $workdir "$Package-$Version.sha256"
        $fetchedFrom = $null

        if ($GitHubRepo) {
            $base = "https://github.com/$GitHubRepo/releases/download/v$Version"
            if (Save-Uri "$base/$Package-$Version.tar.gz" $tarball $null) {
                $fetchedFrom = 'github'
                Save-Uri "$base/$Package-$Version.sha256" $manifest $null | Out-Null
            }
        }

        if (-not $fetchedFrom -and $tokenHeaders -and $GitLabHost -and $GitLabProjectId) {
            if (Save-Uri (Get-RegistryUri $Version "$Package-$Version.tar.gz") $tarball $tokenHeaders) {
                $fetchedFrom = 'registry'
                Save-Uri (Get-RegistryUri $Version "$Package-$Version.sha256") $manifest $tokenHeaders | Out-Null
            }
        }

        if (-not $fetchedFrom) {
            Write-Note "falling back to a git clone of v$Version"
            $checkout = Join-Path $workdir 'checkout'
            $cloned = ''
            foreach ($remote in @($GitHubClone, $GitLabSsh)) {
                if (-not $remote) { continue }
                & git clone --quiet --depth 1 --branch "v$Version" $remote $checkout 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) { $cloned = $remote; break }
                if (Test-Path $checkout) { Remove-Item $checkout -Recurse -Force -ErrorAction SilentlyContinue }
            }
            if (-not $cloned) {
                Stop-WithError "every fetch strategy failed for v$Version; set AGENT_GUARDRAILS_TOKEN or check network access"
            }
            Write-Note "cloned from $cloned"
            $fetchedFrom = 'clone'
            $distribution = $checkout
        }

        if ($fetchedFrom -ne 'clone') {
            if (Test-Path $manifest) {
                Test-Checksum $tarball $manifest
            } else {
                Write-Note "no checksum published for v$Version; skipping verification"
            }
        }
        Write-Note "fetched v$Version from $fetchedFrom"
        $resolvedSource = Resolve-Source $fetchedFrom
    }

    if (-not $distribution) {
        & tar -xzf $tarball -C $workdir
        if ($LASTEXITCODE -ne 0) { Stop-WithError 'tar failed to extract the release archive' }
        $distribution = Join-Path $workdir "$Package-$Version"
        if (-not (Test-Path $distribution)) {
            $distribution = (Get-ChildItem -Path $workdir -Directory -Filter "$Package-*" | Select-Object -First 1).FullName
        }
    }

    $installer = Join-Path $distribution 'installer\guardrails.py'
    if (-not (Test-Path $installer)) {
        Stop-WithError 'release archive is missing installer/guardrails.py'
    }

    Write-Note "installing into $Project"
    $arguments = @($installer, 'install', '--project', $Project, '--source', $resolvedSource) + $InstallerFlags
    $code = Invoke-Python $python $arguments
    if ($code -ne 0) { exit $code }

    $projectRoot = (& git -C $Project rev-parse --show-toplevel)
    if ($LASTEXITCODE -ne 0) { Stop-WithError "not a Git repository: $Project" }
    $verifier = Join-Path $projectRoot '.agents/guardrails/bin/guardrails'
    $code = Invoke-Python $python @($verifier, 'verify', '--project', $projectRoot)
    exit $code
} finally {
    if ($Keep) {
        Write-Note "kept $workdir"
    } elseif (Test-Path $workdir) {
        Remove-Item $workdir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
