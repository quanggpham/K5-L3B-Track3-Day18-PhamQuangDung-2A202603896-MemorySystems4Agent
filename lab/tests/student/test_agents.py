from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config
from memory_store import CompactMemoryManager, UserProfileStore, extract_profile_updates


def make_config(tmp_path: Path) -> LabConfig:
    state_dir = tmp_path / "state"
    repo_root = Path(__file__).resolve().parents[3]
    # load_config creates its state directory before returning the config.
    with patch.dict(os.environ, {"LAB_STATE_DIR": str(state_dir)}):
        base = load_config(repo_root)
    return replace(
        base,
        state_dir=state_dir,
        live_mode=False,
        compact_threshold_tokens=120,
        compact_keep_messages=2,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("first") == ""
    assert store.file_size("first") == 0

    content = "# Hồ sơ\nĐọc sách lúc sáng. Đọc sách lúc tối.\n"
    path = store.write_text("first", content)
    assert path == store.path_for("first")
    assert path.name == "User.md" and path.is_file()
    assert path.parent.is_dir()
    assert store.read_text("first") == content
    assert store.file_size("first") == len(content.encode("utf-8"))

    assert store.edit_text("first", "Đọc sách", "Đi bộ") is True
    edited = "# Hồ sơ\nĐi bộ lúc sáng. Đọc sách lúc tối.\n"
    assert store.read_text("first") == edited
    assert store.edit_text("first", "Không có trong hồ sơ", "Thay thế") is False
    assert store.read_text("first") == edited

    assert store.read_text("second") == ""
    second_path = store.write_text("second", "# Hồ sơ riêng\n")
    assert second_path != path
    assert store.read_text("second") == "# Hồ sơ riêng\n"
    assert store.read_text("first") == edited

    for unsafe_id in ("../../outside", "C:/outside"):
        try:
            candidate = store.path_for(unsafe_id)
        except ValueError:
            continue
        assert candidate.resolve().is_relative_to(store.root_dir.resolve())


def test_compact_trigger(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    memory = CompactMemoryManager(cfg.compact_threshold_tokens, cfg.compact_keep_messages)
    memory.append("long", "user", "Tên mình là Trần Minh Tuấn.")
    recent = []
    for turn in range(8):
        recent = [
            {"role": "user", "content": f"Ghi chú số {turn}. " + "Bản tin có nhiều đoạn để xem lại. " * 18},
            {"role": "assistant", "content": f"Đã nhận bản tin số {turn}."},
        ]
        for message in recent:
            memory.append("long", message["role"], message["content"])

    context = memory.context("long")
    assert memory.compaction_count("long") > 1
    assert context["summary"] and "Trần Minh Tuấn" in context["summary"]
    assert context["messages"] == recent

    memory.append("short", "user", "Chào bạn.")
    assert memory.compaction_count("short") == 0
    assert memory.context("short") == {
        "messages": [{"role": "user", "content": "Chào bạn."}],
        "summary": "",
        "compactions": 0,
    }


def test_cross_session_recall(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    user_id = "vy"
    introduction = "Tên mình là Lê Thảo Vy. Mình sống ở Đà Lạt. Mình làm data engineer."
    question = "Tên, nơi ở và nghề nghiệp của mình là gì?"
    facts = ("Lê Thảo Vy", "Đà Lạt", "data engineer")

    baseline.reply(user_id, "first", introduction)
    same_thread = baseline.reply(user_id, "first", question)["response"]
    new_thread = baseline.reply(user_id, "second", question)["response"]
    assert all(fact in same_thread for fact in facts)
    assert all(fact not in new_thread for fact in facts)
    assert baseline.memory_file_size(user_id) == 0
    assert not list(cfg.state_dir.rglob("User.md"))

    advanced = AdvancedAgent(cfg, force_offline=True)
    advanced.reply(user_id, "first", introduction)
    path = advanced.profile_store.path_for(user_id)
    profile = path.read_text(encoding="utf-8")
    assert all(fact in profile for fact in facts)

    fresh = AdvancedAgent(cfg, force_offline=True)
    recalled = fresh.reply(user_id, "second", question)["response"]
    assert all(fact in recalled for fact in facts)


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    advanced = AdvancedAgent(cfg, force_offline=True)
    for turn in range(24):
        message = f"Bản tin thử nghiệm số {turn}. " + "Nhóm ghi nhận kết quả của từng giai đoạn. " * 20
        baseline.reply("reader", "long", message)
        advanced.reply("reader", "long", message)

    assert advanced.compaction_count("long") > 0
    assert baseline.compaction_count("long") == 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")


def test_correction_noise_and_shared_thread_isolation(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    agent = AdvancedAgent(cfg, force_offline=True)
    agent.reply("first", "shared", "Mình sống ở Cần Thơ. Mình làm kỹ sư dữ liệu.")
    assert agent.profile_store.read_facts("first")["location"] == "Cần Thơ"
    agent.reply("first", "shared", "Đính chính: mình không còn sống ở Cần Thơ nữa, giờ mình sống ở Quy Nhơn.")
    corrected = {"location": "Quy Nhơn", "profession": "kỹ sư dữ liệu"}
    assert agent.profile_store.read_facts("first") == corrected

    for noise in (
        "Vũng Tàu chỉ là nơi đi họp. Mình ở Vũng Tàu chỉ để đi họp.",
        "CEO chỉ là câu đùa. Mình làm CEO chỉ là câu đùa.",
        "Mình có đang sống ở Cần Thơ không?",
    ):
        agent.reply("first", "shared", noise)
        assert agent.profile_store.read_facts("first") == corrected

    question = "Nơi ở và nghề nghiệp của mình là gì?"
    unknown = agent.reply("second", "shared", question)
    fresh = AdvancedAgent(cfg, force_offline=True)
    # The reply and prompt size must match a second user with an empty history.
    assert unknown == fresh.reply("second", "shared", question)
    assert agent.profile_store.read_facts("second") == {}

    agent.reply("second", "shared", "Mình sống ở Hải Phòng. Mình làm kiến trúc sư.")
    for user_id, own_facts, other_facts in (
        ("first", ("Quy Nhơn", "kỹ sư dữ liệu"), ("Hải Phòng", "kiến trúc sư", "Cần Thơ", "Vũng Tàu", "CEO")),
        ("second", ("Hải Phòng", "kiến trúc sư"), ("Quy Nhơn", "kỹ sư dữ liệu")),
    ):
        response = agent.reply(user_id, "shared", question)["response"]
        assert all(fact in response for fact in own_facts)
        assert all(fact not in response for fact in other_facts)
    assert agent.profile_store.read_facts("first") == corrected
    assert agent.profile_store.read_facts("second") == {"location": "Hải Phòng", "profession": "kiến trúc sư"}


def test_location_extraction_regression(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("resident", "shared", "Mình sống ở Huế. Mình muốn trả lời ngắn gọn.")
    original = {"location": "Huế", "response_style": "ngắn gọn"}
    assert agent.profile_store.read_facts("resident") == original

    work_context = "Ở công việc MLOps hiện tại, team thường ghi log rất nhiều."
    assert "location" not in extract_profile_updates(work_context)
    agent.reply("resident", "shared", work_context)
    assert agent.profile_store.read_facts("resident") == original

    correction = "Bạn nhớ là nơi ở đã cập nhật từ Huế sang Đà Nẵng, còn các preference khác vẫn giữ."
    assert extract_profile_updates(correction)["location"] == "Đà Nẵng"
    agent.reply("resident", "shared", correction)
    assert agent.profile_store.read_facts("resident") == {**original, "location": "Đà Nẵng"}
