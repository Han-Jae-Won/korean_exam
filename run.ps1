# 학원 PC에서 서버 시작. 다른 자리에서 접속하게 하려면: .\run.ps1 -Lan
param([switch]$Lan, [int]$Port = 8090)
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python -m pip install -q -r requirements.txt
}
.\.venv\Scripts\python -m app.seed
$addr = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
.\.venv\Scripts\python -m uvicorn app.main:app --host $addr --port $Port
