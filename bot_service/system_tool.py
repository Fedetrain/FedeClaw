"""Tool per informazioni di sistema per FedeClaw."""
from __future__ import annotations

import json
import os
import platform
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from agno.tools import Toolkit


class SystemTool(Toolkit):
    """Fornisce informazioni su data/ora, OS, risorse e ambiente Python.

    Permette all'agente di essere consapevole del contesto in cui opera.
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(
            name="system_tool",
            tools=[
                self.get_current_datetime,
                self.get_system_info,
                self.get_environment_info,
            ],
            **kwargs,
        )

    def get_current_datetime(self) -> str:
        """Restituisce la data e ora corrente sia locale che UTC.

        Usa questo strumento quando hai bisogno di sapere che giorno è, che ora è,
        o per calcolare orari futuri per la schedulazione.
        """
        import time as _time
        utc_now = datetime.now(timezone.utc)
        local_offset = timedelta(seconds=-_time.timezone if _time.daylight == 0 else -_time.altzone)
        local_tz = timezone(local_offset)
        local_now = utc_now.astimezone(local_tz)

        return json.dumps({
            "local_datetime": local_now.strftime("%Y-%m-%d %H:%M:%S"),
            "local_date": local_now.strftime("%Y-%m-%d"),
            "local_time": local_now.strftime("%H:%M:%S"),
            "local_weekday": local_now.strftime("%A"),
            "utc_datetime": utc_now.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone_offset": str(local_offset),
            "iso_local": local_now.isoformat(),
        }, ensure_ascii=False)

    def get_system_info(self) -> str:
        """Restituisce informazioni sul sistema operativo e sulla macchina host."""
        info = {
            "os": platform.system(),
            "os_version": platform.version(),
            "os_release": platform.release(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
            "hostname": platform.node(),
            "python_version": sys.version.split()[0],
            "python_executable": sys.executable,
        }

        # RAM info (solo su Windows con psutil o wmic)
        try:
            import psutil
            mem = psutil.virtual_memory()
            info["ram_total_gb"] = round(mem.total / (1024 ** 3), 1)
            info["ram_available_gb"] = round(mem.available / (1024 ** 3), 1)
            info["ram_percent_used"] = mem.percent
            info["cpu_count"] = psutil.cpu_count()
        except ImportError:
            info["ram_note"] = "psutil non installato, info RAM non disponibili"

        return json.dumps(info, ensure_ascii=False)

    def get_environment_info(self) -> str:
        """Restituisce informazioni sull'ambiente di esecuzione Python (virtualenv, CWD, ecc)."""
        venv = os.environ.get("VIRTUAL_ENV", "")
        return json.dumps({
            "cwd": str(Path.cwd()),
            "virtual_env": venv or "Nessun virtualenv attivo",
            "python_path": sys.executable,
            "path_entries_count": len(os.environ.get("PATH", "").split(os.pathsep)),
        }, ensure_ascii=False)
