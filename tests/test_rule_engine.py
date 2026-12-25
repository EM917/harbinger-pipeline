"""The tagger: several agreement types per filing, each with its phrase and position."""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

import pytest

from harbinger.rule_engine import COMMERCIAL_TAGS, NOISE_TAGS, find_tags, triage

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
RULES = (ROOT / "RULES.md").read_text(encoding="utf-8")
SUPPLY_DEAL = "Item 1.01 Entry into a Material Definitive Agreement. The Company entered into a Supply Agreement with a customer."


def phrases(text: str) -> dict[str, str]:
    return {t.tag: t.phrase for t in find_tags(text)}


def committed_log() -> sqlite3.Connection:
    return sqlite3.connect(f"{(ROOT / 'data' / 'funnel_log.db').as_uri()}?mode=ro", uri=True)


# ---- several agreements in one filing ----

def test_license_supply_and_share_sale_in_one_filing():
    # The shape of Netlist's 8-K about Samsung (0001104659-26-090641), which the old
    # rules dropped as "financing". SEC refused an anonymous download, so the text is
    # synthetic and says so.
    text = (FIXTURES / "synthetic" / "three_agreements_in_one_filing.txt").read_text(encoding="utf-8")
    result = triage(text)
    assert {t.tag: t.phrase for t in result.tags} == {
        "license": "Patent Cross License Agreement",
        "supply": "Supply Agreement",
        "equity_financing": "Securities Purchase Agreement",
    }
    assert (result.surfaced, result.reason) == (True, "commercial_tag")


def test_the_real_netlist_excerpt_is_surfaced_now():
    with committed_log() as conn:
        excerpt, old_label = conn.execute(
            "SELECT body_excerpt, rejection_label FROM raw_hits JOIN triage_decisions USING (accession_number) "
            "WHERE accession_number = '0001104659-26-090641'"
        ).fetchone()
    assert old_label == "financing_marker"
    assert phrases(excerpt) == {"license": "Patent Cross License Agreement"}
    assert triage(excerpt).surfaced


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.txt")), ids=lambda p: p.stem)
def test_every_tag_points_at_its_exact_phrase(path):
    text = path.read_text(encoding="utf-8")
    tags = find_tags(text)
    assert tags
    assert all(text[t.start:t.end] == t.phrase for t in tags)
    assert list(tags) == sorted(tags, key=lambda t: t.start)


# ---- the decision ----

@pytest.mark.parametrize("mention", [
    "The Company's existing Credit Agreement, dated May 1, 2024, remains in effect.",
    "The Company is also party to a promissory note and an Office Lease.",
    "The Company may sell shares in a private placement.",
])
def test_a_side_mention_does_not_hide_a_supply_agreement(mention):
    result = triage(f"{SUPPLY_DEAL} {mention}")
    assert result.surfaced
    assert {t.group for t in result.tags} == {"commercial", "noise"}


def test_noise_alone_is_held_back():
    result = triage("On June 1, 2026, the Company entered into a Credit Agreement with a bank.")
    assert (result.surfaced, result.reason) == (False, "noise_only")


@pytest.mark.parametrize("name", [
    "Cooperation Agreement", "Credit, Pledge and Security Agreement",  # noise names are not joined with others
    "Equity Sales Agreement",  # the word in front of this name is not a sign
])
def test_an_unknown_agreement_goes_to_a_person(name):
    result = triage(f"On May 26, 2026, the Company entered into a {name} with a shareholder.")
    assert (result.surfaced, result.reason, result.tags) == (True, "no_tag", ())


def test_market_cap_is_ignored_unless_a_limit_is_given():
    assert triage(SUPPLY_DEAL, market_cap_mm=900_000).surfaced
    assert triage(SUPPLY_DEAL, market_cap_mm=900_000).cap_resolved is None


@pytest.mark.parametrize("cap, surfaced, reason, resolved", [
    (4_999, True, "commercial_tag", True),
    (5_000, False, "over_market_cap", True),
    (None, True, "commercial_tag", False),
])
def test_market_cap_limit(cap, surfaced, reason, resolved):
    result = triage(SUPPLY_DEAL, market_cap_mm=cap, max_market_cap_mm=5_000)
    assert (result.surfaced, result.reason, result.cap_resolved) == (surfaced, reason, resolved)


# ---- wording ----

@pytest.mark.parametrize("text, tag, phrase", [
    ("a long-term supply agreement", "supply", "supply agreement"),
    ("a Master Supplier Agreement", "supply", "Supplier Agreement"),
    ("a Software-as-a-Service Agreement", "customer_services", "Service Agreement"),
    ("a service and maintenance agreement", "customer_services", "service and maintenance agreement"),
    ("a Capacity Reservation Agreement", "supply", "Capacity Reservation Agreement"),
    ("a Technology Exchange and Crosslicense Agreement", "license", "Crosslicense Agreement"),
    ("a five-year cross-license", "license", "cross-license"),
    ("a License and Release Agreement", "license", "License and Release Agreement"),
    ("two Distributorship Agreements", "distribution", "Distributorship Agreements"),
    ("a Master Strategic Agreement", "collaboration", "Strategic Agreement"),
    ("a supply and distribution agreement", "supply", "supply and distribution agreement"),
    ("the Purchasing Agreement with a hospital group", "customer_services", "Purchasing Agreement"),
    ("a Product Sales Agreement", "customer_services", "Product Sales Agreement"),
    ("an agreement and statement of work", "customer_services", "statement of work"),
    ("a Manufacturing and Supply Agreement", "manufacturing", "Manufacturing and Supply Agreement"),
    ("SUPPLY AND SUPPORT AGREEMENT", "supply", "SUPPLY AND SUPPORT AGREEMENT"),
    ("SUPPLY, LICENSE, AND SUPPORT AGREEMENT", "supply", "SUPPLY, LICENSE, AND SUPPORT AGREEMENT"),
    ("a Material Definitive AgreementSupply Agreement", "supply", "Supply Agreement"),
    ("a Second Amendment to Credit Agreement", "debt", "Credit Agreement"),
    ("two lines of credit", "debt", "lines of credit"),
    ("a Revolving Credit and Security Agreement", "debt", "Credit and Security Agreement"),
    ("a Common Stock Purchase Agreement", "equity_financing", "Common Stock Purchase Agreement"),
    ("a Stock Purchase Agreement", "merger_acquisition", "Stock Purchase Agreement"),
    ("the Third Amendment to Lease", "lease", "Amendment to Lease"),
    ("an employment agreement", "employment", "employment agreement"),
    ("a warrant inducement offer letter", "warrant_exchange", "warrant inducement"),
    ("the Sponsor Letter Agreement", "spac", "Sponsor Letter Agreement"),
])
def test_wording(text, tag, phrase):
    assert phrases(text).get(tag) == phrase


