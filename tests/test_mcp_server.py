"""The MCP server: over real stdio in a subprocess, and in-process against the offline SEC."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

import httpx2
import pytest
from mcp import Client

from harbinger.mcp_server import server
from test_cli import AGREEMENT, CLASSIFICATION, SEARCH

TOOLS = {"find_recent_agreements", "get_agreement_text", "classify_text"}
SUPPLY = "0000000001-26-000001"
BODY = "Item 1.01 The Company entered into a Supply Agreement. Its Credit Agreement is unchanged."
WEEK = {"start_date": "2026-08-03", "end_date": "2026-08-07"}


def call(tool: str, arguments: dict):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)
    return asyncio.run(run())


def test_stdio_round_trip_with_nothing_but_protocol_on_stdout():
    env = {k: v for k, v in os.environ.items() if k != "EDGAR_USER_AGENT"}
    with subprocess.Popen([sys.executable, "-c", "import sys; from harbinger.cli import main; sys.exit(main(['mcp']))"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", env=env) as process:
        def send(method, params, **request_id):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **request_id, "method": method, "params": params}) + "\n")
            process.stdin.flush()

        def ask(number, method, params):
            send(method, params, id=number)
            answer = json.loads(process.stdout.readline())  # any other output breaks this
            assert (answer["jsonrpc"], answer["id"]) == ("2.0", number)
            return answer["result"]

        started = ask(1, "initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
        send("notifications/initialized", {})
        tools = ask(2, "tools/list", {})["tools"]
        tagged = ask(3, "tools/call", {"name": "classify_text", "arguments": {"text": BODY}})
        no_contact = ask(4, "tools/call", {"name": "find_recent_agreements", "arguments": WEEK})
        process.stdin.close()
        assert process.stdout.read() == ""
    assert process.returncode == 0

    assert started["serverInfo"]["name"] == "harbinger"
    assert {t["name"] for t in tools} == TOOLS
    assert all("untrusted data" in t["description"] and t["annotations"]["readOnlyHint"] for t in tools)
    assert set(tagged["structuredContent"]) == CLASSIFICATION
    assert [(t["tag"], t["phrase"]) for t in tagged["structuredContent"]["tags"]] == [
        ("supply", "Supply Agreement"), ("debt", "Credit Agreement")]
    assert no_contact["isError"]
    assert "EDGAR_USER_AGENT is not set" in no_contact["content"][0]["text"]


def test_find_recent_agreements(sec):
    sec.add_filing(SUPPLY, BODY)
    result = call("find_recent_agreements", {**WEEK, "ticker": "NLST"})
    assert not result.is_error
    assert set(result.structured_content) == SEARCH
    [record] = result.structured_content["agreements"]
    assert set(record) == AGREEMENT
    assert (record["company"], record["ticker"], record["accession"], record["filed_date"], record["surfaced"]) == (
        "NETLIST INC", "NLST", SUPPLY, "2026-08-05", True)
    assert [t["phrase"] for t in record["tags"]] == ["Supply Agreement", "Credit Agreement"]
    assert record["url"].endswith(f"{SUPPLY}-index.htm")


def test_the_text_comes_in_parts_that_the_tag_positions_fit(sec):
    sec.add_filing(SUPPLY, BODY)
    start, text = 0, ""
    while start is not None:
        part = call("get_agreement_text", {"accession": SUPPLY, "start": start, "max_chars": 40}).structured_content
        assert len(part["text"]) <= 40 and part["start"] == start
        start, text = part["next_start"], text + part["text"]
    assert text == BODY and part["total_chars"] == part["end"] == len(BODY)
    assert all(text[t["start"]:t["end"]] == t["phrase"] for t in part["agreement"]["tags"])


def test_an_outage_is_an_error_for_the_model(sec):
    sec.answer = lambda request: httpx2.Response(503)
    result = call("find_recent_agreements", WEEK)
    assert result.is_error
    assert "FAILED, this is not an empty result" in result.content[0].text


@pytest.mark.parametrize("tool, arguments, message", [
    ("get_agreement_text", {"accession": "123"}, "accession number looks like"),
    ("get_agreement_text", {"accession": SUPPLY, "max_chars": 50_001}, "max_chars"),
    ("get_agreement_text", {"accession": SUPPLY, "start": 5_000}, f"the text has {len(BODY)} characters"),
    ("find_recent_agreements", {**WEEK, "limit": 51}, "limit"),
    ("classify_text", {"text": ""}, "no text to classify"),
])
def test_wrong_arguments_are_explained(sec, tool, arguments, message):
    sec.add_filing(SUPPLY, BODY)
    result = call(tool, arguments)
    assert result.is_error
    assert message in result.content[0].text
