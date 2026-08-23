from __future__ import annotations

import ast
import importlib.metadata
import json
import re
import subprocess
import sys
from pathlib import Path

from agno.tools import Toolkit


class PythonExperimentTools(Toolkit):
    """Esegue esperimenti Python in cartella temporanea con gestione dipendenze."""

    def __init__(
        self,
        *,
        temp_dir: str,
        auto_install_missing: bool = True,
        max_timeout_seconds: int = 240,
        max_inline_code_chars: int = 14000,
        **kwargs,
    ) -> None:
        self.temp_dir = Path(temp_dir).resolve()
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.auto_install_missing = auto_install_missing
        self.max_timeout_seconds = max(10, int(max_timeout_seconds))
        self.max_inline_code_chars = max(1200, int(max_inline_code_chars))

        super().__init__(
            name="python_experiment_tools",
            tools=[
                self.get_temp_workspace_info,
                self.run_python_experiment,
                self.run_python_file,
            ],
            **kwargs,
        )

    def _sanitize_file_name(self, file_name: str) -> str:
        candidate = (file_name or "experiment.py").strip()
        candidate = candidate.replace("\\", "/").split("/")[-1]
        if not candidate:
            candidate = "experiment.py"
        if not candidate.endswith(".py"):
            candidate = f"{candidate}.py"

        candidate = re.sub(r"[^A-Za-z0-9._-]", "_", candidate)
        if candidate.startswith("."):
            candidate = f"file{candidate}"
        return candidate

    def _parse_requirements(self, requirements_json: str | list[str] | None) -> list[str]:
        if not requirements_json:
            return []

        if isinstance(requirements_json, list):
            payload = requirements_json
        else:
            try:
                payload = json.loads(requirements_json)
            except Exception as exc:
                raise ValueError(
                    "requirements_json deve essere JSON valido (es: [\"python-docx\"])"
                ) from exc

        if not isinstance(payload, list):
            raise ValueError("requirements_json deve essere una lista JSON")

        requirements: list[str] = []
        for item in payload:
            value = str(item).strip()
            if value:
                requirements.append(value)
        return requirements

    def _find_missing_packages(self, packages: list[str]) -> list[str]:
        missing: list[str] = []
        for package_name in packages:
            try:
                importlib.metadata.version(package_name)
            except importlib.metadata.PackageNotFoundError:
                missing.append(package_name)
        return missing

    def _install_packages(self, packages: list[str]) -> str:
        if not packages:
            return ""

        command = [sys.executable, "-m", "pip", "install", *packages]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=str(self.temp_dir),
            timeout=self.max_timeout_seconds,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "Installazione dipendenze fallita. "
                f"stdout={result.stdout[-2000:]} stderr={result.stderr[-2000:]}"
            )

        return result.stdout[-2000:]

    def _resolve_script_path(self, script_path: str) -> Path:
        candidate = Path(script_path)
        candidate = candidate if candidate.is_absolute() else (self.temp_dir / candidate)
        resolved = candidate.resolve()
        
        # Security Sandbox: permetti solo file dentro temp_dir
        if str(resolved) != str(self.temp_dir) and self.temp_dir not in resolved.parents:
            raise ValueError(f"SICUREZZA: Accesso negato. Puoi operare solo in {self.temp_dir}")
            
        return resolved


    @staticmethod
    def _find_constant_index_issues(code: str) -> list[str]:
        """Rileva mismatch semplici tipo lista costante e accesso fuori range."""
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return []

        list_sizes: dict[str, int] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.List, ast.Tuple)):
                size = len(node.value.elts)
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        list_sizes[target.id] = size

        issues: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Subscript):
                continue
            if not isinstance(node.value, ast.Name):
                continue
            list_name = node.value.id
            if list_name not in list_sizes:
                continue

            index_value: int | None = None
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
                index_value = node.slice.value
            elif isinstance(node.slice, ast.UnaryOp) and isinstance(node.slice.op, ast.USub):
                if isinstance(node.slice.operand, ast.Constant) and isinstance(node.slice.operand.value, int):
                    index_value = -int(node.slice.operand.value)

            if index_value is None:
                continue

            size = list_sizes[list_name]
            if index_value >= size or index_value < -size:
                issues.append(
                    f"Indice fuori range rilevato: {list_name}[{index_value}] con lunghezza stimata {size}"
                )
        return issues

    def _preflight_script(self, code: str) -> list[str]:
        try:
            compile(code, "<python_experiment>", "exec")
        except SyntaxError as exc:
            raise ValueError(f"SyntaxError nello script: {exc}") from exc
        return self._find_constant_index_issues(code)

    def _execute_script(
        self,
        *,
        script_path: Path,
        requirements_json: str | list[str] | None,
        timeout_seconds: int,
        preflight_warnings: list[str],
    ) -> str:
        requirements = self._parse_requirements(requirements_json)
        missing = self._find_missing_packages(requirements)
        pip_stdout = ""

        if missing:
            if not self.auto_install_missing:
                raise RuntimeError(
                    f"Dipendenze mancanti: {', '.join(missing)}. auto_install_missing disabilitato."
                )
            pip_stdout = self._install_packages(missing)

        effective_timeout = max(5, min(int(timeout_seconds), self.max_timeout_seconds))
        run_result = subprocess.run(
            [sys.executable, str(script_path)],
            capture_output=True,
            text=True,
            cwd=str(self.temp_dir),
            timeout=effective_timeout,
        )

        return json.dumps(
            {
                "status": "ok" if run_result.returncode == 0 else "error",
                "script_path": str(script_path),
                "return_code": run_result.returncode,
                "installed_packages": missing,
                "pip_stdout_tail": pip_stdout,
                "preflight_warnings": preflight_warnings,
                "stdout": run_result.stdout[-8000:],
                "stderr": run_result.stderr[-8000:],
            },
            ensure_ascii=False,
        )

    def get_temp_workspace_info(self) -> str:
        """Restituisce info sulla cartella temporanea usata per script e output."""
        files = sorted(
            [entry.name for entry in self.temp_dir.iterdir() if entry.is_file()]
        )
        return json.dumps(
            {
                "temp_dir": str(self.temp_dir),
                "files": files,
            },
            ensure_ascii=False,
        )

    def run_python_experiment(
        self,
        code: str,
        file_name: str = "experiment.py",
        requirements_json: str | list[str] | None = None,
        timeout_seconds: int = 120,
    ) -> str:
        """Esegue codice Python in file temporaneo e installa dipendenze mancanti.

        Args:
            code: Codice Python da eseguire.
            file_name: Nome file .py in temp_dir.
            requirements_json: Lista JSON di pacchetti pip richiesti.
            timeout_seconds: Timeout esecuzione script.
        """
        if not code.strip():
            raise ValueError("code non puo essere vuoto")
        if len(code) > self.max_inline_code_chars:
            raise ValueError(
                "Codice inline troppo lungo. Salva il file in temp_dir e usa run_python_file(script_path=...)."
            )

        preflight_warnings = self._preflight_script(code)

        script_name = self._sanitize_file_name(file_name)
        script_path = self.temp_dir / script_name
        script_path.write_text(code, encoding="utf-8")
        return self._execute_script(
            script_path=script_path,
            requirements_json=requirements_json,
            timeout_seconds=timeout_seconds,
            preflight_warnings=preflight_warnings,
        )

    def run_python_file(
        self,
        script_path: str,
        requirements_json: str | list[str] | None = None,
        timeout_seconds: int = 120,
    ) -> str:
        """Esegue uno script gia salvato in temp_dir.

        Args:
            script_path: Path relativo/assoluto allo script Python in temp_dir.
            requirements_json: Lista JSON/lista pacchetti pip richiesti.
            timeout_seconds: Timeout esecuzione script.
        """
        resolved_script = self._resolve_script_path(script_path)
        if not resolved_script.exists() or not resolved_script.is_file():
            raise FileNotFoundError(f"Script non trovato: {resolved_script}")
        if resolved_script.suffix.lower() != ".py":
            raise ValueError("run_python_file accetta solo script .py")

        code = resolved_script.read_text(encoding="utf-8")
        preflight_warnings = self._preflight_script(code)

        return self._execute_script(
            script_path=resolved_script,
            requirements_json=requirements_json,
            timeout_seconds=timeout_seconds,
            preflight_warnings=preflight_warnings,
        )
