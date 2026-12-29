import json
import logging

import groq
import httpx
import pytest

from src.config import load_settings
from src.query import llm as llm_module
from src.query.llm import GroqLLM, LLMUnavailableError

QUESTION = "a private question"


def make_llm(respond):
    """A real Groq client whose network is replaced by respond."""
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return respond(request)

    http = httpx.Client(transport=httpx.MockTransport(handle))
    client = groq.Groq(api_key="test", max_retries=0, http_client=http)
    return GroqLLM(client, load_settings()), requests


def reply(content="Hello", finish="stop"):
    message = {"role": "assistant", "content": content}
    return httpx.Response(
        200,
        json={
            "id": "1",
            "object": "chat.completion",
            "created": 1,
            "model": "m",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        },
        headers={"x-ratelimit-remaining-requests": "42"},
    )


def test_reply_and_request(caplog):
    llm, requests = make_llm(lambda request: reply())

    with caplog.at_level(logging.DEBUG):
        assert llm.complete("system", QUESTION) == "Hello"
    assert requests[0]["model"] == "openai/gpt-oss-120b"
    assert requests[0]["temperature"] == 0
    assert requests[0]["reasoning_effort"] == "low"
    assert requests[0]["include_reasoning"] is False
    assert "response_format" not in requests[0]
    assert "tokens=7" in caplog.text and "requests_left_today=42" in caplog.text
    assert QUESTION not in caplog.text


def test_schema_is_strict():
    llm, requests = make_llm(lambda request: reply("{}"))
    llm.complete("system", QUESTION, {"type": "object"})

    assert requests[0]["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize("response", [reply("The exit", "length"), reply(""), reply(None)])
def test_cut_off_or_empty_reply_is_empty(response):
    assert make_llm(lambda request: response)[0].complete("system", QUESTION) == ""


def test_rate_limit_pauses_calls_until_retry_after(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(llm_module.time, "monotonic", lambda: now[0])
    responses = [httpx.Response(429, headers={"retry-after": "30"}, json={}), reply()]
    llm, requests = make_llm(lambda request: responses.pop(0))

    for _ in range(2):
        with pytest.raises(LLMUnavailableError):
            llm.complete("system", QUESTION)
        now[0] += 29
        assert len(requests) == 1  # neither retried nor called while waiting
    assert llm.complete("system", QUESTION) == "Hello"


def fail(error):
    def respond(request):
        raise error

    return respond


@pytest.mark.parametrize(
    "respond",
    [
        fail(httpx.ReadTimeout("slow")),
        fail(httpx.ConnectError("down")),
        lambda request: httpx.Response(401, json={}),
        lambda request: httpx.Response(400, json={"error": {"message": QUESTION}}),
        lambda request: httpx.Response(503, json={}),
    ],
)
def test_failures_are_reported_once_without_the_question(respond, caplog):
    llm, requests = make_llm(respond)

    with caplog.at_level(logging.DEBUG), pytest.raises(LLMUnavailableError):
        llm.complete("system", QUESTION)
    assert len(requests) == 1
    assert "llm call failed" in caplog.text and QUESTION not in caplog.text


def test_missing_key_means_no_llm(monkeypatch):
    monkeypatch.setattr(llm_module, "load_dotenv", lambda path: None)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert GroqLLM.from_environment(load_settings()) is None
