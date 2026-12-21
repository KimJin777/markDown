"""AI로 문서 다듬기(#12) — 사용자가 넣은 Claude API 열쇠로 글을 고친다."""

from __future__ import annotations

import anthropic

MODEL = "claude-opus-5-5"
DEFAULT_ASK = "맞춤법·띄어쓰기를 고치고 문장을 자연스럽게 다듬어 주세요."
SYSTEM = (
    "You edit Korean Markdown documents. Apply the user's request to the document and "
    "return only the full revised Markdown, with no preface, notes or code fences around it. "
    "Keep the meaning, the structure and all Markdown syntax (headings, lists, tables, links, "
    "images, HTML tags) unless the request asks to change them."
)


class AiError(Exception):
    """사용자에게 그대로 보여 줄 오류."""


def polish(api_key: str, text: str, ask: str) -> str:
    client = anthropic.Anthropic(api_key=api_key)
    try:
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=SYSTEM,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": f"<request>\n{ask}\n</request>\n\n<document>\n{text}\n</document>"}],
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AiError("API 키가 맞지 않습니다. [편집 → AI API 키 넣기]에서 다시 넣어 주세요.") from None
    except anthropic.PermissionDeniedError:
        raise AiError("이 API 키로는 쓸 수 없습니다(권한 없음).") from None
    except anthropic.RateLimitError:
        raise AiError("요청이 너무 많습니다. 잠시 뒤 다시 해 주세요.") from None
    except anthropic.APIStatusError as e:
        raise AiError(f"AI 서버 오류 ({e.status_code}): {e.message}") from None
    except anthropic.APIConnectionError:
        raise AiError("AI 서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None
    if msg.stop_reason == "refusal":
        raise AiError("AI가 이 글을 다듬지 않겠다고 했습니다.")
    if msg.stop_reason == "max_tokens":
        raise AiError("글이 너무 길어 끝까지 다듬지 못했습니다. 일부를 선택해서 다듬어 주세요.")
    out = "".join(b.text for b in msg.content if b.type == "text").strip("\n")
    if not out:
        raise AiError("AI가 빈 답을 보냈습니다.")
    return out
