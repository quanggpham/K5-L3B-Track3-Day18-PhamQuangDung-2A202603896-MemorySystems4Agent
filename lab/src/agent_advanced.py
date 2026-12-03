from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, cast

from config import LabConfig, load_config
from memory_store import (
    PROFILE_FIELDS,
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
)
from vi_text import split_sentences


_RECALL = re.compile(
    r"\?|\b(?:gì|đâu|nào|nhắc lại|nhắc giúp|nhắc ngắn gọn|nhớ lại|là ai)\b"
    r"|^(?:(?:hãy|thử) )?(?:tóm tắt|mô tả|giới thiệu)\b"
    r"|\b(?:không|chưa|à|hả|nhỉ)$"
)
_RECALL_FIELDS = {
    "name": r"\b(?:tên|họ tên)\b",
    "location": r"\b(?:nơi ở|nơi .+? sống|ở đâu|sống đâu|sống (?:ở|tại)|(?:đang|còn) ở|định cư|thành phố)\b",
    "profession": r"\b(?:nghề|công việc|làm gì|làm ngành)\b",
    "response_style": r"\b(?:trả lời|cách giải thích|cách trình bày|phong cách diễn đạt)\b",
    "interests": r"\b(?:mối quan tâm|quan tâm|sở thích|thích gì|thích chủ đề)\b",
    "favorite_drink": r"\b(?:đồ uống|thức uống|uống)\b",
    "favorite_food": r"\b(?:món ăn|món .+? yêu thích|ăn gì|thích ăn)\b",
    "pet": r"\b(?:thú cưng|vật nuôi|nuôi)\b",
}
_PROFILE_RECALL = re.compile(
    r"\b(?:tóm tắt|mô tả|giới thiệu|là ai|nhắc lại|nhắc giúp|nhớ lại|nhớ gì|nhắc ngắn gọn)\b"
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Deterministic agent with persistent profiles and compact session histories."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._scoped_threads: dict[str, set[str]] = {}

        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        if self.langchain_agent is None or self.force_offline:
            return self._reply_offline(user_id, thread_id, message)
        raise NotImplementedError("Live mode is optional and has not been implemented.")

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(
            self.compact_memory.compaction_count(scoped_thread)
            for scoped_thread in self._scoped_threads.get(thread_id, ())
        )

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        updates = extract_profile_updates(message)
        if updates:
            self.profile_store.upsert_facts(user_id, updates)

        scoped_thread = f"{user_id}\0{thread_id}"
        self.compact_memory.append(scoped_thread, "user", message)
        self._scoped_threads.setdefault(thread_id, set()).add(scoped_thread)
        turn_prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        self.thread_prompt_tokens[thread_id] = self.prompt_token_usage(thread_id) + turn_prompt_tokens

        reply_text = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(scoped_thread, "assistant", reply_text)
        self.thread_tokens[thread_id] = (
            self.token_usage(thread_id) + estimate_tokens(message) + estimate_tokens(reply_text)
        )
        return {"response": reply_text, "prompt_tokens": turn_prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        profile = self.profile_store.read_text(user_id)
        context = self.compact_memory.context(f"{user_id}\0{thread_id}")
        summary = cast(str, context["summary"])
        messages = cast(list[dict[str, str]], context["messages"])
        return (
            estimate_tokens(profile)
            + estimate_tokens(summary)
            + sum(estimate_tokens(message["content"]) for message in messages)
        )

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        facts = self.profile_store.read_facts(user_id)
        # shortcut: offline recall uses Vietnamese question cues, extend for new phrasing.
        query = " ".join(
            sentence for sentence in (part.casefold() for part in split_sentences(message))
            if _RECALL.search(sentence)
        )
        fields = [key for key, pattern in _RECALL_FIELDS.items() if re.search(pattern, query)]
        if not fields:
            if not _PROFILE_RECALL.search(query):
                return "Mình đã ghi nhận."
            fields = [key for key in PROFILE_FIELDS if key in facts]

        answers = [f"{PROFILE_FIELDS[key]} là {facts[key]}." for key in fields if key in facts]
        return " ".join(answers) if answers else "Mình chưa có thông tin này trong hồ sơ."

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        raise NotImplementedError
