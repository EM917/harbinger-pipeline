"""What every use of SEC EDGAR here needs: a contact, honest errors and filing links."""

from __future__ import annotations

import os
import re

# SEC asks automated clients to put a name and a contact in the User-Agent.
USER_AGENT_ENV = "EDGAR_USER_AGENT"

# SEC can answer HTTP 200 with a page that says this. It is a refusal like HTTP 403.
REFUSAL = b"Your Request Originates from an Undeclared Automated Tool"


class UsageError(ValueError):
    """The request has to change. Asking again the same way gives the same error."""


class MissingContactError(UsageError):
    """No usable SEC contact in the environment, so no request may be sent."""


class EdgarSearchError(RuntimeError):
    """EDGAR did not give a complete answer, so the result is unknown, not empty."""


def edgar_user_agent() -> str:
    """The User-Agent for SEC requests, taken from EDGAR_USER_AGENT."""
    value = os.environ.get(USER_AGENT_ENV, "").strip()
    # The email check also stops "you@your-domain" copied from the README, and the
    # literal "${EDGAR_USER_AGENT}" that a client sends when the variable is not set.
    if not re.search(r"\S@\S+\.\w", value) or "example.com" in value.lower():
        raise MissingContactError(
            f"{USER_AGENT_ENV} is not set to a real contact. SEC asks automated clients to say "
            f"who they are. Set it to your own name and email, then run this again:\n"
            f'  export {USER_AGENT_ENV}="Your Name you@your-domain"\n'
            f'For an MCP server, set it under "env" in the client\'s configuration.'
        )
    if not value.isascii():  # a request header cannot carry it
        raise MissingContactError(
            f"{USER_AGENT_ENV} has characters that cannot be sent to SEC. "
            "Write your name in Latin letters without accents")
    return value


def item_codes(source: dict) -> tuple[str, ...]:
    """The items of a search result, like ("1.01", "9.01"). Empty if they are unknown: EDGAR
    gave no list, or one with something else in it. Then the filing has to be read."""
    items = source.get("items")
    known = isinstance(items, list) and all(isinstance(i, str) and re.fullmatch(r"\d\.\d\d", i) for i in items)
    return tuple(items) if known else ()


def filing_url(cik: str, accession: str) -> str:
    """The filing's index page on EDGAR. The CIK may have leading zeros."""
    folder = accession.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{folder}/{accession}-index.htm"
