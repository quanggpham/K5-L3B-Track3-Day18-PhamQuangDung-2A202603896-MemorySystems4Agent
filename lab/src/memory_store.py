from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict, cast

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    return (len((text or "").strip()) + 3) // 4


_FACT_LINE = re.compile(r"- (" + "|".join(PROFILE_FIELDS) + r"): (.+)")
_CUMULATIVE_FIELDS = {"response_style", "interests"}
_PREFERENCE_SEPARATOR = " · "


def _merge_preference(previous: str, update: str) -> str:
    preferences = {}
    for value in (previous + _PREFERENCE_SEPARATOR + update).split(_PREFERENCE_SEPARATOR):
        if value:
            preferences.setdefault(value.casefold(), value)
    return _PREFERENCE_SEPARATOR.join(preferences.values())


def _fact_lines(facts: dict[str, str]) -> list[str]:
    return [f"- {key}: {facts[key]}" for key in PROFILE_FIELDS if key in facts]


def _read_facts(text: str) -> dict[str, str]:
    facts = {}
    for line in text.splitlines():
        if match := _FACT_LINE.fullmatch(line):
            key, value = match.groups()
            facts[key] = value
    return facts


@dataclass
class UserProfileStore:
    """Persistent Markdown profiles with one file per user."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if (
            not user_id.strip()
            or user_id != user_id.strip()
            or user_id in {".", ".."}
            or re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', user_id)
        ):
            raise ValueError("Unsafe user ID")

        # Hex avoids case collisions and Windows device names without losing identity.
        directory = f"user-{user_id.encode('utf-8').hex()}"
        root = self.root_dir.resolve()
        path = self.root_dir / directory / "User.md"
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or resolved != root / directory / "User.md":
            raise ValueError("Unsafe profile path")
        return path

    def read_text(self, user_id: str) -> str:
        try:
            return self.path_for(user_id).read_bytes().decode("utf-8")
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        data = content.encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0

    def read_facts(self, user_id: str) -> dict[str, str]:
        return _read_facts(self.read_text(user_id))

    def upsert_facts(self, user_id: str, updates: dict[str, str]) -> Path:
        facts = {key: normalize_text(updates[key]) for key in PROFILE_FIELDS if key in updates}
        facts = {key: value for key, value in facts.items() if value}
        if not facts:
            return self.path_for(user_id)

        current = self.read_text(user_id)
        previous = _read_facts(current)
        for key in facts.keys() & _CUMULATIVE_FIELDS:
            facts[key] = _merge_preference(previous.get(key, ""), facts[key])

        lines = []
        for line in current.splitlines(keepends=True):
            match = _FACT_LINE.fullmatch(line.rstrip("\r\n"))
            if match is None or match[1] not in facts:
                lines.append(line)
        content = "".join(lines)
        if content and not content.endswith(("\n", "\r")):
            content += "\n"
        return self.write_text(user_id, content + "\n".join(_fact_lines(facts)) + "\n")


_QUESTION = re.compile(
    r"\b(?:phải không|đúng không|là gì|ở đâu|tên gì|làm nghề gì|như thế nào|"
    r"bạn (?:có biết|biết)|nhắc lại|thử nhớ lại|hỏi lại)\b|\b(?:không|chưa|à|hả|nhỉ)$",
    re.IGNORECASE,
)
_NOISE = re.compile(
    r"\b(?:chỉ (?:là (?:một )?(?:câu đùa|nơi|địa điểm)|"
    r"(?:đến|tới|ghé|ở) .+? (?:họp|công tác|du lịch|thăm))|"
    r"nói đùa|đùa với|đùa rằng|bay (?:ra|vào|đến|tới) .+?\bhọp|"
    r"(?:đi|đến|tới|ghé|ở) .+?\b(?:để (?:đi )?họp|để thăm|công tác|du lịch)|ví dụ cũ)\b",
    re.IGNORECASE,
)
_CLAUSE_BREAK = re.compile(
    r"\s+(?:chứ|dù|vì|như mình từng nhắc|mà(?=\s+chuyển))\s+|;\s+"
    r"|(?<=nữa)\s+(?=(?:bây )?giờ\b)"
    r"|(?:,\s*|\s+(?:và|nhưng)\s+)(?="
    r"(?:và\s+)?(?:bây giờ|giờ|hiện(?: tại| nay)?|nay|từ nay|thực ra|thật ra|"
    r"mình|tôi|tớ|em|không|chưa|ở|sống|đang|làm|muốn|hãy|chuyển|cập nhật|đổi|"
    r"tên|nghề|nơi ở|đồ uống|món ăn|thú cưng)\b)",
    re.IGNORECASE,
)
_PREFIX = re.compile(
    r"^(?:(?:mình|tôi|tớ|em|bây giờ|giờ|hiện(?: tại| nay)?|nay|từ nay|"
    r"thực ra|thật ra|vẫn|đang|còn|mới|cũng|rất|hãy|bạn nhớ(?: giúp)?(?: mình)?(?: là)?"
    r"|và|nhưng|thứ (?:nhất|hai|ba|tư))\s+)+",
    re.IGNORECASE,
)
_OWNER = r"(?:\s+của\s+(?:mình|tôi|tớ|em))?"
_LABEL = _OWNER + r"(?:\s+hiện tại)?(?:\s+thì)?(?:\s+vẫn)?(?:\s+là\s+|\s*:\s*)"
_FACT_PATTERNS = (
    ("name", rf"tên(?:\s+(?:mình|tôi|tớ|em)|{_OWNER})(?:\s+là\s+|\s*:\s*|\s+)"),
    ("location", rf"(?:nơi ở|nơi (?:mình|tôi) (?:đang )?sống){_LABEL}"
     r"|chuyển(?:\s+(?:hẳn|sang|đến|tới|về|qua|ra|vào))+\s+(?:(?:sinh )?sống ở\s+|ở\s+)"
     r"|(?:sinh sống|sống|cư trú|định cư)\s+(?:tại|ở)\s+"),
    ("profession", rf"nghề(?: nghiệp)?{_LABEL}|làm việc (?:với vai trò|như một)\s+"
     r"|làm\s+(?:(?:nghề nghiệp|nghề)\s+)?"
     r"(?!việc\b|bài\b|sao\b|gì\b|thế nào\b|sạch\b)"),
    ("response_style", r"(?:(?:muốn|thích|ưu tiên|đánh giá cao)\s+(?:bạn\s+)?(?:các\s+)?"
     r"(?:câu trả lời|trả lời|cách giải thích|cách trình bày|(?:style|phong cách|kiểu) trả lời)"
     r"|trả lời|(?:style|phong cách) trả lời\s+là)\s+"),
    ("favorite_drink", rf"đồ uống\s+yêu thích{_LABEL}|(?:thích|hay|thường)\s+uống\s+"
     r"|thích\s+(?=(?:trà|cà phê|sinh tố|nước ép|sữa|bia|rượu)\b)"),
    ("favorite_food", rf"món(?:\s+ăn)?\s+yêu thích{_LABEL}|(?:thích|khoái)\s+ăn\s+"
     r"|thích\s+món\s+"),
    ("pet", rf"thú cưng{_LABEL}|(?:có )?nuôi\s+"),
    ("interests", r"quan tâm(?:\s+(?:nhiều|nhất))*\s+(?:(?:đến|tới|về)\s+)?|thích\s+"),
)
_VALUE_TAIL = re.compile(
    r"\s+(?:chứ|dù|vì|cho|để|trong (?:giai đoạn|thời gian)|từ (?:tuần|tháng|năm)|"
    r"mỗi (?:ngày|tuần|tháng)|như cũ|nữa|nhé)\b",
    re.IGNORECASE,
)


def _profile_assertion(clause: str, previous_field: str | None) -> tuple[str, str] | None:
    clause = _PREFIX.sub("", clause.strip(" ,.;!"))
    if match := re.fullmatch(
        r"(?:(nơi ở|nghề(?: nghiệp)?)(?:\s+hiện tại)?\s+(?:đã\s+)?)?"
        r"(?:cập nhật|đổi|chuyển)\s+từ\s+.+?\s+sang\s+(.+)",
        clause,
        re.IGNORECASE,
    ):
        label, value = match.groups()
        if label:
            return ("location" if label.casefold() == "nơi ở" else "profession", value)
        if previous_field:
            return previous_field, value
        if find_known_locations(value):
            return "location", value
        return None

    if match := re.fullmatch(r"ở\s+(.+)", clause, re.IGNORECASE):
        value = _VALUE_TAIL.split(match[1].partition(",")[0], maxsplit=1)[0].strip(' .;!:"“”')
        known = find_known_locations(value)
        if (known and known[0][1] == 0) or (value and all(word[0].isupper() for word in value.split())):
            return "location", value
        return None

    for key, pattern in _FACT_PATTERNS:
        if match := re.fullmatch(rf"(?:{pattern})(.+)", clause, re.IGNORECASE):
            return key, match[1]

    if match := re.fullmatch(r"chuyển\s+(?:sang|đến|tới|về|qua|ra|vào)\s+(.+)", clause, re.IGNORECASE):
        value = match[1]
        if profession := re.fullmatch(r"(?:làm|nghề)\s+(.+)", value, re.IGNORECASE):
            return "profession", profession[1]
        if previous_field in {"location", "profession"}:
            return previous_field, value
        if find_known_locations(value) or value[0].isupper():
            return "location", value
    return None


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract current profile facts from Vietnamese assertions."""
    updates: dict[str, str] = {}
    corrected_field = None
    for sentence in split_sentences(message):
        previous_field, corrected_field = corrected_field, None
        bare = normalize_text(sentence).rstrip(" !.")
        if bare.endswith("?") or _QUESTION.search(bare) or re.search(r"\bnếu\b", bare, re.IGNORECASE):
            continue

        # Discard the claim attached to a joke or temporary visit.
        if noise := _NOISE.search(bare):
            continuation = re.split(r"[,;]|\s+nhưng\s+", bare[noise.end():], maxsplit=1)
            if len(continuation) == 1:
                continue
            bare = continuation[1]

        for clause in _CLAUSE_BREAK.split(bare):
            clause = re.sub(
                r"^.*?\b(?:đính chính|sửa lại)\b[^:]*:\s*", "", clause.strip(" ,.;!"),
                flags=re.IGNORECASE,
            )
            if negation := re.fullmatch(r"không còn\s+(.+)", _PREFIX.sub("", clause), re.IGNORECASE):
                assertion = _profile_assertion(negation[1], None)
                corrected_field = assertion[0] if assertion else None
                continue
            if re.match(r"(?:đừng|nếu|lúc đầu|trước (?:đây|kia)|hồi trước)\b", clause, re.IGNORECASE):
                continue
            assertion = _profile_assertion(clause, corrected_field or previous_field)
            if assertion is None:
                continue
            key, value = assertion
            if key != "response_style":
                value = _VALUE_TAIL.split(value, maxsplit=1)[0]
            if key == "location":
                value = value.partition(",")[0]
            value = value.strip(' ,.;!:"“”')
            if key == "location":
                known = find_known_locations(value)
                if known and known[0][1] == 0:
                    value = known[0][0]
            if value and not re.match(r"(?:đó|đây|kia|gì|đâu|việc|không|tin này|kiểu này|cách này)\b", value, re.IGNORECASE):
                if key in _CUMULATIVE_FIELDS:
                    if re.fullmatch(r"(?:tin|kiểu|cách) .+ này", value, re.IGNORECASE):
                        continue
                    value = _merge_preference(updates.get(key, ""), value)
                updates[key] = value
                corrected_field = previous_field = None
    return updates


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Summarize history with current facts and short contextual highlights."""
    return _merge_summary("", messages, max_items)


def _merge_summary(previous: str, messages: list[dict[str, str]], max_items: int = 6) -> str:
    facts = _read_facts(previous)
    highlights = [line for line in previous.splitlines() if line.startswith("> ")]
    for message in messages:
        updates = extract_profile_updates(message["content"]) if message["role"] == "user" else {}
        if updates:
            facts.update({key: value[:160] for key, value in updates.items()})
        elif sentences := split_sentences(message["content"]):
            highlight = "> " + sentences[0][:72].rstrip()
            if highlight in highlights:
                highlights.remove(highlight)
            highlights.append(highlight)

    selected = []
    budget = 240
    for highlight in reversed(highlights):
        if len(selected) >= max_items or len(highlight) + 1 > budget:
            break
        selected.append(highlight)
        budget -= len(highlight) + 1
    return "\n".join([*_fact_lines(facts), *reversed(selected)])


class _ThreadContext(TypedDict):
    messages: list[dict[str, str]]
    summary: str
    compactions: int


@dataclass
class CompactMemoryManager:
    """Retain recent turns and compact older history per thread."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = cast(_ThreadContext, self.state.setdefault(thread_id, self._empty_context()))
        messages = thread["messages"]
        messages.append({"role": role, "content": content})
        split_at = len(messages) - max(0, self.keep_messages)
        if split_at <= 0:
            return
        tokens = estimate_tokens(thread["summary"]) + sum(estimate_tokens(m["content"]) for m in messages)
        if tokens > self.threshold_tokens:
            thread["summary"] = _merge_summary(thread["summary"], messages[:split_at])
            thread["messages"] = messages[split_at:]
            thread["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        thread = cast(_ThreadContext, self.state.get(thread_id, self._empty_context()))
        return {**thread, "messages": [message.copy() for message in thread["messages"]]}

    def compaction_count(self, thread_id: str) -> int:
        return cast(int, self.state.get(thread_id, {}).get("compactions", 0))

    @staticmethod
    def _empty_context() -> dict[str, object]:
        return {"messages": [], "summary": "", "compactions": 0}
