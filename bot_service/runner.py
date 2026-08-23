from __future__ import annotations

import asyncio
import inspect
import logging
from pathlib import Path

from agno.agent import Agent
from agno.db.sqlite import SqliteDb

from agno.models.ollama import Ollama
from agno.models.openrouter import OpenRouter
from agno.skills import LocalSkills, Skills

from .config import Settings, load_settings
from .agent_tools import AgentToolsFactory
from .models import IncomingMessage
from .skill_tools import LocalSkillTools
from .token_budget import TokenBudgetManager
from .telegram_ingress import TelegramBotService



def _build_agent_instructions(settings: Settings) -> str:
    instructions_path = Path(settings.agent_instructions_md_path).resolve()
    
    if not instructions_path.exists():
        logging.getLogger("runner").error(
            "File instructions markdown NON TROVATO in %s. L'agente non ha istruzioni operative!",
            instructions_path
        )
        return "Sei un assistente AI. Rispondi in italiano."

    try:
        return instructions_path.read_text(encoding="utf-8").strip()
    except Exception as exc:
        logging.getLogger("runner").warning(
            "Impossibile leggere instructions markdown: %s. Uso fallback generico.", exc
        )
        return "Sei un assistente AI. Rispondi in italiano."


def _clip(value: str | None, max_chars: int) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + " ...[troncato]"


def _build_agent_input(incoming: IncomingMessage, settings: Settings) -> str:
    base_text = incoming.text.strip()
    if not incoming.attachments:
        return base_text

    attachment_lines: list[str] = ["Allegati ricevuti da Telegram:"]
    max_attachment_chars = max(120, int(settings.max_attachment_chars))
    for index, attachment in enumerate(incoming.attachments, start=1):
        attachment_lines.append(
            (
                f"{index}. tipo={attachment.attachment_type}, "
                f"nome={_clip(attachment.file_name, max_attachment_chars)}, "
                f"mime={_clip(attachment.mime_type or '-', 80)}, "
                f"path_locale={_clip(attachment.local_path or 'non disponibile', max_attachment_chars)}"
            )
        )

    attachments_block = "\n".join(attachment_lines)
    if base_text:
        return f"{base_text}\n\n{attachments_block}"

    return (
        "L'utente ha inviato allegati senza testo. "
        "Analizza i file indicati e rispondi in base al loro contenuto.\n\n"
        f"{attachments_block}"
    )


def _build_local_skills(settings: Settings) -> Skills | None:
    if not settings.enable_local_skills:
        return None

    skills_path = Path(settings.local_skills_path).resolve()
    try:
        return Skills(loaders=[LocalSkills(str(skills_path))])
    except Exception as exc:
        logging.getLogger("runner").warning(
            "LocalSkills non caricate da %s: %s. Continuo senza skills.",
            skills_path,
            exc,
        )
        return None


def _is_ollama_provider(settings: Settings) -> bool:
    return settings.agent_model_provider == "ollama"


def _is_openrouter_provider(settings: Settings) -> bool:
    return settings.agent_model_provider == "openrouter"


def _build_optional_model_kwargs(model_class: type, settings: Settings) -> dict[str, int]:
    if settings.max_output_tokens is None:
        return {}

    max_tokens = max(64, int(settings.max_output_tokens))
    signature = inspect.signature(model_class)
    if "max_tokens" in signature.parameters:
        return {"max_tokens": max_tokens}
    return {}


def _build_model(settings: Settings):
    if _is_ollama_provider(settings):
        optional_kwargs = _build_optional_model_kwargs(Ollama, settings)
        return Ollama(id=settings.agent_model_id, **optional_kwargs)

    if _is_openrouter_provider(settings):
        api_key = (settings.agent_model_api_key or "").strip()
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY mancante in .env")
        optional_kwargs = _build_optional_model_kwargs(OpenRouter, settings)
        return OpenRouter(
            id=settings.agent_model_id,
            api_key=api_key,
            base_url=settings.agent_model_base_url or "https://openrouter.ai/api/v1",
            **optional_kwargs,
        )

    raise RuntimeError(
        f"Provider non gestito: {settings.agent_model_provider}. Usa ollama o openrouter."
    )


def build_agent(settings: Settings) -> Agent:
    # Database locale per cronologia sessioni e memoria agentica persistente.
    # Il path e' risolto dalla root del progetto, non dalla cwd del processo.
    db = SqliteDb(db_file=settings.agent_db_path)
    model = _build_model(settings)

    tool_factory = AgentToolsFactory(
        tools_base_dir=settings.tools_base_dir,
        agno_tools=settings.agno_tools or [],
        custom_tools=settings.custom_tools or [],
    )
    tools = tool_factory.build()

    if settings.enable_skill_tools and settings.enable_local_skills:
        tools.append(LocalSkillTools(skills_root=settings.local_skills_path))

    local_skills = _build_local_skills(settings)
    agent_instructions = _build_agent_instructions(settings)

    # Agente AI locale con sola memoria conversazionale SQLite.
    return Agent(
        model=model,
        markdown=False,
        instructions=agent_instructions,
        db=db,
        tools=tools,
        skills=local_skills,
        add_history_to_context=True,
        enable_session_summaries=True,
        debug_mode=True,
    )



async def run_service() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    # Riduce i log molto verbosi del polling Telegram via httpx.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    agent = build_agent(settings)
    token_budget = TokenBudgetManager(
        max_input_tokens=settings.max_input_tokens,
        token_safety_margin=settings.token_safety_margin,
        chars_per_token=settings.chars_per_token,
    )
    logging.getLogger("runner").info(
        "Provider AI attivo: %s (model_id=%s)",
        settings.agent_model_provider,
        settings.agent_model_id,
    )


    async def process_with_agent(incoming: IncomingMessage) -> str:
        # Questa funzione viene chiamata da on_message per ogni testo ricevuto.
        model_input_raw = _build_agent_input(incoming, settings)
        raw_tokens = token_budget.estimate_tokens(model_input_raw)
        model_input = token_budget.enforce(model_input_raw)
        final_tokens = token_budget.estimate_tokens(model_input)
        if final_tokens < raw_tokens:
            logging.getLogger("runner").warning(
                "Input troncato per token budget: stimati prima=%s dopo=%s",
                raw_tokens,
                final_tokens,
            )
        else:
            logging.getLogger("runner").debug(
                "Input token stimati=%s (nessuna truncation)",
                raw_tokens,
            )
        if settings.single_user_mode:
            run_session_id = settings.fixed_session_id
            run_user_id = settings.fixed_user_id
        else:
            run_session_id = str(incoming.chat_id)
            run_user_id = str(incoming.user_id)


        response = await agent.arun(
            input=model_input,
            session_id=run_session_id,
            user_id=run_user_id,
        )
        return response.content or "Nessuna risposta generata."

    telegram_service = TelegramBotService(
        bot_token=settings.telegram_bot_token,
        process_message=process_with_agent,
        allowed_chat_ids=settings.allowed_chat_ids,
        ai_timeout_seconds=settings.ai_timeout_seconds,
        incoming_media_dir=settings.incoming_media_dir,
    )

    await telegram_service.start()

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await telegram_service.stop()
