"""Tool di scheduling per FedeClaw — permette all'agente di pianificare azioni future.

NOTA: i task vivono in memoria nel processo del bot. Non sono persistiti su
disco: un riavvio del servizio cancella tutta la coda pianificata.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from agno.tools import Toolkit


@dataclass(slots=True)
class ScheduledTask:
    task_id: str
    description: str
    execute_at: datetime
    script_path: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "pending"  # pending | running | completed | failed | cancelled
    result: str = ""


class SchedulerTool(Toolkit):
    """Pianifica ed esegue script Python a orari specifici.

    L'agente può creare task schedulati specificando:
    - Un orario di esecuzione (assoluto o relativo)
    - Uno script Python da eseguire a quell'ora

    I task sono in-memory: vengono persi al riavvio del servizio.
    """

    def __init__(self, *, temp_dir: str, **kwargs) -> None:
        self._temp_dir = Path(temp_dir).resolve()
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        self._tasks: dict[str, ScheduledTask] = {}
        self._running_handles: dict[str, asyncio.Task] = {}
        self._logger = logging.getLogger("SchedulerTool")

        super().__init__(
            name="scheduler_tool",
            tools=[
                self.schedule_task,
                self.schedule_task_relative,
                self.list_scheduled_tasks,
                self.cancel_task,
            ],
            **kwargs,
        )

    def _generate_id(self) -> str:
        return f"task_{uuid.uuid4().hex[:8]}"

    def _write_script(self, file_name: str, python_code: str, task_id: str) -> Path:
        """Salva lo script con un suffisso univoco.

        Senza suffisso due task schedulati con il file_name di default finirebbero
        per sovrascriversi lo stesso file prima dell'esecuzione.
        """
        stem = file_name[:-3] if file_name.endswith(".py") else file_name
        safe_name = f"{Path(stem).name or 'scheduled_script'}_{task_id}.py"
        script_path = self._temp_dir / safe_name
        script_path.write_text(python_code, encoding="utf-8")
        return script_path

    def _spawn(self, task: ScheduledTask, delay_seconds: float) -> None:
        """Registra la coroutine di esecuzione sul loop attualmente in esecuzione."""
        loop = asyncio.get_running_loop()
        handle = loop.create_task(self._execute_after_delay(task, delay_seconds))
        self._running_handles[task.task_id] = handle

    def schedule_task(
        self,
        description: str,
        execute_at_iso: str,
        python_code: str,
        file_name: str = "scheduled_script.py",
    ) -> str:
        """Pianifica l'esecuzione di codice Python ad un orario specifico.

        Args:
            description: Descrizione umana del task (es: "Backup della cartella progetti alle 17:00").
            execute_at_iso: Orario di esecuzione in formato ISO 8601 locale (es: "2026-05-19T17:00:00").
            python_code: Codice Python da eseguire all'orario specificato.
            file_name: Prefisso del file .py salvato in cartella temporanea
                (viene sempre aggiunto un suffisso univoco).
        """
        try:
            # Interpreta come ora locale se non ha timezone
            execute_at = datetime.fromisoformat(execute_at_iso)
            if execute_at.tzinfo is None:
                import time as _time
                local_offset = timedelta(seconds=-_time.timezone if _time.daylight == 0 else -_time.altzone)
                local_tz = timezone(local_offset)
                execute_at = execute_at.replace(tzinfo=local_tz)
        except ValueError as exc:
            return json.dumps({"error": f"Formato data non valido: {exc}. Usa ISO 8601, es: 2026-05-19T17:00:00"})

        now = datetime.now(timezone.utc)
        execute_at_utc = execute_at.astimezone(timezone.utc)

        if execute_at_utc <= now:
            return json.dumps({"error": "L'orario specificato è nel passato. Specifica un orario futuro."})

        task_id = self._generate_id()
        script_path = self._write_script(file_name, python_code, task_id)

        task = ScheduledTask(
            task_id=task_id,
            description=description,
            execute_at=execute_at_utc,
            script_path=str(script_path),
        )
        self._tasks[task_id] = task

        # Avvia il timer asincrono sul loop corrente.
        delay_seconds = (execute_at_utc - now).total_seconds()
        self._spawn(task, delay_seconds)

        self._logger.info(
            "Task schedulato: %s → esecuzione tra %.0f secondi (%s)",
            task_id, delay_seconds, execute_at.isoformat(),
        )

        return json.dumps({
            "status": "scheduled",
            "task_id": task_id,
            "description": description,
            "execute_at_local": execute_at.isoformat(),
            "delay_seconds": round(delay_seconds),
        }, ensure_ascii=False)

    def schedule_task_relative(
        self,
        description: str,
        delay_minutes: int,
        python_code: str,
        file_name: str = "scheduled_script.py",
    ) -> str:
        """Pianifica l'esecuzione di codice Python dopo N minuti da adesso.

        Args:
            description: Descrizione umana del task.
            delay_minutes: Minuti da adesso (es: 30 per "tra 30 minuti").
            python_code: Codice Python da eseguire.
            file_name: Prefisso del file .py (viene aggiunto un suffisso univoco).
        """
        if delay_minutes <= 0:
            return json.dumps({"error": "delay_minutes deve essere > 0"})

        now = datetime.now(timezone.utc)
        execute_at = now + timedelta(minutes=delay_minutes)

        task_id = self._generate_id()
        script_path = self._write_script(file_name, python_code, task_id)

        task = ScheduledTask(
            task_id=task_id,
            description=description,
            execute_at=execute_at,
            script_path=str(script_path),
        )
        self._tasks[task_id] = task

        delay_seconds = delay_minutes * 60
        self._spawn(task, delay_seconds)

        self._logger.info("Task schedulato: %s → tra %d minuti", task_id, delay_minutes)

        return json.dumps({
            "status": "scheduled",
            "task_id": task_id,
            "description": description,
            "delay_minutes": delay_minutes,
            "execute_at_utc": execute_at.isoformat(),
        }, ensure_ascii=False)

    def list_scheduled_tasks(self) -> str:
        """Elenca tutti i task schedulati con il loro stato corrente."""
        tasks_list = []
        for task in self._tasks.values():
            tasks_list.append({
                "task_id": task.task_id,
                "description": task.description,
                "execute_at": task.execute_at.isoformat(),
                "status": task.status,
                "script_path": task.script_path,
                "result_preview": task.result[:500] if task.result else "",
            })
        return json.dumps({"tasks": tasks_list, "total": len(tasks_list)}, ensure_ascii=False)

    def cancel_task(self, task_id: str) -> str:
        """Annulla un task schedulato non ancora eseguito.

        Args:
            task_id: ID del task da annullare (es: "task_abc12345").
        """
        task = self._tasks.get(task_id)
        if not task:
            return json.dumps({"error": f"Task {task_id} non trovato"})

        if task.status != "pending":
            return json.dumps({"error": f"Task {task_id} non è pending (status: {task.status})"})

        handle = self._running_handles.get(task_id)
        if handle and not handle.done():
            handle.cancel()

        task.status = "cancelled"
        self._logger.info("Task annullato: %s", task_id)
        return json.dumps({"status": "cancelled", "task_id": task_id})

    async def _execute_after_delay(self, task: ScheduledTask, delay_seconds: float) -> None:
        """Coroutine interna: attende e poi esegue lo script."""
        try:
            await asyncio.sleep(delay_seconds)
            task.status = "running"
            self._logger.info("Esecuzione task: %s — %s", task.task_id, task.description)

            result = await asyncio.to_thread(self._run_script, task.script_path)
            task.result = result
            task.status = "completed"
            self._logger.info("Task completato: %s", task.task_id)

        except asyncio.CancelledError:
            task.status = "cancelled"
            self._logger.info("Task annullato (CancelledError): %s", task.task_id)
        except Exception as exc:
            task.status = "failed"
            task.result = str(exc)
            self._logger.error("Task fallito: %s — %s", task.task_id, exc)

    @staticmethod
    def _run_script(script_path: str) -> str:
        """Esegue lo script Python in un sottoprocesso."""
        result = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=3600,  # 1 ora max per task schedulati
        )
        output = f"exit_code={result.returncode}\nstdout:\n{result.stdout[-4000:]}"
        if result.stderr:
            output += f"\nstderr:\n{result.stderr[-2000:]}"
        return output
