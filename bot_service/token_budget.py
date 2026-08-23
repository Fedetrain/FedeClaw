from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class TokenBudgetManager:
    """Gestisce budget input con stima token leggera e truncation robusta."""

    max_input_tokens: int
    token_safety_margin: int = 1200
    chars_per_token: float = 3.8

    def estimate_tokens(self, text: str) -> int:
        if not text:
            return 0
        ratio = self.chars_per_token if self.chars_per_token > 0 else 3.8
        return max(1, int(len(text) / ratio))

    def enforce(self, text: str) -> str:
        if not text:
            return text

        max_tokens = max(256, int(self.max_input_tokens))
        safe_tokens = max(128, max_tokens - max(0, int(self.token_safety_margin)))
        current_tokens = self.estimate_tokens(text)
        if current_tokens <= safe_tokens:
            return text

        max_chars = int(safe_tokens * (self.chars_per_token if self.chars_per_token > 0 else 3.8))
        if max_chars < 300:
            max_chars = 300

        head_size = int(max_chars * 0.7)
        tail_size = max_chars - head_size
        head = text[:head_size].rstrip()
        tail = text[-tail_size:].lstrip() if tail_size > 0 else ""

        return (
            f"{head}\n\n"
            "[... input troncato automaticamente per rispettare il token budget ...]\n\n"
            f"{tail}"
        )
