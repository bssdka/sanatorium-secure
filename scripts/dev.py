#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Управление локальным стендом без PowerShell-скриптов.

Команды:
    .venv\\Scripts\\python.exe scripts\\dev.py init    — создать БД, применить схему и справочники
    .venv\\Scripts\\python.exe scripts\\dev.py start   — запустить PostgreSQL (в фоне)
    .venv\\Scripts\\python.exe scripts\\dev.py stop    — остановить PostgreSQL
    .venv\\Scripts\\python.exe scripts\\dev.py status  — проверить, запущен ли сервер
    .venv\\Scripts\\python.exe scripts\\dev.py seed    — загрузить демонстрационные данные
    .venv\\Scripts\\python.exe scripts\\dev.py demo    — всё сразу и запуск сайта

PostgreSQL берётся из пакета pgserver, установленного в .venv (отдельная
установка СУБД и Docker не нужны). Данные кластера — в каталоге .localdb.
"""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / ".localdb"
PORT = int(os.environ.get("SANATORIUM_DB_PORT", "5433"))
DB_NAME = "sanatorium"
DB_USER = "postgres"

SQL_FILES = ("01_schema.sql", "02_roles_grants.sql", "03_reference_data.sql", "04_dwh.sql")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def bin_dir() -> Path:
    """Каталог с бинарниками PostgreSQL из пакета pgserver."""
    import pgserver

    return Path(pgserver.__file__).resolve().parent / "pginstall" / "bin"


def is_ready() -> bool:
    """Сервер не просто слушает порт, а уже принимает подключения."""
    try:
        result = subprocess.run(
            [str(bin_dir() / "pg_isready.exe"), "-h", "127.0.0.1", "-p", str(PORT)],
            capture_output=True,
            timeout=5,
        )
        return result.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def psql(*args: str, db: str = DB_NAME):
    env = os.environ.copy()
    env["PGCLIENTENCODING"] = "UTF8"
    return subprocess.run(
        [str(bin_dir() / "psql.exe"), "-h", "127.0.0.1", "-p", str(PORT), "-U", DB_USER,
         "-d", db, *map(str, args)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def start() -> None:
    if not (DATA / "PG_VERSION").exists():
        raise SystemExit("База не инициализирована. Сначала выполните: python scripts/dev.py init")
    if is_ready():
        print(f"PostgreSQL уже запущен на 127.0.0.1:{PORT}")
        return

    DATA.mkdir(parents=True, exist_ok=True)
    log = open(DATA / "server.log", "ab")
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    subprocess.Popen(
        [str(bin_dir() / "postgres.exe"), "-D", str(DATA), "-p", str(PORT),
         "-c", "listen_addresses=127.0.0.1"],
        stdout=log, stderr=log, stdin=subprocess.DEVNULL,
        creationflags=flags,
    )
    for _ in range(60):
        time.sleep(0.5)
        if is_ready():
            print(f"PostgreSQL запущен на 127.0.0.1:{PORT}")
            return
    raise SystemExit("Не удалось запустить PostgreSQL. Смотрите .localdb/server.log")


def stop() -> None:
    if not is_ready():
        print("PostgreSQL уже остановлен")
        return
    try:
        subprocess.run([str(bin_dir() / "pg_ctl.exe"), "-D", str(DATA), "-m", "fast", "stop"],
                       timeout=60)
    except Exception as exc:  # noqa: BLE001
        print("pg_ctl:", exc)
    if is_ready():
        pid_file = DATA / "postmaster.pid"
        if pid_file.exists():
            pid = int(pid_file.read_text().splitlines()[0])
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError as exc:
                print(exc)
        time.sleep(2)
    print("PostgreSQL остановлен" if not is_ready() else "Не удалось остановить сервер")


def init() -> None:
    b = bin_dir()
    if not DATA.exists() or not (DATA / "PG_VERSION").exists():
        DATA.mkdir(parents=True, exist_ok=True)
        print("Инициализация кластера PostgreSQL...")
        subprocess.run([str(b / "initdb.exe"), "-D", str(DATA), "-U", DB_USER,
                        "--auth=trust", "--encoding=UTF8", "--locale=C"], check=True)

    start()

    exists = psql("-tAc", "SELECT 1 FROM pg_database WHERE datname='sanatorium'", db="postgres")
    if exists.stdout.strip() != "1":
        psql("-c", "CREATE DATABASE sanatorium", db="postgres")
        print("База sanatorium создана")
    else:
        has_core = psql("-tAc", "SELECT to_regclass('core.users')", db=DB_NAME).stdout.strip()
        if has_core:
            print("Схема уже применена — шаг пропущен")
            return

    for name in SQL_FILES:
        psql("-v", "ON_ERROR_STOP=1", "-q", "-f", str(ROOT / "sql" / name))
        print("  применён", name)
    print("Схема готова.")


def seed() -> None:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_demo.py")], env=env, check=False)


def demo() -> None:
    init()
    seed()
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"

    with socket.socket() as sock:
        sock.settimeout(0.5)
        busy = sock.connect_ex(("127.0.0.1", 8000)) == 0
    if busy:
        print("Порт 8000 уже занят. Скорее всего, сайт уже запущен в другом окне —")
        print("откройте http://127.0.0.1:8000/login или закройте старое окно и повторите.")
        return

    print("\nСервер запускается. Не закрывайте это окно, пока пользуетесь сайтом.")
    print("Откройте в браузере: http://127.0.0.1:8000/login")
    print("Остановить сайт: Ctrl+C\n")
    subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(ROOT),
        env=env,
    )


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    actions = {"init": init, "start": start, "stop": stop, "seed": seed, "demo": demo}
    if action == "status":
        print(f"PostgreSQL: {'запущен' if is_ready() else 'не запущен'} (127.0.0.1:{PORT})")
        return
    if action not in actions:
        print("Команды: init, start, stop, status, seed, demo")
        return
    actions[action]()


if __name__ == "__main__":
    main()
