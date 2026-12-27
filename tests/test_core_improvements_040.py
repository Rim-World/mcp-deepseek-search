from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastmcp.exceptions import ToolError

from deepseek_scout_mcp import server
from mcp_harness import (
    McpStdioClient,
    StubReply,
    tool_result,
    tool_text,
)
from mcp_harness import _FakeUpstream as FakeUpstream


def make_response(
    status_code: int,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> server._HTTPResponse:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    normalized = {key.lower(): value for key, value in (headers or {}).items()}
    return server._HTTPResponse(status_code=status_code, headers=normalized, body=body)


def test_stdio_040_instructions_annotations_and_lean_host_neutral_tools_list() -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        initialization = client.initialize()
        assert initialization["serverInfo"]["version"] == "0.7.0"
        instructions = initialization.get("instructions")
        assert isinstance(instructions, str) and len(instructions.strip()) >= 20
        assert "deepseek_search" in instructions
        assert "deepseek_fetch" in instructions
        assert "deepseek_image_search" in instructions

        tools = client.list_tools()
        assert [tool["name"] for tool in tools] == [
            "deepseek_search",
            "deepseek_fetch",
            "deepseek_image_search",
        ]
        by_name = {tool["name"]: tool for tool in tools}
        expected_titles = {
            "deepseek_search": "DeepSeek Web Search",
            "deepseek_fetch": "DeepSeek Web Fetch",
            "deepseek_image_search": "DeepSeek Image Search",
        }
        for name, expected_title in expected_titles.items():
            tool = by_name[name]
            annotations = tool.get("annotations")
            assert isinstance(annotations, dict), f"{name} missing annotations"
            assert annotations.get("title") == expected_title
            assert annotations.get("readOnlyHint") is True
            assert annotations.get("destructiveHint") is False
            assert annotations.get("idempotentHint") is True
            assert annotations.get("openWorldHint") is True
            if "title" in tool:
                assert tool["title"] == expected_title

        serialized = json.dumps(tools, ensure_ascii=False)
        assert len(serialized.encode("utf-8")) <= 7000, (
            f"tools/list too bloated: {len(serialized.encode('utf-8'))} UTF-8 bytes"
        )
        desc_total = sum(len(tool.get("description", "")) for tool in tools)
        assert desc_total <= 600, f"tool descriptions too long: {desc_total} chars"
        for forbidden in ("DSH", "阶段 A", "DEEPSEEK_API_KEY", "5 元"):
            assert forbidden not in serialized, f"forbidden internal/host text leaked: {forbidden}"

        fetch_props = by_name["deepseek_fetch"]["inputSchema"]["properties"]
        assert set(fetch_props) == {"url", "max_length", "start_index", "response_format"}
        assert fetch_props["max_length"]["default"] == 200_000
        assert fetch_props["start_index"]["default"] == 0
        assert fetch_props["response_format"]["default"] == "compact"
        assert fetch_props["response_format"]["enum"] == ["compact", "raw"]


def test_fetch_compact_short_page_single_channel_and_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    payloads: list[dict[str, Any]] = []

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        payloads.append(payload)
        return make_response(
            200,
            {"title": "Example Docs", "content": "# Hello\n\nBody text.", "extra": 42},
        )

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(server.deepseek_fetch("https://example.com/docs"))
    assert payloads == [{"url": "https://example.com/docs"}]
    assert hasattr(result, "content")
    assert getattr(result, "structured_content", None) is None
    text = result.content[0].text
    assert "Fetched https://example.com/docs" in text
    assert "Title: Example Docs" in text
    assert server.EXTERNAL_WEB_CONTENT_NOTICE in text
    assert "# Hello\n\nBody text." in text
    assert "Content truncated" not in text


def test_fetch_compact_omits_empty_title(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        return make_response(200, {"title": "", "content": "Plain body"})

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(server.deepseek_fetch("https://example.com/plain"))
    text = result.content[0].text
    assert "Fetched https://example.com/plain" in text
    assert "Title:" not in text
    assert "Plain body" in text


def test_fetch_compact_truncates_and_paginates_to_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    long_body = "".join(f"[chunk-{i:05d}]" for i in range(3000))  # 39000 chars

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        assert payload == {"url": "https://example.com/long"}
        return make_response(200, {"title": "Long Page", "content": long_body})

    monkeypatch.setattr(server, "_post_once", fake_post)

    first = asyncio.run(
        server.deepseek_fetch("https://example.com/long", max_length=20_000, start_index=0)
    )
    first_text = first.content[0].text
    assert first_text.startswith(server.EXTERNAL_WEB_CONTENT_NOTICE)
    assert long_body[:20_000] in first_text
    assert "Content truncated" in first_text
    assert "start_index=" in first_text

    marker = "start_index="
    idx = first_text.index(marker) + len(marker)
    digits = ""
    while idx < len(first_text) and first_text[idx].isdigit():
        digits += first_text[idx]
        idx += 1
    next_offset = int(digits)
    assert next_offset == 20_000

    second = asyncio.run(
        server.deepseek_fetch(
            "https://example.com/long", max_length=50_000, start_index=next_offset
        )
    )
    second_text = second.content[0].text
    assert "Content truncated" not in second_text
    assert long_body[next_offset:] in second_text


def test_fetch_compact_default_200k_dsh_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    huge_body = "A" * 250_000

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        return make_response(200, {"title": "Huge", "content": huge_body})

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(server.deepseek_fetch("https://example.com/huge"))
    text = result.content[0].text
    assert huge_body[:200_000] in text
    assert len(text) > 200_000
    assert "Content truncated" in text
    assert "start_index=200000" in text


@pytest.mark.parametrize("max_length", [1, 15, 50, 120, 19_999])
def test_fetch_compact_small_max_length_is_accepted(
    max_length: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        return make_response(200, {"title": "Tiny", "content": "X" * 500})

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(server.deepseek_fetch("https://example.com/tiny", max_length=max_length))
    text = result.content[0].text
    assert calls == 1
    assert server.EXTERNAL_WEB_CONTENT_NOTICE in text
    assert "Fetched https://example.com/tiny" in text
    assert "Tiny" in text
    assert "X" * min(max_length, 500) in text


def test_fetch_compact_start_index_past_end_is_graceful(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        return make_response(200, {"title": "Short", "content": "Hello"})

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(server.deepseek_fetch("https://example.com/short", start_index=999))
    text = result.content[0].text
    assert "Fetched https://example.com/short" in text
    assert "999" in text
    assert "5" in text


def test_fetch_compact_malformed_upstream_is_sanitized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        return make_response(200, {"title": "SECRET_TITLE", "content": 12345})

    monkeypatch.setattr(server, "_post_once", fake_post)
    with pytest.raises(ToolError) as caught:
        asyncio.run(server.deepseek_fetch("https://example.com/bad"))
    msg = str(caught.value)
    assert "raw" in msg
    assert "SECRET_TITLE" not in msg


def test_fetch_raw_mode_passthrough_and_invalid_params_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    raw_payload = {"title": "Raw", "content": "R" * 500, "extra": True}
    calls = 0

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        nonlocal calls
        calls += 1
        assert payload == {"url": "https://example.com/raw"}
        return make_response(200, raw_payload)

    monkeypatch.setattr(server, "_post_once", fake_post)
    out = asyncio.run(
        server.deepseek_fetch(
            "https://example.com/raw", max_length=1, start_index=50, response_format="raw"
        )
    )
    assert out == raw_payload
    assert calls == 1

    for bad_kwargs in (
        {"response_format": "markdown"},
        {"max_length": 0},
        {"max_length": -1},
        {"max_length": 1_000_001},
        {"max_length": True},
        {"start_index": -1},
        {"start_index": server.FETCH_MAX_START_INDEX + 1},
        {"start_index": False},
    ):
        with pytest.raises(ToolError):
            asyncio.run(server.deepseek_fetch("https://example.com/raw", **bad_kwargs))
    assert calls == 1


def test_stdio_field_level_validation_errors_hide_values_and_unknown_keys() -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        client.initialize()

        resp1 = client.call_tool("deepseek_search", {"query": "hello", "count": 999})
        r1 = tool_result(resp1)
        assert r1.get("isError") is True
        t1 = tool_text(resp1)
        assert "Invalid tool arguments" in t1
        assert "count" in t1
        assert "999" not in t1

        resp2 = client.call_tool("deepseek_fetch", {"url": 7})
        r2 = tool_result(resp2)
        assert r2.get("isError") is True
        t2 = tool_text(resp2)
        assert "Invalid tool arguments" in t2
        assert "url" in t2

        resp3 = client.call_tool(
            "deepseek_fetch",
            {
                "url": "https://example.com",
                "SECRET_KEY_NAME": "SECRET_KEY_VALUE",
            },
        )
        r3 = tool_result(resp3)
        assert r3.get("isError") is True
        t3 = tool_text(resp3)
        assert "Invalid tool arguments" in t3
        assert "SECRET_KEY_NAME" not in t3
        assert "SECRET_KEY_VALUE" not in t3

        # 5+ unknown keys plus a real declared-field error: deduplication preserves the real field.
        resp4 = client.call_tool(
            "deepseek_fetch",
            {
                "url": "https://example.com",
                "max_length": 0,
                "EXTRA_1": "a",
                "EXTRA_2": "b",
                "EXTRA_3": "c",
                "EXTRA_4": "d",
                "EXTRA_5": "e",
                "EXTRA_6": "f",
            },
        )
        r4 = tool_result(resp4)
        assert r4.get("isError") is True
        t4 = tool_text(resp4)
        assert "max_length" in t4
        assert "EXTRA_1" not in t4

        assert upstream.requests == []


def test_fetch_compact_oversized_title_cannot_evict_notice_or_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    huge_title = "T" * 10_000

    async def fake_post(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        deadline: float,
    ) -> server._HTTPResponse:
        return make_response(
            200,
            {"title": huge_title, "content": "REAL_PAGE_BODY" * 5000},
        )

    monkeypatch.setattr(server, "_post_once", fake_post)
    result = asyncio.run(
        server.deepseek_fetch("https://example.com/huge-title", max_length=20_000)
    )
    text = result.content[0].text
    assert len(text) > 20_000
    assert server.EXTERNAL_WEB_CONTENT_NOTICE in text
    assert "REAL_PAGE_BODY" in text
    assert "start_index=" in text
    assert huge_title not in text
    assert ("Title: " + ("T" * 299) + "…") in text


def test_stdio_fetch_compact_wire_single_channel_and_pagination() -> None:
    long_body = "".join(f"[p-{i:04d}]" for i in range(4000))  # 32000 chars
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        client.initialize()
        upstream.enqueue(
            StubReply(200, {"title": "Wire Title", "content": long_body}),
            StubReply(200, {"title": "Wire Title", "content": long_body}),
        )
        r1 = client.call_tool(
            "deepseek_fetch",
            {"url": "https://example.com/wire", "max_length": 20_000},
        )
        res1 = tool_result(r1)
        assert res1.get("isError", False) is False
        assert "structuredContent" not in res1 or not res1["structuredContent"]
        t1 = tool_text(r1)
        assert "Fetched https://example.com/wire" in t1
        assert "Title: Wire Title" in t1
        assert server.EXTERNAL_WEB_CONTENT_NOTICE in t1
        assert "start_index=20000" in t1
        assert long_body[:20_000] in t1

        idx = t1.index("start_index=") + len("start_index=")
        digits = ""
        while idx < len(t1) and t1[idx].isdigit():
            digits += t1[idx]
            idx += 1
        next_offset = int(digits)

        r2 = client.call_tool(
            "deepseek_fetch",
            {"url": "https://example.com/wire", "max_length": 50_000, "start_index": next_offset},
        )
        res2 = tool_result(r2)
        assert res2.get("isError", False) is False
        assert "structuredContent" not in res2 or not res2["structuredContent"]
        t2 = tool_text(r2)
        assert long_body[next_offset:] in t2
        assert "Content truncated" not in t2
        assert [req["body"] for req in upstream.requests] == [
            {"url": "https://example.com/wire"},
            {"url": "https://example.com/wire"},
        ]


def test_shared_http_client_reused_within_loop_and_closed_via_lifespan() -> None:
    async def run_check() -> None:
        async with server._server_lifespan(server.mcp):
            c1 = server._get_http_client()
            c2 = server._get_http_client()
            assert c1 is c2
            assert not c1.is_closed
        assert c1.is_closed

    asyncio.run(run_check())
    asyncio.run(run_check())
