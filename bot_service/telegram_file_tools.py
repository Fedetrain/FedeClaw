from __future__ import annotations

import asyncio
import json
import mimetypes
import uuid
from pathlib import Path
from urllib import request

from agno.tools import Toolkit


class TelegramFileTools(Toolkit):
    """Invia file locali su Telegram usando sendDocument."""

    def __init__(
        self,
        *,
        bot_token: str,
        default_chat_id: int | None = None,
        base_dir: str = ".",
        restrict_to_base_dir: bool = True,
        max_file_size_mb: int = 45,
        **kwargs,
    ) -> None:
        self.bot_token = bot_token.strip()
        self.default_chat_id = default_chat_id
        self.base_dir = Path(base_dir).resolve()
        self.restrict_to_base_dir = restrict_to_base_dir
        self.max_file_size_mb = max_file_size_mb

        if not self.bot_token:
            raise ValueError("Telegram bot token mancante")

        super().__init__(
            name="telegram_file_tools",
            tools=[self.send_file_to_telegram],
            **kwargs,
        )

    def _resolve_chat_id(self, chat_id: int | str | None) -> int:
        if chat_id is None:
            if self.default_chat_id is None:
                raise ValueError("chat_id non impostato")
            return int(self.default_chat_id)

        if isinstance(chat_id, int):
            return chat_id

        value = str(chat_id).strip().lower()
        if value in {"", "default", "default_chat_id", "use_default", "configured_default"}:
            if self.default_chat_id is None:
                raise ValueError("chat_id non impostato")
            return int(self.default_chat_id)

        if value.lstrip("-").isdigit():
            return int(value)

        raise ValueError(
            "chat_id non valido. Usa un intero oppure ometti chat_id per usare il default configurato"
        )

    def _resolve_file(self, file_path: str) -> Path:
        candidate = Path(file_path)
        candidate = candidate if candidate.is_absolute() else (self.base_dir / candidate)
        resolved = candidate.resolve()

        if self.restrict_to_base_dir:
            if resolved != self.base_dir and self.base_dir not in resolved.parents:
                raise ValueError("Il file deve essere dentro base_dir")

        if not resolved.exists() or not resolved.is_file():
            raise ValueError(f"File non trovato: {resolved}")

        max_bytes = max(1, self.max_file_size_mb) * 1024 * 1024
        size = resolved.stat().st_size
        if size > max_bytes:
            raise ValueError(
                f"File troppo grande ({size} bytes). Limite corrente: {max_bytes} bytes"
            )

        return resolved

    def _build_multipart(self, chat_id: int, path: Path, caption: str | None) -> tuple[bytes, str]:
        boundary = f"----fedeclaw-{uuid.uuid4().hex}"
        crlf = "\r\n"
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        content = path.read_bytes()

        chunks: list[bytes] = []

        chunks.append(f"--{boundary}{crlf}".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="chat_id"{crlf}{crlf}'
                f"{chat_id}{crlf}"
            ).encode("utf-8")
        )

        if caption:
            chunks.append(f"--{boundary}{crlf}".encode("utf-8"))
            chunks.append(
                (
                    f'Content-Disposition: form-data; name="caption"{crlf}{crlf}'
                    f"{caption}{crlf}"
                ).encode("utf-8")
            )

        chunks.append(f"--{boundary}{crlf}".encode("utf-8"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="document"; filename="{path.name}"{crlf}'
                f"Content-Type: {mime}{crlf}{crlf}"
            ).encode("utf-8")
        )
        chunks.append(content)
        chunks.append(crlf.encode("utf-8"))
        chunks.append(f"--{boundary}--{crlf}".encode("utf-8"))

        return b"".join(chunks), boundary

    @staticmethod
    def _post(url: str, body: bytes, boundary: str) -> str:
        req = request.Request(
            url=url,
            data=body,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
            },
        )
        with request.urlopen(req, timeout=120) as resp:
            return resp.read().decode("utf-8")

    async def send_file_to_telegram(
        self,
        file_path: str,
        caption: str | None = None,
        chat_id: int | str | None = None,
    ) -> str:
        """Invia un file locale su Telegram.

        Args:
            file_path: Path del file (relativo a base_dir o assoluto).
            caption: Testo opzionale da allegare.
            chat_id: Chat di destinazione (fallback su default_chat_id).
        """
        target_chat_id = self._resolve_chat_id(chat_id)

        resolved = self._resolve_file(file_path)
        body, boundary = self._build_multipart(int(target_chat_id), resolved, caption)

        url = f"https://api.telegram.org/bot{self.bot_token}/sendDocument"
        # urlopen e' bloccante: fuori dal loop, altrimenti un upload grosso
        # congela il polling Telegram e l'intero agente.
        raw = await asyncio.to_thread(self._post, url, body, boundary)

        payload = json.loads(raw)
        if not payload.get("ok"):
            raise RuntimeError(f"Invio Telegram fallito: {raw}")

        result = payload.get("result", {})
        return json.dumps(
            {
                "status": "success",
                "chat_id": result.get("chat", {}).get("id", target_chat_id),
                "message_id": result.get("message_id"),
                "file_name": resolved.name,
                "path": str(resolved),
            },
            ensure_ascii=False,
        )
