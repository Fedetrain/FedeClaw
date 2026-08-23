from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

DEFAULT_OLLAMA_MODEL = "qwen3-coder-next:cloud"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-4o-mini"
# Un singolo turno puo' incatenare piu' tool call: il valore va tenuto alto e
# allineato a bot_config.json (agent.ai_timeout_seconds) e a TelegramBotService.
DEFAULT_AI_TIMEOUT_SECONDS = 600


@dataclass(slots=True)
class Settings:
    telegram_bot_token: str
    allowed_chat_ids: set[int]
    # Path assoluti risolti da load_settings() a partire dalla root del progetto.
    incoming_media_dir: str
    temp_files_dir: str
    agent_instructions_md_path: str
    local_skills_path: str
    agent_db_path: str
    agent_model_id: str = DEFAULT_OLLAMA_MODEL
    agent_model_provider: str = "ollama"
    agent_model_api_key: str | None = None
    agent_model_base_url: str | None = None
    tools_base_dir: str = "."
    agno_tools: list[dict[str, Any]] | None = None
    custom_tools: list[dict[str, Any]] | None = None
    enable_local_skills: bool = False
    single_user_mode: bool = True
    fixed_user_id: str = "owner"
    fixed_session_id: str = "owner-telegram"
    ai_timeout_seconds: int = DEFAULT_AI_TIMEOUT_SECONDS
    max_output_tokens: int | None = None
    max_input_tokens: int = 12000
    token_safety_margin: int = 1500
    chars_per_token: float = 3.8
    max_attachment_chars: int = 1400
    enable_skill_tools: bool = True
    log_level: str = "INFO"


def _parse_chat_ids(raw: Any) -> set[int]:
    if raw is None:
        return set()
    if isinstance(raw, str):
        if not raw.strip():
            return set()
        return {int(token.strip()) for token in raw.split(",") if token.strip()}
    if isinstance(raw, list):
        return {int(item) for item in raw}
    raise RuntimeError("telegram.allowed_chat_ids deve essere una stringa o una lista")


def _get_nested(config: dict[str, Any], keys: list[str], default: Any) -> Any:
    current: Any = config
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def _parse_bool(raw: Any, *, default: bool) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return default
    if isinstance(raw, (int, float)):
        return raw != 0
    if isinstance(raw, str):
        value = raw.strip().lower()
        if not value:
            return default
        return value in {"1", "true", "yes", "on"}
    return default


def _normalize_model_provider(raw: str) -> str:
    provider = raw.strip().lower()
    if provider in {"", "ollama", "local", "local-ollama"}:
        return "ollama"
    if provider in {"openrouter", "open-router", "or"}:
        return "openrouter"
    raise RuntimeError(
        "agent.model_provider non supportato. Valori validi: ollama, openrouter"
    )


def _load_json_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        raise RuntimeError(
            f"File di configurazione non trovato: {config_path}. "
            "Crea bot_config.json nella root del progetto."
        )
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise RuntimeError("Il file JSON di configurazione deve contenere un oggetto")
        return payload
    except Exception as exc:
        raise RuntimeError(f"Impossibile leggere il file JSON {config_path}: {exc}") from exc


def _resolve_dir(project_root: Path, configured_path: str, field_name: str) -> Path:
    requested_path = (project_root / configured_path).resolve()
    if requested_path != project_root and project_root not in requested_path.parents:
        raise RuntimeError(f"{field_name} deve rimanere dentro la cartella del progetto")
    requested_path.mkdir(parents=True, exist_ok=True)
    return requested_path


def _parse_dynamic_tools(raw: Any, field_name: str) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise RuntimeError(f"{field_name} deve essere una lista")
    parsed: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise RuntimeError(f"{field_name}[{index}] deve essere un oggetto")
        import_path = str(item.get("import", "")).strip()
        if not import_path:
            raise RuntimeError(f"{field_name}[{index}].import e obbligatorio")
        kwargs = item.get("kwargs", {})
        parsed.append({"import": import_path, "kwargs": kwargs if isinstance(kwargs, dict) else {}})
    return parsed


