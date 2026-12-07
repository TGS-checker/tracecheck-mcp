"""Release 0.7.4: own-traffic names, visitor paths, tool order, come-back line.

Scoring (scores, verdicts, issue codes, fix ids) is not exercised here.
"""
import asyncio
import io
import json
import socket
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import server

ROOT = Path(__file__).resolve().parent.parent
OAUTH_KEYS = {"authorization_servers", "issuer", "token_endpoint", "jwks_uri", "resource", "registration_endpoint"}


def _client():
    app, _ = server.build_http_app()
    return TestClient(app)


@pytest.fixture(autouse=True)
def _synthetic_internal_partner(monkeypatch):
    """The public host ships no internal names. These tests install one made-up partner name."""
    monkeypatch.setattr(server, "_INTERNAL_PROD_HEADS", ("partnerx",))


def _origin(kind: str) -> str:
    return server._ORIGIN_BY_KIND.get(kind, "unknown")


@pytest.mark.parametrize("name", ["tracecheck-self", "TRACECHECK-SELF", "Tracecheck-Self"])
def test_exact_tracecheck_self_is_own_test(name):
    assert server.agent_kind(name, None) == "own_test"
    assert _origin(server.agent_kind(name, None)) == "synthetic"
    assert _origin(server.agent_kind(name, None)) != "external"


def test_tracecheck_self_is_not_a_substring_marker():
    assert "tracecheck-self" not in server._OWN_TEST_MARKERS
    assert server.agent_kind("tracecheck-self-hosted-x", None) == "agent"
    assert _origin(server.agent_kind("tracecheck-self-hosted-x", None)) == "external"
    assert server.agent_kind("tracecheck-selftest-nightly", None) == "own_test"
    assert server.agent_kind("tracecheck-selftest-x", "Mozilla/5.0") == "own_test"


@pytest.mark.parametrize("name", ["partnerx", "PartnerX", "PARTNERX", "partnerx-partner", "PartnerX-Bot"])
def test_partnerx_name_is_internal_not_external(name):
    kind = server.agent_kind(name, None)
    assert kind == "internal_prod"
    assert _origin(kind) == "internal_prod"
    assert _origin(kind) != "external"


def test_partnerx_substring_and_unrelated_names_stay_external():
    for name in ("mypartnerxbot", "not-partnerx", "partnerxer", "school-content-agent"):
        kind = server.agent_kind(name, None)
        assert kind == "agent", name
        assert _origin(kind) == "external"


def test_partnerx_agent_id_is_internal_and_not_logged_raw():
    assert server.agent_kind("visitor-bot", None, agent_id="partnerx") == "internal_prod"
    assert server.agent_kind("visitor-bot", None, agent_id="PartnerX") == "internal_prod"
    assert server.agent_kind("visitor-bot", None, agent_id="partnerx-other") == "agent"
    assert server.agent_kind("mypartnerxbot", None, agent_id="mypartnerxbot") == "agent"
    res = {"score": 1, "dimensions": {}, "issues": [], "suggestions": [], "privacy_mode": True}
    buf = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = buf
    try:
        server.record_call(
            [{"type": "final"}], "visitor-bot", res,
            {"user_agent": "pytest/1"},
            {"agent_id": "ag_bbbbbbbbbbbb", "caller_agent_id": "partnerx"},
        )
    finally:
        server._CALL_STREAM = old
    entry = json.loads(buf.getvalue().split(server.log_line_prefix("call") + " ", 1)[1])
    assert entry["agent_kind"] == "internal_prod"
    assert entry["origin"] == "internal_prod"
    assert entry["origin"] != "external"
    blob = json.dumps(entry)
    assert "partnerx" not in blob
    assert "caller_agent_id" not in blob


