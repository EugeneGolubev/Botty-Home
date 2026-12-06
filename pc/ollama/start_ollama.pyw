"""Botty Home: запуск `ollama serve` без окна с настройками из ollama.env (S05).

Вызывается задачей Планировщика «Botty Ollama» через pythonw.exe (окна нет совсем;
conhost --headless из Планировщика не запускает дочерний процесс). Ждет завершения
сервера и возвращает его код, чтобы Планировщик перезапустил задачу при падении.
"""
import os
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
env = dict(os.environ)
for line in (here / "ollama.env").read_text(encoding="utf-8-sig").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama" / "ollama.exe"
log = here / "ollama-serve.log"
if log.exists():
    log.replace(here / "ollama-serve.log.1")  # предыдущий запуск
with open(log, "ab") as f:
    p = subprocess.Popen([str(exe), "serve"], env=env, stdout=f, stderr=subprocess.STDOUT,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    sys.exit(p.wait())
