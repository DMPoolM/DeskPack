param(
    [string]$Python = $env:DESKPACK_PYTHON,
    [string]$DistPath = "$PSScriptRoot\dist"
)

$ErrorActionPreference = 'Stop'

if (-not $Python) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $Python) {
    throw "未找到 Python 解释器：请通过 -Python 参数或环境变量 DESKPACK_PYTHON 指定。"
}
if (-not (Test-Path $Python)) {
    throw "Python 解释器不存在：$Python"
}

$env:PYTHONNOUSERSITE = '1'
& $Python -m pip install --no-user --disable-pip-version-check -r requirements-lock.txt
if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，exit code $LASTEXITCODE" }
New-Item -ItemType Directory -Force -Path "$PSScriptRoot\.test-tmp" | Out-Null
& $Python -m pytest -q -p no:cacheprovider --basetemp="$PSScriptRoot\.test-tmp\build"
if ($LASTEXITCODE -ne 0) { throw "测试失败，exit code $LASTEXITCODE" }

$Node = (Get-Command node -ErrorAction SilentlyContinue).Source
if ($Node) {
    & $Node --check "$PSScriptRoot\browser_extension\background.js"
    if ($LASTEXITCODE -ne 0) { throw "扩展 JavaScript 语法检查失败，exit code $LASTEXITCODE" }
} else {
    Write-Warning "未找到 node，跳过 browser_extension\background.js 语法检查"
}

$PortableDir = Join-Path $DistPath 'DeskPack'
if (Test-Path $PortableDir) {
    Remove-Item $PortableDir -Recurse -Force
}
& $Python -m PyInstaller --noconfirm --clean --distpath $DistPath DeskPack.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败，exit code $LASTEXITCODE" }
Copy-Item -LiteralPath "$PSScriptRoot\browser_extension" -Destination "$PortableDir\browser_extension" -Recurse -Force

$SelfTest = Start-Process -FilePath "$PortableDir\DeskPack.exe" -ArgumentList '--self-test' -PassThru -Wait
if ($SelfTest.ExitCode -ne 0) {
    throw "portable 自检失败，exit code $($SelfTest.ExitCode)"
}

Write-Host "portable 构建完成：$PortableDir\DeskPack.exe"
