param(
    [Parameter(Position = 0)][string]$Source,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$ExtraArgs
)
# เปิดเปล่าๆ = หน้าต่างโปรแกรม / ใส่ลิงก์หรือไฟล์ = ทำงานในคอนโซล
# ครั้งแรกจะสร้าง .venv และติดตั้งทุกอย่างให้เอง

$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$root = $PSScriptRoot
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$requirements = Join-Path $root 'requirements.txt'
$check = "import sys,sysconfig; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,14) and sysconfig.get_platform() == 'win-amd64'))"

function Test-Python([string]$Exe, [string[]]$Prefix) {
    try { & $Exe @Prefix -c $check 2>$null; return $LASTEXITCODE -eq 0 } catch { return $false }
}

function Find-Python {
    foreach ($version in '3.12', '3.13', '3.11', '3.14') {
        if ((Get-Command py -ErrorAction SilentlyContinue) -and (Test-Python 'py' @("-$version"))) { return @('py', "-$version") }
    }
    $local = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    foreach ($exe in 'python', $local) {
        if ((Get-Command $exe -ErrorAction SilentlyContinue) -and (Test-Python $exe @())) { return @($exe) }
    }
}

function Stop-Setup([string]$Message) {
    Write-Host $Message -ForegroundColor Red
    exit 1
}

if (-not ((Test-Path $python) -and (Test-Python $python @()))) {
    $found = @(Find-Python)
    if (-not $found) {
        Write-Host 'ไม่พบ Python 3.11 ถึง 3.14 แบบ 64 บิต (x64) ในเครื่องนี้'
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Read-Host 'ติดตั้ง Python 3.12 ให้เลยไหม (y/n)') -eq 'y') {
            winget install --id Python.Python.3.12 --exact --scope user --architecture x64
            $found = @(Find-Python)
        }
        if (-not $found) { Stop-Setup 'ติดตั้ง Python 3.12 (64-bit) จาก https://www.python.org/downloads/ แล้วเปิดใหม่' }
    }
    Write-Host 'กำลังเตรียมโปรแกรมครั้งแรก...'
    $prefix = @($found | Select-Object -Skip 1)
    & $found[0] @prefix -m venv --clear $venv
    if ($LASTEXITCODE) { Stop-Setup 'สร้าง .venv ไม่สำเร็จ ตรวจพื้นที่ว่างแล้วลองใหม่' }
}

$stamp = Join-Path $venv 'vocalremover.stamp'
$hash = (Get-FileHash $requirements).Hash
if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $hash) {
    Write-Host 'กำลังติดตั้งส่วนประกอบ (ประมาณ 130 MB ครั้งเดียว)...'
    & $python -m pip install --disable-pip-version-check --upgrade -r $requirements
    if ($LASTEXITCODE) { Stop-Setup 'ติดตั้งไม่สำเร็จ ตรวจอินเทอร์เน็ตและพื้นที่ว่างแล้วลองใหม่' }
    Set-Content -Path $stamp -Value $hash -Encoding ascii
}

if ($Source) {
    & $python (Join-Path $root 'vocal_remover.py') $Source @ExtraArgs
    exit $LASTEXITCODE
}

# หน้าต่างใช้ Electron ซึ่งต้องมี Node.js 22.12 ขึ้นไป ถ้าไม่มีจะเปิดหน้าจอเดียวกันในเบราว์เซอร์
$desktop = Join-Path $root 'desktop'
$electron = Join-Path $desktop 'node_modules\electron\dist\electron.exe'
if (-not (Test-Path $electron) -and (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    Write-Host 'กำลังติดตั้งหน้าต่างโปรแกรม (ครั้งเดียว)...'
    Push-Location $desktop
    npm.cmd ci --no-fund --no-audit --loglevel=error
    if (-not $LASTEXITCODE) { npm.cmd exec --no -- install-electron }
    Pop-Location
}
if (Test-Path $electron) {
    $env:VOCALREMOVER_PYTHON = $python
    Start-Process -FilePath $electron -ArgumentList "`"$desktop`""
} else {
    Write-Host 'เปิดหน้าจอในเบราว์เซอร์ เพราะยังไม่มี Node.js สำหรับหน้าต่างโปรแกรม'
    Start-Process -FilePath (Join-Path $venv 'Scripts\pythonw.exe') -ArgumentList '-m', 'vocalremover' -WorkingDirectory $root
}
