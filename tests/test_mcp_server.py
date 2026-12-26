"""The MCP server: over real stdio in a subprocess, and in-process against the offline SEC."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from itertools import count
from pathlib import Path

import httpx2
import pytest
from mcp import Client

from harbinger.mcp_server import ABOUT_PILES, server
from test_cli import AGREEMENT, CLASSIFICATION, SEARCH

TOOLS = {"find_recent_agreements", "get_agreement_text", "classify_text"}
SUPPLY = "0000000001-26-000001"
LOAN = "0000000001-26-000002"
BODY = "Item 1.01 The Company entered into a Supply Agreement. Its Credit Agreement is unchanged."
WEEK = {"start_date": "2026-08-03", "end_date": "2026-08-07"}


def call(tool: str, arguments: dict):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)
    return asyncio.run(run())


@contextmanager
def stdio_server(before: str = "", **env):
    """`harbinger mcp` in its own process. Gives a function that sends a request and returns the result."""
    code = f"import sys\n{before}\nfrom harbinger.cli import main\nsys.exit(main(['mcp']))"
    env = {k: v for k, v in os.environ.items() if k != "EDGAR_USER_AGENT"} | env
    with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env) as process:
        numbers = count(1)

        def send(method, params, **request_id):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **request_id, "method": method, "params": params}) + "\n")
            process.stdin.flush()

        def ask(method, params):
            number = next(numbers)
            send(method, params, id=number)
            answer = json.loads(process.stdout.readline())  # any other output breaks this
            assert (answer["jsonrpc"], answer["id"]) == ("2.0", number)
            return answer["result"]

        started = ask("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
        assert started["serverInfo"]["name"] == "harbinger"
        send("notifications/initialized", {})
        yield ask
        process.stdin.close()
        assert process.stdout.read() == ""
    assert process.returncode == 0


def test_stdio_round_trip_with_nothing_but_protocol_on_stdout():
    with stdio_server() as ask:
        tools = ask("tools/list", {})["tools"]
        tagged = ask("tools/call", {"name": "classify_text", "arguments": {"text": BODY}})
        no_contact = ask("tools/call", {"name": "find_recent_agreements", "arguments": WEEK})
        misnamed = ask("tools/call", {"name": "find_recent_agreements", "arguments": {**WEEK, "company": "AXTI"}})
    assert {t["name"] for t in tools} == TOOLS
    assert all("untrusted data" in t["description"] and t["annotations"]["readOnlyHint"] for t in tools)
    assert all(t["inputSchema"]["additionalProperties"] is False for t in tools)
    descriptions = {t["name"]: t["description"] for t in tools}
    # Claude Code before 2.1.296 cuts a description after this many characters.
    assert max(map(len, descriptions.values())) <= 2048 and len(server.instructions) <= 2048
    for name in ("find_recent_agreements", "classify_text"):
        assert ABOUT_PILES in descriptions[name]
    for sentence in (
        "Fixed word patterns choose the pile, and no person has checked the result.",
        "worth_reading: a sentence says that the company signed or changed a business contract.",
        "unsure: the rules cannot tell, or the text could not be read.",
        "noise: the only names that the rules know in it are those of loans, share sales, mergers, leases, employment "
        "contracts and similar. It can still be a business contract, for example under a name that the rules do not know, "
        "or a lease of equipment to a customer.",
        "why gives the reason and repeats contract names from the filing.",
        "status earlier means an old one, and a new one can be missing.",
        "names is the other side: some or all can be missing, so read the text.",
        "amounts, only for a business contract, stand near it and need not be its price.",
        "tags are the types of agreement that the text names, signed or not, each at its first mention.",
    ):
        assert sentence in ABOUT_PILES
    for sentence in (
        "first worth_reading, then unsure. Every call sorts and counts only the filings it read: later calls can have "
        "worth_reading ones too.",
        "Read every unsure filing before you say that it reports a business contract, or that it does not. If its reason "
        "is text_unavailable, give the user the link.",
        "If filings_found is not 0, do this before you say that a company reported no contract: start again with "
        "include_noise, go on until next_skip is null, and read the unsure and noise filings.",
        "A company does not have to report one that is part of its normal business, and many foreign companies, such as "
        "ASML, use form 6-K, which is not searched.",
        "If next_skip is set, there are older filings: call again with skip set to it.",
        "To see newly arrived ones, start again without skip.",
    ):
        assert sentence in descriptions["find_recent_agreements"]
    [search] = [t["inputSchema"]["properties"] for t in tools if t["name"] == "find_recent_agreements"]
    assert search["include_noise"]["description"] == "Also list the filings in the pile noise."
    assert "If the pile is noise, it can still be a business contract." in descriptions["get_agreement_text"]
    assert "form 6-K, which many foreign companies use instead" in server.instructions
    assert set(tagged["structuredContent"]) == CLASSIFICATION
    assert [(t["tag"], t["phrase"]) for t in tagged["structuredContent"]["tags"]] == [
        ("supply", "Supply Agreement"), ("debt", "Credit Agreement")]
    assert no_contact["isError"]
    assert "EDGAR_USER_AGENT is not set" in no_contact["content"][0]["text"]
    assert misnamed["isError"]
    assert "find_recent_agreements has no argument company. Its arguments are: start_date, end_date, ticker," in (
        misnamed["content"][0]["text"])


FAKE_SEC = f"""
import httpx2
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
from conftest import FakeSec
fake = FakeSec()
fake.add_filing({SUPPLY!r}, {BODY!r})
fake.add_filing({LOAN!r})
del fake.bodies[{LOAN!r}]  # the server warns about this one
httpx2.HTTPTransport.handle_request = lambda transport, request: fake.handle(request)
"""


def test_stdio_carries_nothing_but_protocol_while_filings_are_fetched(tmp_path):
    with stdio_server(FAKE_SEC, EDGAR_USER_AGENT="Test Client contact@test.invalid", EDGAR_IDENTITY="",
                      EDGAR_LOCAL_DATA_DIR=str(tmp_path)) as ask:
        found = ask("tools/call", {"name": "find_recent_agreements", "arguments": {**WEEK, "ticker": "NLST"}})
        text = ask("tools/call", {"name": "get_agreement_text", "arguments": {"accession": SUPPLY}})
        unread = ask("tools/call", {"name": "get_agreement_text", "arguments": {"accession": LOAN}})
    assert [(a["accession"], a["reason"]) for a in found["structuredContent"]["agreements"]] == [
        (SUPPLY, "commercial_tag"), (LOAN, "text_unavailable")]
    assert text["structuredContent"]["text"] == BODY
    assert unread["isError"]


def test_find_recent_agreements(sec):
    sec.add_filing(SUPPLY, BODY)
    result = call("find_recent_agreements", {**WEEK, "ticker": "NLST"})
    assert not result.is_error
    assert set(result.structured_content) == SEARCH
    [record] = result.structured_content["agreements"]
    assert set(record) == AGREEMENT
    assert (record["company"], record["ticker"], record["accession"], record["filed_date"], record["pile"]) == (
        "NETLIST INC", "NLST", SUPPLY, "2026-08-05", "worth_reading")
    [signing] = record["signings"]
    assert "Supply Agreement" in signing["contract"] and signing["names"] == []
    assert [t["phrase"] for t in record["tags"]] == ["Supply Agreement", "Credit Agreement"]
    assert record["url"].endswith(f"{SUPPLY}-index.htm")


def test_the_list_can_be_continued_and_can_show_noise(sec):
    sec.add_filing(SUPPLY, BODY, filed="2026-08-06")
    sec.add_filing(LOAN, "Item 1.01 The Company entered into a Credit Agreement.", filed="2026-08-05")
    sec.add_filing("0000000001-26-000003", BODY, filed="2026-08-04")
    request = {**WEEK, "limit": 1, "skip": 1}
    result = call("find_recent_agreements", request).structured_content
    assert (result["filings_read"], result["noise"], result["next_skip"], result["agreements"]) == (1, 1, 2, [])
    result = call("find_recent_agreements", {**request, "include_noise": True}).structured_content
    assert [(a["accession"], a["pile"]) for a in result["agreements"]] == [(LOAN, "noise")]


def test_the_list_holds_what_its_description_says(sec):
    unknown = "The Company entered into a Tolling Agreement."
    for number, body in [(1, BODY), (2, f"Item 1.01 {unknown}"), (3, f"Item 1.01 {unknown} It has a Credit Agreement."),
                         (4, "unread")]:
        sec.add_filing(f"0000000001-26-00000{number}", body)
    del sec.bodies["0000000001-26-000004"]
    def listed(**arguments):
        result = call("find_recent_agreements", {**WEEK, **arguments}).structured_content
        return result["noise"], {a["accession"][-1]: (a["pile"], a["reason"]) for a in result["agreements"]}
    without_noise = {"1": ("worth_reading", "commercial_tag"), "2": ("unsure", "no_tag"), "4": ("unsure", "text_unavailable")}
    assert listed() == (1, without_noise)
    assert listed(include_noise=True) == (1, without_noise | {"3": ("noise", "noise_only")})


def test_noise_counts_only_the_filings_of_that_call(sec):
    for number, name in enumerate(["Settlement Agreement", "Credit Agreement"], 1):
        sec.add_filing(f"0000000001-26-00000{number}", f"Item 1.01 The Company entered into a {name}.")
    parts = [call("find_recent_agreements", {**WEEK, "limit": 1, "skip": skip}).structured_content for skip in (0, 1)]
    assert [(p["noise"], p["next_skip"]) for p in parts] == [(1, 1), (0, None)]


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
    ("find_recent_agreements", {**WEEK, "ticker": ""}, "the ticker is empty"),
    ("find_recent_agreements", {**WEEK, "skip": 1}, "there are only 1"),
    ("find_recent_agreements", {"start_date": "2026-08-03", "to_date": "2026-08-04"}, "no argument to_date"),
    ("get_agreement_text", {"accession": SUPPLY, "offset": 5, "length": 9}, "no argument length, offset"),
    ("classify_text", {"text": BODY, "language": "en"}, "no argument language"),
    ("classify_text", {}, "text"),
    ("no_such_tool", {"text": BODY}, "Unknown tool"),
    ("classify_text", {"text": ""}, "no text to classify"),
])
def test_wrong_arguments_are_explained(sec, tool, arguments, message):
    sec.add_filing(SUPPLY, BODY)
    result = call(tool, arguments)
    assert result.is_error
    assert message in result.content[0].text
