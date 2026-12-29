"""Where a voice reply goes: as a linked reply in the session's own chat, else (no chat,
or Telegram refused it) to the group chat with a caption saying what it answers."""

import pytest

pygame = pytest.importorskip("pygame")
pytest.importorskip("ffpyplayer")

from test_viewer_video import make_app, viewer_mod  # noqa: F401,E402

GROUP = "-5325249311"


class Calls(list):
    """The send attempts, plus `refuse`: chat ids whose sends fail."""
    def __init__(self):
        super().__init__()
        self.refuse = set()


@pytest.fixture
def sent(viewer_mod, monkeypatch):
    """Every send attempt; the ones listed in `refuse` (chat ids) fail."""
    calls = Calls()

    async def fake_send(bot_token, chat_id, voice_path, reply_to_message_id=None, caption=None):
        calls.append({"chat": str(chat_id), "reply_to": reply_to_message_id, "caption": caption})
        return None if str(chat_id) in calls.refuse else 1000 + len(calls)

    monkeypatch.setattr(viewer_mod, "_send_voice_note_async", fake_send)
    monkeypatch.setattr(viewer_mod, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(viewer_mod, "TELEGRAM_GROUP_CHAT_ID", GROUP)
    return calls


def on_screen(app, chat, msg, sender="Sophia", type_="PHOTO", created="2026-12-24 18:22:59"):
    app.current_session = {"id": 38, "sender_id": sender, "type": type_, "created_at": created}
    app.current_telegram_chat_id = chat
    app.current_telegram_msg_id = msg


def test_a_linked_reply_in_the_sessions_own_chat(make_app, sent):
    app, _, _ = make_app()
    on_screen(app, 5643212104, 18)
    assert app.send_voice_reply("/tmp/r.ogg")
    assert sent == [{"chat": "5643212104", "reply_to": 18, "caption": None}], "no fallback needed"


def test_a_photo_from_the_web_goes_to_the_group_with_a_caption(make_app, sent):
    app, _, _ = make_app()
    on_screen(app, 0, 0, sender="Web")
    assert app.send_voice_reply("/tmp/r.ogg")
    assert sent == [{"chat": GROUP, "reply_to": None,
                     "caption": "🎙️ Voice reply from the frame to a photo uploaded from the web (2026-12-24)."}]


def test_refused_in_its_chat_it_falls_back_to_the_group(make_app, sent):
    app, _, _ = make_app()
    on_screen(app, 5643212104, 14, sender="Jon", type_="VIDEO")
    sent.refuse.add("5643212104")
    assert app.send_voice_reply("/tmp/r.ogg")
    assert [c["chat"] for c in sent] == ["5643212104", GROUP]
    assert sent[1]["caption"] == "🎙️ Voice reply from the frame to Jon's video (2026-12-24)."


def test_from_the_group_itself_no_second_try_there(make_app, sent):
    app, _, _ = make_app()
    on_screen(app, int(GROUP), 77)
    sent.refuse.add(GROUP)
    assert not app.send_voice_reply("/tmp/r.ogg")
    assert len(sent) == 1, "the group was the first target already"


def test_nowhere_to_send(make_app, sent, viewer_mod, monkeypatch):
    monkeypatch.setattr(viewer_mod, "TELEGRAM_GROUP_CHAT_ID", "")
    app, _, _ = make_app()
    on_screen(app, 0, 0, sender="Web")
    assert not app.send_voice_reply("/tmp/r.ogg") and sent == []


def test_a_deleted_original_message_still_gets_the_note(viewer_mod, monkeypatch):
    """The send itself asks Telegram to deliver even if the replied-to message is gone."""
    import asyncio

    seen = {}

    class FakeBot:
        def __init__(self, token):
            pass

        async def send_voice(self, **kw):
            seen.update(kw)

            class Msg:
                message_id = 5
            return Msg()

    import telegram
    monkeypatch.setattr(telegram, "Bot", FakeBot)
    voice = viewer_mod.PROJECT_ROOT / "tests" / "test_viewer_voice_reply.py"   # any readable file
    mid = asyncio.run(viewer_mod._send_voice_note_async("123:abc", 42, str(voice), reply_to_message_id=14))
    assert mid == 5 and seen["reply_parameters"].message_id == 14
    assert seen["reply_parameters"].allow_sending_without_reply is True
