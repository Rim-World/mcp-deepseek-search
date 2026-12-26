from __future__ import annotations

import hashlib
import json
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

import pytest

from deepseek_scout_mcp import server
from mcp_harness import McpStdioClient, StubReply, tool_result, tool_text
from mcp_harness import _FakeUpstream as FakeUpstream


SRC_ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_MIT_SHA256 = "334a91dcc86e797b481dec3213b15d0b6d055aba17822a7f29270c9184f59f6e"

SEARCH_PAYLOAD: dict[str, Any] = {
    "results": [
        {
            "url": "https://example.com/a",
            "title": "Example A",
            "snippet": "short snippet",
            "summary": "concise summary",
            "date": "2026-12-27",
            "content": "",
            "authority": 4,
            "rerank_score": 2.5,
        }
    ],
    "type": "text",
}

IMAGE_PAYLOAD: dict[str, Any] = {
    "results": [
        {
            "url": "https://example.com/gallery/1",
            "title": "Gallery One",
            "snippet": "image snippet",
            "summary": "image summary",
            "date": "2026-12-27",
            "content": [],
            "image": {
                "url": "https://img.example.com/temp.jpg",
                "thumbnail_url": "https://img.example.com/thumb.jpg",
                "originurl": "https://example.com/origin.jpg",
                "image_alt": "sample photo",
            },
        }
    ],
    "type": "text_to_image",
}

FETCH_PAYLOAD: dict[str, Any] = {
    "title": "Fetch Page",
    "content": "# Fetch Heading\n\nBody text.",
}