@pytest.mark.parametrize("text, tags", [
    # A share sale program, not a distribution deal, also under its short name.
    ("an Equity Distribution Agreement (the “Distribution Agreement”). The Distribution Agreement ends in 2027.",
     {"equity_financing"}),
    ("a Sales Agreement for shares under its Registration Statement on Form S-3", {"equity_financing"}),
    ("a transition services agreement after closing the Merger Agreement", {"merger_acquisition"}),
    ("a Transition Service Agreement after closing the Merger Agreement", {"merger_acquisition"}),
    ("a Transitional Service Agreement (the “Service Agreement”). The Service Agreement ends in 2027", set()),
    ("an Employment Service Agreement with its new manager", set()),
    ("an Executive Service Agreement (the “Service Agreement”) with its new manager", set()),
    ("a Director’s Service Agreement and a director service agreement", set()),
    ("an Employment Services Agreement with a staffing company", {"customer_services"}),
    ("a License and Release Agreement", {"license"}),  # not a lease
    ("a Share Exchange Agreement (the “Exchange Agreement”)", {"merger_acquisition"}),
    ("an Equity Line of Credit Agreement", {"equity_financing"}),
    ("a warrant inducement offer letter", {"warrant_exchange"}),  # not employment
    ("an Inducement Offer Letter to a holder of warrants, whose employment ended", {"warrant_exchange"}),
    ("a Common Stock Purchase Agreement", {"equity_financing"}),  # not the purchase of a company
    ("a Preferred Stock Purchase Agreement", {"equity_financing"}),
    ("a Product Sales Agreement. The Company also filed a registration statement", {"customer_services"}),
    ("an Equipment Sales Agreement. The Company also filed a registration statement", {"customer_services"}),
    ("its “at the market” offering program", {"equity_financing"}),
    ("capital needed to perform customer contracts", set()),
    ("the Company purchased a Distribution Agreement and an Equity Distribution Agreement",
     {"distribution", "equity_financing"}),
])
def test_lookalikes(text, tags):
    assert set(phrases(text)) == tags


# ---- joined names ----

@pytest.mark.parametrize("name, tag", [
    ("license and royalty agreement", "license"),
    ("patent license and settlement agreement", "license"),
    ("supply and quality agreement", "supply"),
    ("Supply and quality Agreement", "supply"),
    ("supply/quality agreement", "supply"),
    ("collaboration and research agreement", "collaboration"),
    ("distribution and promotion agreement", "distribution"),
    ("offtake and prepayment agreement", "supply"),
    ("license, supply and technology transfer agreement", "license"),
    ("license and stock purchase agreement", "license"),
    ("Joint Venture and Shareholders' Agreement", "collaboration"),
    ("Joint Venture and Shareholders\u2019 Agreement", "collaboration"),
    ("joint venture and shareholders\u2019 agreement", "collaboration"),
    ("License and Right of First Refusal Agreement", "license"),
    ("license and right to purchase agreement", "license"),
    ("License and Right to Purchase Agreement", "license"),
    ("License and Option to Purchase Agreement", "license"),
    ("SUPPLY AND TRANSFER OF TECHNOLOGY AGREEMENT", "supply"),
    ("Supply and 3PL Agreement", "supply"),
    ("Supply and take\u2011or\u2011pay Agreement", "supply"),
    ("Supply and LP\u2011Gas Storage Agreement", "supply"),
    ("Supply and All Risk Agreement", "supply"),
    ("SUPPLY AND ALL RISK AGREEMENT", "supply"),
    ("Supply and A&B Services Agreement", "supply"),
    ("supply and on-site support agreement", "supply"),
    ("License, Development, & Commercialization Agreement", "license"),
    ("License / Royalty Agreement", "license"),
    ("Supply and/or Tolling Agreement", "supply"),
    ("supply, tolling and/or storage agreement", "supply"),
    ("License and U.S. Commercialization Agreement", "license"),
    ("license and non-U.S. promotion agreement", "license"),
    ("LICENSE, U.K. AND E.U. PROMOTION AGREEMENT", "license"),
    ("Supply and Loan Agreement", "supply"),
    ("supply and loan agreement", "supply"),
    ("supply, installation & lease agreement", "supply"),
    ("supply, lease and maintenance agreement", "supply"),
    ("supply, credit, storage, and security agreement", "supply"),
    ("supply, lease, storage, transport, billing, marketing, delivery and support agreement", "supply"),
    ("supply and credit risk data exchange agreement", "supply"),
    ("license and security monitoring agreement", "license"),
    ("supply, lease and technical support agreement", "supply"),
    ("license, security and data processing agreement", "license"),
    ("supply and credit support agreement", "supply"),
    ("supply & loan facility agreement", "supply"),
    ("supply and/or loan agreement", "supply"),
    ("supply/lease agreement", "supply"),
    ("supply / lease agreement", "supply"),
    ("Supply, Storage, Transport, Marketing, Delivery, Billing and Technical Support Agreement", "supply"),
])
def test_a_joined_name_is_found_in_any_letter_case(name, tag):
    text = f"On August 4, 2026, the Company entered into a {name} with Example. It also repaid a promissory note."
    assert triage(text).surfaced
    assert phrases(text)[tag] == name


@pytest.mark.parametrize("name", [  # known limits
    "License (Non-Exclusive) Agreement", "License \u2013 Technology Transfer Agreement", "Supply Framework Agreement",
    "Supply, Storage, Transport, Marketing, Delivery, Billing and Extended Technical Support Agreement",
    "supply and equipment lease agreement", "License and Version 2.0 Support Agreement",
])
def test_joined_names_that_are_not_found(name):
    assert not triage(f"The Company entered into a {name}. The Credit Agreement was amended.").surfaced


