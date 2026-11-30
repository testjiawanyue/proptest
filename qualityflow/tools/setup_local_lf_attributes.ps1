[CmdletBinding()]
param(
    [string]$RepoRoot = 'E:\proptest\prop_new'
)

$ErrorActionPreference = 'Stop'

$resolvedRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$commonDir = & git -C $resolvedRoot rev-parse --git-common-dir 2>$null
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($commonDir)) {
    throw "不是有效的 Git 仓库：$resolvedRoot"
}

if (-not [System.IO.Path]::IsPathRooted($commonDir)) {
    $commonDir = Join-Path $resolvedRoot $commonDir
}
$commonDir = (Resolve-Path -LiteralPath $commonDir).Path
$infoDir = Join-Path $commonDir 'info'
New-Item -ItemType Directory -Force -Path $infoDir | Out-Null

$attributesPath = Join-Path $infoDir 'attributes'
$attributes = @'
# 当前克隆本地规则：前端统一 LF，避免 Windows core.autocrlf 与 Prettier 冲突。
ruoyi-ui/** text=auto eol=lf
ruoyi-ui/**/*.cmd text eol=crlf
ruoyi-ui/**/*.bat text eol=crlf
'@
[System.IO.File]::WriteAllText(
    $attributesPath,
    $attributes.Replace("`r`n", "`n").TrimStart(),
    [System.Text.UTF8Encoding]::new($false)
)

Write-Output "已写入本地 Git 属性：$attributesPath"
& git -C $resolvedRoot check-attr text eol -- 'ruoyi-ui/src/App.vue'
