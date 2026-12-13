<#
.SYNOPSIS
    Локальный PostgreSQL 16 для стенда ИС «Санаторно-курортный комплекс».

.DESCRIPTION
    Поднимает PostgreSQL без установки СУБД и без Docker: используются
    бинарники из пакета pgserver, установленного в .venv.
    Данные кластера — в каталоге .localdb (в Git не попадает).

.EXAMPLE
    .\scripts\local_db.ps1 init
    .\scripts\local_db.ps1 start
    .\scripts\local_db.ps1 status
    .\scripts\local_db.ps1 stop
#>
param(
    [ValidateSet('init', 'start', 'stop', 'status')]
    [string]$Action = 'status',
    [int]$Port = 5433
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$bin  = Join-Path $root '.venv\Lib\site-packages\pgserver\pginstall\bin'
$data = Join-Path $root '.localdb'
$log  = Join-Path $data 'server.log'
$pidFile = Join-Path $data 'server.pid'
$env:PGCLIENTENCODING = 'UTF8'

if (-not (Test-Path (Join-Path $bin 'postgres.exe'))) {
    Write-Host 'Не найдены бинарники PostgreSQL. Выполните:' -ForegroundColor Red
    Write-Host '  .\.venv\Scripts\pip install -r requirements-dev.txt'
    exit 1
}

function Test-Ready {
    & (Join-Path $bin 'pg_isready.exe') -h 127.0.0.1 -p $Port 2>&1 | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Wait-Ready([int]$Seconds = 30) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        if (Test-Ready) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

switch ($Action) {

    'init' {
        if (-not (Test-Path (Join-Path $data 'PG_VERSION'))) {
            Write-Host 'Инициализация кластера...'
            & (Join-Path $bin 'initdb.exe') -D $data -U postgres --auth=trust --encoding=UTF8 --locale=C | Out-Null
        }
        if (-not (Test-Ready)) {
            & $PSCommandPath start -Port $Port
            if (-not (Wait-Ready 30)) { throw 'Сервер не запустился' }
        }
        & (Join-Path $bin 'psql.exe') -h 127.0.0.1 -p $Port -U postgres -d postgres -tAc `
            "SELECT 1 FROM pg_database WHERE datname='sanatorium'" | Out-Null
        $exists = (& (Join-Path $bin 'psql.exe') -h 127.0.0.1 -p $Port -U postgres -d postgres -tAc `
            "SELECT 1 FROM pg_database WHERE datname='sanatorium'") 2>$null
        if (-not $exists) {
            & (Join-Path $bin 'psql.exe') -h 127.0.0.1 -p $Port -U postgres -d postgres -q -c 'CREATE DATABASE sanatorium'
        }
        foreach ($f in @('01_schema.sql', '02_roles_grants.sql', '03_reference_data.sql', '04_dwh.sql')) {
            Write-Host "Применяется $f ..."
            & (Join-Path $bin 'psql.exe') -h 127.0.0.1 -p $Port -U postgres -d sanatorium `
                -v ON_ERROR_STOP=1 -q -f (Join-Path $root "sql\$f")
            if ($LASTEXITCODE -ne 0) { throw "Ошибка в $f" }
        }
        Write-Host 'Готово: база sanatorium создана.' -ForegroundColor Green
    }

    'start' {
        if (Test-Ready) { Write-Host "Сервер уже слушает порт $Port" -ForegroundColor Yellow; break }
        if (-not (Test-Path (Join-Path $data 'PG_VERSION'))) {
            throw 'Кластер не инициализирован: выполните .\scripts\local_db.ps1 init'
        }
        $proc = Start-Process -FilePath (Join-Path $bin 'postgres.exe') `
            -ArgumentList '-D', $data, '-p', $Port, '-c', 'listen_addresses=127.0.0.1' `
            -RedirectStandardError $log -RedirectStandardOutput (Join-Path $data 'server.out') `
            -WindowStyle Hidden -PassThru
        $proc.Id | Out-File -FilePath $pidFile -Encoding ascii
        if (Wait-Ready 30) {
            Write-Host "PostgreSQL запущен (pid $($proc.Id), порт $Port)" -ForegroundColor Green
        } else {
            Write-Host "Сервер не поднялся, смотрите $log" -ForegroundColor Red
            exit 1
        }
    }

    'stop' {
        & (Join-Path $bin 'pg_ctl.exe') -D $data -m fast stop 2>&1 | Out-Null
        if (Test-Ready) {
            $p = (Get-Content $pidFile -ErrorAction SilentlyContinue)
            if ($p) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }
        }
        Write-Host 'Сервер остановлен.'
    }

    'status' {
        if (Test-Ready) { Write-Host "PostgreSQL доступен на 127.0.0.1:$Port" -ForegroundColor Green }
        else { Write-Host 'PostgreSQL не запущен' -ForegroundColor Yellow }
    }
}