@pytest.mark.parametrize("text", [
    "provides banking services and entered into a credit agreement",
    "provides banking services and amended credit agreements",
    "provides commercial, investment banking and other services under agreements",
    "signed a commercial and industrial loan agreement",
    "may not end any license, permit, lease or other agreement",
    "may not end any lease, license or loan agreement",
    "limits its lease, license and loan agreements",
    "limits its license and loan facility agreements",
    "ended its license, loan agreement and lease agreement",
    "ended its license, loan facility agreement",
    "sells pumps through distribution and has loan agreements with two banks",
    "granted a license, and its credit agreement ends in 2027",
    "changed the ABC Supply and Distribution credit agreement",
    "needs steel supply; quality agreements are signed later",
])
def test_running_text_is_not_a_joined_name(text):
    assert {t.group for t in find_tags(f"The Company {text}.")} <= {"noise"}


def test_every_word_that_ends_a_joined_name():
    lists = re.findall(r"^- (?:small words and verbs|the first word of).*?: (.+?)\. ", RULES, re.DOTALL | re.MULTILINE)
    small, noise = [re.split(r",\s+", words) for words in lists]
    assert (len(small), len(noise)) == (85, 9)
    for word in [*small, *noise]:
        assert phrases(f"It has supply and {word} outsourcing agreements.") == {}, word
        assert phrases(f"The Supply and {word.title()} Outsourcing Agreement.") != {}, word


# ---- a look-alike with a short name, next to a real contract ----

@pytest.mark.parametrize("text, tag, phrase", [
    # The quotes define the real contract, not the share sale.
    ("the Company entered into an Equity Distribution Agreement with Example Securities LLC. On the same date, the "
     "Company entered into an exclusive Distribution Agreement with Example Medical GmbH (the “Distribution "
     "Agreement”), under which Example Medical will distribute the Company’s products in Germany.",
     "distribution", "Distribution Agreement"),
    ("the Company closed the Asset Purchase Agreement. The parties signed a Transition Services Agreement and a "
     "Master Services Agreement (the “Services Agreement”) under which the Company will process claims for the buyer.",
     "customer_services", "Master Services Agreement"),
    # The quotes define the look-alike, and the real contract is another one.
    ("in connection with the Asset Purchase Agreement, the parties entered into a Transition Services Agreement (the "
     "“Services Agreement”). Separately, the Company and Acme entered into a Master Services Agreement for cloud "
     "hosting worth $50 million.", "customer_services", "Master Services Agreement"),
    ("the Company entered into a Separation and Distribution Agreement (the “Distribution Agreement”) and a Tax "
     "Matters Agreement. The Company also entered into an Exclusive Distribution Agreement with Acme for its pumps, "
     "and amended its Credit Agreement.", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement (the “Distribution Agreement”). It also entered into "
     "a distribution agreement with Acme for its pumps.", "distribution", "distribution agreement"),
    # The quotes define a contract that has another name.
    ("the Company entered into an Equity Distribution Agreement with a bank and a five-year sales contract with Acme "
     "(the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank and an exclusive arrangement with Acme "
     "(the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank. It also entered into a distributorship "
     "with Acme (the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company signed an Equity Distribution Agreement with a bank. The Company also signed a five-year exclusive "
     "distributorship with Meridia Medical (the “Distribution Agreement”), under which Meridia will buy 4,000 pumps a "
     "year. The Distribution Agreement renews in 2031.", "distribution", "Distribution Agreement"),
    ("the Company closed the Asset Purchase Agreement and signed a Transition Services Agreement. It also signed a "
     "ten-year outsourcing deal with the buyer worth $300 million (the “Services Agreement”). Under the Services "
     "Agreement the Company will process claims.", "customer_services", "Services Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank and an outsourcing agreement with Acme "
     "(the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank and closed a five-year deal with Acme "
     "(the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank and an exclusive distributorship with "
     "Acme (the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company entered into an Equity Distribution Agreement with a bank and entered into five-year terms with "
     "Acme (the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company signed an Equity Distribution Agreement with a bank and signed five-year terms with Acme (the "
     "“Distribution Agreement”).", "distribution", "Distribution Agreement"),
    ("the Company executed an Equity Distribution Agreement with a bank and executed five-year terms with Acme (the "
     "“Distribution Agreement”).", "distribution", "Distribution Agreement"),
    # A new sentence is about something new, whatever its verb is.
    ("the Company entered into an Equity Distribution Agreement with Example Securities LLC. Meridia Medical was "
     "appointed as its distributor in Japan (the “Distribution Agreement”).", "distribution", "Distribution Agreement"),
    # The quotes define the look-alike first, and a real contract later.
    ("the Company entered into an Equity Distribution Agreement (the “Distribution Agreement”). It also entered into "
     "a distributorship with Acme (the “Distribution Agreement”). The Distribution Agreement ends in 2031.",
     "distribution", "Distribution Agreement"),
    # Without capitals it is not the short name.
    ("the Company entered into an Equity Distribution Agreement (the “Distribution Agreement”). It also extended the "
     "distribution agreement with Acme.", "distribution", "distribution agreement"),
    # "Services Agreement" is not the short name "Service Agreement".
    ("the Company closed the sale under the Merger Agreement and entered into a Transition Service Agreement (the "
     "“Service Agreement”) with the buyer. It also renewed the Services Agreement with Example Health, its largest "
     "customer, for $60 million.", "customer_services", "Services Agreement"),
    ("the Company entered into an Executive Service Agreement (the “Service Agreement”) with its new chief executive. On "
     "the same day it extended the Services Agreement with Example Health. The Credit Agreement was also amended.",
     "customer_services", "Services Agreement"),
    ("the Company entered into an Executive Service Agreement with its new chief executive and extended its hosting for "
     "Example Health (the “Services Agreement”).", "customer_services", "Services Agreement"),
    # The share sale has no short name, so "the Distribution Agreement" is a contract of its own.
    ("the Company entered into an Equity Distribution Agreement and extended the Distribution Agreement with Acme.",
     "distribution", "Distribution Agreement"),
])
def test_a_real_contract_next_to_a_lookalike_is_surfaced(text, tag, phrase):
    result = triage(f"Item 1.01 Entry into a Material Definitive Agreement. On August 4, 2026, {text}")
    assert (result.surfaced, result.reason) == (True, "commercial_tag")
    assert {t.tag: t.phrase for t in result.tags}[tag] == phrase


