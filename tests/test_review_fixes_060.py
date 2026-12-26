from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx2
import pytest
from fastmcp.exceptions import ToolError

from deepseek_scout_mcp import server
from mcp_harness import McpStdioClient, StubReply, tool_result, tool_text
from mcp_harness import _FakeUpstream as FakeUpstream


MIN_FETCH_LENGTH = 20_000


def make_response(
    status_code: int,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> server._HTTPResponse:
    return server._HTTPResponse(
        status_code,
        {key.lower(): value for key, value in (headers or {}).items()},
        json.dumps(payload).encode("utf-8"),
    )


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def python_index_at_utf16_offset(text: str, offset: int) -> int:
    used = 0
    for index, char in enumerate(text):
        if used >= offset:
            return index
        used += 2 if ord(char) > 0xFFFF else 1
    return len(text)


def pagination_offset(text: str) -> int:
    marker = "start_index="
    start = text.index(marker) + len(marker)
    end = start
    while end < len(text) and text[end].isdigit():
        end += 1
    assert end > start
    return int(text[start:end])


def test_060_fetch_schema_and_runtime_require_minimum_max_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        client.initialize()
        tools = {tool["name"]: tool for tool in client.list_tools()}
        schema = tools["deepseek_fetch"]["inputSchema"]["properties"]["max_length"]
        assert schema["minimum"] == MIN_FETCH_LENGTH
        assert schema["maximum"] == 1_000_000
        assert schema["default"] == 200_000
        start_schema = tools["deepseek_fetch"]["inputSchema"]["properties"]["start_index"]
        assert start_schema["maximum"] == 16_777_216 == server.MAX_RESPONSE_BYTES
        assert server.FETCH_MAX_START_INDEX == 16_777_216

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    async def fake_post(*args: Any, **kwargs: Any) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        return make_response(200, {"content": "body"})

    monkeypatch.setattr(server, "_post_once", fake_post)
    for invalid in (1, 120, MIN_FETCH_LENGTH - 1):
        with pytest.raises(ToolError):
            asyncio.run(
                server.deepseek_fetch(
                    "https://example.com/tiny", max_length=invalid
                )
            )
    assert calls == 0


def test_060_fetch_minimum_budget_preserves_notice_url_body_and_pagination() -> None:
    long_url = "https://example.com/" + "😀" * 8172
    assert len(long_url) == 8192
    long_title = "😀" * 1000
    content = "BODY_START" + "X" * 60_000
    text = server._format_compact_fetch(
        long_url,
        {"title": long_title, "content": content},
        max_length=MIN_FETCH_LENGTH,
        start_index=0,
    )

    assert utf16_units(text) <= MIN_FETCH_LENGTH
    assert text.startswith(server.EXTERNAL_WEB_CONTENT_NOTICE)
    assert text.index(server.EXTERNAL_WEB_CONTENT_NOTICE) < text.index("Fetched ")
    assert long_url in text
    assert "Title: " in text
    assert "BODY_START" in text
    assert "Content truncated" in text
    offset = pagination_offset(text)
    assert 0 < offset < utf16_units(content)


def test_060_fetch_utf16_pagination_and_offsets_inside_surrogate_pair() -> None:
    content = "😀" * 13_000
    first = server._format_compact_fetch(
        "https://example.com/emoji",
        {"title": "Emoji", "content": content},
        max_length=MIN_FETCH_LENGTH,
        start_index=0,
    )
    assert utf16_units(first) <= MIN_FETCH_LENGTH
    assert first.startswith(server.EXTERNAL_WEB_CONTENT_NOTICE)
    next_offset = pagination_offset(first)
    assert next_offset % 2 == 0 and 0 < next_offset < 26_000

    second = server._format_compact_fetch(
        "https://example.com/emoji",
        {"title": "Emoji", "content": content},
        max_length=MIN_FETCH_LENGTH,
        start_index=next_offset,
    )
    assert utf16_units(second) <= MIN_FETCH_LENGTH
    assert "Content truncated" not in second
    body_start = content
    python_index = python_index_at_utf16_offset(body_start, next_offset)
    assert content[python_index:] in second

    inside_pair = server._format_compact_fetch(
        "https://example.com/emoji",
        {"title": "Emoji", "content": content},
        max_length=MIN_FETCH_LENGTH,
        start_index=next_offset - 1,
    )
    assert inside_pair == second

    past_end = server._format_compact_fetch(
        "https://example.com/emoji",
        {"content": "😀"},
        max_length=MIN_FETCH_LENGTH,
        start_index=1,
    )
    assert "start_index 2" in past_end
    assert "2 UTF-16 code units" in past_end and "past the end" in past_end


def test_060_fetch_past_end_and_header_notice_order() -> None:
    text = server._format_compact_fetch(
        "https://example.com/short",
        {"title": "Short", "content": "Hello"},
        max_length=MIN_FETCH_LENGTH,
        start_index=0,
    )
    assert text.index(server.EXTERNAL_WEB_CONTENT_NOTICE) < text.index("Title: Short")
    assert text.index(server.EXTERNAL_WEB_CONTENT_NOTICE) < text.index("Fetched ")

    empty = server._format_compact_fetch(
        "https://example.com/empty",
        {"content": ""},
        max_length=MIN_FETCH_LENGTH,
        start_index=0,
    )
    assert empty.startswith(server.EXTERNAL_WEB_CONTENT_NOTICE)
    assert "Fetched https://example.com/empty" in empty
    assert "past the end" not in empty


def test_060_fetch_pagination_offset_covers_full_response_size() -> None:
    content = "A" * 10_500_000
    first = server._format_compact_fetch(
        "https://example.com/large",
        {"title": "Large", "content": content},
        max_length=200_000,
        start_index=9_990_000,
    )
    offset = pagination_offset(first)
    assert 10_000_000 < offset <= server.FETCH_MAX_START_INDEX

    second = server._format_compact_fetch(
        "https://example.com/large",
        {"title": "Large", "content": content},
        max_length=200_000,
        start_index=offset,
    )
    assert "Content truncated" in second
    assert content[offset : offset + 100] in second


def test_060_rate_limit_counts_each_http_attempt_including_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [100.0]
    monkeypatch.setattr(
        server,
        "_SEARCH_RATE_LIMITER",
        server.SlidingWindowRateLimiter(3, 10.0, clock=lambda: clock[0]),
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0
    sleeps: list[float] = []

    async def fake_post(*args: Any, **kwargs: Any) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        if calls < 3:
            return make_response(
                429,
                {"error": {"message": "slow down", "type": "rate_limit_error"}},
                {"Retry-After": "0"},
            )
        return make_response(200, {"results": [], "type": "text"})

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(server, "_post_once", fake_post)
    monkeypatch.setattr(server, "_sleep", fake_sleep)

    result = asyncio.run(server.deepseek_search(query="quota probe", count=1))
    assert getattr(result, "content", None) is not None
    assert calls == 3
    assert sleeps == [0.0, 0.0]

    with pytest.raises(ToolError) as caught:
        asyncio.run(server.deepseek_search(query="quota probe 2", count=1))
    message = str(caught.value).lower()
    assert calls == 3
    assert "rate limit" in message and "search" in message
    assert "3 http attempts" in message and "10 seconds" in message

    clock[0] += 10.0
    resumed = asyncio.run(server.deepseek_search(query="after window", count=1))
    assert getattr(resumed, "content", None) is not None
    assert calls == 4


def test_060_connect_retry_backoff_releases_inflight_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [300.0]
    monkeypatch.setattr(server, "_HTTP_IN_FLIGHT", server.InFlightLimiter(1))
    monkeypatch.setattr(
        server,
        "_SEARCH_RATE_LIMITER",
        server.SlidingWindowRateLimiter(2, 10.0, clock=lambda: clock[0]),
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0
    slot_free_during_sleep: list[bool] = []

    async def fake_post(*args: Any, **kwargs: Any) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx2.ConnectError(
                "connection failed before send",
                request=httpx2.Request("POST", "http://127.0.0.1/"),
            )
        return make_response(200, {"results": [], "type": "text"})

    async def fake_sleep(delay: float) -> None:
        acquired = server._HTTP_IN_FLIGHT.try_enter()
        slot_free_during_sleep.append(acquired)
        if acquired:
            server._HTTP_IN_FLIGHT.leave()

    monkeypatch.setattr(server, "_post_once", fake_post)
    monkeypatch.setattr(server, "_sleep", fake_sleep)

    result = asyncio.run(server.deepseek_search(query="retry slot", count=1))
    assert getattr(result, "content", None) is not None
    assert calls == 2
    assert slot_free_during_sleep == [True]


def test_060_local_rejections_do_not_consume_search_quota(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [200.0]
    monkeypatch.setattr(
        server,
        "_SEARCH_RATE_LIMITER",
        server.SlidingWindowRateLimiter(1, 10.0, clock=lambda: clock[0]),
    )
    calls = 0

    async def fake_post(*args: Any, **kwargs: Any) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        return make_response(200, {"results": [], "type": "text"})

    monkeypatch.setattr(server, "_post_once", fake_post)

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ToolError):
        asyncio.run(server.deepseek_search(query="no key"))
    with pytest.raises(ToolError):
        asyncio.run(server.deepseek_search(query="bad count", count=999))
    assert calls == 0

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    result = asyncio.run(server.deepseek_search(query="valid"))
    assert getattr(result, "content", None) is not None
    assert calls == 1


def test_060_stdio_schema_rejection_does_not_consume_rate_limit() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(200, {"results": [], "type": "text"}),
            StubReply(200, {"results": [], "type": "text"}),
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={
                "SCOUT_TEST_SEARCH_RATE_LIMIT": "1",
                "SCOUT_TEST_RATE_LIMIT_WINDOW": "10",
            },
        ) as client:
            client.initialize()
            bad = client.call_tool(
                "deepseek_search", {"query": "bad", "count": 999}
            )
            assert tool_result(bad).get("isError") is True
            assert len(upstream.requests) == 0

            ok = client.call_tool("deepseek_search", {"query": "good"})
            assert tool_result(ok).get("isError", False) is False
            assert len(upstream.requests) == 1

            limited_response = client.call_tool(
                "deepseek_search", {"query": "second"}
            )
            assert tool_result(limited_response).get("isError") is True
            limited = tool_text(limited_response).lower()
            assert "rate limit" in limited and "http attempt" in limited
            assert len(upstream.requests) == 1
