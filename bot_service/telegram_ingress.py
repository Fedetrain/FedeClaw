from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from telegram import Document, Message, PhotoSize, Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .config import DEFAULT_AI_TIMEOUT_SECONDS
from .models import IncomingAttachment, IncomingMessage

ProcessMessageFn = Callable[[IncomingMessage], Awaitable[str]]

_TELEGRAM_MAX_MESSAGE_LENGTH = 4096


class TelegramBotService:
    def __init__(
        self,
        *,
        bot_token: str,
        process_message: ProcessMessageFn,
        allowed_chat_ids: set[int] | None = None,
        ai_timeout_seconds: int = DEFAULT_AI_TIMEOUT_SECONDS,
        incoming_media_dir: str = "./incoming_media",
    ) -> None:
        self._logger = logging.getLogger(self.__class__.__name__)
        self._process_message = process_message
        self._allowed_chat_ids = allowed_chat_ids or set()
        self._ai_timeout_seconds = ai_timeout_seconds
        self._incoming_media_dir = Path(incoming_media_dir).resolve()
        self._incoming_media_dir.mkdir(parents=True, exist_ok=True)
        self._app = Application.builder().token(bot_token).build()

        # Mappa i comandi/aggiornamenti Telegram ai metodi del servizio.
        self._app.add_handler(CommandHandler("start", self.on_start))
        self._app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_message)
        )
        self._app.add_handler(
            MessageHandler(filters.PHOTO | filters.Document.ALL, self.on_media_message)
        )

    async def start(self) -> None:
        await self._app.initialize()
        await self._app.start()
        if self._app.updater is None:
            raise RuntimeError("Updater Telegram non inizializzato")
        await self._app.updater.start_polling(drop_pending_updates=True)
        self._logger.info("Telegram ingress in ascolto")

    async def stop(self) -> None:
        if self._app.updater is not None:
            await self._app.updater.stop()
        await self._app.stop()
        await self._app.shutdown()
        self._logger.info("Telegram ingress fermato")

    def is_chat_allowed(self, chat_id: int) -> bool:
        return not self._allowed_chat_ids or chat_id in self._allowed_chat_ids

    async def on_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_chat is None or update.message is None:
            return
        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id):
            await update.message.reply_text("Chat non autorizzata")
            return

        await update.message.reply_text(
            "Servizio attivo. Invia un messaggio e lo passerò al bridge AI."
        )

    async def on_message(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        # Handler principale: qui arriva ogni messaggio testuale non-comando.
        del context
        if update.effective_chat is None or update.effective_user is None:
            return
        if update.message is None or update.message.text is None:
            return

        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id):
            self._logger.warning("Messaggio ignorato da chat non autorizzata: %s", chat_id)
            await update.message.reply_text("Chat non autorizzata")
            return

        incoming = IncomingMessage.now(
            chat_id=chat_id,
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            text=update.message.text,
            telegram_message_id=update.message.message_id,
        )

        await self._process_and_reply(update.message, incoming)

    async def on_media_message(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        # Handler media: riceve immagini/file e li salva in locale.
        del context
        if update.effective_chat is None or update.effective_user is None:
            return
        if update.message is None:
            return

        chat_id = update.effective_chat.id
        if not self.is_chat_allowed(chat_id):
            self._logger.warning("Media ignorato da chat non autorizzata: %s", chat_id)
            await update.message.reply_text("Chat non autorizzata")
            return

        attachments: list[IncomingAttachment] = []
        if update.message.photo:
            image_attachment = await self._build_photo_attachment(
                photo=update.message.photo[-1],
                telegram_message_id=update.message.message_id,
            )
            attachments.append(image_attachment)

        if update.message.document is not None:
            file_attachment = await self._build_document_attachment(
                document=update.message.document,
                telegram_message_id=update.message.message_id,
            )
            attachments.append(file_attachment)

        if not attachments:
            return

        incoming = IncomingMessage.now(
            chat_id=chat_id,
            user_id=update.effective_user.id,
            username=update.effective_user.username,
            text=(update.message.caption or ""),
            telegram_message_id=update.message.message_id,
            attachments=attachments,
        )

        await self._process_and_reply(update.message, incoming)

    async def _build_photo_attachment(
        self,
        *,
        photo: PhotoSize,
        telegram_message_id: int,
    ) -> IncomingAttachment:
        file_name = f"photo_{telegram_message_id}_{photo.file_unique_id[:8]}.jpg"
        local_path = await self._download_telegram_file(
            telegram_file_id=photo.file_id,
            suggested_file_name=file_name,
        )
        return IncomingAttachment(
            attachment_type="image",
            telegram_file_id=photo.file_id,
            telegram_file_unique_id=photo.file_unique_id,
            file_name=file_name,
            file_size=photo.file_size,
            local_path=local_path,
        )

    async def _build_document_attachment(
        self,
        *,
        document: Document,
        telegram_message_id: int,
    ) -> IncomingAttachment:
        base_name = document.file_name or f"document_{telegram_message_id}_{document.file_unique_id[:8]}"
        safe_name = Path(base_name).name
        local_path = await self._download_telegram_file(
            telegram_file_id=document.file_id,
            suggested_file_name=safe_name,
        )

        attachment_type = "image" if (document.mime_type or "").startswith("image/") else "file"
        return IncomingAttachment(
            attachment_type=attachment_type,
            telegram_file_id=document.file_id,
            telegram_file_unique_id=document.file_unique_id,
            file_name=safe_name,
            mime_type=document.mime_type,
            file_size=document.file_size,
            local_path=local_path,
        )

    async def _download_telegram_file(
        self,
        *,
        telegram_file_id: str,
        suggested_file_name: str,
    ) -> str | None:
        try:
            telegram_file = await self._app.bot.get_file(telegram_file_id)
            target_path = self._incoming_media_dir / Path(suggested_file_name).name

            if target_path.exists():
                target_path = target_path.with_name(
                    f"{target_path.stem}_{int(time.time())}{target_path.suffix}"
                )

            await telegram_file.download_to_drive(custom_path=str(target_path))
            return str(target_path)
        except Exception:
            self._logger.exception(
                "Errore download file telegram file_id=%s",
                telegram_file_id,
            )
            return None

    @staticmethod
    def _split_message(
        text: str, max_length: int = _TELEGRAM_MAX_MESSAGE_LENGTH
    ) -> list[str]:
        """Spezza testo lungo in chunk compatibili con il limite Telegram."""
        if len(text) <= max_length:
            return [text]

        chunks: list[str] = []
        while text:
            if len(text) <= max_length:
                chunks.append(text)
                break
            split_pos = text.rfind("\n", 0, max_length)
            if split_pos <= 0:
                split_pos = text.rfind(" ", 0, max_length)
            if split_pos <= 0:
                split_pos = max_length
            chunks.append(text[:split_pos])
            text = text[split_pos:].lstrip("\n")
        return chunks

    async def _process_and_reply(self, message: Message, incoming: IncomingMessage) -> None:

        # Inoltra il messaggio all'elaborazione AI e invia la risposta su Telegram.
        # Se l'AI non risponde o va in errore, l'utente riceve un messaggio chiaro.
        try:
            answer = await asyncio.wait_for(
                self._process_message(incoming),
                timeout=self._ai_timeout_seconds,
            )
            for chunk in self._split_message(answer):
                await message.reply_text(chunk)
        except asyncio.TimeoutError:
            self._logger.warning(
                "Timeout elaborazione AI (%ss) chat_id=%s user_id=%s",
                self._ai_timeout_seconds,
                incoming.chat_id,
                incoming.user_id,
            )
            await message.reply_text(
                "Sto impiegando troppo tempo a rispondere. Riprova tra poco."
            )
        except Exception:
            self._logger.exception(
                "Errore elaborazione AI chat_id=%s user_id=%s",
                incoming.chat_id,
                incoming.user_id,
            )
            await message.reply_text(
                "Il servizio AI non e disponibile al momento. Verifica provider/configurazione e riprova."
            )
