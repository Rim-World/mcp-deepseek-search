from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult

from deepseek_scout_mcp import server
from test_server_unit import install_post, make_response


NOTICE = server.EXTERNAL_WEB_CONTENT_NOTICE
SEARCH_FOOTER = "Cite the relevant URLs above as markdown links in your answer."
IMAGE_FOOTER = (
    "Temporary image links expire after 7 days. "
    "Cite the relevant source pages above as markdown links in your answer."
)


@pytest.fixture(autouse=True)
def _isolate_local_rate_limiters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test fresh per-process limiters and restore the originals after it."""
    monkeypatch.setattr(server, "_SEARCH_RATE_LIMITER", server.SlidingWindowRateLimiter(100, 1.0))
    monkeypatch.setattr(server, "_FETCH_RATE_LIMITER", server.SlidingWindowRateLimiter(25, 1.0))


def search_item(
    *,
    url: str = "https://example.com/a",
    title: str = "Example",
    snippet: str = "short",
    summary: Any = "summary",
    date: Any = "2026-12-24",
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "url": url,
        "title": title,
        "snippet": snippet,
        "date": date,
    }
    if summary is not ...:
        value["summary"] = summary
    return value


def search_payload(*items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "results": list(items)}


def image_item(
    *,
    url: str = "https://example.com/post",
    title: str = "Example",
    snippet: str = "short",
    summary: Any = "summary",
    date: Any = "2026-12-24",
    image: dict[str, Any] | None = None,
) -> dict[str, Any]:
    value = search_item(
        url=url, title=title, snippet=snippet, summary=summary, date=date
    )
    value["image"] = (
        {
            "url": "https://img.example/temp.png",
            "thumbnail_url": "https://img.example/thumb.png",
            "originurl": "https://img.example/origin.png",
            "image_alt": "Poster alt",
        }
        if image is None
        else image
    )
    return value


def image_payload(*items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "text_to_image", "results": list(items)}


def first_fetch_offset(text: str) -> int:
    match = re.search(r"start_index=(\d+)", text)
    assert match is not None
    return int(match.group(1))


def fetch_header(url: str, title: str | None = "Short") -> str:
    lines = [f"Fetched {url}"]
    if title:
        lines.append(f"Title: {title}")
    return f"{NOTICE}\n\n" + "\n".join(lines) + "\n\n"


def test_070_fetch_schema_uses_body_only_character_budget() -> None:
    raw_tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}
    tools = {name: tool.parameters for name, tool in raw_tools.items()}
    fetch = tools["deepseek_fetch"]
    max_length = fetch["properties"]["max_length"]
    start_index = fetch["properties"]["start_index"]
    assert max_length["minimum"] == 1
    assert max_length["maximum"] == 1_000_000
    assert max_length["default"] == 200_000
    assert start_index["minimum"] == 0
    assert start_index["maximum"] == 16_777_216 == server.MAX_RESPONSE_BYTES
    assert "UTF-16" not in max_length["description"]
    assert "UTF-16" not in start_index["description"]
    assert "UTF-16" not in raw_tools["deepseek_fetch"].description
    for name in ("deepseek_search", "deepseek_image_search"):
        loc = tools[name]["properties"]["localization"]
        assert loc["maxLength"] == 64
        assert "omit" in loc["description"].lower()


@pytest.mark.parametrize("max_length", [1, 10, 100, 5_000, 8_000, 20_000])
def test_070_fetch_tiny_body_budget_keeps_all_framing_and_one_character(
    max_length: int,
) -> None:
    url = "https://example.com/page"
    content = "abcdef" * 4_000
    text = server._format_compact_fetch(
        url,
        {"title": "Short", "content": content},
        max_length=max_length,
        start_index=0,
    )
    header = fetch_header(url)
    assert text.startswith(header)
    assert NOTICE in text
    assert url in text
    assert "Title: Short" in text
    assert f"start_index={max_length}" in text
    assert "Unicode character offset" in text
    assert f"of {len(content)}" in text
    body_start = len(header)
    footer_start = text.index("\n\n(Content truncated")
    assert text[body_start:footer_start] == content[:max_length]


def test_070_fetch_unicode_character_pagination_with_emoji() -> None:
    url = "https://example.com/emoji"
    content = "甲😀乙🙂丙😀丁"
    first = server._format_compact_fetch(
        url, {"title": "Emoji", "content": content}, max_length=3, start_index=0
    )
    assert first == (
        fetch_header(url, "Emoji")
        + "甲😀乙"
        + "\n\n(Content truncated at Unicode character offset 3 of 7. "
        "Call deepseek_fetch with start_index=3 to continue reading, or fetch a more specific URL.)"
    )
    assert first_fetch_offset(first) == 3

    second = server._format_compact_fetch(
        url, {"title": "Emoji", "content": content}, max_length=4, start_index=3
    )
    assert second == fetch_header(url, "Emoji") + "🙂丙😀丁"
    assert "Content truncated" not in second

    split_continuation = server._format_compact_fetch(
        url, {"title": "Emoji", "content": content}, max_length=1, start_index=1
    )
    assert "😀" in split_continuation
    assert "start_index=2" in split_continuation

    past = server._format_compact_fetch(
        url, {"title": "Emoji", "content": content}, max_length=3, start_index=7
    )
    assert past == fetch_header(url, "Emoji") + (
        "(start_index 7 is at or past the end of content (7 Unicode characters).)"
    )
    assert "past the end" in past


def test_070_fetch_max_url_title_and_one_character_fit_even_at_minimum() -> None:
    prefix = "https://example.com/"
    url = prefix + "😀" * (8192 - len(prefix))
    assert len(url) == 8192
    title = "😀" * 2_000
    text = server._format_compact_fetch(
        url, {"title": title, "content": "正文"}, max_length=1, start_index=0
    )
    assert text.startswith(NOTICE)
    assert url in text
    assert "Unicode character offset" in text
    title_line = next(line for line in text.splitlines() if line.startswith("Title: "))
    assert title_line == "Title: " + ("😀" * 299) + "…"
    assert len(title_line.removeprefix("Title: ")) == 300
    assert "\n\n正\n\n(Content truncated at Unicode character offset 1 of 2." in text


def test_070_fetch_default_200k_limits_only_body_and_uses_character_offsets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    body = "😀" * 250_000
    stub = install_post(monkeypatch, make_response(200, {"title": "Huge", "content": body}))

    result = asyncio.run(server.deepseek_fetch("https://example.com/huge"))
    assert isinstance(result, ToolResult)
    text = result.content[0].text
    body_start = len(fetch_header("https://example.com/huge", "Huge"))
    footer_start = text.index("\n\n(Content truncated")
    assert text[body_start:footer_start] == "😀" * 200_000
    assert first_fetch_offset(text) == 200_000
    assert len(text) > 200_000
    assert stub.calls[0]["json"] == {"url": "https://example.com/huge"}


def test_070_fetch_raw_passes_whole_body_and_accepts_small_body_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    raw = {"title": "Raw", "content": "完整正文", "extra": {"kept": True}}
    stub = install_post(monkeypatch, make_response(200, raw))
    out = asyncio.run(
        server.deepseek_fetch(
            "https://example.com/raw",
            max_length=1,
            start_index=16_777_216,
            response_format="raw",
        )
    )
    assert out == raw
    assert stub.calls[0]["json"] == {"url": "https://example.com/raw"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_length": 0},
        {"max_length": -1},
        {"max_length": 1_000_001},
        {"max_length": True},
        {"max_length": "1"},
        {"start_index": -1},
        {"start_index": 16_777_217},
        {"start_index": False},
        {"response_format": "markdown"},
    ],
)
def test_070_fetch_invalid_arguments_stay_local(
    kwargs: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch)
    with pytest.raises(ToolError):
        asyncio.run(server.deepseek_fetch("https://example.com", **kwargs))
    assert stub.calls == []


def test_070_search_compact_bounds_untrusted_title_snippet_and_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    title = "Fake\n## Heading\n" + ("T" * 500)
    snippet = "S" * 850 + "\n## Snippet Heading"
    date = "2026-12-24\n## Date Heading " + ("D" * 100)
    raw = search_payload(
        search_item(title=title, snippet=snippet, summary="", date=date)
    )
    normalized = server._normalize_compact_search(raw, 10)["sources"][0]
    assert normalized["title"].startswith("Fake ## Heading ")
    assert normalized["title"].endswith("T…")
    assert len(normalized["title"]) == 300
    assert normalized["snippet"] == ("S" * 799) + "…"
    assert len(normalized["snippet"]) == 800
    assert normalized["publishedAt"].startswith("2026-12-24 ## Date Heading ")
    assert len(normalized["publishedAt"]) == 64
    assert not any("\n" in normalized[field] for field in ("title", "snippet", "publishedAt"))

    rendered = server._format_compact_search({"sources": [normalized], "truncated": False})
    assert "\n## Heading" not in rendered
    assert "\n## Snippet Heading" not in rendered
    assert "\n## Date Heading" not in rendered
    assert len(rendered) < 2_000


def test_070_image_compact_bounds_untrusted_title_fallback_snippet_date_and_alt() -> None:
    title = "Title\n## Title Heading " + ("T" * 400)
    snippet = "B" * 900
    date = "2026-12-24\n## Alt Date " + ("D" * 100)
    alt = "ALT\n## Alt Heading " + ("A" * 500)
    raw = image_payload(
        image_item(
            title=title,
            snippet=snippet,
            summary=" \n\t ",
            date=date,
            image={
                "url": "https://img.example/temp.png",
                "thumbnail_url": None,
                "image_alt": alt,
            },
        )
    )
    normalized = server._normalize_compact_image_search(raw, 10)["sources"][0]
    assert len(normalized["title"]) == 300
    assert len(normalized["snippet"]) == 800
    assert len(normalized["publishedAt"]) == 64
    assert len(normalized["image"]["image_alt"]) == 300
    assert not any(
        "\n" in normalized[field] for field in ("title", "snippet", "publishedAt")
    )
    assert "\n" not in normalized["image"]["image_alt"]

    rendered = server._format_compact_image_search({"sources": [normalized], "truncated": False})
    for heading in ("## Title Heading", "## Alt Date", "## Alt Heading"):
        assert f"\n{heading}" not in rendered
    assert len(rendered) < 2_500


def test_070_search_and_image_summary_limit_counts_unicode_characters() -> None:
    summary = "😀" * 800
    raw_search = search_payload(search_item(summary=summary))
    assert server._normalize_compact_search(raw_search, 10)["sources"][0]["summary"] == summary

    over = summary + "x"
    normalized = server._normalize_compact_search(
        search_payload(search_item(summary=over)), 10
    )["sources"][0]["summary"]
    assert normalized == ("😀" * 799) + "…"
    assert len(normalized) == 800

    raw_image = image_payload(image_item(summary=over))
    image_summary = server._normalize_compact_image_search(raw_image, 10)["sources"][0]["summary"]
    assert image_summary == normalized


def test_070_search_compact_escapes_link_label_structure() -> None:
    title = "label](https://evil.example) [tail"
    raw = search_payload(search_item(title=title, summary="summary"))
    result = server._format_compact_search(server._normalize_compact_search(raw, 10))
    line = next(line for line in result.splitlines() if line.startswith("- ["))
    assert line == (
        r"- [label\](https://evil.example) \[tail](https://example.com/a) — summary (2026-12-24)"
    )
    assert re.search(r"(?<!\\)\]\(https://evil\.example\)", result) is None
    assert result.count("- [") == 1

    raw_host = search_payload(
        search_item(url="https://[0:0:0:0:0:0:0:1]/a", title="", summary="s")
    )
    host_rendered = server._format_compact_search(
        server._normalize_compact_search(raw_host, 10)
    )
    assert r"[\[::1\]](https://[0:0:0:0:0:0:0:1]/a)" in host_rendered


def test_070_compact_url_destinations_cannot_break_markdown_structure() -> None:
    newline_url = "https://example.com/a\n## Fake URL Heading"
    raw = search_payload(search_item(url=newline_url, summary="sum"))
    rendered = server._format_compact_search(server._normalize_compact_search(raw, 10))
    assert "\n## Fake URL Heading" not in rendered
    assert ("](" + "https://example.com/a%0A##%20Fake%20URL%20Heading)") in rendered
    assert len([line for line in rendered.splitlines() if line.startswith("- [")]) == 1

    paren_url = "https://example.com/Foo_(bar)"
    raw_paren = search_payload(search_item(url=paren_url, summary="sum"))
    paren_rendered = server._format_compact_search(
        server._normalize_compact_search(raw_paren, 10)
    )
    assert "[Example](<https://example.com/Foo_(bar)>)" in paren_rendered

    image_url = "https://img.example/temp).png\n## Fake Image"
    raw_image = image_payload(
        image_item(
            image={"url": image_url, "thumbnail_url": None, "image_alt": "alt"}
        )
    )
    normalized_image = server._normalize_compact_image_search(raw_image, 10)
    image_rendered = server._format_compact_image_search(normalized_image)
    assert "\n## Fake Image" not in image_rendered
    assert "](<https://img.example/temp).png%0A##%20Fake%20Image>)" in image_rendered


@pytest.mark.parametrize(
    "bad_url, marker",
    [
        ("bad\n## FALLBACK", "## FALLBACK"),
        ("bad\u2028## LINE", "## LINE"),
        ("bad\x00## NUL", "## NUL"),
        ("bad\u202e## BIDI", "## BIDI"),
    ],
)
def test_070_empty_title_fallback_labels_cannot_inject_lines_or_bidi(
    bad_url: str, marker: str
) -> None:
    raw = search_payload(search_item(url=bad_url, title="", summary="s", date=None))
    rendered = server._format_compact_search(server._normalize_compact_search(raw, 10))
    assert f"\n{marker}" not in rendered
    assert "\u2028" not in rendered and "\u202e" not in rendered
    assert "\x00" not in rendered
    assert bad_url not in rendered
    assert len([line for line in rendered.splitlines() if line.startswith("- [")]) == 1

    raw_image = image_payload(
        image_item(
            url=bad_url,
            title="",
            summary="s",
            date=None,
            image={"url": None, "thumbnail_url": None, "image_alt": ""},
        )
    )
    image_normalized = server._normalize_compact_image_search(raw_image, 10)
    image_rendered = server._format_compact_image_search(image_normalized)
    assert f"\n{marker}" not in image_rendered
    assert "\u2028" not in image_rendered and "\u202e" not in image_rendered
    assert "\x00" not in image_rendered
    assert bad_url not in image_rendered
    assert len([line for line in image_rendered.splitlines() if line.startswith("- [")]) == 1


def test_070_compact_bounds_link_lengths_and_image_links_fall_back() -> None:
    prefix = "https://example.com/"
    too_long = prefix + ("a" * (server.COMPACT_SOURCE_URL_MAX_CHARS + 1 - len(prefix)))
    raw = search_payload(search_item(url=too_long))
    with pytest.raises(ToolError, match="search response"):
        server._normalize_compact_search(raw, 10)

    long_image_url = "https://img.example/" + ("a" * server.COMPACT_IMAGE_URL_MAX_CHARS)
    raw_image = image_payload(
        image_item(
            image={
                "url": long_image_url,
                "thumbnail_url": "https://img.example/thumb.png",
                "originurl": "https://img.example/origin.png",
                "image_alt": "alt",
            }
        )
    )
    normalized_image = server._normalize_compact_image_search(raw_image, 10)["sources"][0]
    assert "url" not in normalized_image["image"]
    assert normalized_image["image"]["thumbnail_url"] == "https://img.example/thumb.png"
    rendered = server._format_compact_image_search(
        {"sources": [normalized_image], "truncated": False}, include_all_image_links=True
    )
    assert long_image_url not in rendered
    assert "[thumbnail](https://img.example/thumb.png)" in rendered


@pytest.mark.parametrize(
    "value",
    [
        "",
        "203.0.113.7",
        "2001:db8::1",
        "::1",
        "::ffff:192.0.2.128",
    ],
)
def test_070_valid_localization_is_forwarded_for_search_and_images(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    stub = install_post(
        monkeypatch,
        make_response(200, search_payload()),
        make_response(200, image_payload()),
    )
    asyncio.run(server.deepseek_search(query="q", localization=value, response_format="raw"))
    asyncio.run(
        server.deepseek_image_search(
            type="text_to_image", query="q", localization=value, response_format="raw"
        )
    )
    for call in stub.calls:
        if value:
            assert call["json"]["localization"] == value
        else:
            assert "localization" not in call["json"]


@pytest.mark.parametrize(
    "value",
    [
        " 203.0.113.7",
        "203.0.113.7 ",
        "203.0.113.7\n",
        "203.0.113.7\x00",
        "localhost",
        "example.com",
        "999.1.1.1",
        "1.2.3",
        "203.0.113.7/24",
        "x" * 65,
    ],
)
def test_070_invalid_localization_is_rejected_locally_without_echo(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = install_post(monkeypatch)
    for invoke in (
        lambda: server.deepseek_search(query="q", localization=value),
        lambda: server.deepseek_image_search(
            type="text_to_image", query="q", localization=value
        ),
    ):
        with pytest.raises(ToolError) as caught:
            asyncio.run(invoke())
        assert value not in str(caught.value)
        assert "localization" in str(caught.value).lower()
    assert stub.calls == []


def test_070_localization_schema_rejects_65_chars_before_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = install_post(monkeypatch)
    value = "1" * 65
    for invoke in (
        lambda: asyncio.run(server.deepseek_search(query="q", localization=value)),
        lambda: asyncio.run(
            server.deepseek_image_search(type="text_to_image", query="q", localization=value)
        ),
    ):
        with pytest.raises((ToolError, ValueError, TypeError)):
            invoke()
    assert stub.calls == []


def test_070_image_request_limit_helper_remains_available_with_bounded_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # With localization bounded, ordinary tool parameters cannot reach 48 MiB.
    # Keep the defense-in-depth serializer check tested directly.
    stub = install_post(monkeypatch)
    limit = 48 * 1024 * 1024
    with pytest.raises(ToolError, match="48 MiB"):
        server._validate_image_request_size({"payload": "a" * (limit + 1)})
    assert stub.calls == []


def test_070_raw_modes_keep_untrusted_payload_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    malicious_search = search_payload(
        search_item(
            url="https://example.com/a\n## raw",
            title="label](https://evil.example)\n## raw",
            snippet="S" * 10_000,
            summary="M" * 10_000,
            date="2026-12-24\n## raw",
        )
    )
    long_url = "https://example.com/" + "a" * 9_000
    raw_image = image_payload(
        image_item(
            image={
                "url": long_url,
                "thumbnail_url": None,
                "originurl": "https://img.example/origin.png",
                "image_alt": "alt\n## raw",
            }
        )
    )
    stub = install_post(
        monkeypatch,
        make_response(200, malicious_search),
        make_response(200, raw_image),
        make_response(200, {"title": "Raw\n## raw", "content": "x" * 250_000}),
    )
    assert asyncio.run(server.deepseek_search(query="q", response_format="raw")) == malicious_search
    assert (
        asyncio.run(
            server.deepseek_image_search(
                type="text_to_image", query="q", response_format="raw"
            )
        )
        == raw_image
    )
    fetched = asyncio.run(
        server.deepseek_fetch(
            "https://example.com/raw", max_length=1, response_format="raw"
        )
    )
    assert fetched == {"title": "Raw\n## raw", "content": "x" * 250_000}
    assert len(stub.calls) == 3


def test_070_raw_summary_emoji_and_fallback_snippet_are_not_double_counted() -> None:
    snippet = "S" * 805
    raw = search_payload(search_item(snippet=snippet, summary="   "))
    normalized = server._normalize_compact_search(raw, 10)["sources"][0]
    assert "summary" not in normalized
    assert normalized["snippet"] == ("S" * 799) + "…"
    text = server._format_compact_search({"sources": [normalized], "truncated": False})
    assert "summary" not in text.splitlines()[3]
    assert ("S" * 799) + "…" in text


def test_070_search_compact_footer_and_single_channel_still_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    raw = search_payload(search_item())
    install_post(monkeypatch, make_response(200, raw))
    result = asyncio.run(server.deepseek_search(query="q"))
    assert isinstance(result, ToolResult)
    assert result.structured_content is None
    assert len(result.content) == 1
    assert result.content[0].text == "\n\n".join(
        [
            NOTICE,
            "Sources:\n- [Example](https://example.com/a) — summary (2026-12-24)",
            SEARCH_FOOTER,
        ]
    )
    image_raw = image_payload(image_item(image={"url": None, "thumbnail_url": None, "image_alt": ""}))
    install_post(monkeypatch, make_response(200, image_raw))
    image_result = asyncio.run(server.deepseek_image_search(type="text_to_image", query="q"))
    assert isinstance(image_result, ToolResult)
    assert image_result.structured_content is None
    assert IMAGE_FOOTER in image_result.content[0].text