@pytest.mark.parametrize("word", ["the", "this", "such", "said", "each"])
def test_words_that_refer_back_to_a_lookalike(word):
    text = f"an Equity Distribution Agreement (the “Distribution Agreement”). Sales under {word} Distribution Agreement end."
    assert set(phrases(text)) == {"equity_financing"}


def test_a_short_name_can_be_given_to_another_contract():
    # The second "Exchange Agreement" is the one that "the Exchange Agreement" then means. Its
    # sign of a share sale stands far behind the definition.
    terms = "The terms of the swap are set out in its schedules. " * 10
    text = ("On August 4, 2026, the Company entered into a Share Exchange Agreement (the “Exchange Agreement”). It then "
            f"signed a swap with a lender (the “Exchange Agreement”). {terms}Under the Exchange Agreement, the lender "
            "gets common stock.")
    [tag] = [t for t in find_tags(text) if t.tag == "warrant_exchange"]
    assert tag.start == text.rindex("Exchange Agreement")


@pytest.mark.parametrize("signing", [
    "entered into on May 1, 2024", "entered into as of May 1, 2024", "entered into by the Company",
    "entered into with Example Bank", "entered into between the Company and Example Bank",
    "entered into among the Company and two banks", "entered into in May 2024", "assigned to Example Bank",
])
def test_the_signing_of_a_lookalike_is_not_another_contract(signing):
    text = f"The Company amended the Equity Distribution Agreement {signing} (the “Distribution Agreement”)."
    assert set(phrases(text)) == {"equity_financing"}


BANKS = ", ".join(f"Example Securities Number {n} LLC" for n in range(12))


@pytest.mark.parametrize("text, tags", [
    ('an Equity Distribution Agreement (the "Distribution Agreement," and the offering, the "Offering"). Sales under '
     "the Distribution Agreement are made by the agent.", {"equity_financing"}),
    (f"an Equity Distribution Agreement with {BANKS} (the “Distribution Agreement”). Such Distribution Agreement ends "
     "in 2027.", {"equity_financing"}),
    # The signing of the look-alike itself, and names with periods.
    ("Amendment No. 1 to the Equity Distribution Agreement, originally entered into on May 1, 2024 with Example "
     "Securities LLC (as amended, the “Distribution Agreement”). Sales under the Distribution Agreement are made under "
     "the Company’s registration statement.", {"equity_financing"}),
    ("an amendment of the Equity Distribution Agreement, signed by Example Bank and executed as of May 1, 2024 (the "
     "“Distribution Agreement”).", {"equity_financing"}),
    ("an Equity Distribution Agreement with J.P. Example Securities LLC, Example & Co. LLC, B. Example Securities, "
     "Inc., Example, Inc. and U.S. Example Investments, Inc. (the “Distribution Agreement”).", {"equity_financing"}),
    ("Equity Distribution Agreements with two banks (each, a “Distribution Agreement”). Each Distribution Agreement "
     "ends in 2027.", {"equity_financing"}),
    ("a Merger Agreement and a Separation and Distribution Agreement (the “Spin-Off Agreement” or the “Distribution "
     "Agreement”). The Distribution Agreement sets out the split.", {"merger_acquisition"}),
    ("a Merger Agreement and a Transitional Services Agreement (the “Services Agreement”). This Services Agreement ends "
     "after a year.", {"merger_acquisition"}),
    ("a Merger Agreement and a Transition Services Agreement (the “Services Agreement”). THE SERVICES AGREEMENT ends "
     "after a year. The Services\u2011Agreement cannot be renewed.", {"merger_acquisition"}),
    ("Equity Distribution Agreements with two banks (each, a “Distribution Agreement”). The Distribution Agreements "
     "end in 2027.", {"equity_financing"}),
    ("a Loan Agreement and a Limited Partnership Agreement (the “Partnership Agreement”). The Partnership Agreement "
     "names the general partner.", {"debt"}),
    ("a Stock Exchange Agreement (the “Exchange Agreement”). Under the Exchange Agreement, all shares of Target are "
     "exchanged for shares of the Company.", {"merger_acquisition"}),
])
def test_the_short_name_of_a_lookalike_is_not_a_contract_of_its_own(text, tags):
    result = triage(f"On August 4, 2026, the Company entered into {text}")
    assert ({t.tag for t in result.tags}, result.surfaced) == (tags, False)


# ---- names that commercial contracts and share sales both use ----