def load_settings() -> Settings:
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN non impostato")

    project_root = Path(__file__).parent.parent.resolve()
    config_payload = _load_json_config(project_root / "bot_config.json")

    def get_val(keys, default=None):
        return _get_nested(config_payload, keys, default)

    # Telegram
    chat_ids = _parse_chat_ids(get_val(["telegram", "allowed_chat_ids"]))
    if not os.getenv("TELEGRAM_TOKEN"):
        os.environ["TELEGRAM_TOKEN"] = token
    if not os.getenv("TELEGRAM_CHAT_ID") and chat_ids:
        os.environ["TELEGRAM_CHAT_ID"] = str(next(iter(chat_ids)))

    # Model
    provider = _normalize_model_provider(str(get_val(["agent", "model_provider"], "ollama")))
    def_model = DEFAULT_OPENROUTER_MODEL if provider == "openrouter" else DEFAULT_OLLAMA_MODEL

    model_id = str(get_val(["agent", "model_id"], def_model)).strip() or def_model
    api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv("AGENT_MODEL_API_KEY") or get_val(["agent", "model_api_key"])
    base_url = os.getenv("AGENT_MODEL_BASE_URL") or get_val(["agent", "model_base_url"])

    # Dirs
    tools_base = _resolve_dir(project_root, str(get_val(["tools", "tools_base_dir"], ".")), "tools.tools_base_dir")
    temp_dir = _resolve_dir(project_root, str(get_val(["tools", "temp_files_dir"], "./temp_files")), "tools.temp_files_dir")
    if not os.getenv("TEMP_FILES_DIR"):
        os.environ["TEMP_FILES_DIR"] = str(temp_dir)

    return Settings(
        telegram_bot_token=token,
        allowed_chat_ids=chat_ids,
        incoming_media_dir=str((project_root / str(get_val(["telegram", "incoming_media_dir"], "./incoming_media"))).resolve()),
        temp_files_dir=str(temp_dir),
        agent_model_id=model_id,
        agent_model_provider=provider,
        agent_model_api_key=api_key,
        agent_model_base_url=base_url,
        agent_instructions_md_path=str((project_root / str(get_val(["agent", "instructions_md_path"], "./AGENT_INSTRUCTIONS.md"))).resolve()),
        tools_base_dir=str(tools_base),
        agno_tools=_parse_dynamic_tools(get_val(["tools", "agno_tools"]), "tools.agno_tools"),
        custom_tools=_parse_dynamic_tools(get_val(["tools", "custom_tools"]), "tools.custom_tools"),
        enable_local_skills=_parse_bool(get_val(["skills", "enable_local_skills"]), default=False),
        local_skills_path=str((project_root / str(get_val(["skills", "local_skills_path"], "./skills"))).resolve()),
        # Il DB di memoria vive sempre nella root del progetto, mai nella cwd corrente.
        agent_db_path=str((project_root / str(get_val(["agent", "db_file"], "agent_memory.db"))).resolve()),
        single_user_mode=_parse_bool(get_val(["agent", "single_user_mode"]), default=True),
        fixed_user_id=str(get_val(["agent", "fixed_user_id"], "owner")),
        fixed_session_id=str(get_val(["agent", "fixed_session_id"], "owner-telegram")),
        ai_timeout_seconds=int(
            get_val(["agent", "ai_timeout_seconds"], DEFAULT_AI_TIMEOUT_SECONDS)
        ),
        max_output_tokens=int(get_val(["agent", "max_output_tokens"])) if get_val(["agent", "max_output_tokens"]) else None,
        max_input_tokens=int(get_val(["agent", "max_input_tokens"], 12000)),
        token_safety_margin=int(get_val(["agent", "token_safety_margin"], 1500)),
        chars_per_token=float(get_val(["agent", "chars_per_token"], 3.8)),
        max_attachment_chars=int(get_val(["agent", "max_attachment_chars"], 1400)),
        enable_skill_tools=_parse_bool(get_val(["agent", "enable_skill_tools"]), default=True),
        log_level=str(get_val(["agent", "log_level"], "INFO")).upper(),
    )
