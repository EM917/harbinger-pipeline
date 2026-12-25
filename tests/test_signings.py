"""Who signed. A wrong name is worse than none, so most of these sentences are traps. All companies are made up."""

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

@pytest.mark.parametrize("text, expected", [
    ("On June 1, 2026, Example Chips, Inc. (the “Company”) entered into a Supply Agreement (the “Agreement”) with Sample "
     "Wafers Co., Ltd., a company organized under the laws of Japan (“Sample”).", ["Sample Wafers Co., Ltd."]),
    (SUPPLY + "with SAMPLE WAFERS, INC. (“Sample”).", ["SAMPLE WAFERS, INC."]),
    (SUPPLY + "with eSample, Inc. and Sample Trading S.R.O.", ["eSample, Inc.", "Sample Trading S.R.O."]),
    (SUPPLY + "with The Sample Company.", ["The Sample Company"]),
    (SUPPLY + "(the “Agreement”), dated June 1, 2026, by and between the Company and Sample Wafers GmbH.", ["Sample Wafers GmbH"]),
    (SUPPLY + "by and between Example and Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    (SUPPLY + "with each of Alpha Corp. and Beta Corp.", ["Alpha Corp.", "Beta Corp."]),
    (SUPPLY + "with its largest customer, Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    (SUPPLY + "with Sample Wafers Corp Holdings LLC to buy wafers.", ["Sample Wafers Corp Holdings LLC"]),
    ("The Company entered into Amendment No. 2 (the “Amendment”) to the Supply Agreement, dated as of March 1, 2020 (as "
     "amended, the “Agreement”), with Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    ("The Company entered into a Credit Agreement among the Company, the lenders party thereto and Sample Bank, N.A., as "
     "administrative agent.", ["Sample Bank, N.A."]),
    ("Our wholly owned subsidiary, Opco LLC, entered into a Supply Agreement with Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    ("The Company, through its wholly owned subsidiary, Opco LLC, entered into a Supply Agreement with Sample Wafers, Inc.",
     ["Sample Wafers, Inc."]),
    ("On June 1, 2026, the Company and certain of its subsidiaries party thereto entered into a Supply Agreement with Sample, Inc.",
     ["Sample, Inc."]),
    ("On June 1, 2026, after approval by its Board of Directors, the Company simultaneously entered into a Supply Agreement with "
     "Sample, Inc.", ["Sample, Inc."]),
    ("Opco Limited, a subsidiary of Example Chips, Inc. (the “Company”) in the British Virgin Islands, entered into a Supply "
     "Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("On June 1, 2026, the Company closed its offering and entered into a Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("On June 1, 2026, the parties also entered into a Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("On June 1, 2026, we entered into a Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("The Company, on June 1, 2026, entered into a Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("The Company entered into the following Supply Agreement with Sample, Inc.", ["Sample, Inc."]),
    ("The Company entered into Amendment No. 2 of the Supply Agreement between the Company and Sample, Inc.", ["Sample, Inc."]),
    (SUPPLY + "among the Company, the lenders from time to time party thereto and Sample Bank, N.A.", ["Sample Bank, N.A."]),
    # Two legal forms, a Roman number or a branch belong to the name.
    (SUPPLY + "with Sample Wafers Pte. Ltd. (“Sample”), a Singapore company.", ["Sample Wafers Pte. Ltd."]),
    (SUPPLY + "with Sample Wafers Sdn. Bhd. and Beta Pty. Ltd.", ["Sample Wafers Sdn. Bhd.", "Beta Pty. Ltd."]),
    (SUPPLY + "with Sample Acquisition Corp. II, as buyer.", ["Sample Acquisition Corp. II"]),
    (SUPPLY + "with Sample Bank AG, Stamford Branch, as lender.", ["Sample Bank AG, Stamford Branch"]),
    (SUPPLY + "with Sample & Co. LLC.", ["Sample & Co. LLC"]),
    # The name behind a comma is that of the party in front of it, or of a new party.
    (SUPPLY + "with the Buyer, Alpha Corp., a company organized under the laws of Japan, Beta Corp. and Gamma Corp.",
     ["Alpha Corp.", "Beta Corp.", "Gamma Corp."]),
    # One verb can stand for two contracts. Plural names need no article.
    ("The Company entered into a Credit Agreement with Sample Bank, N.A. and a Supply Agreement with Sample, Inc.",
     ["Sample Bank, N.A.", "Sample, Inc."]),
    ("The Company entered into (i) a Supply Agreement with Sample, Inc. and (ii) a Supply Agreement with Beta Corp.",
     ["Sample, Inc.", "Beta Corp."]),
    ("The Company entered into long-term supply agreements with Sample, Inc. and Beta Corp.", ["Sample, Inc.", "Beta Corp."]),
    # The names can stand in front of "entered into".
    ("Example Chips, Inc. (the “Company”) and Sample Wafers, Ltd. (“Sample”) have entered into a Supply Agreement.",
     ["Sample Wafers, Ltd."]),
    ("On June 1, 2026, Sample Wafers, Inc. (“Sample”) and the Company entered into a Supply Agreement.", ["Sample Wafers, Inc."]),
    ("Item 1.01 Sample Wafers, Inc. and the Company entered into a Supply Agreement.", ["Sample Wafers, Inc."]),
    (SUPPLY + "with Sample Wafers, Inc. The Company also entered into a License Agreement with Other Labs, Inc. (“Other”).",
     ["Sample Wafers, Inc.", "Other Labs, Inc."]),
])
def test_the_name_is_copied(text, expected):
    assert names(text) == expected


def test_a_name_can_stand_in_two_contracts_but_not_twice_in_one():
    signings = find_signings(SUPPLY + "with Sample, Inc. and Sample, Inc. The Company entered into a License Agreement with "
                             "Sample, Inc.", FILER)
    assert [[name.text for name in signing.names] for signing in signings] == [["Sample, Inc."], ["Sample, Inc."]]


# --- Traps: a wrong name is worse than none ----------------------------------------

@pytest.mark.parametrize("text, expected", [
    # The company's own subsidiaries, and companies that were made for a merger.
    (SUPPLY + "with its subsidiary, Opco LLC, and Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    (SUPPLY + "with its subsidiaries, Opco LLC and Fabco LLC.", []),  # where do the subsidiaries end?
    (SUPPLY + "with Example Foundry LLC and Sample Wafers, Inc.", ["Sample Wafers, Inc."]),
    ("Opco LLC is an indirect subsidiary of the Company. " + SUPPLY + "among the Company, Opco LLC and Beta Corp.", ["Beta Corp."]),
    ("New Name, Inc. (the “Company”) makes chips. " + SUPPLY + "between New Name, Inc. and Beta Corp.", ["Beta Corp."]),
    ("The Company entered into a Merger Agreement with Hawk Merger Sub, Inc., Dove MergerCo, Inc. and Target Holdings, LLC.",
     ["Target Holdings, LLC"]),
    ("The Company entered into a Merger Agreement with Hawk Acquisition Sub, Inc. and Target Holdings, LLC.",
     ["Target Holdings, LLC"]),
    ("Example Chips, Inc. (the “Company”) and Opco LLC (together with the Company, the “Borrowers”) entered into a Credit "
     "Agreement.", []),
    ("The Company entered into a Credit Agreement among the Company, Opco LLC, as co-borrower, and Sample Bank, N.A.",
     ["Sample Bank, N.A."]),
    (SUPPLY + "among the Company, Opco LLC and Fabco LLC, each a subsidiary of the Company, and Beta Corp.", ["Beta Corp."]),
    (SUPPLY + "among the Company, Opco LLC, a company wholly owned by the Company, and Beta Corp.", ["Beta Corp."]),
    (SUPPLY + "among the Company, Opco LLC and Beta Corp.\nOpco LLC is wholly owned by the Company.", ["Beta Corp."]),
    ("Opco is a subsidiary of the Company. " + SUPPLY + "among the Company, Opco LLC (“Opco”) and Beta Corp.", ["Beta Corp."]),
    (SUPPLY + "among the Company, its operating partnership, Opco, L.P., and Beta Corp.", ["Beta Corp."]),
    (SUPPLY + "among the Company, Opco LLC, a subsidiary of our operating partnership, and Beta Corp.", ["Beta Corp."]),
    (SUPPLY + "among the Company, its wholly owned subsidiary bank, Opco Bank, N.A., and Beta Corp.", ["Beta Corp."]),
    ("Example Chips, Inc. (“Parent”) entered into a Merger Agreement with Hawk LLC, a subsidiary of Parent, and Target, Inc.",
     ["Target, Inc."]),
    # But a subsidiary of somebody else can sign.
    (SUPPLY + "with Sample Foundry LLC, a wholly owned subsidiary of Sample Wafers, Inc.", ["Sample Foundry LLC"]),
    (SUPPLY + "with Sample GmbH, as buyer, and Beta AG, as guarantor.", ["Sample GmbH", "Beta AG"]),
    # Only the parent, a partner or a customer of the one that signed.
    (SUPPLY + "with Sample Wafers Inc.’s wholly owned subsidiary, Sample Foundry LLC.", []),
    (SUPPLY + "with an affiliate of Sample Wafers Inc.", []),
    (SUPPLY + "with Sample JV LLC, a joint venture between Alpha Corp. and Beta Corp.", ["Sample JV LLC"]),
    (SUPPLY + "with Sample JV LLC, a joint venture between the Company and Beta Corp.", ["Sample JV LLC"]),
    (SUPPLY + "with the customers of Alpha LLC and Beta LLC.", []),
    (SUPPLY + "with Sample LLC as a replacement for its former supplier, Beta Corp.", ["Sample LLC"]),
    (SUPPLY + "with Sample LLC, a company controlled by our largest stockholder, Beta Corp.", ["Sample LLC"]),
    ("The Company entered into a Lease Agreement with the landlord for the space of the prior tenant, Beta Corp.", []),
    ("The Company entered into a Purchase Agreement with certain investors through its placement agent, Beta Securities, LLC.", []),
    (SUPPLY + "with Sample Holdings, Inc. shareholders.", []),
    # Another company starts a new thought.
    (SUPPLY + "with Sample Wafers, Inc. and Beta Corp. agreed to guarantee it.", ["Sample Wafers, Inc."]),
    (SUPPLY + "with Sample, Inc., and Beta Corp., the parent of Sample, terminated its option.", ["Sample, Inc."]),
    ("The Company entered into a Purchase Agreement with certain investors, and Beta Securities, LLC acted as placement agent.", []),
    # The name belongs to another contract.
    ("The Company entered into an amendment under its license agreement with Old Partner, Inc.", []),
    (SUPPLY + "in connection with its settlement with Old Partner, Inc.", []),
    (SUPPLY + "to replace its existing agreement with Old Partner, Inc.", []),
    (SUPPLY + "and ended its work with Old Partner, Inc.", []),
    ("The Company entered into a consent to the agreement between Sample Wafers, Inc. and Other Labs, Inc.", []),
    ("The Company entered into an Assignment of the License Agreement between Sample Wafers, Inc. and Other Labs, Inc.", []),
    ("The Company entered into a new Lease Agreement and terminated its old Lease Agreement with Old Partner, LLC.", []),
    (SUPPLY + "in place of its contract with Old Partner, Inc.", []),
    (SUPPLY + "in place of an agreement with Old Partner, Inc.", []),
    (SUPPLY + "in lieu of an agreement with Old Partner, Inc.", []),
    (SUPPLY + "following an agreement with Old Partner, Inc.", []),
    (SUPPLY + "superseding an agreement with Old Partner, Inc.", []),
    (SUPPLY + "replacing an agreement with Old Partner, Inc.", []),
    # It is not clear where the name starts or ends.
    (SUPPLY + "with Alpha and Beta Corp.", []),
    (SUPPLY + "with the Farmers and Merchants Bank, N.A.", []),
    (SUPPLY + "with the Alpha & Beta Company, an Ohio corporation.", []),
    (SUPPLY + "with Sample Wafers Inc. Sample Wafers Inc. makes wafers.", []),
    (SUPPLY + "with Sample Co., Ltd. Beta Corp. is a customer.", []),
    (SUPPLY + "with Japan-based Sample Wafers Co., Ltd.", []),
    (SUPPLY + "with Sample Casinos LLC, Las Vegas, NV.", ["Sample Casinos LLC"]),
    (SUPPLY + "with Sample Capital Master Fund, L.P. – Series 5.", []),
    (SUPPLY + "with JPSample Chase, Bank, N.A.", []),
    (SUPPLY + "with its lender, Bank, N.A.", []),
    (SUPPLY + "with the lenders and Smith, Jones & Company, LLC.", []),
    (SUPPLY + "with Sample Wafers, Inc., Smith, Jones & Company, LLC and Other Labs, Inc.", ["Sample Wafers, Inc."]),
    ("On June 1, 2026, Smith, Jones & Company, LLC and the Company entered into a Supply Agreement.", []),
    # People, and names without a legal form. Some of these are right names that are missed.
    (SUPPLY + "with John Smith and Beta Corp.", []),
    (SUPPLY + "with the University of Somewhere.", []),
])
def test_no_name_is_better_than_a_wrong_one(text, expected):
    assert names(text) == expected


@pytest.mark.parametrize("text", [
    "Certain stockholders of the Company entered into a Voting Agreement with Parent Holdings, Inc.",
    "The Company announced that Target Holdings, LLC entered into a Supply Agreement with Third Party, LLC.",
    "The Company bought Target, which entered into a Supply Agreement with Third Party, LLC.",
    "Following its merger with the Company, Target entered into a Supply Agreement with Third Party, LLC.",
    "The Company’s customer, Big Customer, Inc., entered into a Supply Agreement with Third Party, LLC.",
    "Our largest customer entered into a Supply Agreement with Third Party, LLC.",
    "On June 1, 2026, Parent Holdings, Inc. entered into a Supply Agreement with Third Party, LLC.",
    "The Company has not entered into a Supply Agreement with Sample Wafers, Inc.",
    "Neither the Company nor its subsidiaries entered into a Supply Agreement with Third Party, LLC.",
    "The Company announced that Target Holdings, LLC recently entered into a Supply Agreement with Third Party, LLC.",
    "The Company bought Target, whose subsidiary entered into a Supply Agreement with Third Party, LLC.",
    "The Company bought Target, which makes wafers and entered into a Supply Agreement with Third Party, LLC.",
    "The Company was informed that a competitor entered into a License Agreement with Third Party, LLC.",
    "At the request of the Company, the landlord entered into a Supply Agreement with Third Party, LLC.",
    "On June 1, 2026, the parent of the Company entered into a Supply Agreement with Third Party, LLC.",
    "The Company’s partner, Big Customer, Inc., through its subsidiary, Small Customer LLC, entered into a Supply Agreement with "
    "Third Party, LLC.",
    "As agreed with its parent, the Company, Opco LLC entered into a Supply Agreement with Third Party, LLC.",
    # Such a name is never the other side, but it does not prove that this company signed.
    "On June 1, 2026, Parent Holdings, Inc. and Hawk Acquisition Sub, Inc. entered into a Supply Agreement with Third Party, LLC.",
    "The Company announced that Exampleton, Inc. entered into a Supply Agreement with Third Party, LLC.",
    COVER + "The Supply Agreement, dated as of June 1, 2026, between Alpha, Inc. and Third Party, LLC, is long.",
    COVER + "The Voting Agreement, dated as of June 1, 2026, among certain stockholders of the Company and Alpha, Inc., is long.",
    COVER + "The Supply Agreement, dated June 1, 2026, between Alpha, Inc. and the Company’s sponsor, is long.",
])
def test_a_contract_of_somebody_else_is_no_signing(text):
    assert find_signings(text, FILER) == ()


def test_which_names_look_like_the_company():
    assert names(SUPPLY + "with American Wafers, Inc.", "American Chips, Inc.") == ["American Wafers, Inc."]
    assert names(SUPPLY + "with Sampleton, Inc. and Beta Corp.", "Sample, Inc.") == ["Beta Corp."]  # left out to be safe
    assert names(SUPPLY + "with Opco LLC, a subsidiary of Sampleton Holdings, and Beta Corp.", "Sample, Inc.") == ["Beta Corp."]
    assert names(SUPPLY + "with O’Sample’s Stores, LLC and Beta Corp.", "OSAMPLES HOLDINGS INC") == ["Beta Corp."]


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


def test_only_a_heading_ends_the_item():
    text = ("Item 1.01 Entry into a Material Definitive Agreement.\nIt includes the contracts described Item 8.01.\n" + SUPPLY
            + "with Sample, Inc.\nItem 8.01 Other Events.\n" + SUPPLY + "with Beta Corp.")
    assert names(text) == ["Sample, Inc."]


def test_the_item_can_stand_in_a_table_of_contents_too():
    text = "Item 1.01 Entry into a Material Definitive Agreement.\nItem 9.01 Exhibits.\n"
    assert names(text + text.replace("Item 9.01", SUPPLY + "with Sample, Inc.\nItem 9.01")) == ["Sample, Inc."]


@pytest.mark.parametrize("text", [
    "Example Chips, Inc. (the “\nCompany\n” or “\nwe\n”) entered into a Supply Agreement (the “\nAgreement\n”) with Sample, Inc.",
    "On June 1, 2026, the Company entered into a Supply Agreement\nwith Sample, Inc.",
])
def test_a_sentence_can_go_on_in_the_next_line(text):
    signing = only(text)
    assert (signing.sentence, [name.text for name in signing.names]) == (text, ["Sample, Inc."])


def test_a_long_list_is_not_one_sentence():
    text = SUPPLY + "with Sample, Inc. on these terms:\n" + "a term in small letters;\n" * 300
    assert only(text).sentence == SUPPLY + "with Sample, Inc. on these terms:"


def test_the_v_of_a_court_case_does_not_end_the_sentence():
    text = "To settle Example Chips v. Sample Labs, the Company entered into a License Agreement with Sample Labs, Inc."
    assert only(text).sentence == text


def test_a_contract_without_a_readable_name_is_still_a_signing():
    signing = only(SUPPLY + "with a customer.")
    assert (signing.contract, signing.tags, signing.names) == ("Supply Agreement", ("supply",), ())


@pytest.mark.parametrize("words", ["a Supply Agreement", "that certain Supply Agreement", "its Supply Agreement"])
def test_the_contract_is_named_without_its_article(words):
    assert only(f"The Company signed {words} with Sample, Inc.").contract == "Supply Agreement"


def test_words_behind_the_name_say_what_it_is():
    signing = only("The Company entered into a Subscription Agreement with Sample, Inc. to sell 500 shares of common stock.")
    assert signing.tags == ("equity_financing",)


def test_the_whole_text_says_what_a_short_title_stands_for():
    text = ("The Company has an Equity Distribution Agreement (the “Distribution Agreement”) with Sample Securities, LLC. "
            "The Company entered into an amendment to the Distribution Agreement.")
    assert only(text).tags == ()


def test_the_cover_page_names_the_company_that_filed():
    body = "Item 1.01\nOn June 1, 2026, Example Funding LLC entered into a Credit Agreement with Sample Bank, N.A. and Example Two LLC."
    assert names("Example Chips, Inc.\n(Exact name of registrant as specified in its charter)\n" + body, "") == ["Sample Bank, N.A."]


def test_a_word_that_an_old_log_cut_is_no_name():
    assert names(SUPPLY + "with Sample Corp...") == []
    assert names(SUPPLY + "with Sample Corp....") == ["Sample Corp."]


# --- New, changed or old -------------------------------------------------------------

@pytest.mark.parametrize("sentence, status", [
    ("On June 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("On June 1, 2026, the Company entered into Amendment No. 1 to the Supply Agreement, dated March 3, 2019, with Sample, Inc.",
     "changed"),
    ("The Company entered into an Amended and Restated Supply Agreement with Sample, Inc.", "changed"),
    ("The Company entered into a Renewal of the Supply Agreement with Sample, Inc.", "changed"),
    ("The Company entered into a letter of intent with Sample, Inc.", "letter_of_intent"),
    ("The Company entered into a non-binding Supply Agreement with Sample, Inc.", "letter_of_intent"),
    ("As previously disclosed, on May 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("On March 3, 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("In March 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("The Company entered into a Supply Agreement, dated March 3, 2019, with Sample, Inc.", "earlier"),
    ("The Company had entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("As disclosed in a press release, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("As described in its last annual report, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("The Company previously disclosed that the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("The Company entered into a Supply Agreement with Sample, Inc. on March 3, 2019.", "earlier"),
    ("The Company entered into a Supply Agreement with Sample, Inc. (“Sample”), dated March 3, 2019.", "earlier"),
    ("On 3 March 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("During fiscal 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    ("In the third quarter of 2019, the Company entered into a Supply Agreement with Sample, Inc.", "earlier"),
    # These look old, but the contract is new.
    ("The Company entered into Amendment No. 1 to the Supply Agreement, dated March 3, 2019, with Sample, Inc.", "changed"),
    ("As previously announced, on June 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("In connection with the previously announced sale, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("In connection with its listing in March 2019, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("On June 1, 2026, effective January 1, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),
    ("The Company entered into a Supply Agreement, effective as of January 1, 2026, with Sample, Inc. on June 1, 2026.", "signed"),
    ("On June 1, 2026, to end the case that started, in March 2024, the Company entered into a Supply Agreement with Sample, Inc.",
     "signed"),
    ("On June 31, 2026, the Company entered into a Supply Agreement with Sample, Inc.", "signed"),  # there is no such day
])
def test_status(sentence, status):
    signing = only(COVER + sentence)
    assert (signing.status, [name.text for name in signing.names]) == (status, ["Sample, Inc."])


def test_the_date_can_stand_in_front_of_its_label():
    cover = ("June 2, 2026\nDate of Report (Date of earliest event reported)\nExample Chips, Inc.\n(Exact name of registrant as "
             "specified in its charter)\nDelaware\n(State or other jurisdiction of incorporation)\n1 Wafer Road, Springfield\n"
             "(Address of principal executive offices)\nItem 1.01\n")
    assert only(cover + "On March 3, 2019, the Company entered into a Supply Agreement with Sample, Inc.").status == "earlier"


def test_without_a_cover_page_an_old_date_proves_nothing():
    assert only("On March 3, 2019, the Company entered into a Supply Agreement with Sample, Inc.").status == "signed"


def test_a_contract_told_by_its_date_can_have_short_names():
    text = COVER + "The Supply Agreement, dated as of June 1, 2026, between Opco Grid and Sample Compute, is long.\n"
    assert find_signings(text, FILER) == ()
    assert only(text + "Opco Grid is a subsidiary of the Company.").contract == "Supply Agreement"


def test_a_contract_can_be_told_by_its_date():
    sentence = "The information about the Supply Agreement, dated as of June 1, {}, between the Company and Sample, Inc., is in Item 5.02."
    signing = only(COVER + sentence.format(2026))
    assert (signing.contract, signing.status, signing.names[0].text) == ("Supply Agreement", "signed", "Sample, Inc.")
    assert find_signings(COVER + sentence.format(2025), FILER) == ()
    assert only(COVER + SUPPLY + "with Sample, Inc.\n" + sentence.format(2026)).sentence == SUPPLY + "with Sample, Inc."  # not twice


# --- Amounts --------------------------------------------------------------------------

def amounts(text: str) -> list[list[str]]:
    signings = find_signings(text, FILER)
    assert all(text[a.start:a.end] == a.text for s in signings for a in s.amounts)
    return [[a.text for a in s.amounts] for s in signings]


def test_amounts_are_copied_and_not_added_up():
    text = SUPPLY + "with Sample, Inc. for $335 million. It pays US$22,288,500 (RMB 173,000,000), $335 million and $1.5bn."
    assert amounts(text) == [["$335 million", "US$22,288,500", "RMB 173,000,000"]]  # each one once, and at most three


@pytest.mark.parametrize("text, expected", [
    ("$3 to $5 million", ["$3 to $5 million"]),
    ("$25 Million", ["$25 Million"]),
    ("US$5 mn or $7 mil", ["US$5 mn", "$7 mil"]),
    # Without its currency or its size, an amount would be wrong.
    ("NZ$5 million", []),
    ("$3, $5 and $7 million", ["$5 and $7 million"]),
    ("$12 for each wafer", []),
])
def test_an_amount_has_its_size_and_its_currency(text, expected):
    assert amounts(SUPPLY + f"with Sample, Inc. for {text}.") == [expected]


def test_the_price_of_a_share_is_no_amount():
    text = "with Sample, Inc. It has shares with a par value of $0.001 and sold them at $1.25 per share, for €3.5 million."
    assert amounts(SUPPLY + text) == [["€3.5 million"]]


def test_amounts_end_where_the_next_contract_or_item_starts():
    text = (SUPPLY + "with Sample, Inc. It pays $5 million.\nThe Company entered into a License Agreement with Beta Corp. for "
            "$7 million and signed a Lease Agreement for $8 million.\nItem 2.03 Debt\nIt owes $9 million.")
    assert amounts("Item 1.01\n" + text)[:2] == [["$5 million"], ["$7 million"]]
    assert "$9 million" not in sum(amounts("Item 1.01\n" + text), [])


def test_two_verbs_make_two_contracts():
    signings = find_signings(SUPPLY + "and signed a License Agreement with Beta Corp.", FILER)
    assert [(s.contract, len(s.names)) for s in signings] == [("Supply Agreement", 0), ("License Agreement", 1)]


def test_two_contracts_in_one_sentence_have_their_own_amounts():
    text = SUPPLY + "with Sample, Inc. for $5 million and signed a License Agreement with Beta Corp. for $7 million."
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
    find_signings(piece * (100_000 // len(piece)), "")  # looks for the name on the cover page
    assert time.process_time() - start < 3