@pytest.mark.parametrize("contract, tag", [
    ("an LNG Sale and Purchase Agreement (the “SPA”) under which the Company will sell 1.0 million tonnes per year of "
     "liquefied natural gas to Example Energy for 20 years", "supply"),
    ("a fifteen-year Power Purchase Agreement with a utility", "supply"),
    ("a Software Subscription Agreement with Example Bank, its largest customer, worth $60 million over five years",
     "customer_services"),
    ("a Master Subscription Agreement with Example Bank worth $60 million", "customer_services"),
    ("a 15-year Data Center Lease Agreement under which Example Cloud will use 250 MW for $7 billion",
     "customer_services"),
    ("a Datacentre Lease with Example Cloud", "customer_services"),
    ("a five-year Hosting Agreement under which it will host 40 MW of computers", "customer_services"),
    ("a Colocation Agreement with Example Cloud", "customer_services"),
    ("a Lease Agreement (the “Lease Agreement”) with Example Cloud for its data center in Ohio. The Lease Agreement "
     + "runs for 15 years. " * 40 + "A copy of the Lease Agreement will be filed", None),
    ("a Lease Agreement with Example Cloud for its data centre in Leeds", None),
    ("a Lease Agreement with Example Cloud. " + "It runs for 15 years. " * 100 + "The data center is in Ohio", None),
    ("a lease of 250 MW in its data center to Example Cloud. The Lease Agreement runs for 15 years", None),
    ("a Media Rights Agreement with Example Streaming, which will show the Company’s events for ten years", "license"),
    ("a Naming Rights Agreement with Example Bank", "license"),
    ("a Marketing Rights Agreement under which Example Pharma will sell the Company’s product in Japan", "license"),
    ("a Gas Purchase and Sale Agreement under which Example Utility will buy gas from the Company for ten years", None),
    ("a Railcar Purchase and Sale Agreement for 5,000 railcars that the Company will build for Example Rail", None),
    ("a Gas Purchase and Sale Agreement under which Example Utility will purchase the gas for its business", None),
    ("a Purchase and Sale Agreement under which it will sell the pumps to its business customers", None),
    ("a Railcar Purchase and Sale Agreement under which it will sell the railcars through its subsidiary", None),
    ("a Railcar Purchase and Sale Agreement with a subsidiary of Example Rail", None),
    ("a Data Acquisition Agreement with Example Labs. Investor Relations will answer questions", None),
    ("a Technology Exchange Agreement with Example Foundry. It contains Representations and Warranties", None),
    ("a Technology Exchange Agreement, under which each side shares its process data", None),
    ("a Technology Exchange Agreement with Example Foundry, under which each party shares process technology with the "
     "other for ten years", None),
    ("a Data Acquisition Agreement with Example Hospital, which shares de-identified patient images with the Company "
     "for five years", None),
    ("a Rights Agreement with Example Studio for three films. Each party shares equally in the net profits", None),
    ("a Unit Purchase Agreement for 40 compressor units", None),
    ("a Subscription Agreement with Example Hospital for its imaging software", None),
    ("a Subscription Agreement with Example Hospital for its imaging software. Investors are urged to read it", None),
    ("a Subscription Agreement with Example Hospital for its imaging software. Investors should read it", None),
    ("a Rights Agreement with Example Studio for three films", None),
    ("a Sales Agreement with Example Hospital for its pumps", None),
    ("a Purchase Agreement under which Example Foundry will buy wafers at the market price", None),
    ("a Renewable Energy Credit Agreement with Example Utility, which will buy credits from the Company’s solar plants "
     "for 15 years", None),
    ("a Carbon Credit Agreement with Example Airline, which will buy 2 million credits", None),
    ("a Carbon\u2011Credit Agreement with Example Airline, which will buy 2 million credits", None),
    ("an Underwriting Agreement with Example Insurance, which will insure the extended warranties that the Company "
     "sells", None),
    ("an Insurance Underwriting Agreement with Example Re for the extended warranties that the Company sells", None),
    ("an agreement, by accepting an Offer Letter from the U.S. Army for 500 radar units worth $90 million", None),
])
def test_an_ordinary_contract_name_does_not_hold_a_filing_back(contract, tag):
    result = triage(f"Item 1.01 Entry into a Material Definitive Agreement. The Company entered into {contract}.")
    assert (result.surfaced, {t.tag for t in result.tags}) == (True, {tag} - {None})


@pytest.mark.parametrize("contract, tag", [
    ("an Equipment Lease Agreement under which it leases 200 trucks to Example Stores", "lease"),  # a known limit
    ("a Subscription Agreement with an accredited investor", "equity_financing"),
    ("a Subscription Agreement\nwith an accredited investor", "equity_financing"),
    ("a Subscription Agreement, under which it sold 5,000 shares", "equity_financing"),
    ("a Rights Agreement with Example Trust, as Rights Agent", "equity_financing"),
    ("a Preferred Stock Rights Agreement", "equity_financing"),
    ("an At-The-Market Sales Agreement with a bank", "equity_financing"),
    ("a Sale and Purchase Agreement for all of the equity interests in Target GmbH", "merger_acquisition"),
    ("a Purchase and Sale Agreement, under which it will sell its Example Training business", "merger_acquisition"),
    ("a Purchase and Sale Agreement to sell its wholly-owned subsidiary Example GmbH", "merger_acquisition"),
    ("a Purchase and Sale Agreement for the sale of its two German subsidiaries", "merger_acquisition"),
    ("a Purchase and Sale Agreement for substantially all of the assets of Target", "merger_acquisition"),
    ("a Purchase and Sale Agreement for a plant on 40 acres", "merger_acquisition"),
    ("an Equity Purchase Agreement, under which it will buy Target LLC", "merger_acquisition"),
    ("an Equity Purchase Agreement with an investor", "equity_financing"),
    ("an Acquisition Agreement to buy the share capital of Target Ltd.", "merger_acquisition"),
    ("a Unit Purchase Agreement for all membership interests in Target LLC", "merger_acquisition"),
    ("an Exchange Agreement with the holder of its Notes", "warrant_exchange"),
    ("an Exchange Agreement with Example Capital, LLC", "warrant_exchange"),
    ("a Securities Exchange Agreement with Example Ltd.", "warrant_exchange"),
    ("a Credit Agreement with a renewable energy fund", "debt"),
    ("an Underwriting Agreement with a bank for a public offering", "equity_financing"),
    ("an Offer Letter with its new finance chief, with an annual base salary of $400,000", "employment"),
    ("an Offer Letter, which sets the terms of the employment of Jane Doe", "employment"),
])
def test_the_same_name_is_noise_with_a_sign_of_a_share_sale_or_company_purchase(contract, tag):
    result = triage(f"Item 1.01 Entry into a Material Definitive Agreement. The Company entered into {contract}.")
    assert (result.surfaced, {t.tag for t in result.tags}) == (False, {tag})


@pytest.mark.parametrize("deal", [
    "sold 5,000 shares under a Subscription Agreement",
    "entered into an Acquisition Agreement to acquire 100% of Target GmbH",
])
def test_without_a_sign_behind_the_name_a_share_sale_or_company_purchase_is_surfaced(deal):
    result = triage(f"On October 6, 2026, the Company {deal}.")
    assert (result.surfaced, result.reason) == (True, "no_tag")


@pytest.mark.parametrize("sign", [
    "5,000,000 shares", "2 million shares", "all shares", "any shares", "the shares", "its shares", "such shares",
    "the sale of shares", "outstanding shares", "newly issued shares", "ordinary shares", "common shares",
    "preferred shares", "will sell shares", "sold shares", "to buy shares", "to purchase shares", "will issue shares",
    "Class A shares of Target", "American Depositary Shares", "share capital", "common stock", "preferred stock",
    "capital stock", "equity interests", "membership interests", "partnership interests",
    "limited liability company interests", "common units", "preferred units", "membership units", "partnership units",
    "promissory notes", "convertible notes", "senior notes", "secured notes", "warrants to purchase", "Notes",
    "a Warrant", "Warrants", "an investor", "registration rights", "a rights agent", "Example Capital, LLC",
    "Example Fund, L.P.", "Example Investments Ltd", "certain of its assets", "all of the assets",
    "to acquire the business", "to buy its business", "to purchase the business", "to sell its business",
    "the sale of its subsidiary", "real property", "oil and gas properties", "40 acres",
])
def test_each_sign_of_a_share_sale_or_company_purchase(sign):
    result = triage(f"The Company entered into an Exchange Agreement with Example Ltd. The terms cover this: {sign}.")
    assert "warrant_exchange" in {t.tag for t in result.tags}
    assert not result.surfaced