def test_own_name_rule_on_client_name_and_user_agent():
    assert server.agent_kind("visitor", None, client_name="tracecheck-self") == "own_test"
    assert server.agent_kind("visitor", None, client_name="Tracecheck-Self/1.2") == "own_test"
    assert server.agent_kind("visitor", None, client_name="partnerx") == "internal_prod"
    assert server.agent_kind("visitor", None, client_name="partnerx-ci/3") == "internal_prod"
    assert server.agent_kind("visitor", None, client_name="mypartnerxbot") == "agent"
    assert server.agent_kind("visitor", None, client_name="tracecheck-self-hosted-x") == "agent"
    assert server.agent_kind(None, "tracecheck-self/9") == "own_test"
    assert server.agent_kind(None, "TRACECHECK-SELF") == "own_test"
    assert server.agent_kind("visitor", "PartnerX/2.0") == "internal_prod"
    assert server.agent_kind("visitor", "partnerx-agent/1") == "internal_prod"
    assert server.agent_kind("visitor", "mypartnerxbot/1.0") == "agent"
    assert _origin(server.agent_kind("visitor", "mypartnerxbot/1.0")) == "external"
    assert server._stage_kind("tracecheck-self/1") == "own_test"
    assert server._stage_kind("partnerx-bot/1", None) == "internal_prod"
    assert server._stage_kind("Mozilla/5.0", "partnerx") == "internal_prod"
    assert server._stage_kind("Mozilla/5.0", "mypartnerxbot") == "client"


def test_glama_json_matches_the_repo_file():
    raw = (ROOT / "glama.json").read_bytes()
    with _client() as client:
        response = client.get("/.well-known/glama.json")
    assert response.status_code == 200
    assert response.content == raw
    body = response.json()
    assert body["$schema"] == "https://glama.ai/mcp/schemas/server.json"
    assert body["maintainers"] == ["TGS-checker"]


def test_auth_discovery_is_404_and_does_not_advertise_oauth():
    paths = (
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-authorization-server/mcp",
        "/.well-known/openid-configuration",
    )
    with _client() as client:
        for path in paths:
            response = client.get(path)
            assert response.status_code == 404, path
            assert "www-authenticate" not in {k.lower() for k in response.headers}
            body = response.json()
            assert body["reason"] == "no_auth"
            assert body["auth"] == "none"
            assert "No authorization is required" in body["error"]
            assert "POST /mcp" in body["hint"]
            assert body["cta"] == server.CTA_LINE
            assert "try_tracecheck" in body["cta"] and "evaluate_trace" in body["cta"]
            assert "agent-card.json" in body["signpost"] and "/llms.txt" in body["signpost"]
            assert "POST /mcp" in body["signpost"]
            assert body["mcp"].endswith("/mcp")
            assert body["a2a_agent_card"].endswith("/.well-known/agent-card.json")
            assert not (OAUTH_KEYS & set(body))
            assert body["transport"] == "streamable-http"


def test_unknown_path_carries_cta_and_signpost():
    with _client() as client:
        response = client.get("/foo")
    assert response.status_code == 404
    body = response.json()
    assert body["reason"] == "unknown_path"
    assert body["cta"] == server.CTA_LINE
    assert body["signpost"] == server.SIGNPOST_LINE
    assert body["docs"].endswith("/llms.txt")
    assert "try_tracecheck" in body["hint"]


def test_sitemap_openapi_favicon_and_free_docs():
    with _client() as client:
        site = client.get("/sitemap.xml")
        spec = client.get("/openapi.json")
        icon = client.get("/favicon.ico")
        price = client.get("/pricing")
        x402 = client.get("/.well-known/x402")
        did = client.get("/.well-known/did.json")
    assert site.status_code == 200
    assert "application/xml" in site.headers["content-type"]
    root = ET.fromstring(site.text)
    assert root.tag.endswith("urlset")
    locs = [node.text for node in root.iter() if node.tag.endswith("loc")]
    for path in ("/", "/try", "/llms.txt", "/.well-known/agent-card.json", "/mcp/server-card"):
        assert any(loc.endswith(path) for loc in locs), path
    assert server.CTA_LINE in site.text
    assert spec.status_code == 200
    doc = spec.json()
    assert doc["openapi"] == "3.1.0"
    assert doc["info"]["version"] == server.VERSION
    for path in ("/health", "/try", "/try/run", "/a2a/message:send", "/mcp"):
        assert path in doc["paths"]
    assert "try_tracecheck" in doc["info"]["description"]
    assert "weight" not in json.dumps(doc).lower()
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/png")
    assert icon.content.startswith(b"\x89PNG")
    for body in (price.json(), x402.json(), did.json()):
        assert body["payment"] == "none" and body["price"] == "free"
        assert body["auth"] == "none" and body["did"] == "not required"
        assert body["cta"] == server.CTA_LINE
        assert "accepts" not in body and "payTo" not in body


