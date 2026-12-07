#requires -Version 7.0
<#
.SYNOPSIS
    Documentation integrity gate for the aegis-graph documentation suite.

.DESCRIPTION
    Runs with the .NET/PowerShell standard library only - no node, no external
    linters, no network. Guards the five failure classes actually observed in
    this repository:

      1. Leaked markdown escapes outside code fences (e.g. document\_id).
      2. Unbalanced ``` code fences.
      3. Broken relative links between documents.
      4. A document that is not listed in docs/README.md (coverage).
      5. A document missing its **Status:** / **Last reviewed:** control banner.

    Exits 0 when clean, 1 when any check fails.

.EXAMPLE
    pwsh -File scripts/check-docs.ps1
#>
[CmdletBinding()]
param(
    [string]$DocsPath = (Join-Path $PSScriptRoot '..\docs')
)

$ErrorActionPreference = 'Stop'
$failures = [System.Collections.Generic.List[string]]::new()

$files = @(Get-ChildItem -LiteralPath $DocsPath -Filter *.md -File | Sort-Object Name)
if ($files.Count -eq 0) { throw "No markdown files found in '$DocsPath'." }

# --- 1 + 2: leaked escapes and fence balance -------------------------------
foreach ($f in $files) {
    $lines = Get-Content -LiteralPath $f.FullName
    $inFence = $false
    $fenceCount = 0
    $lineNo = 0
    foreach ($line in $lines) {
        $lineNo++
        if ($line -match '^\s{0,3}```') { $fenceCount++; $inFence = -not $inFence; continue }
        if ($inFence) { continue }
        if ($line -match '\\[_&<>()\[\]=+*.]') {
            $failures.Add("$($f.Name):${lineNo}: leaked markdown escape outside a code fence -> $($line.Trim())")
        }
    }
    if ($fenceCount % 2 -ne 0) {
        $failures.Add("$($f.Name): unbalanced code fences (found $fenceCount)")
    }
}

# --- 3: relative links resolve --------------------------------------------
foreach ($f in $files) {
    $text = Get-Content -LiteralPath $f.FullName -Raw
    foreach ($m in [regex]::Matches($text, '\]\((?<t>[^)\s]+)')) {
        $target = $m.Groups['t'].Value
        if ($target -match '^(https?:|mailto:|#)') { continue }
        $path = ($target -split '#')[0]
        if ([string]::IsNullOrWhiteSpace($path)) { continue }

        # Decode percent-escapes so 'Database%20Design.md' resolves against the real filename.
        $path = [System.Uri]::UnescapeDataString($path)

        # Only resolve things that name a file. Prose examples such as [text](path) and
        # [text](path#anchor) are documentation of the convention, not links.
        if ($path -notmatch '\.[A-Za-z0-9]+$') { continue }

        $resolved = Join-Path $f.DirectoryName $path
        if (-not (Test-Path -LiteralPath $resolved)) {
            $failures.Add("$($f.Name): broken relative link -> $target")
        }
    }
}

# --- 4: coverage - every doc is reachable from docs/README.md -------------
$indexPath = Join-Path $DocsPath 'README.md'
if (-not (Test-Path -LiteralPath $indexPath)) {
    $failures.Add("docs/README.md is missing - the documentation index is required.")
}
else {
    $index = Get-Content -LiteralPath $indexPath -Raw
    foreach ($f in $files) {
        if ($f.Name -eq 'README.md') { continue }
        if ($index -notmatch [regex]::Escape($f.Name)) {
            $failures.Add("$($f.Name): not listed in docs/README.md")
        }
    }
}

# --- 5: document control banner -------------------------------------------
foreach ($f in $files) {
    if ($f.Name -eq 'README.md') { continue }
    $text = Get-Content -LiteralPath $f.FullName -Raw
    if ($text -notmatch '\*\*Status:\*\*') {
        $failures.Add("$($f.Name): missing the '**Status:**' document-control banner")
    }
    if ($text -notmatch '\*\*Last reviewed:\*\*') {
        $failures.Add("$($f.Name): missing the '**Last reviewed:**' field")
    }
}

# --- report ---------------------------------------------------------------
if ($failures.Count -eq 0) {
    Write-Host "check-docs: PASS ($($files.Count) documents, 5 checks)" -ForegroundColor Green
    exit 0
}

Write-Host "check-docs: FAIL - $($failures.Count) problem(s)" -ForegroundColor Red
$failures | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
exit 1
