from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import PROFILE_FIELDS, estimate_tokens, extract_profile_updates
from vi_text import split_sentences


_RECALL = re.compile(r"\?|\b(?:gì|đâu|nào|nhắc lại|nhắc ngắn gọn|tóm tắt)\b", re.IGNORECASE)
_RECALL_FIELDS = {
    "name": r"\btên\b",
    "location": r"\b(?:nơi ở|ở đâu|sống đâu|sống (?:ở|tại)|(?:đang|còn) ở|định cư|thành phố)\b",
    "profession": r"\b(?:nghề|công việc|làm gì)\b",
    "response_style": r"\b(?:trả lời|cách giải thích|cách trình bày)\b",
    "interests": r"\b(?:mối quan tâm|quan tâm|sở thích|thích gì)\b",
    "favorite_drink": r"\b(?:đồ uống|uống)\b",
    "favorite_food": r"\b(?:món ăn|ăn)\b",
    "pet": r"\b(?:thú cưng|nuôi)\b",
}


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Deterministic agent with in-memory history per thread."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        if self.langchain_agent is None or self.force_offline:
            return self._reply_offline(thread_id, message)
        raise NotImplementedError("Live mode is optional and has not been implemented.")

    def token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.token_usage if session else 0

    def prompt_token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.prompt_tokens_processed if session else 0

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})
        turn_prompt_tokens = sum(estimate_tokens(turn["content"]) for turn in session.messages)
        session.prompt_tokens_processed += turn_prompt_tokens

        # shortcut: recall uses Vietnamese question cues and field keywords, extend for new phrasing.
        query = " ".join(
            sentence.casefold() for sentence in split_sentences(message) if _RECALL.search(sentence)
        )
        fields = [key for key, pattern in _RECALL_FIELDS.items() if re.search(pattern, query)]
        reply_text = "Mình đã ghi nhận."
        if fields:
            facts: dict[str, str] = {}
            for turn in session.messages:
                if turn["role"] == "user":
                    assertions = [
                        sentence for sentence in split_sentences(turn["content"])
                        if not _RECALL.search(sentence)
                    ]
                    facts.update(extract_profile_updates("\n".join(assertions)))
            answers = [
                f"{PROFILE_FIELDS[key]} là {facts[key]}." if key in facts
                else f"Mình chưa có thông tin về {PROFILE_FIELDS[key].lower()} trong cuộc trò chuyện này."
                for key in fields
            ]
            reply_text = " ".join(answers)

        session.messages.append({"role": "assistant", "content": reply_text})
        session.token_usage += estimate_tokens(message) + estimate_tokens(reply_text)
        return {"response": reply_text, "prompt_tokens": turn_prompt_tokens, "mode": "offline"}

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        raise NotImplementedError