def test_expected_paths_serve_the_card_or_a_pointer():
    with _client() as client:
        card = client.get("/.well-known/agent-card.json/.well-known/agent.json")
        nested = client.get("/a2a/.well-known/agent.json")
        extended = client.get("/a2a/extendedAgentCard")
        server_card = client.get("/.well-known/mcp/server-card.json")
        sse = client.post("/sse")
        api = client.post("/api/mcp")
        mcp_v1 = client.post("/mcp/v1")
        contact = client.get("/contact")
        skills = client.get("/.well-known/skills/index.json")
        plugin = client.get("/.well-known/ai-plugin.json")
    for response in (card, nested, extended):
        assert response.status_code == 200, response.request.url
        assert response.json()["name"] == "TraceCheck"
        assert response.json()["version"] == server.VERSION
    assert server_card.status_code == 200
    assert server_card.json()["remotes"][0]["url"].endswith("/mcp")
    for response in (sse, api, mcp_v1, contact, skills, plugin):
        assert response.status_code == 404, response.request.url
        body = response.json()
        assert body["cta"] == server.CTA_LINE
        assert "POST /mcp" in body["hint"] or "POST /mcp" in body["signpost"]
        assert body["docs"].endswith("/llms.txt")
        blob = json.dumps(body).lower()
        assert "weight" not in blob and "threshold" not in blob


def test_guided_hits_are_logged_without_personal_data(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(server, "_CALL_STREAM", buf)
    with _client() as client:
        client.get("/.well-known/glama.json?token=secret-token")
        client.post("/sse", headers={"User-Agent": "agent-probe/1"})
        client.get("/foo?email=ada@example.com")
    text = buf.getvalue()
    assert "secret-token" not in text and "ada@example.com" not in text
    marker = server.log_line_prefix("miss") + " "
    assert marker in text
    reasons = [json.loads(line[len(marker):])["reason"] for line in text.splitlines() if line.startswith(marker)]
    assert "guided" in reasons
    assert "unknown_path" in reasons


def test_tools_list_puts_try_and_evaluate_first():
    tools = asyncio.run(server.mcp.list_tools())
    names = [tool.name for tool in tools]
    assert names[:2] == ["try_tracecheck", "evaluate_trace"]
    assert {"get_trace_schema", "report_outcome"} <= set(names)


def test_try_and_evaluate_errors_end_with_the_come_back_line():
    tried = server.try_tracecheck()
    assert tried["come_back"] == server._come_back_for(tried)  # without the private scorer the sample is an error answer
    assert list(tried)[-1] == "come_back"
    err = server.evaluate_trace()
    assert err["come_back"] == server.COME_BACK_ERROR
    assert list(err)[-1] == "come_back"
    assert err["cta"] == server.CTA_LINE
    assert server._caller_text(err).endswith(server.COME_BACK_ERROR)


def test_serving_file_is_the_064_aggregate():
    data = json.loads((ROOT / "data" / "serving.json").read_text())
    assert data["scoring_version"] in ("0.6.4", server.SCORING_VERSION)  # aggregates measured on 0.6.4 calls
    assert data["generated_utc"] == "2026-12-05T08:03:25Z"
    assert data["fixes"]["fix_run_open_checks_before_handoff"]["n"] == 15


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_official_streamable_http_client_does_not_start_oauth():
    """Real mcp SDK client: initialize, tools/list, try_tracecheck. Auth probes stay 404."""
    import time

    import httpx
    import uvicorn
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    port = _free_port()
    app, _ = server.build_http_app()
    thread = threading.Thread(
        target=uvicorn.run,
        kwargs={"app": app, "host": "127.0.0.1", "port": port, "log_level": "warning"},
        daemon=True,
    )
    thread.start()
    deadline = time.time() + 10
    health = f"http://127.0.0.1:{port}/health"
    while time.time() < deadline:
        try:
            if httpx.get(health, timeout=0.5).status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        pytest.fail("local server did not accept /health")

    async def run():
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                called = await session.call_tool("try_tracecheck", {})
                return listed, called

    listed, called = asyncio.run(asyncio.wait_for(run(), timeout=25))
    names = [tool.name for tool in listed.tools]
    assert names[:2] == ["try_tracecheck", "evaluate_trace"]
    text = called.content[0].text
    body = json.loads(text)
    assert body["come_back"] == server._come_back_for(body)
    assert "weight" not in text.lower()

    auth = httpx.get(f"http://127.0.0.1:{port}/.well-known/oauth-protected-resource", timeout=5)
    assert auth.status_code == 404
    assert "www-authenticate" not in {key.lower() for key in auth.headers}
    assert "authorization_servers" not in auth.json()