@pytest.mark.parametrize("words", [
    "99.1 Investor Presentation, dated October 6, 2026", "It will be shown at the Investor Conference on October 8, 2026.",
    "The Company will hold an investor call on October 8, 2026.", "It will be shown at the Investor Day.",
    "It is on the investor website.", "The Company will hold a conference call for investors on October 8, 2026.",
    "The Company will hold a call with investors on October 8, 2026.", "Contact: Investor Relations",
])
def test_words_for_investors_are_no_sign_of_a_share_sale(words):
    result = triage(f"Item 1.01 The Company entered into a Subscription Agreement with Example Cloud for its software. {words}")
    assert (result.surfaced, result.reason) == (True, "no_tag")


@pytest.mark.parametrize("word", ["for", "from", "in", "of", "through", "to", "with"])
def test_goods_sold_for_a_business_are_not_the_sale_of_the_business(word):
    text = f"The Company signed a Purchase and Sale Agreement. It will sell the pumps {word} its business."
    assert triage(text).reason == "no_tag"


@pytest.mark.parametrize("name", [
    "Share", "Stock", "Equity", "Securities", "Asset", "Note", "Debt", "Warrant",
])
def test_each_word_in_front_of_the_name_that_is_a_sign(name):
    # "Share Exchange Agreement" is the purchase of a company, so this uses another name.
    assert set(phrases(f"The Company signed a {name} Subscription Agreement.")) == {"equity_financing"}


@pytest.mark.parametrize("distance, tags", [(400, {"warrant_exchange"}), (401, set())])
def test_a_sign_counts_up_to_400_characters_behind_the_name(distance, tags):
    gap = "," + "x" * (distance - 2) + " "
    assert set(phrases(f"an Exchange Agreement{gap}acres")) == tags


# ---- the cover page ----

COVER = """FORM 8-K
Example Hosting, Inc.
Securities registered pursuant to Section 12(b) of the Act:
{}
The Nasdaq Stock Market
"""


@pytest.mark.parametrize("security", [
    "8.50% Senior Notes due 2028", "Convertible Notes", "Debentures", "Senior Secured Notes", "Pre-Funded Warrants",
])
@pytest.mark.parametrize("heading", ["Item 1.01", "ITEM 1.01.", "Items 1.01 and 9.01", "Item\n1.01", "Item1.01", "Item\u00a01.01", "\u2610Item 1.01", "oItem 1.01", "Item 7.01"])
def test_a_security_on_the_cover_page_is_not_noise(security, heading):
    text = COVER.format(security) + heading + " The Company will build a plant for Example Digital."
    assert (triage(text).surfaced, triage(text).reason) == (True, "no_tag")
    text += "\u200b It also signed a Credit Agreement."
    [tag] = find_tags(text)
    assert (tag.tag, text[tag.start:tag.end]) == ("debt", "Credit Agreement")
    assert not triage(text).surfaced


@pytest.mark.parametrize("ending", [
    "", "See section 1.01, item 5 or item 10.", "It is incorporated into this Item 1.01.", "It is described in Item 2.03.",
    "It refers to Item 2.03.", "It is part of Items 1.01 and 2.03.", "It is reported under Item 2.03.", "See Item 2.03.",
])
def test_without_a_heading_the_whole_text_counts(ending):
    assert triage(f"The Company signed a Credit Agreement. {ending}").reason == "noise_only"


def test_a_commercial_name_counts_in_front_of_the_first_item_too():
    text = "The Supply Agreement and the Credit Agreement were signed.\nItem 1.01 See above."
    assert phrases(text) == {"supply": "Supply Agreement"}


# ---- company names, hidden characters, glued words ----

@pytest.mark.parametrize("company", [
    "ABC Distribution, LLC", "ABC Supply, Inc", "ABC Services, Limited", "ABC Licensing, Ltd.", "ABC Supply, L.P.",
    "ABC Supply, N.V.", "ABC Distribution / Example, S.A.",
    "ABC Supply and Distribution Holdings", "ABC Distribution, GmbH",
])
def test_a_company_name_is_not_part_of_an_agreement_name(company):
    result = triage(f"The {company} Credit Agreement was amended to extend the maturity date.")
    assert ({t.tag for t in result.tags}, result.surfaced) == ({"debt"}, False)


def test_every_company_suffix_in_rules_md_ends_a_name():
    [listed] = re.findall(r"The suffixes are: (.+?)\.", RULES, re.DOTALL)
    suffixes = re.split(r",\s+", listed)
    assert len(suffixes) == 18
    for suffix in [*suffixes, "S.p.A.", "Limited", "Company", "Co", "Holding", "Holdings"]:
        text = f"The ABC Distribution, {suffix} Credit Agreement was amended."
        assert set(phrases(text)) == {"debt"}, suffix


@pytest.mark.parametrize("company, agreement, tag", [
    ("ABC Supply and Company", "Credit Agreement", "debt"),
    ("ABC Supply & Co", "Credit Agreement", "debt"),
    ("ABC Services, Limited", "Loan and Security Agreement", "debt"),
    ("ABC Supply and Distribution Company", "Senior Secured Credit Agreement", "debt"),
    ("ABC Supply, Limited", "Stock Purchase Agreement", "merger_acquisition"),
    ("ABC Services, Limited", "Merger Agreement", "merger_acquisition"),
    ("ABC Services, Limited", "Employment Agreement", "employment"),
    ("ABC Supply, Limited", "Lease Agreement", "lease"),
])
def test_an_ordinary_word_is_a_company_suffix_in_front_of_a_loan_and_the_like(company, agreement, tag):
    result = triage(f"The {company} {agreement} was amended.")
    assert ({t.tag for t in result.tags}, result.surfaced) == ({tag}, False)


