"""Sentences that look like a business contract of the company and are none, or are an old one.
A second reader made them up to break the rules. Every one of them was wrong before."""

import pytest

from harbinger.records import classify
from harbinger.signings import find_signings

COVER = ("Date of Report (Date of earliest event reported): June 2, 2026\n"
         "Item 1.01 Entry into a Material Definitive Agreement.\n")
NEW = "On June 1, 2026, the Company entered into "
CHANGED = "On June 1, 2026, the Company amended "
LOAN = "On June 1, 2026, the Company entered into a Loan Agreement with Sample Bank, N.A."


def pile(text, company="Example Chips, Inc."):
    return classify(COVER + text, company).pile


def told(text):
    return [(s.contract, s.status, [name.text for name in s.names]) for s in find_signings(COVER + text, "Example Chips, Inc.")]


# --- Loans, share sales, jobs and support that carry the name of a business contract ---

@pytest.mark.parametrize("name", [
    "Construction and Permanent Loan Agreement", "Construction and Term Loan Agreement", "CONSTRUCTION AND TERM LOAN AGREEMENT",
    "Acquisition, Development and Construction Loan Agreement", "Construction & Term Loan Agreement",
    "Construction, Term Loan and Letter of Credit Facility Agreement", "Construction, Acquisition and Revolving Credit Agreement",
    "Construction, Term Loan, Revolving Credit and Security Agreement", "Development and Financing Agreement",
    "Infrastructure and Equipment Loan Agreement", "Master Credit, Construction and Security Agreement",
    "Assignment of Property Management Agreement", "Collateral Assignment of the Construction Agreement",
    "Subordination of Investment Advisory Agreement", "Investment Management and Trust Agreement",
    "Economic Development Agreement", "Tax Increment Development Agreement", "Community Development Agreement",
    "Business Development Agreement", "Termination and Distribution Agreement", "Capital Markets Advisory Agreement",
])
def test_the_name_of_a_loan_or_of_support_is_no_business_contract(name):
    assert pile(f"{NEW}a {name} with Sample Bank, N.A. Its operating partnership is the borrower.") != "worth_reading"


@pytest.mark.parametrize("name", [
    "Construction Agreement", "EPC Agreement", "Operation and Maintenance Agreement", "Development and Purchase Agreement",
    "Product Development and Commercialization Agreement", "Area Development Agreement", "Infrastructure Agreement",
    "Real Estate Development and Construction Management Agreement", "First Amendment of Construction Agreement",
    "Construction Agreement and a Loan Agreement", "Development Agreement and a Security Agreement",
    "Strategic Partnership Agreement", "Partnership Agreement", "Distribution Agreement", "Clinical Trial Agreement",
    "Gas Gathering Agreement", "Transportation Agreement", "Co-Promotion Agreement", "O&M Agreement", "Procurement Agreement",
])
def test_these_stay_business_contracts(name):
    assert pile(f"{NEW}a {name} with Sample, Inc.") == "worth_reading"


@pytest.mark.parametrize("text", [
    # A share sale.
    CHANGED + "its Partnership Agreement to create the Series C Preferred Units.",
    "On June 1, 2026, the Company, as general partner, amended the Partnership Agreement to establish the terms of the Series B Preferred Units.",
    "On June 1, 2026, the Company amended and restated its Partnership Agreement to provide for the issuance of 1,000,000 Preferred Units.",
    CHANGED + "its Distribution Agreement, dated May 3, 2024, with Sample Securities LLC, as sales agent, to sell shares for $500 million.",
    NEW + "an agreement (the “Distribution Agreement”) with Sample Securities LLC, under which it can sell shares of common stock.",
    NEW + "an agreement (the “Strategic Agreement”) with Sample Capital LLC to sell 3,000,000 shares of its common stock.",
    # A job.
    NEW + "an agreement (the “Services Agreement”) with John Smith to serve as Chief Financial Officer.",
    NEW + "a Transition and Advisory Agreement with Jane Smith. Her units in the Operating Partnership will vest in full.",
    # Advice on a share sale.
    NEW + "a Strategic Advisory Agreement with Sample Capital LLC, a registered investment adviser, and issued warrants.",
    # An old story next to a loan.
    "The Company previously amended its Supply Agreement with Sample, Inc. to lower the price. " + LOAN,
    "The Company had renewed its Supply Agreement with Sample, Inc. for five years. " + LOAN,
    "The Company extended the Supply Agreement with Sample, Inc. in March 2021. " + LOAN,
    "The Company subsequently amended the License Agreement with Sample, Inc. in 2018, 2020 and 2023. " + LOAN,
])
def test_nothing_here_is_worth_reading(text):
    assert pile(text) != "worth_reading"


