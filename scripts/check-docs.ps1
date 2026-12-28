#requires -Version 7.0
<#
.SYNOPSIS
    Documentation integrity gate for the aegis-graph documentation suite.

.DESCRIPTION
    Runs with the .NET/PowerShell standard library only - no node, no external
    linters, no network. Guards seven invariant classes across root markdown,
    docs/*.md, and docs/adr/*.md:

      1. Leaked markdown escapes outside code fences and inline code spans.
      2. Unbalanced ``` code fences (and missing language tags in docs/ and docs/adr/).
      3. Broken relative file links and #anchor targets across all scanned files.
      4. Index coverage: every docs/*.md in docs/README.md and every ADR in docs/adr/README.md.
      5. Document-control banners (**Status:**, **Owner:**, **Last reviewed:**) and kebab-case
         naming for newly added docs/*.md files.
      6. Single schema of record (ADR-0003): CREATE TABLE only in docs/Database Design.md.
      7. Environment contract parity: every variable in .env.example appears in
         docs/Source Code Documentation.md.

    Exits 0 when clean, 1 when any check fails.

.EXAMPLE
    pwsh -File scripts/check-docs.ps1
#>
[CmdletBinding()]
param(
    [string]$DocsPath = (Join-Path $PSScriptRoot '..\docs')
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $DocsPath '..')).Path
$docsRoot = (Resolve-Path $DocsPath).Path
$adrRoot  = Join-Path $docsRoot 'adr'
$failures = [System.Collections.Generic.List[string]]::new()

$rootFiles = @(Get-ChildItem -LiteralPath $repoRoot -Filter *.md -File | Sort-Object Name)
$docFiles  = @(Get-ChildItem -LiteralPath $docsRoot -Filter *.md -File | Sort-Object Name)
$adrFiles  = if (Test-Path -LiteralPath $adrRoot) {
    @(Get-ChildItem -LiteralPath $adrRoot -Filter *.md -File | Sort-Object Name)
} else { @() }

if ($docFiles.Count -eq 0) { throw "No markdown files found in '$docsRoot'." }
$allFiles = @($rootFiles + $docFiles + $adrFiles)

function Get-RelPath([System.IO.FileInfo]$file) {
    return [System.IO.Path]::GetRelativePath($repoRoot, $file.FullName).Replace('\', '/')
}

# Build GitHub-style heading anchor map for all scanned files.
$headingsMap = @{}
foreach ($f in $allFiles) {
    $lines = Get-Content -LiteralPath $f.FullName
    $inFence = $false
    $anchors = [System.Collections.Generic.HashSet[string]]::new()
    $counts = @{}
    foreach ($line in $lines) {
        if ($line -match '^\s{0,3}```') { $inFence = -not $inFence; continue }
        if ($inFence) { continue }
        if ($line -match '^(#{1,6})\s+(.+)$') {
            $h = $matches[2].Trim()
            $h = $h -replace '`', ''
            $h = $h -replace '\[([^\]]+)\]\([^)]+\)', '$1'
            $h = $h -replace '\*\*|\*|__', ''
            $slug = ($h.ToLower() -replace '[^\p{L}\p{Nd}\s-]', '' -replace '\s', '-')
            if ($counts.ContainsKey($slug)) {
                $counts[$slug]++
                $anchors.Add("$slug-$($counts[$slug])") | Out-Null
            }
            else {
                $counts[$slug] = 0
                $anchors.Add($slug) | Out-Null
            }
        }
    }
    $headingsMap[$f.FullName.ToLower()] = $anchors
}

# --- 1 + 2: leaked escapes, fence balance & language tags ------------------
foreach ($f in $allFiles) {
    $rel = Get-RelPath $f
    $isSuiteDoc = $f.DirectoryName.StartsWith($docsRoot, [System.StringComparison]::OrdinalIgnoreCase)
    $lines = Get-Content -LiteralPath $f.FullName
    $inFence = $false
    $fenceCount = 0
    $lineNo = 0
    foreach ($line in $lines) {
        $lineNo++
        if ($line -match '^\s{0,3}```(?<lang>.*)$') {
            $fenceCount++
            if (-not $inFence) {
                $lang = $matches['lang'].Trim()
                if ($isSuiteDoc -and [string]::IsNullOrWhiteSpace($lang)) {
                    $failures.Add("${rel}:${lineNo}: fenced code block missing language tag")
                }
            }
            $inFence = -not $inFence
            continue
        }
        if ($inFence) { continue }
        $stripped = [regex]::Replace($line, '`[^`]*`', '')
        if ($stripped -match '\\[_&<>()\[\]=+*.]') {
            $failures.Add("${rel}:${lineNo}: leaked markdown escape outside a code fence -> $($line.Trim())")
        }
    }
    if ($fenceCount % 2 -ne 0) {
        $failures.Add("${rel}: unbalanced code fences (found $fenceCount)")
    }
}

# --- 3: relative file links and #anchor targets resolve --------------------
foreach ($f in $allFiles) {
    $rel = Get-RelPath $f
    $lines = Get-Content -LiteralPath $f.FullName
    $inFence = $false
    $lineNo = 0
    foreach ($line in $lines) {
        $lineNo++
        if ($line -match '^\s{0,3}```') { $inFence = -not $inFence; continue }
        if ($inFence) { continue }
        $stripped = [regex]::Replace($line, '`[^`]*`', '')
        foreach ($m in [regex]::Matches($stripped, '\]\((?<t>[^)\s]+)\)')) {
            $target = $m.Groups['t'].Value
            if ($target -match '^(https?:|mailto:)') { continue }
            $parts = $target -split '#', 2
            $path = [System.Uri]::UnescapeDataString($parts[0])
            $anchor = if ($parts.Count -gt 1) { $parts[1].ToLower() } else { $null }

            if ([string]::IsNullOrWhiteSpace($path)) {
                $targetFull = $f.FullName
            }
            else {
                if ($path -notmatch '\.[A-Za-z0-9]+$' -and -not $path.EndsWith('/')) { continue }
                $candidate = Join-Path $f.DirectoryName $path
                if (-not (Test-Path -LiteralPath $candidate)) {
                    $failures.Add("${rel}:${lineNo}: broken relative link -> $target")
                    continue
                }
                $targetFull = (Resolve-Path -LiteralPath $candidate).Path
            }

            if (-not [string]::IsNullOrWhiteSpace($anchor) -and $headingsMap.ContainsKey($targetFull.ToLower())) {
                if (-not $headingsMap[$targetFull.ToLower()].Contains($anchor)) {
                    $failures.Add("${rel}:${lineNo}: broken anchor link -> $target")
                }
            }
        }
    }
}

# --- 4: index coverage (docs/README.md and docs/adr/README.md) -------------
$indexPath = Join-Path $docsRoot 'README.md'
if (-not (Test-Path -LiteralPath $indexPath)) {
    $failures.Add("docs/README.md is missing - the documentation index is required.")
}
else {
    $index = Get-Content -LiteralPath $indexPath -Raw
    foreach ($f in $docFiles) {
        if ($f.Name -eq 'README.md') { continue }
        $escaped = [System.Uri]::EscapeDataString($f.Name)
        if ($index -notmatch [regex]::Escape($f.Name) -and $index -notmatch [regex]::Escape($escaped)) {
            $failures.Add("docs/$($f.Name): not listed in docs/README.md")
        }
    }
}

$adrIndexPath = Join-Path $adrRoot 'README.md'
if (Test-Path -LiteralPath $adrIndexPath) {
    $adrIndex = Get-Content -LiteralPath $adrIndexPath -Raw
    foreach ($f in $adrFiles) {
        if ($f.Name -eq 'README.md') { continue }
        if ($adrIndex -notmatch [regex]::Escape($f.Name)) {
            $failures.Add("docs/adr/$($f.Name): not listed in docs/adr/README.md")
        }
    }
}

# --- 5: document-control banners & kebab-case filename policy --------------
$grandfatheredDocs = [System.Collections.Generic.HashSet[string]]::new(
    [string[]]@(
        'AegisGraph.md', 'API Documentation.md', 'Architecture.md',
        'DATA-PRIVACY.md', 'Database Design.md', 'GLOSSARY.md',
        'OPERATIONS.md', 'README.md', 'Source Code Documentation.md',
        'SRS.md', 'SyRS.md', 'TDD.md', 'TESTING.md',
        'THREAT-MODEL.md', 'TRACEABILITY.md', 'WBS.md'
    ),
    [System.StringComparer]::Ordinal
)

foreach ($f in $docFiles) {
    if ($f.Name -eq 'README.md') { continue }
    $text = Get-Content -LiteralPath $f.FullName -Raw
    if ($text -notmatch '\*\*Status:\*\*') {
        $failures.Add("docs/$($f.Name): missing the '**Status:**' document-control banner")
    }
    if ($text -notmatch '\*\*Owner:\*\*') {
        $failures.Add("docs/$($f.Name): missing the '**Owner:**' field")
    }
    if ($text -notmatch '\*\*Last reviewed:\*\*') {
        $failures.Add("docs/$($f.Name): missing the '**Last reviewed:**' field")
    }
    if (-not $grandfatheredDocs.Contains($f.Name) -and $f.Name -notmatch '^[a-z0-9]+(?:-[a-z0-9]+)*\.md$') {
        $failures.Add("docs/$($f.Name): new documentation files must use kebab-case with no spaces")
    }
}

foreach ($f in $adrFiles) {
    if ($f.Name -eq 'README.md') { continue }
    $text = Get-Content -LiteralPath $f.FullName -Raw
    if ($text -notmatch '(?m)^-\s+\*\*Status:\*\*') {
        $failures.Add("docs/adr/$($f.Name): missing '- **Status:**' header")
    }
    if ($f.Name -notmatch '^[0-9]{4}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$') {
        $failures.Add("docs/adr/$($f.Name): ADR filename must match NNNN-kebab-case.md")
    }
}

# --- 6: single schema of record (ADR-0003: CREATE TABLE only in Database Design.md)
foreach ($f in @($docFiles + $adrFiles)) {
    if ($f.Name -eq 'Database Design.md') { continue }
    $rel = Get-RelPath $f
    $lines = Get-Content -LiteralPath $f.FullName
    $lineNo = 0
    foreach ($line in $lines) {
        $lineNo++
        $stripped = [regex]::Replace($line, '`[^`]*`', '')
        if ($stripped -match '(?i)\bCREATE\s+TABLE\b') {
            $failures.Add("${rel}:${lineNo}: CREATE TABLE is only permitted in docs/Database Design.md (ADR-0003)")
        }
    }
}

# --- 7: .env.example <-> docs/Source Code Documentation.md parity ----------
$envPath = Join-Path $repoRoot '.env.example'
$srcDocPath = Join-Path $docsRoot 'Source Code Documentation.md'
if ((Test-Path -LiteralPath $envPath) -and (Test-Path -LiteralPath $srcDocPath)) {
    $srcDocText = Get-Content -LiteralPath $srcDocPath -Raw
    foreach ($line in (Get-Content -LiteralPath $envPath)) {
        if ($line -match '^\s*([A-Z][A-Z0-9_]+)=') {
            $varName = $matches[1]
            if ($srcDocText -notmatch "\b$([regex]::Escape($varName))\b") {
                $failures.Add(".env.example: variable '$varName' is not documented in docs/Source Code Documentation.md")
            }
        }
    }
}

# --- report ---------------------------------------------------------------
if ($failures.Count -eq 0) {
    Write-Host "check-docs: PASS ($($allFiles.Count) files: $($rootFiles.Count) root, $($docFiles.Count) docs, $($adrFiles.Count) ADRs; 7 checks)" -ForegroundColor Green
    exit 0
}

Write-Host "check-docs: FAIL - $($failures.Count) problem(s)" -ForegroundColor Red
$failures | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
exit 1