@pytest.mark.parametrize("name, tag", [
    ("Supply and Limited Exclusivity Agreement", "supply"),
    ("Supply & Limited Exclusivity Agreement", "supply"),
    ("Supply, Limited Warranty and Support Agreement", "supply"),
    ("Supply and Limited Warranty and Loan Agreement", "supply"),
    ("Services and Limited Access Agreement", "customer_services"),
    ("Collaboration, Option and Company Support Agreement", "collaboration"),
    ("Development and Commercialization Agreement", "collaboration"),
    ("development & commercialisation agreement", "collaboration"),
    ("License, Co-Development and Commercialization Agreement", "license"),
    ("Supply and Co Marketing Agreement", "supply"),
    ("Supply, LP-Gas Storage and Transport Agreement", "supply"),
    ("Supply and PLC Integration Agreement", "supply"),
    ("Supply & PLC Integration Agreement", "supply"),
])
def test_an_agreement_name_can_hold_a_word_that_looks_like_a_company_suffix(name, tag):
    result = triage(f"On October 6, 2026, the Company entered into a {name} with Example Motors for battery cells. The "
                    "Company's Credit Agreement was not affected.")
    assert result.surfaced
    assert {t.tag: t.phrase for t in result.tags}[tag] == name


def test_the_loan_in_the_next_heading_does_not_make_a_company_suffix():
    assert phrases("Supply and Limited Warranty Agreement\nCredit Agreement")["supply"] == (
        "Supply and Limited Warranty Agreement")


@pytest.mark.parametrize("text, phrase", [
    ("a Supply\u200bAgreement", "Supply\u200bAgreement"),
    ("a Supply \u200bAgreement", "Supply \u200bAgreement"),
    ("a Supply Agree\u00adment", "Supply Agree\u00adment"),
    ("a Sup\u2060ply\ufeffAgreement\u200b", "Sup\u2060ply\ufeffAgreement"),
    ("the\u200bSupply Agreement", "Supply Agreement"),
    ("a\u200bsupply agreement", "supply agreement"),
    ("A\u200bSUPPLY\u200bAGREEMENT", "SUPPLY\u200bAGREEMENT"),
    ("a\u200bsup\u00adply\n2\nagreement", "sup\u00adply\n2\nagreement"),
    *((f"a Sup{char}ply Agreement", f"Sup{char}ply Agreement")
      for char in "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"),
    ("a SupplyAgreement", "SupplyAgreement"),
    ("MATERIAL DEFINITIVE AGREEMENTSUPPLY AGREEMENT", "SUPPLY AGREEMENT"),
    ("a material definitive agreementsupply agreement", "supply agreement"),
])
def test_hidden_characters_and_glued_words_do_not_hide_a_name(text, phrase):
    [tag] = find_tags(text)
    assert (tag.tag, tag.phrase, text[tag.start:tag.end]) == ("supply", phrase, phrase)


def test_a_zero_width_space_does_not_make_a_look_alike_a_contract():
    text = "The Company signed an\u200bequity\u200bdistribution\u200bagreement with a bank."
    assert set(phrases(text)) <= {"equity_financing"}


@pytest.mark.parametrize("gap", ["\n2\n", "\n- 2 -\n", "\nPage 2 of 5\n", "\n\n      2\n\n\n", "\n2\n3\n", "\n 2 \n<PAGE>\n  ", "\n2\n\nTable of Contents\n",
                                 "\n2\nTABLE OF CONTENTS\n", "\n(2)\n", "\n2.\n", "\n2 \n \n "])
@pytest.mark.parametrize("name", ["Supply{}Agreement", "Supply and{}License Agreement", "Supply,{}License and Services Agreement"])
def test_a_page_number_does_not_split_a_name(name, gap):
    name = name.format(gap)
    text = f"The Credit Agreement was amended. The Company also signed a {name} with Acme."
    assert phrases(text)["supply"] == name
    [tag] = [t for t in find_tags(text) if t.tag == "supply"]
    assert text[tag.start:tag.end] == name


@pytest.mark.parametrize("number", ["2", "2.", "(2)", "- 2 -"])
@pytest.mark.parametrize("first, second, tag", [
    ("Credit Agreement with Example Bank Limited", "Partnership Agreement with Example Pharma", "collaboration"),
    ("Credit Agreement, signed by John Smith as director", "Service Agreement with Example Hosting", "customer_services"),
    ("Credit Agreement for the time of the transition", "Services Agreement with Example Health", "customer_services"),
    ("Credit Agreement, secured by the bank's equity", "Distribution Agreement with Example Motors", "distribution"),
    ("Warrant for common stock", "Purchase Agreement for wafers", None),
    ("Transfer of the asset", "Purchase Agreement for wafers", None),
])
def test_the_number_of_a_list_entry_does_not_hide_a_contract(first, second, tag, number):
    result = triage(f"Item 1.01 The Company signed these contracts:\n1\n{first}\n{number}\n{second}")
    assert result.surfaced
    assert {t.tag for t in result.tags if t.group == "commercial"} == {tag} - {None}


@pytest.mark.parametrize("contract", [
    "sells its output under a Renewable Energy | Credit Agreement for ten years", "signed a Carbon | Credit Agreement with Example Airlines",
    "builds a data | center in Ohio, and signed a Lease Agreement with Example Cloud as the tenant",
    "signed an Insurance | Underwriting Agreement with Example Re",
    "signed a Subscription Agreement for software with Example Cloud. It will hold a conference call for | investors",
])
@pytest.mark.parametrize("gap", [" ", "\n2\n", "\n- 2 -\nTable of Contents\n", "\u200b"])
def test_a_page_number_does_not_turn_a_contract_into_noise(contract, gap):
    result = triage("Item 1.01 The Company " + contract.replace(" | ", gap))
    assert (result.surfaced, result.reason) == (True, "no_tag")


def test_a_page_number_inside_a_noise_name_holds_nothing_back():
    assert triage("Item 1.01 The Company signed a Credit\n2\nAgreement.").reason == "no_tag"


def test_the_first_mention_counts_in_every_reading():
    [tag] = find_tags("A supply\n2\nagreement was signed. The Supply Agreement was amended.")
    assert tag.phrase == "supply\n2\nagreement"


@pytest.mark.parametrize("gap", ["\n1,500\n", "\n$2\n", "\n2026\n", " 2 ", "\nExhibit 2\n"])
def test_other_numbers_do_split_a_name(gap):
    assert phrases(f"a Supply{gap}Agreement") == {}


