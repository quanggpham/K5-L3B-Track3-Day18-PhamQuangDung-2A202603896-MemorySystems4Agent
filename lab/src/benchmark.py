from __future__ import annotations

import json
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Read UTF-8 JSON conversations from disk."""

    return json.loads(path.read_text(encoding="utf-8"))


def _fact_hits(normalized_answer: str, expected: list[str]) -> int:
    return sum(unicodedata.normalize("NFC", item).casefold() in normalized_answer for item in expected)


def recall_points(answer: str, expected: list[str]) -> float:
    """Score full, partial, and missing recall as 1, 0.5, and 0."""

    hits = _fact_hits(unicodedata.normalize("NFC", answer).casefold(), expected)
    if not hits:
        return 0.0
    return 1.0 if hits == len(expected) else 0.5


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Score offline answers with a deterministic heuristic from 0 to 5.

    Strip surrounding whitespace. An empty result scores 0.0. Count expected
    substrings after NFC normalization and casefolding. Fact coverage scores
    3.5 * hits / len(expected), or 1.5 when expected is empty. Conciseness and
    readability add 1.0 for a stripped length of 12 through 600 characters
    inclusive, or 0.5 otherwise. Directness adds 0.5 when the normalized answer
    contains neither "chưa có thông tin" nor "không biết" and either hits > 0
    or expected is empty. Clamp the sum to [0.0, 5.0] and round to two decimals.
    """

    cleaned = answer.strip()
    if not cleaned:
        return 0.0
    normalized = unicodedata.normalize("NFC", cleaned).casefold()
    hits = _fact_hits(normalized, expected)
    score = 3.5 * (hits / len(expected)) if expected else 1.5
    score += 1.0 if 12 <= len(cleaned) <= 600 else 0.5
    if (hits or not expected) and not any(
        phrase in normalized for phrase in ("chưa có thông tin", "không biết")
    ):
        score += 0.5
    return round(max(0.0, min(5.0, score)), 2)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Train and score one agent using a fresh thread for each recall question."""

    user_ids = dict.fromkeys(conversation["user_id"] for conversation in conversations)
    before_mem = {uid: agent.memory_file_size(uid) for uid in user_ids}
    run_id = uuid4().hex
    thread_ids = []
    recall_total = quality_total = 0.0
    recall_count = 0
    for index, conversation in enumerate(conversations):
        user_id = conversation["user_id"]
        training_id = f"{run_id}-{index}-train"
        thread_ids.append(training_id)
        for turn in conversation["turns"]:
            agent.reply(user_id, training_id, turn)
        for question_index, item in enumerate(conversation["recall_questions"]):
            recall_id = f"{run_id}-{index}-recall-{question_index}"
            thread_ids.append(recall_id)
            answer = agent.reply(user_id, recall_id, item["question"])["response"]
            expected = item["expected_contains"]
            recall_total += recall_points(answer, expected)
            quality_total += heuristic_quality(answer, expected)
            recall_count += 1

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(tid) for tid in thread_ids),
        prompt_tokens_processed=sum(agent.prompt_token_usage(tid) for tid in thread_ids),
        recall_score=recall_total / recall_count if recall_count else 0.0,
        response_quality=quality_total / recall_count if recall_count else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(uid) - before_mem[uid] for uid in user_ids),
        compactions=sum(agent.compaction_count(tid) for tid in thread_ids),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """Render benchmark results as a Markdown table."""

    lines = [
        "| Agent | Agent tokens only | Prompt tokens processed | Cross-session recall | "
        "Response quality | Memory growth (bytes) | Compactions |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            f"| {row.agent_name} | {row.agent_tokens_only} | {row.prompt_tokens_processed} | "
            f"{row.recall_score:.2f} | {row.response_quality:.2f} | "
            f"{row.memory_growth_bytes} | {row.compactions} |"
        )
    return "\n".join(lines)


def main() -> None:
    """Run both offline benchmark suites with isolated profile state."""

    config = load_config(Path(__file__).resolve().parents[2])
    suites = (
        ("Standard", "conversations.json"),
        ("Long-Context Stress", "advanced_long_context.json"),
    )
    for title, filename in suites:
        conversations = load_conversations(config.data_dir / filename)
        conversation_count = len(conversations)
        conversation_label = "conversation" if conversation_count == 1 else "conversations"
        turns = sum(len(conversation["turns"]) for conversation in conversations)
        questions = sum(len(conversation["recall_questions"]) for conversation in conversations)
        with tempfile.TemporaryDirectory() as tmp_dir:
            suite_config = replace(config, state_dir=Path(tmp_dir))
            baseline = BaselineAgent(suite_config, force_offline=True)
            advanced = AdvancedAgent(suite_config, force_offline=True)
            baseline_row = run_agent_benchmark("Baseline", baseline, conversations, suite_config)
            advanced_row = run_agent_benchmark("Advanced", advanced, conversations, suite_config)
        print(f"## {title} ({conversation_count} {conversation_label}, {turns} turns, {questions} recall questions)")
        print()
        print(format_rows([baseline_row, advanced_row]))
        print()


if __name__ == "__main__":
    main()