# --- Who signed what ---

@pytest.mark.parametrize("text, expected", [
    # Two signatures in one sentence.
    (CHANGED + "its bylaws, and Beta Corp. entered into a Supply Agreement with Sample, Inc.", []),
    (CHANGED + "the Supply Agreement and Sample, Inc. signed a License Agreement with Beta Corp.", [("Supply Agreement", "changed", [])]),
    (CHANGED + "its Credit Agreement, and Opco LLC, a wholly owned subsidiary of the Company, entered into a Supply Agreement with Beta Corp.",
     [("Credit Agreement", "changed", []), ("Supply Agreement", "signed", ["Beta Corp."])]),
    (CHANGED + "its Supply Agreement with Sample, Inc., and Beta Corp. and Gamma LLC extended the License Agreement.",
     [("Supply Agreement", "changed", ["Sample, Inc."])]),
    # The number of a list is nothing about the party in front of it.
    (NEW + "a Supply Agreement with Sample, Inc., (ii) Beta Corp. and (iii) Gamma LLC.", [("Supply Agreement", "signed", ["Sample, Inc."])]),
    (NEW + "(i) a Supply Agreement with Sample, Inc., (ii) a License Agreement with Opco LLC, a wholly owned subsidiary of the Company, "
     "and (iii) a lease.\nOn May 1, 2026, Sample, Inc. entered into a Distribution Agreement with Beta Corp.",
     [("Supply Agreement", "signed", ["Sample, Inc."])]),
    # The day can stand behind the contract.
    ("As previously disclosed, the Company entered into a Supply Agreement with Sample, Inc. on June 1, 2026.",
     [("Supply Agreement", "signed", ["Sample, Inc."])]),
    ("On June 1, 2026, the Company extended the expiration date of the License Agreement with Sample, Inc.",
     [("License Agreement", "changed", ["Sample, Inc."])]),
    # "Parent" is not always the company, and neither is a sister of the company.
    ("The loan is guaranteed by Parent and certain other domestic subsidiaries of the Company. On June 1, 2026, Parent entered into a "
     "Supply Agreement with Beta Corp.", []),
    ("Opco LLC and certain other subsidiaries of the Company’s parent signed notes. On June 1, 2026, Opco LLC entered into a Supply "
     "Agreement with Beta Corp.", []),
    ("Opco LLC and certain other subsidiaries of the Company’s customer are bankrupt. " + NEW + "a Supply Agreement with Opco LLC and Beta Corp.",
     [("Supply Agreement", "signed", ["Opco LLC", "Beta Corp."])]),
])
def test_who_signed_what(text, expected):
    assert told(text) == expected


def test_a_sentence_about_the_amendment_is_no_second_contract():
    [signing] = find_signings(COVER + NEW + (
        "Amendment No. 2 to the Supply Agreement with Sample, Inc. Pursuant to the Amendment, the parties extended the term of the "
        "Supply Agreement to December 31, 2030, and the Company will buy at least $50 million of wafers each year."), "Example Chips, Inc.")
    assert (signing.contract, [a.text for a in signing.amounts]) == ("Amendment No. 2 to the Supply Agreement", ["$50 million"])


def test_the_role_in_a_list_belongs_to_the_last_party():
    [signing, *_] = find_signings(COVER + NEW + (
        "(i) a Supply Agreement with Sample, Inc., (ii) a License Agreement with Beta Corp. and (iii) a Loan Agreement with "
        "Gamma Bank, N.A., as lender."), "Example Chips, Inc.")
    assert [(name.text, name.role) for name in signing.names] == [("Sample, Inc.", None)]