def test_known_limits_that_the_documents_name():
    loan = "The Credit Agreement was amended. The Company signed "
    for name in ("a Co-Promotion Agreement", "a Joint Venture and Limited Partnership Agreement"):
        assert triage(f"{loan}{name} with Example Pharma.").reason == "noise_only"
    assert "collaboration" in phrases(f'{loan}an Agreement of Limited Partnership (the "Partnership Agreement").')


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.txt")), ids=lambda p: p.stem)
def test_hidden_characters_change_no_tag(path):
    plain = path.read_text(encoding="utf-8").replace("\u200b", "")
    text = "\u00ad".join(plain[i:i + 3] for i in range(0, len(plain), 3))
    tags = find_tags(text)
    assert [(t.tag, t.phrase.replace("\u00ad", "")) for t in tags] == [(t.tag, t.phrase) for t in find_tags(plain)]
    assert all(text[t.start:t.end] == t.phrase for t in tags)


@pytest.mark.parametrize("sentence", [
    "The pumps are registered directly with the FDA.", "THE PUMPS ARE REGISTERED DIRECTLY WITH THE FDA.",
    "They are made in an office leased from Example.", "The amount of credit increased.",
    "One owner is the founder shareholder.", "Two convertible noteholders own the plant.",
])
def test_a_noise_name_ends_at_a_word_end(sentence):
    assert triage(f"The Company signed a contract with Example Hospital for 500 pumps. {sentence}").reason == "no_tag"


@pytest.mark.parametrize("text, phrase", [
    ("a Credit AgreementThe Company", "Credit Agreement"), ("A CREDIT AGREEMENTTHE COMPANY", "CREDIT AGREEMENT"),
    ("a Credit AgreementSupply", "Credit Agreement"), ("Senior NotesThe Company", "Senior Notes"),
    ("the Credit Agreements1", "Credit Agreements"), ("a credit agreementthe company", "credit agreement"),
])
def test_a_noise_name_that_is_glued_to_the_next_word_counts(text, phrase):
    assert phrases(text) == {"debt": phrase}


# ---- names that look like a service contract or a distribution contract ----

@pytest.mark.parametrize("text", [
    "a Financial Advisory Agreement with Sample Securities LLC, the operating partnership of a bank",
    "an Advisory Agreement with Sample Securities LLC to assist on a financing",
    "an Investment Management Trust Agreement with Sample Trust Company",
    "an Omnibus Distribution and Termination Agreement with Sample Bank, N.A., as indenture trustee",
    "a Voting and Support Agreement with certain stockholders",
])
def test_these_names_are_no_business_contract(text):
    assert not {tag.tag for tag in find_tags(f"The Company entered into {text}.")} & set(COMMERCIAL_TAGS)


@pytest.mark.parametrize("sign", [
    "among the Company, its Operating Partnership and Sample LLC", "with Sample LLC as investment advisor",
    "with Sample LLC, which gets 1% of the net asset value",
])
def test_an_advisory_agreement_of_a_fund_is_a_service_contract(sign):
    assert phrases(f"The Company entered into an Advisory Agreement {sign}.") == {"customer_services": "Advisory Agreement"}


# ---- time ----

@pytest.mark.parametrize("start, repeated", [
    ("Supply", " "), ("Supply", ","), ("Supply, ", "and "), ("Supply, ", "Limited "), ("signed", " "), (".", " "), ("Supply, ", "Aa Bb "), ("Supply, ", "A&"), ("", "supply, aa bb cc dd ee ff gg hh "), ("supply, ", "a"), ("", "supply, and loan "),
    ("", "supply/"), ("", "supply, loan "),
    ("", "Equity Distribution Agreement (the “Distribution Agreement” "), ("the", " "), ("", "“"),
    ("Supply", "\n"), ("Supply", "\n2"), ("Supply", "\n2 "), ("Supply\n2", "\n"), ("Supply\n2", " "), ("Supply", "\n- 2 - "), ("Supply", " \n- "), ("", "a\n"), ("", "a\n2"),
    ("", "exchange agreement "), ("purchase and sale agreement all", "-"), ("purchase and sale agreement all ", "a"),
])
def test_a_long_run_of_the_same_words_takes_no_longer_than_other_text(start, repeated):
    # Each takes well under a second. A pattern that tries every split of the run would take minutes.
    began = time.perf_counter()
    find_tags(start + repeated * (100_000 // len(repeated)))
    assert time.perf_counter() - began < 20


# ---- RULES.md ----

LISTED = [(tag, wording) for tag, wordings in re.findall(r"^\| `(\w+)` \| (.+?) \| [A-Z]+ `", RULES, re.MULTILINE)
          for wording in wordings.split(", ")]


def test_rules_md_lists_every_tag():
    assert {tag for tag, _ in LISTED} == {*COMMERCIAL_TAGS, *NOISE_TAGS}


@pytest.mark.parametrize("tag, wording", LISTED)
def test_every_wording_in_rules_md_gets_its_tag(tag, wording):
    assert phrases(f"The Company signed the {wording}.")[tag].lower() == wording.lower()


@pytest.mark.parametrize("space", ["-", *"\u2010\u2011\u2012\u2013\u2014\u2015", " ", "\u00a0", ""], ids=ascii)
def test_every_wording_is_found_with_any_dash_or_space_or_nothing_between_its_words(space):
    for tag, wording in LISTED:
        name = re.sub("[ -]", space, wording)
        assert phrases(f"The Company signed the {name}.").get(tag) == name, name


@pytest.mark.parametrize("tag, wording", [(tag, wording) for tag, wording in LISTED if not wording.endswith("s")])
def test_every_wording_in_rules_md_can_be_plural(tag, wording):
    plural = re.sub("ys$", "ies", wording + "s")
    assert phrases(f"The Company signed the {plural}.").get(tag) == plural


def test_rules_md_says_which_wordings_were_not_seen_in_a_filing():
    def flat(text):
        return re.sub(r"[\s\-\u2010-\u2015]+", " ", text).lower()

    with committed_log() as conn:
        texts = [flat(text) for (text,) in conn.execute("SELECT body_excerpt FROM raw_hits WHERE body_excerpt != ''")]
    texts += [flat(p.read_text(encoding="utf-8")) for p in (FIXTURES / "week1_bodies").glob("*.txt")]
    unseen = [flat(wording) for _, wording in LISTED if not any(flat(wording) in text for text in texts)]
    [listed] = re.findall(r"tried on made-up sentences:\n(.+?)\.\n", RULES, re.DOTALL)
    assert flat(listed).split(", ") == unseen
