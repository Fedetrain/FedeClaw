"""Tool di automazione browser generico per FedeClaw — usa Playwright."""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import uuid
from pathlib import Path

from agno.tools import Toolkit


class BrowserTool(Toolkit):
    """Automazione browser Playwright generica.

    Permette all'agente di:
    - Aprire qualsiasi URL in un browser reale
    - Eseguire script Playwright personalizzati
    - Navigare, cliccare, compilare form automaticamente
    """

    def __init__(self, *, temp_dir: str, **kwargs) -> None:
        self._temp_dir = Path(temp_dir).resolve()
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        self._logger = logging.getLogger("BrowserTool")

        super().__init__(
            name="browser_tool",
            tools=[
                self.open_url_in_browser,
                self.run_browser_automation,
            ],
            **kwargs,
        )

    def open_url_in_browser(
        self,
        url: str,
        headless: bool = False,
        deny_permissions: bool = True,
        wait_seconds: float = 0.0,
    ) -> str:
        """Apre un URL in un browser Chromium controllato da Playwright.

        Args:
            url: URL da visitare (es: "https://meet.google.com/abc-def-ghi").
            headless: True per eseguire in background senza finestra visibile.
            deny_permissions: True per negare automaticamente i permessi del browser (microfono, camera).
            wait_seconds: Secondi di attesa dopo il caricamento (0 = rimane aperto finché l'utente non chiude). Può essere decimale (es. 0.5 = mezzo secondo).
        """
        if not url.startswith(("http://", "https://")):
            return json.dumps({"error": "URL non valido. Deve iniziare con http:// o https://"})

        args_line = '["--deny-permission-prompts"]' if deny_permissions else "[]"
        headless_str = "True" if headless else "False"

        if wait_seconds > 0:
            wait_code = f"    page.wait_for_timeout({int(wait_seconds * 1000)})"
        else:
            wait_code = "    try:\n        page.wait_for_event('close', timeout=0)\n    except Exception:\n        pass"

        # json.dumps() produce un literal Python valido ed evita che un URL
        # contenente virgolette rompa lo script generato o vi inietti codice.
        url_literal = json.dumps(url)

        script = f"""from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless={headless_str}, args={args_line})
    context = browser.new_context()
    page = context.new_page()
    page.goto({url_literal}, wait_until="domcontentloaded", timeout=60000)
{wait_code}
    context.close()
    browser.close()
"""

        script_path = self._temp_dir / f"browser_open_{uuid.uuid4().hex[:8]}.py"
        script_path.write_text(script, encoding="utf-8")

        try:
            subprocess.Popen(
                [sys.executable, str(script_path)],
                cwd=str(self._temp_dir),
            )
            self._logger.info("Browser aperto su: %s", url)
            return json.dumps({
                "status": "success",
                "message": f"Browser avviato su {url}",
                "headless": headless,
            }, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": f"Errore avvio browser: {exc}"})

    def run_browser_automation(
        self,
        python_code: str,
        file_name: str = "browser_automation.py",
        timeout_seconds: int = 300,
        background: bool = False,
    ) -> str:
        """Esegue uno script Playwright personalizzato per automazione browser avanzata.

        Scrivi codice Python completo che usa playwright.sync_api. Lo script viene
        salvato ed eseguito. Utile per: login automatici, compilazione form,
        scraping, partecipazione a meeting, ecc.

        Args:
            python_code: Codice Python completo con import e logica Playwright.
            file_name: Nome del file .py da salvare.
            timeout_seconds: Timeout massimo di esecuzione (ignorato se background=True).
            background: True per eseguire in background senza aspettare il risultato.
        """
        if not python_code.strip():
            return json.dumps({"error": "python_code non può essere vuoto"})

        stem = file_name[:-3] if file_name.endswith(".py") else file_name
        safe_name = f"{Path(stem).name}_{uuid.uuid4().hex[:8]}.py"
        script_path = self._temp_dir / safe_name
        script_path.write_text(python_code, encoding="utf-8")

        if background:
            try:
                subprocess.Popen(
                    [sys.executable, str(script_path)],
                    cwd=str(self._temp_dir),
                )
                return json.dumps({
                    "status": "background_started",
                    "script_path": str(script_path),
                    "message": "Script browser avviato in background.",
                }, ensure_ascii=False)
            except Exception as exc:
                return json.dumps({"error": f"Errore avvio background: {exc}"})

        try:
            result = subprocess.run(
                [sys.executable, str(script_path)],
                capture_output=True,
                text=True,
                cwd=str(self._temp_dir),
                timeout=timeout_seconds,
            )
            return json.dumps({
                "status": "ok" if result.returncode == 0 else "error",
                "return_code": result.returncode,
                "stdout": result.stdout[-4000:],
                "stderr": result.stderr[-2000:],
                "script_path": str(script_path),
            }, ensure_ascii=False)
        except subprocess.TimeoutExpired:
            return json.dumps({"error": f"Timeout ({timeout_seconds}s) raggiunto."})
        except Exception as exc:
            return json.dumps({"error": f"Errore esecuzione: {exc}"})
