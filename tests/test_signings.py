"""Who signed. A wrong name is worse than none: a list of parties is read up to the first words that are not clear.
All companies are made up."""

from __future__ import annotations

import time

import pytest

from harbinger.signings import MAX_SENTENCE, Signing, find_signings

FILER = "Example Chips, Inc."
SUPPLY = "The Company entered into a Supply Agreement "
COVER = "Date of Report (Date of earliest event reported): June 2, 2026\nItem 1.01 Entry into a Material Definitive Agreement.\n"


def names(text: str, company: str = FILER) -> list[str]:
    return [name.text for signing in find_signings(text, company) for name in signing.names]


def only(text: str) -> Signing:
    [signing] = find_signings(text, FILER)
    return signing


# --- Names that are found ---------------------------------------------------------

@pytest.mark.parametrize("name", [
    "Sample Wafers, Inc.", "SAMPLE WAFERS, INC.", "eSample, Inc.", "The Sample Company", "Bank of Sample, N.A.",
    # Several legal forms, a word in brackets, a Roman number or a branch belong to the name.
    "Sample & Co. LLC", "Sample Wafers Corp Holdings LLC", "Sample Wafers Co., Ltd.", "Sample Wafers Pte. Ltd.",
    "Sample GmbH & Co. KG", "Sample Trading S.R.O.", "Sample Securities (USA) LLC", "Sample Acquisition Corp. II",
    "Sample Bank AG, Stamford Branch",
])
def test_a_name_ends_with_its_legal_form(name):
    assert names(SUPPLY + f"with {name}, a company from Japan (“Sample”).") == [name]


@pytest.mark.parametrize("parties, expected", [
    ("with Sample, Inc. and Beta Corp.", ["Sample, Inc.", "Beta Corp."]),
    ("(the “Agreement”), dated June 1, 2026, by and between the Company and Sample GmbH.", ["Sample GmbH"]),
    ("by and between Example and Sample, Inc.", ["Sample, Inc."]),
    ("by and between Sample, Inc. and the Company.", ["Sample, Inc."]),
    ("by and between Example Chips, Inc., a Delaware corporation, and Sample, Inc., a Nevada corporation.", ["Sample, Inc."]),
    ("with Sample, Inc., a Delaware corporation (“Sample”), Beta Corp. (“Beta”), and Gamma LLC, as guarantor of it.",
     ["Sample, Inc.", "Beta Corp."]),
    ("among the Company, the lenders from time to time party thereto and Sample Bank, N.A.", ["Sample Bank, N.A."]),
    ("with Sample, Inc. and Sample, Inc.", ["Sample, Inc."]),  # each name once
    ("with Sample, Inc. The Company also entered into a License Agreement with Beta Corp.", ["Sample, Inc.", "Beta Corp."]),
])
def test_the_names_behind_the_contract(parties, expected):
    assert names(SUPPLY + parties) == expected


