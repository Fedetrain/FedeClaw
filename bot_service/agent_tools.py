from __future__ import annotations

import importlib
import logging
import os
from pathlib import Path
from typing import Any


class AgentToolsFactory:
    """Factory minimale per tool dinamici Agno e custom."""

    def __init__(
        self,
        *,
        tools_base_dir: str,
        agno_tools: list[dict[str, Any]] | None = None,
        custom_tools: list[dict[str, Any]] | None = None,
    ) -> None:
        self._tools_base_dir = Path(tools_base_dir).resolve()
        self._agno_tools = agno_tools or []
        self._custom_tools = custom_tools or []
        self._logger = logging.getLogger(self.__class__.__name__)
        self._extra_tools: list[Any] = []

    @staticmethod
    def _expand_dynamic_value(value: Any, tools_base_dir: Path) -> Any:
        if isinstance(value, str):
            if value == "${TOOLS_BASE_DIR}":
                return tools_base_dir
            if value == "${TEMP_FILES_DIR}":
                temp_files_dir = os.getenv("TEMP_FILES_DIR", "")
                return Path(temp_files_dir) if temp_files_dir else temp_files_dir
            if value.startswith("${ENV:") and value.endswith("}"):
                env_key = value[6:-1].strip()
                return os.getenv(env_key, "")
            return value
        if isinstance(value, dict):
            return {
                key: AgentToolsFactory._expand_dynamic_value(item, tools_base_dir)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [AgentToolsFactory._expand_dynamic_value(item, tools_base_dir) for item in value]
        return value

    def register_tool(self, tool: Any) -> None:
        """Permette di aggiungere tool custom dall'esterno."""
        self._extra_tools.append(tool)

    def _resolve_dynamic_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Risolve placeholder noti nei kwargs dei tool dinamici."""
        return self._expand_dynamic_value(kwargs, self._tools_base_dir)

    @staticmethod
    def _is_tool_enabled(entry: dict[str, Any]) -> bool:
        enabled = entry.get("enabled", True)
        if isinstance(enabled, bool):
            return enabled
        if isinstance(enabled, (int, float)):
            return enabled != 0
        if isinstance(enabled, str):
            return enabled.strip().lower() not in {"0", "false", "no", "off"}
        return True

    def _build_tools_from_specs(self, specs: list[dict[str, Any]], *, scope: str) -> list[Any]:
        """Carica tool da specifiche dinamiche in configurazione.

        Ogni entry deve avere:
        - import: "package.module:ClassName"
        - kwargs: opzionale
        """
        tools: list[Any] = []

        seen_imports: set[str] = set()
        ordered_specs = sorted(
            specs,
            key=lambda item: str(item.get("import", "")).strip(),
        )

        for entry in ordered_specs:
            if not self._is_tool_enabled(entry):
                continue

            import_path = str(entry.get("import", "")).strip()
            kwargs_raw = entry.get("kwargs", {})
            kwargs = kwargs_raw if isinstance(kwargs_raw, dict) else {}

            if not import_path:
                self._logger.warning("Entry %s senza import, skip.", scope)
                continue

            if import_path in seen_imports:
                self._logger.info("Tool duplicato '%s' in %s, skip.", import_path, scope)
                continue

            if ":" not in import_path:
                self._logger.warning(
                    "Import path non valido '%s' in %s (usa package.module:ClassName), skip.",
                    import_path,
                    scope,
                )
                continue

            module_name, class_name = import_path.split(":", 1)
            module_name = module_name.strip()
            class_name = class_name.strip()

            try:
                module = importlib.import_module(module_name)
                tool_class = getattr(module, class_name)
                resolved_kwargs = self._resolve_dynamic_kwargs(kwargs)
                tools.append(tool_class(**resolved_kwargs))
                seen_imports.add(import_path)
            except Exception as exc:
                self._logger.warning(
                    "Tool dinamico '%s' non caricato (%s): %s",
                    import_path,
                    scope,
                    exc,
                )

        return tools

    def build(self) -> list[Any]:
        tools: list[Any] = []

        tools.extend(self._build_tools_from_specs(self._agno_tools, scope="agno_tools"))
        tools.extend(self._build_tools_from_specs(self._custom_tools, scope="custom_tools"))

        tools.extend(self._extra_tools)
        self._logger.info("Tool totali caricati: %s", len(tools))
        return tools