def test_050_license_reverted_to_pure_mit_preserving_upstream() -> None:
    pyproject = tomllib.loads((SRC_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    assert project["version"] == "0.6.0"
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]

    license_file = SRC_ROOT / "LICENSE"
    assert license_file.is_file()
    assert hashlib.sha256(license_file.read_bytes()).hexdigest() == UPSTREAM_MIT_SHA256
    assert not (SRC_ROOT / "LICENSE-MITNC-1.0").exists()


def test_050_official_per_endpoint_qps_rate_limit_constants_and_guards() -> None:
    assert server.__version__ == "0.6.0"
    assert server.SEARCH_RATE_LIMIT_QPS == 100
    assert server.FETCH_RATE_LIMIT_QPS == 25
    assert server.RATE_LIMIT_WINDOW_SECONDS == 1.0
    assert server.MAX_CONCURRENT_REQUESTS == 8
    assert server._SEARCH_RATE_LIMITER.max_calls == 100
    assert server._SEARCH_RATE_LIMITER.window_seconds == 1.0
    assert server._FETCH_RATE_LIMITER.max_calls == 25
    assert server._FETCH_RATE_LIMITER.window_seconds == 1.0

    for bad_max, bad_win in (
        (0, 1.0),
        (True, 1.0),
        (10, 0.0),
        (10, -1.0),
        (10, float("nan")),
        (10, float("inf")),
        (10, True),
    ):
        with pytest.raises(ValueError):
            server.SlidingWindowRateLimiter(bad_max, bad_win)  # type: ignore[arg-type]

    # Thread-safe concurrent boundary test: exactly max_calls succeed.
    limiter = server.SlidingWindowRateLimiter(5, 10.0, clock=lambda: 100.0)
    results: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        ok, _ = limiter.try_acquire()
        with lock:
            results.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(results) == 5
    assert len(results) == 12


def test_050_stdio_search_and_fetch_rate_limits_are_independent_and_unknown_tool_does_not_burn_quota() -> None:
    with FakeUpstream() as upstream:
        upstream.enqueue(
            StubReply(200, SEARCH_PAYLOAD),
            StubReply(200, IMAGE_PAYLOAD),
            StubReply(200, FETCH_PAYLOAD),
            StubReply(200, SEARCH_PAYLOAD),
            StubReply(200, FETCH_PAYLOAD),
        )
        with McpStdioClient(
            upstream.base_url,
            extra_env={
                "SCOUT_TEST_SEARCH_RATE_LIMIT": "2",
                "SCOUT_TEST_FETCH_RATE_LIMIT": "1",
                "SCOUT_TEST_RATE_LIMIT_WINDOW": "1.0",
            },
        ) as client:
            client.initialize()

            # Unknown tool must NOT consume Search or Fetch rate-limit quota.
            unk_resp = client.call_tool("unknown_nonexistent_tool", {})
            assert "error" in unk_resp or tool_result(unk_resp).get("isError") is True

            # Search + Image Search share the Search bucket (limit=2 per 1 second).
            s1 = tool_result(client.call_tool("deepseek_search", {"query": "q1"}))
            s2 = tool_result(
                client.call_tool("deepseek_image_search", {"type": "text_to_image", "query": "q2"})
            )
            s3_resp = client.call_tool(
                "deepseek_image_search", {"type": "text_to_image", "query": "q3"}
            )
            s3 = tool_result(s3_resp)
            s3_text = tool_text(s3_resp)
            assert s1.get("isError", False) is False
            assert s2.get("isError", False) is False
            assert s3.get("isError") is True
            assert "for the Search endpoint" in s3_text
            assert "2 HTTP attempts per 1 second." in s3_text

            # Fetch has its own independent bucket (limit=1 per 1 second).
            f1 = tool_result(client.call_tool("deepseek_fetch", {"url": "https://example.com/1"}))
            f2_resp = client.call_tool("deepseek_fetch", {"url": "https://example.com/2"})
            f2 = tool_result(f2_resp)
            f2_text = tool_text(f2_resp)
            assert f1.get("isError", False) is False
            assert f2.get("isError") is True
            assert "for the Fetch endpoint" in f2_text
            assert "1 HTTP attempt per 1 second." in f2_text
            assert len(upstream.requests) == 3

            # Both buckets recover after window elapses.
            time.sleep(1.05)
            s4 = tool_result(client.call_tool("deepseek_search", {"query": "q4"}))
            f3 = tool_result(client.call_tool("deepseek_fetch", {"url": "https://example.com/3"}))
            assert s4.get("isError", False) is False
            assert f3.get("isError", False) is False
            assert len(upstream.requests) == 5


def test_050_stdio_single_channel_compact_and_lean_tools_list() -> None:
    with FakeUpstream() as upstream, McpStdioClient(upstream.base_url) as client:
        initialization = client.initialize()
        assert initialization["serverInfo"]["version"] == "0.6.0"

        tools = client.list_tools()
        assert [tool["name"] for tool in tools] == [
            "deepseek_search",
            "deepseek_fetch",
            "deepseek_image_search",
        ]
        by_name = {tool["name"]: tool for tool in tools}

        # No-op anyOf outputSchema removed from all tools.
        for name, tool in by_name.items():
            assert not tool.get("outputSchema"), f"{name} should not declare redundant outputSchema"

        serialized = json.dumps(tools, ensure_ascii=False)
        compact_wire = json.dumps(tools, ensure_ascii=False, separators=(",", ":"))
        assert len(serialized.encode("utf-8")) <= 5500, (
            f"tools/list too large: {len(serialized.encode('utf-8'))} bytes"
        )
        assert len(compact_wire.encode("utf-8")) <= 5000, (
            f"compact wire tools/list too large: {len(compact_wire.encode('utf-8'))} bytes"
        )

        # Item (5): property-level guidance on image.url and image.base64.
        img_input_schema = by_name["deepseek_image_search"]["inputSchema"]
        image_field = img_input_schema["properties"]["image"]
        if "properties" in image_field:
            image_props = image_field["properties"]
        else:
            obj_branch = next(
                branch
                for branch in image_field.get("anyOf", [])
                if branch.get("type") == "object" or "$ref" in branch
            )
            if "$ref" in obj_branch:
                ref_name = obj_branch["$ref"].rsplit("/", 1)[-1]
                image_props = img_input_schema["$defs"][ref_name]["properties"]
            else:
                image_props = obj_branch["properties"]
        assert "chat" in image_props["url"]["description"].lower()
        base64_desc = image_props["base64"]["description"].lower()
        assert "programmatic" in base64_desc
        assert "do not hand-encode" in base64_desc

        # Local file path rejected with clear message and zero path echo.
        for local_path in ("/tmp/secret_photo.png", "C:/secret/photo.jpg", "file:///etc/passwd"):
            bad = client.call_tool(
                "deepseek_image_search",
                {"type": "image_to_image", "image": {"url": local_path}},
            )
            bad_res = tool_result(bad)
            bad_text = tool_text(bad)
            assert bad_res.get("isError") is True
            assert "local file paths are not supported" in bad_text
            assert local_path not in bad_text
            assert "secret" not in bad_text
            assert "passwd" not in bad_text

        # All 3 tools in compact mode return single-channel text (no structuredContent key).
        upstream.enqueue(
            StubReply(200, SEARCH_PAYLOAD),
            StubReply(200, IMAGE_PAYLOAD),
            StubReply(200, IMAGE_PAYLOAD),
            StubReply(200, FETCH_PAYLOAD),
            StubReply(200, SEARCH_PAYLOAD),
            StubReply(200, IMAGE_PAYLOAD),
            StubReply(200, FETCH_PAYLOAD),
        )

        r_search = client.call_tool("deepseek_search", {"query": "compact test"})
        res_search = tool_result(r_search)
        assert res_search.get("isError", False) is False
        assert "structuredContent" not in res_search
        assert "[Example A](https://example.com/a)" in tool_text(r_search)
        assert "concise summary" in tool_text(r_search)

        r_img_default = client.call_tool(
            "deepseek_image_search", {"type": "text_to_image", "query": "cat"}
        )
        res_img_default = tool_result(r_img_default)
        assert res_img_default.get("isError", False) is False
        assert "structuredContent" not in res_img_default
        img_default_text = tool_text(r_img_default)
        assert "[temporary image](https://img.example.com/temp.jpg)" in img_default_text
        assert "thumb.jpg" not in img_default_text
        assert "origin.jpg" not in img_default_text

        r_img_all = client.call_tool(
            "deepseek_image_search",
            {"type": "text_to_image", "query": "cat", "include_all_image_links": True},
        )
        res_img_all = tool_result(r_img_all)
        assert res_img_all.get("isError", False) is False
        assert "structuredContent" not in res_img_all
        img_all_text = tool_text(r_img_all)
        assert "temp.jpg" in img_all_text
        assert "thumb.jpg" in img_all_text
        assert "origin.jpg" in img_all_text

        r_fetch = client.call_tool("deepseek_fetch", {"url": "https://example.com/page"})
        res_fetch = tool_result(r_fetch)
        assert res_fetch.get("isError", False) is False
        assert "structuredContent" not in res_fetch
        assert "# Fetch Heading" in tool_text(r_fetch)

        # All 3 tools in raw mode return identical full JSON in content + structuredContent.
        r_search_raw = client.call_tool(
            "deepseek_search", {"query": "raw test", "response_format": "raw"}
        )
        res_search_raw = tool_result(r_search_raw)
        assert res_search_raw["structuredContent"] == SEARCH_PAYLOAD
        assert json.loads(tool_text(r_search_raw)) == SEARCH_PAYLOAD

        r_img_raw = client.call_tool(
            "deepseek_image_search",
            {"type": "text_to_image", "query": "cat", "response_format": "raw"},
        )
        res_img_raw = tool_result(r_img_raw)
        assert res_img_raw["structuredContent"] == IMAGE_PAYLOAD
        assert json.loads(tool_text(r_img_raw)) == IMAGE_PAYLOAD

        r_fetch_raw = client.call_tool(
            "deepseek_fetch", {"url": "https://example.com/page", "response_format": "raw"}
        )
        res_fetch_raw = tool_result(r_fetch_raw)
        assert res_fetch_raw["structuredContent"] == FETCH_PAYLOAD
        assert json.loads(tool_text(r_fetch_raw)) == FETCH_PAYLOAD


def test_050_readme_is_concise_mit_and_matches_single_channel_contract() -> None:
    readme_text = (SRC_ROOT / "README.md").read_text(encoding="utf-8")
    lines = readme_text.splitlines()
    assert len(lines) <= 220, f"README still too verbose: {len(lines)} lines"
    assert "0.6.0" in readme_text
    assert "MITNC" not in readme_text
    assert "MIT" in readme_text
    assert "weigu77" in readme_text
    assert "100 QPS" in readme_text
    assert "25 QPS" in readme_text
    assert "每分钟 100 次" not in readme_text
