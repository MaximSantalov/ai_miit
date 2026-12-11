"""Подключение курсового прокси при локальном запуске студии."""
import os
from pathlib import Path
import subprocess


KEY_FILE = Path(__file__).resolve().parent / "data" / ".course-key.dpapi"
COURSE_URL = "https://llm.kamani.tech/v1"
COURSE_MODEL = "course-fast"


def configure_course():
    # An explicitly configured endpoint always uses its own credentials.
    if os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_MODEL"):
        return
    key = os.getenv("COURSE_LLM_API_KEY")
    if not key and os.name == "nt" and KEY_FILE.is_file():
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference='Stop'; "
             "$s=Get-Content -Raw -LiteralPath $env:REELS_CREDENTIAL; "
             "$cred=[pscredential]::new('course', (ConvertTo-SecureString $s.Trim())); "
             "[Console]::Write($cred.GetNetworkCredential().Password)"],
            # Windows PowerShell must load its own built-in security module
            # even when the studio was started from PowerShell 7.
            env={**{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
                 "REELS_CREDENTIAL": str(KEY_FILE)},
            capture_output=True, timeout=15, text=True,
        )
        if result.returncode or not result.stdout:
            raise SystemExit("Windows не удалось расшифровать ключ. Задайте COURSE_LLM_API_KEY для этой учётной записи.")
        key = result.stdout
    if key:
        os.environ.update(OPENAI_BASE_URL=COURSE_URL, OPENAI_MODEL=COURSE_MODEL, OPENAI_API_KEY=key)
