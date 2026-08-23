"""Tool per esecuzione comandi shell per FedeClaw."""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from agno.tools import Toolkit


# Comandi potenzialmente distruttivi che richiedono più attenzione.
_DANGEROUS_PATTERNS = frozenset([
    "rm -rf", "rmdir /s", "del /f", "format ", "mkfs.",
    "dd if=", ":(){", "shutdown", "reboot",
])


class ShellTool(Toolkit):
    """Esegue comandi shell sul sistema host.

    Permette all'agente di lanciare comandi come git, npm, pip, curl, ecc.
    Include protezione contro comandi potenzialmente distruttivi.
    """

    def __init__(
        self,
        *,
        working_dir: str,
        max_timeout_seconds: int = 120,
        **kwargs,
    ) -> None:
        self._working_dir = Path(working_dir).resolve()
        self._working_dir.mkdir(parents=True, exist_ok=True)
        self._max_timeout = max(5, int(max_timeout_seconds))
        self._logger = logging.getLogger("ShellTool")

        super().__init__(
            name="shell_tool",
            tools=[
                self.run_shell_command,
                self.run_shell_background,
            ],
            **kwargs,
        )

    @staticmethod
    def _is_dangerous(command: str) -> bool:
        cmd_lower = command.lower().strip()
        return any(pattern in cmd_lower for pattern in _DANGEROUS_PATTERNS)

    def run_shell_command(
        self,
        command: str,
        working_dir: str | None = None,
        timeout_seconds: int = 60,
    ) -> str:
        """Esegue un comando shell e restituisce l'output.

        Args:
            command: Comando da eseguire (es: "git status", "pip list", "dir").
            working_dir: Directory di lavoro opzionale (default: base del progetto).
            timeout_seconds: Timeout massimo in secondi.
        """
        if not command.strip():
            return json.dumps({"error": "Comando vuoto"})

        if self._is_dangerous(command):
            return json.dumps({
                "error": "Comando potenzialmente distruttivo bloccato per sicurezza.",
                "command": command,
                "suggestion": "Se sei sicuro, modifica il comando per essere più specifico."
            }, ensure_ascii=False)

        cwd = Path(working_dir).resolve() if working_dir else self._working_dir
        effective_timeout = max(5, min(timeout_seconds, self._max_timeout))

        self._logger.info("Shell: %s (cwd=%s, timeout=%ds)", command, cwd, effective_timeout)

        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                cwd=str(cwd),
                timeout=effective_timeout,
            )
            return json.dumps({
                "status": "ok" if result.returncode == 0 else "error",
                "return_code": result.returncode,
                "stdout": result.stdout[-6000:],
                "stderr": result.stderr[-3000:],
            }, ensure_ascii=False)
        except subprocess.TimeoutExpired:
            return json.dumps({"error": f"Timeout ({effective_timeout}s) raggiunto."})
        except Exception as exc:
            return json.dumps({"error": f"Errore esecuzione: {exc}"})

    def run_shell_background(
        self,
        command: str,
        working_dir: str | None = None,
    ) -> str:
        """Avvia un comando shell in background (non blocca l'agente).

        Utile per avviare server, processi lunghi o script che devono rimanere attivi.

        Args:
            command: Comando da eseguire in background.
            working_dir: Directory di lavoro opzionale.
        """
        if not command.strip():
            return json.dumps({"error": "Comando vuoto"})

        if self._is_dangerous(command):
            return json.dumps({
                "error": "Comando potenzialmente distruttivo bloccato per sicurezza.",
            }, ensure_ascii=False)

        cwd = Path(working_dir).resolve() if working_dir else self._working_dir

        try:
            process = subprocess.Popen(
                command,
                shell=True,
                cwd=str(cwd),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._logger.info("Background shell PID=%d: %s", process.pid, command)
            return json.dumps({
                "status": "background_started",
                "pid": process.pid,
                "command": command,
            }, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": f"Errore avvio background: {exc}"})