@pytest.mark.parametrize("text, expected", [
    ("The Company entered into Amendment No. 2 (the “Amendment”) to the Supply Agreement, dated as of March 1, 2020 (as "
     "amended, the “Agreement”), with Sample, Inc.", ["Sample, Inc."]),
    ("The Company entered into Amendment No. 2 of the Supply Agreement between the Company and Sample, Inc.", ["Sample, Inc."]),
    ("The Company entered into the following Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("The Company entered into long-term supply agreements with Sample, Inc. and Beta Corp.", ["Sample, Inc.", "Beta Corp."]),
    # The names can stand in front of "entered into".
    ("Example Chips, Inc. (the “Company”) and Sample, Ltd. (“Sample”) have entered into a Supply Agreement.", ["Sample, Ltd."]),
    ("Item 1.01 Sample, Inc. and the Company entered into a Supply Agreement.", ["Sample, Inc."]),
    ("On June 1, 2026, the Company, Sample, Inc. and Beta Corp. entered into a Supply Agreement.", ["Sample, Inc.", "Beta Corp."]),
])
def test_the_names_and_the_contract_can_stand_in_other_forms(text, expected):
    assert names(text) == expected


@pytest.mark.parametrize("signer", [
    "Example Chips, Inc. (the “Company”)", "On June 1, 2026, we", "The Company also", "On June 1, 2026, the parties",
    "On June 1, 2026, after approval by its Board of Directors, the Company simultaneously",
    "Our wholly owned subsidiary, Opco LLC,", "The Company’s wholly owned subsidiary, Opco LLC,",
    "Opco LLC (“Opco”), a subsidiary of Example Chips, Inc., a Delaware corporation,",
    "The Company, through its wholly owned subsidiary, Opco LLC,",
    "On June 1, 2026, the Company and certain of its subsidiaries party thereto",
])
def test_the_company_or_its_subsidiary_signed(signer):
    assert names(f"{signer} entered into a Supply Agreement with Sample, Inc.") == ["Sample, Inc."]


def test_a_comma_in_front_of_the_short_name():
    assert names("Example Chips, Inc., (the “Company”) entered into a Supply Agreement with Sample, Inc., (“Sample”) and Beta Corp.") == [
        "Sample, Inc.", "Beta Corp."]


def test_the_name_of_the_contract_can_be_in_the_bracket():
    text = "The Company entered into an agreement (the “Chip Supply Agreement”) with Sample, Inc. for $5 million."
    signing = only(text)
    assert (signing.contract, signing.tags) == ("Chip Supply Agreement", ("supply",))
    assert ([name.text for name in signing.names], [amount.text for amount in signing.amounts]) == (["Sample, Inc."], ["$5 million"])
    # Such a short name says no more than "agreement".
    assert only("The Company entered into an agreement (the “Agreement”) with Sample, Inc.").contract == "agreement"
    # A contract with a name of its own keeps it.
    assert only("The Company entered into a Loan Agreement (the “Supply Agreement”) with Sample, Inc.").contract == "Loan Agreement"


# --- Where a list stops ------------------------------------------------------------

@pytest.mark.parametrize("parties, expected", [
    # Behind words, a name can belong to these words.
    ("with an affiliate of Sample, Inc.", []),
    ("with the customers of Alpha LLC and Beta LLC.", []),
    ("with certain investors through their placement agent, Beta Securities, LLC.", []),
    ("with its largest customer, Sample, Inc.", []),  # a right name that is missed
    ("with Sample LLC, a joint venture between the Company and Beta Corp.", ["Sample LLC"]),
    ("with Sample LLC as a replacement for its former supplier, Beta Corp.", ["Sample LLC"]),
    ("with Sample LLC, a company controlled by our largest stockholder, Beta Corp.", ["Sample LLC"]),
    # Another word behind a name says something else about it.
    ("with Sample, Inc. and Beta Corp. agreed to guarantee it.", ["Sample, Inc."]),
    ("with Sample, Inc., and Beta Corp., the parent of Sample, ended its option.", ["Sample, Inc."]),
    ("with certain investors, and Beta Securities, LLC (“Beta”) acted as placement agent.", []),
    ("with Sample, Inc. shareholders.", []),
    ("with Sample Inc.’s subsidiary, Sample Foundry LLC.", []),
    ("with Sample Capital Master Fund, L.P. – Series 5.", []),
    ("with Japan-based Sample Wafers, Inc.", []),
    ("with Sample Corp...", []),  # an old log cut the text here
    ("with Sample Corp., a Delaware corporation (“Sample”)...", ["Sample Corp."]),  # cut behind the name
    # Without a legal form nobody can tell where a name starts or ends. Some of these are right names that are missed.
    ("with John Smith and Beta Corp.", []),
    ("with the University of Somewhere.", []),
    ("with Alpha and Beta Corp.", []),
    ("with the Farmers and Merchants Bank, N.A.", []),
    ("with JPSample Chase, Bank, N.A.", []),
    ("with the lenders and Smith, Jones & Company, LLC.", []),
    ("with Sample, Inc., Smith, Jones & Company, LLC and Beta Corp.", ["Sample, Inc."]),
])
def test_a_list_stops_at_the_first_words_that_are_not_clear(parties, expected):
    assert names(SUPPLY + parties) == expected


def test_joint_signers_without_a_clear_list_give_no_name():
    assert names("On June 1, 2026, Smith, Jones & Company, LLC and the Company entered into a Supply Agreement.") == []
    assert names("With the consent of its lender, Sample Bank, N.A., the Company entered into a Supply Agreement.") == []


# --- The company's own side ----------------------------------------------------------

@pytest.mark.parametrize("parties, expected", [
    ("with Example Foundry LLC and Sample, Inc.", ["Sample, Inc."]),
    ("with its subsidiary, Opco LLC, and Sample, Inc.", []),
    ("among the Company, Opco LLC, a company wholly owned by the Company, and Beta Corp.", ["Beta Corp."]),
    ("among the Company, Opco LLC and Fabco LLC, each a subsidiary of the Company, and Beta Corp.", ["Beta Corp."]),
    ("among the Company, Opco LLC and Fabco LLC, direct subsidiaries of the Company, and Beta Corp.", ["Beta Corp."]),
    ("among the Company, Opco LLC, a wholly owned subsidiary (“Opco”), and Beta Corp.", ["Beta Corp."]),
    ("among the Company, Opco, Inc. and Beta Corp.\nOpco, Inc. is a subsidiary of the Company.", ["Beta Corp."]),
    # The company did not sign with these either, but they do not prove that the company signed.
    ("with Hawk Merger Sub, Inc., Dove Acquisition Sub, Inc. and Target, LLC.", ["Target, LLC"]),
    ("among the Company, Opco LLC, as co-borrower, and Sample Bank, N.A.", ["Sample Bank, N.A."]),
    ("among the Company, Opco LLC (together with the Company, the “Borrowers”) and Sample Bank, N.A.", ["Sample Bank, N.A."]),
    ("among the Company, Opco, L.P. (the “Operating Partnership”) and Beta Corp.", ["Beta Corp."]),
    ("among the Company, Opco LLC and Fabco LLC, as borrowers, and Sample Bank, N.A.", ["Sample Bank, N.A."]),
    # But a subsidiary of somebody else can sign.
    ("with Sample Foundry LLC, a wholly owned subsidiary of Sample, Inc.", ["Sample Foundry LLC"]),
])
def test_a_company_on_the_own_side_is_not_the_other_side(parties, expected):
    assert names(SUPPLY + parties) == expected


def test_the_text_says_what_the_company_is_called():
    assert names("Example Chips, Inc. (“Parent”) entered into a Merger Agreement with Hawk LLC, a subsidiary of Parent, and "
                 "Target, Inc.") == ["Target, Inc."]
    # Also if nobody says who filed.
    assert names("New Name, Inc. (the “Company”) makes chips. " + SUPPLY + "between New Name, Inc. and Beta Corp.", "") == ["Beta Corp."]


def test_the_first_word_says_who_belongs_to_the_company():
    assert names(SUPPLY + "with Sampleton, Inc. and Sample Foundry LLC.", "Sample, Inc.") == ["Sampleton, Inc."]
    assert names(SUPPLY + "with O’Sample’s Stores, LLC and Beta Corp.", "OSAMPLES HOLDINGS INC") == ["Beta Corp."]


# --- Contracts of somebody else, and other contracts in the sentence --------------------

@pytest.mark.parametrize("signer", [
    "Certain stockholders of the Company",
    "The Company announced that Target Holdings, LLC",
    "The Company bought Target, which makes wafers and",
    "The Company bought Target, whose subsidiary",
    "Following its merger with the Company, Target",
    "The Company’s customer, Big Customer, Inc.,",
    "Our largest customer",
    "At the request of the Company, the landlord",
    "On June 1, 2026, the parent of the Company",
    "On June 1, 2026, Parent Holdings, Inc. and Hawk Acquisition Sub, Inc.",
    "Big Customer, Inc., through its subsidiary, Small Customer LLC,",
    "Neither the Company nor its subsidiaries",
    "The Company has not",
])
def test_a_contract_that_the_company_did_not_sign_is_no_signing(signer):
    assert find_signings(f"{signer} entered into a Supply Agreement with Third Party, LLC.", FILER) == ()


@pytest.mark.parametrize("words", [
    "in connection with its settlement with Old Partner, Inc.",
    "under the licence with Old Partner, Inc.",
    "as part of a settlement with Old Partner, Inc.",
    "to replace an existing agreement with Old Partner, Inc.",
    "replacing the agreement with Old Partner, Inc.",
    "and ended its work with Old Partner, Inc.",
    "and terminated the Lease Agreement with Old Partner, Inc.",
    "and, on the same day, ended the Lease Agreement with Old Partner, Inc.",
    "to end a case about the agreement between Alpha, Inc. and Beta Corp.",
])
def test_a_name_in_another_contract_is_not_the_other_side(words):
    signing = only(SUPPLY + words)
    assert (signing.contract, signing.names) == ("Supply Agreement", ())


def test_between_needs_the_company_in_the_list():
    assert names("The Company entered into an Assignment of the License Agreement between Alpha, Inc. and Beta Corp.") == []


# --- Positions, and where to look ----------------------------------------------------

def test_positions_sentence_role_and_tags():
    text = ("Item 1.01 Entry into a Material Definitive Agreement.\nOn June 1, 2026, the Company entered into a Lease "
            "Agreement with Sample Towers, LLC (“Landlord”). It is long.\nItem 9.01 Exhibits.\nThe Company signed a Supply "
            "Agreement with Sample Wafers, Inc.")
    signing = only(text)  # nothing from Item 9.01
    [name] = signing.names
    assert text[name.start:name.end] == name.text == "Sample Towers, LLC"
    assert text[signing.start:signing.end] == signing.sentence
    assert signing.sentence.startswith("On June 1") and signing.sentence.endswith("(“Landlord”).")
    assert (signing.contract, signing.tags, name.role) == ("Lease Agreement", ("lease",), "Landlord")


def test_the_item_can_stand_in_a_table_of_contents_too():
    text = "Item 1.01 Entry into a Material Definitive Agreement.\nItem 9.01 Exhibits.\n"
    assert names(text + text.replace("Item 9.01", SUPPLY + "with Sample, Inc.\nItem 9.01")) == ["Sample, Inc."]


@pytest.mark.parametrize("text", [
    "Example Chips, Inc. (the “\nCompany\n” or “\nwe\n”) entered into a Supply Agreement (the “\nAgreement\n”) with Sample, Inc.",
    "On June 1, 2026, the Company entered into a Supply Agreement\nwith Sample, Inc.",
    "To settle Example Chips v. Sample Labs, the Company entered into a License Agreement with Sample, Inc.",
])
def test_a_line_or_a_short_word_does_not_end_the_sentence(text):
    signing = only(text)
    assert (signing.sentence, [name.text for name in signing.names]) == (text, ["Sample, Inc."])


def test_a_long_list_is_not_one_sentence():
    text = SUPPLY + "with Sample, Inc. on these terms:\n" + "a term in small letters;\n" * 300
    assert only(text).sentence == SUPPLY + "with Sample, Inc. on these terms:"


@pytest.mark.parametrize("words", ["a Supply Agreement", "that certain Supply Agreement", "the Supply Agreement"])
def test_the_contract_is_named_without_its_article(words):
    assert only(f"The Company signed {words} with a customer.").contract == "Supply Agreement"


def test_the_text_around_a_title_says_what_it_is():
    signing = only("The Company entered into a Subscription Agreement with Sample, Inc. to sell 500 shares of common stock.")
    assert signing.tags == ("equity_financing",)
    text = ("The Company has an Equity Distribution Agreement (the “Distribution Agreement”) with Sample Securities, LLC. "
            "The Company entered into an amendment to the Distribution Agreement.")
    assert only(text).tags == ()


# --- New, changed or old -------------------------------------------------------------

@pytest.mark.parametrize("sentence, status", [
    ("On June 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("The Company entered into Amendment No. 1 to the Supply Agreement, dated March 3, 2019, with Sample, Inc.", "changed"),
    ("The Company entered into an Amended and Restated Supply Agreement with Sample, Inc.", "changed"),
    ("The Company entered into a Renewal of the Supply Agreement with Sample, Inc.", "changed"),
    ("The Company entered into a letter of intent with Sample, Inc.", "letter_of_intent"),
    ("The Company entered into a non-binding Supply Agreement with Sample, Inc.", "letter_of_intent"),
    # An old story: more than 60 days ago, or told before.
    ("On March 3, 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("In March 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("In February 2026, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("During fiscal 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("As previously disclosed, on May 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("As disclosed in a press release, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("The Company had entered into a Supply Agreement with Sample, Inc.", "earlier"),
    # These look old, but the contract is new.
    ("In June 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("In February 2028, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),  # a leap year
    ("As previously announced, on June 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("In connection with the previously announced sale, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("On June 1, 2026, to end the case that started on March 3, 2024, the Company entered into a Supply Agreement with "
     "Sample, Inc.", "signed"),
    ("On June 31, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),  # there is no such day
])
def test_status(sentence, status):
    signing = only(COVER + sentence)
    assert (signing.status, [name.text for name in signing.names]) == (status, ["Sample, Inc."])


@pytest.mark.parametrize("verb", ["amended", "amended and restated", "amended and extended", "renewed", "has extended", "adopted"])
@pytest.mark.parametrize("whose", ["its", "the"])
def test_a_change_without_an_amendment(verb, whose):
    signing = only(COVER + f"On June 1, 2026, the Company {verb} {whose} Supply Agreement with Sample, Inc.")
    assert (signing.contract, signing.status, [name.text for name in signing.names]) == ("Supply Agreement", "changed", ["Sample, Inc."])


@pytest.mark.parametrize("sentence", [
    "Sample, Inc. amended its Supply Agreement with Beta Corp.",
    "The amended Supply Agreement with Sample, Inc. is long.",
    "The Company amended its bylaws. The Supply Agreement with Sample, Inc. is long.",
    "The Company extended the date under its Supply Agreement with Sample, Inc.",
])
def test_no_change_of_a_contract_of_the_company(sentence):
    assert find_signings(COVER + sentence, FILER) == ()


def test_an_old_change_is_an_old_story():
    assert only(COVER + "On March 3, 2026, the Company amended its Supply Agreement with Sample, Inc.").status == "earlier"


def test_without_a_cover_page_an_old_date_proves_nothing():
    assert only("On March 3, 2019, the Company entered into a Supply Agreement with Sample, Inc.").status == "signed"


# --- A contract told by its date ------------------------------------------------------

def test_a_date_in_the_week_of_the_report_also_proves_the_signature():
    sentence = ("The information about the Supply Agreement, dated as of June 1, {} (the “Agreement”), between the Company and "
                "Sample, Inc., is in Item 5.02.")
    signing = only(COVER + sentence.format(2026))
    assert (signing.contract, signing.status, signing.names[0].text) == ("Supply Agreement", "signed", "Sample, Inc.")
    assert find_signings(COVER + sentence.format(2025), FILER) == ()
    assert only(COVER + SUPPLY + "with Sample, Inc.\n" + sentence.format(2026)).sentence == SUPPLY + "with Sample, Inc."  # not twice


@pytest.mark.parametrize("parties, found", [
    ("between Sample Compute and Example Grid", 1),  # short names: the contract counts, without a name
    ("between Alpha, Inc. and Third Party, LLC", 0),
    ("among certain stockholders of the Company and Alpha, Inc.", 0),
    ("between Alpha, Inc. and the Company’s sponsor", 0),
])
def test_a_contract_told_by_its_date_needs_the_company_too(parties, found):
    signings = find_signings(COVER + f"The Supply Agreement, dated as of June 1, 2026, {parties}, is long.", FILER)
    assert [signing.names for signing in signings] == [()] * found


def test_a_list_has_to_end_at_the_verb():
    assert find_signings("The Company, which was in talks, said Sample, Inc. entered into a Supply Agreement with Beta Corp.", FILER) == ()


def test_a_line_without_a_full_stop_ends_a_sentence():
    assert only("Supply of wafers\n" + SUPPLY + "with Sample, Inc.").sentence == SUPPLY + "with Sample, Inc."


def test_a_short_first_word_is_not_enough_for_a_brand():
    assert names(SUPPLY + "with T Sample, Inc. and T Stamp Foundry LLC.", "T Stamp Inc.") == ["T Sample, Inc."]


@pytest.mark.parametrize("contract, status", [
    ("Memorandum of Understanding", "letter_of_intent"), ("Term Sheet", "letter_of_intent"),
    ("Extension of the Supply Agreement", "changed"), ("Restated Supply Agreement", "changed"),
    ("Agreement and Plan of Merger", "signed"), ("Purchase Order", "signed"), ("Supply Agreement No. 2", "signed"),
])
def test_the_status_and_the_whole_name_of_a_contract(contract, status):
    signing = only(f"The Company entered into a {contract} with Sample, Inc.")
    assert (signing.contract, signing.status, [n.text for n in signing.names]) == (contract, status, ["Sample, Inc."])


@pytest.mark.parametrize("role", ["administrative agent", "collateral agent", "lender", "Purchaser", "licensee"])
def test_the_role_is_copied_whole(role):
    [name] = only(SUPPLY + f"with Sample, Inc., as {role}.").names
    assert name.role == role


@pytest.mark.parametrize("behind", ["pursuant to which it buys wafers", "providing for wafers", "under which it buys wafers"])
def test_a_small_word_behind_a_name_does_not_hide_it(behind):
    assert names(SUPPLY + f"with Sample, Inc. {behind}.") == ["Sample, Inc."]


@pytest.mark.parametrize("parties, expected", [
    ("with Morgan Sample & Co. International plc and Beta Corp.", ["Morgan Sample & Co. International plc", "Beta Corp."]),
    ("with Sample Corp. Holdings LLC.", ["Sample Corp. Holdings LLC"]),
    ("with Sample Fund, L.P. Series 5.", []),
])
def test_a_full_stop_inside_a_name_does_not_end_it(parties, expected):
    assert names(SUPPLY + parties) == expected


@pytest.mark.parametrize("told", [
    "Sample, Inc. is a chip maker.\nOpco LLC is a subsidiary of the Company.", "Sample, Inc. is a customer of our foundry subsidiary.",
    "Example Chips, Inc. is a customer of a large foundry (“Sample”).",
])
def test_who_only_stands_near_the_company_is_not_its_subsidiary(told):
    assert names(f"{told}\n{SUPPLY}with Sample, Inc. (“Sample”).") == ["Sample, Inc."]
    assert find_signings(f"{told}\nSample, Inc. (“Sample”) entered into a Supply Agreement with Third Party, LLC.", FILER) == ()


@pytest.mark.parametrize("told", [
    "Opco LLC (“Opco”) is a subsidiary of the Company.", "Opco LLC is a direct, wholly owned subsidiary of the Company.",
    "Opco LLC (“Opco”) makes chips. Opco is an indirect subsidiary of the Company.",
])
def test_a_subsidiary_described_in_another_sentence_is_left_out(told):
    assert names(f"{told}\n{SUPPLY}with Opco LLC (“Opco”) and Sample, Inc.") == ["Sample, Inc."]


@pytest.mark.parametrize("told", [
    "The loan can be borrowed by Opco and certain other Canadian subsidiaries of the Company.",
    "It is guaranteed by Opco LLC (“Opco”) and the other subsidiaries of the Company.",
])
def test_a_company_among_the_subsidiaries_is_left_out(told):
    assert names(f"{SUPPLY}with Opco LLC (“Opco”) and Sample, Inc.\n{told}") == ["Sample, Inc."]


def test_the_word_the_belongs_to_no_name():
    assert names("The Opco Company is a subsidiary of the Company.\n" + SUPPLY + "with The Opco Company and Sample, Inc.") == ["Sample, Inc."]
    assert names("Example Chips, Inc. (“The Issuer”) makes chips. The Issuer entered into a Supply Agreement with Sample, Inc.") == ["Sample, Inc."]


def test_a_company_of_our_manager_is_not_the_company():
    assert find_signings("Hawk LLC, a company owned by our chief executive officer, entered into a Supply Agreement with Beta Corp.", FILER) == ()


@pytest.mark.parametrize("text", [
    "The Company\nentered into a Supply Agreement with Sample, Inc.", "Sample, Inc. and\nthe Company entered into a Supply Agreement.",
    SUPPLY + "by and between\nthe Company and Sample, Inc.", "The\u00a0Company entered into a Supply Agreement with Sample, Inc.",
])
def test_a_line_end_is_a_space(text):
    assert names(text) == ["Sample, Inc."]



def test_the_legal_form_of_a_parent_belongs_to_its_name():
    assert names(SUPPLY + "with Sample Foundry LLC, a subsidiary of Sample, Inc., and Beta Corp.") == ["Sample Foundry LLC", "Beta Corp."]
    assert names("Opco, Inc., a subsidiary of Example Chips, Inc. (the “Company”), and Sample, Inc. entered into a Supply Agreement.", "") == ["Sample, Inc."]


# --- Amounts --------------------------------------------------------------------------

def amounts(text: str) -> list[list[str]]:
    signings = find_signings(text, FILER)
    assert all(text[a.start:a.end] == a.text for s in signings for a in s.amounts)
    return [[a.text for a in s.amounts] for s in signings]


def test_amounts_are_copied_and_not_added_up():
    text = SUPPLY + "with Sample, Inc. for $335 million. It pays US$22,288,500 (RMB 173,000,000), $335 million and $1.5bn."
    assert amounts(text) == [["$335 million", "US$22,288,500", "RMB 173,000,000"]]  # each one once, and at most three


@pytest.mark.parametrize("text, expected", [
    ("$25 Million", ["$25 Million"]), ("NZ$5 million", ["NZ$5 million"]), ("US $5 million", ["US $5 million"]), ("€3.5 million", ["€3.5 million"]),
    ("fees that it pays to ABC $25,000 a year", ["$25,000"]),  # a short name in front of it is no currency
    # Without thousands or a word such as "million" it can be a price or a part of an amount.
    ("$12 for each wafer", []), ("shares with a par value of $0.001", []), ("$3, $5 and $7 million", ["$7 million"]),
])
def test_an_amount_has_its_currency_and_its_size(text, expected):
    assert amounts(SUPPLY + f"with Sample, Inc. for {text}.") == [expected]


def test_amounts_end_where_the_next_contract_or_item_starts():
    text = ("Item 1.01\n" + SUPPLY + "with Sample, Inc. It pays $5 million.\nThe Company entered into a License Agreement with "
            "Beta Corp. for $7 million.\nItem 2.03 Debt\nIt owes $9 million.")
    assert amounts(text) == [["$5 million"], ["$7 million"]]


def test_a_loan_has_no_amounts():
    assert amounts("The Company entered into a Credit Agreement with Sample Bank, N.A. for $10 million.") == [[]]


# --- Speed ------------------------------------------------------------------------------

@pytest.mark.parametrize("piece", [
    "Sample ", "the Company, ", "(", "(a) ", "Sample Corp., a ", "Agreement (the “A”) and ", "A, B and ", "Company ",
    "Supply Agreement, dated June 1, 2026, ", "entered into a Supply Agreement with ", "Opco is a subsidiary of the Company and ",
    "A", " " * 80 + "\n", "\n", "Item 1.01 ", "its subsidiary, Opco LLC, ", "entered into a Supply Agreement with A, Inc. and ",
])
def test_long_text_does_not_hang(piece):
    longest = piece * ((MAX_SENTENCE - 100) // len(piece))
    start = time.process_time()
    find_signings(SUPPLY + "with " + longest, FILER)
    find_signings(longest + "entered into a Supply Agreement", FILER)
    find_signings(piece * (100_000 // len(piece)), FILER)
    assert time.process_time() - start < 3


def test_a_long_gap_does_not_hang():
    start = time.process_time()
    find_signings("Opco LLC is a" + " " * 100_000 + "b", FILER)
    assert time.process_time() - start < 3
