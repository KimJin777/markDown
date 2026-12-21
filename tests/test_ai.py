from types import SimpleNamespace

import anthropic
import pytest

from mdeditor import ai


class FakeStream:
    def __init__(self, msg, kw):
        self.msg, self.kw = msg, kw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


def fake_client(monkeypatch, msg, seen):
    def stream(**kw):
        seen.update(kw)
        return FakeStream(msg, kw)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key: seen.setdefault("key", api_key) and client)


def msg(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])


def test_polish_returns_text_and_sends_key(monkeypatch):
    seen = {}
    fake_client(monkeypatch, msg("고친 글\n"), seen)
    assert ai.polish("sk-test", "고칠 글", "다듬어") == "고친 글"
    assert seen["key"] == "sk-test"
    assert seen["model"] == ai.MODEL
    assert "고칠 글" in seen["messages"][0]["content"] and "다듬어" in seen["messages"][0]["content"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_polish_stop_reasons_raise(monkeypatch, stop):
    fake_client(monkeypatch, msg("x", stop), {})
    with pytest.raises(ai.AiError):
        ai.polish("k", "t", "a")
