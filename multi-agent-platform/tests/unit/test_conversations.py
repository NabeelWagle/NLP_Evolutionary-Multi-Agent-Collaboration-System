"""Independent chats preserve legacy data, context, files, approvals and persisted history."""
import threading

import pytest

pytest.importorskip("gradio")

from mas_platform.app import build_platform
from mas_platform.core.runlog import append_run, runs_path
from mas_platform.llm import MockLLMClient
from mas_platform.ui.conversations import ConversationStore, LEGACY
from mas_platform.ui.web import TeamSessions, build_ui


@pytest.fixture
def sessions(settings):
    def build(human=None, team="general", **kwargs):
        config = kwargs.get("settings", settings).model_copy(deep=True)
        config.human.clarify_direct = False
        return build_platform(settings=config, human=human, llm=MockLLMClient())
    return TeamSessions(build=build)


def callbacks(demo):
    return {fn.fn.__name__: fn.fn for fn in demo.fns.values() if fn.fn}


def test_legacy_data_stays_in_place_and_chats_reload(sessions):
    old, _ = sessions.get("general")
    old.bus.post("group:main", "human", "The original conversation")
    old.sandbox.resolve("coder", "old.txt").write_text("keep me")
    log = old.settings.runtime_path / "logs" / "messages.jsonl"
    before = log.read_bytes()
    store = sessions.conversations("general")
    store.touch(LEGACY, "The original conversation")
    cid = sessions.create("general")
    new, _ = sessions.get("general", cid)
    assert not new.bus.history("group:main")
    assert not new.team_files()
    assert new.settings.runtime_path != old.settings.runtime_path
    new.bus.post("group:main", "human", "An independent conversation")
    new.sandbox.resolve("coder", "new.txt").write_text("new file")
    store.touch(cid, "An independent conversation")
    assert log.read_bytes() == before
    assert old.sandbox.resolve("coder", "old.txt").read_text() == "keep me"
    assert not old.sandbox.resolve("coder", "new.txt").exists()
    assert not new.sandbox.resolve("coder", "old.txt").exists()
    assert not new.registry.get("coder").memory.all()

    restarted = TeamSessions(build=sessions._build)
    reopened, _ = restarted.get("general", cid)
    assert [m.content for m in reopened.bus.history("group:main")] == ["An independent conversation"]
    assert reopened.sandbox.resolve("coder", "new.txt").read_text() == "new file"
    assert restarted.conversations("general").resolve(None) == cid
    assert {r["title"] for r in restarted.conversations("general").all()} == {
        "The original conversation", "An independent conversation"}


def test_legacy_migration_reads_title_without_rewriting_messages(tmp_path):
    root = tmp_path / "runtime"
    (root / "logs").mkdir(parents=True)
    log = root / "logs" / "messages.jsonl"
    log.write_text('{"sender":"human","content":"Original question","ts":12}\ninvalid\n[]\n')
    before = log.read_bytes()
    store = ConversationStore(root)
    assert store.all()[0]["title"] == "Original question"
    assert store.runtime(LEGACY) == root
    assert log.read_bytes() == before
    cid = store.create()
    store.touch(cid, "New question")
    store.touch(cid, "A follow-up must not replace the title")
    assert ConversationStore(root).all()[0]["title"] == "New question"
    with pytest.raises(ValueError):
        store.runtime("../outside")
    with pytest.raises(ValueError):
        store.runtime("chat_" + "f" * 32)  # a well-formed but unregistered ID
    target = store.runtime(cid)
    target.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        store.runtime(cid)


def test_followup_context_does_not_cross_conversations(sessions):
    old, _ = sessions.get("general")
    old.bus.post("group:main", "human", "OLD_ONLY_SECRET_MARKER")
    old.sandbox.resolve("coder", "legacy-only.txt").write_text("old artifact")
    cid = sessions.create("general")
    new, _ = sessions.get("general", cid)
    histories = []
    for platform in (old, new):
        platform.router.route = lambda text, history: (histories.append(history) or ("coder", text))
    new.handle_group_message("NEW_ONLY_MARKER")
    new.handle_group_message("Continue the new discussion")
    old.handle_group_message("Continue the original discussion")
    assert histories[0] == ""
    assert "NEW_ONLY_MARKER" in histories[1] and "OLD_ONLY_SECRET_MARKER" not in histories[1]
    assert "OLD_ONLY_SECRET_MARKER" in histories[2] and "NEW_ONLY_MARKER" not in histories[2]
    assert "legacy-only.txt" not in new.team_files()


def test_clear_starts_real_chat_and_keeps_old_history(sessions):
    old, _ = sessions.get("general")
    old.bus.post("group:main", "human", "A previous question")
    old.sandbox.resolve("coder", "old.txt").write_text("old file")
    append_run(runs_path(old.settings.runtime_path), {
        "run_id": "old_run", "goal": "A previous question", "kind": "direct", "success": True})
    demo = build_ui(sessions)
    try:
        fns = callbacks(demo)
        values = fns["new_conversation"]("general")
        cid = values[0]["value"]
        assert cid != LEGACY and values[2] == []  # newly selected chat is empty
        assert len(values) == len(next(f.outputs for f in demo.fns.values()
                                       if f.fn and f.fn.__name__ == "new_conversation"))
        fresh = fns["refresh"]("general", "Group chat", -1, cid)
        assert fresh[0] == []   # a timer refresh cannot resurrect the old conversation
        # A browser reload must read the current index, not just the server's original UI defaults.
        loaded = fns["open_latest_chat"]("general")
        assert loaded[0]["value"] == cid and loaded[-1] == cid
        assert {value for _, value in loaded[0]["choices"]} == {LEGACY, cid}
        assert fns["files_view"]("general", cid)[0]["choices"] == []
        assert fns["results_view"]("general", "all", "all", None, cid)[2] == []
        restored = fns["select_conversation"]("general", LEGACY)
        assert any("A previous question" in m["content"] for m in restored[2])
        assert fns["files_view"]("general", LEGACY)[0]["choices"] == ["coder/old.txt"]
        assert len(fns["results_view"]("general", "all", "all", None, LEGACY)[2]) == 1
        clear_bindings = [dep for dep in demo.config["dependencies"]
                          if any(event == "clear" for _, event in dep["targets"])]
        assert any(demo.fns[dep["id"]].fn.__name__ == "new_conversation" for dep in clear_bindings)
    finally:
        demo.close()


def test_busy_and_approval_are_scoped_to_the_selected_chat(sessions):
    old, human = sessions.get("general")
    cid = sessions.create("general")
    new, new_human = sessions.get("general", cid)
    human.pending = {"id": "old-approval", "kind": "approve", "agent": "coder", "text": "Delete?",
                     "event": threading.Event(), "answer": None}
    assert sessions.try_start("general", "Old task", "group:main", LEGACY)
    assert sessions.try_start("general", "New task", "group:main", cid)
    assert not sessions.try_start("general", "Duplicate task", "group:main", cid)
    demo = build_ui(sessions)
    try:
        fns = callbacks(demo)
        assert fns["refresh"]("general", "Group chat", -1, cid)[3]["visible"] is False
        fns["approve"]("general", "old-approval", cid)
        assert human.pending["answer"] is None and new_human.pending is None
        fns["deny"]("general", "old-approval", LEGACY)
        assert human.pending["answer"] is False
        assert fns["refresh"]("general", "Group chat", -1, LEGACY)[3]["visible"] is True
    finally:
        sessions.finish("general", LEGACY)
        sessions.finish("general", cid)
        demo.close()
