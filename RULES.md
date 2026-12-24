# The rules

This page explains how `src/harbinger/rule_engine.py` reads a filing and why it
surfaces some filings and holds others back.

## What it reads

US public companies file a form 8-K when something important happens. The form
has numbered items. **Item 1.01 means "we just signed an important contract
outside our normal business".** Some supply deals and licences are filed there. So
are bank loans, share sales and mergers, and this project's log has far more of
those.

The engine reads the full text of the filing. It uses fixed word patterns. There
is no AI model in it, so the same text always gives the same answer.

## The decision

1. Look for the wording of each agreement type below. A filing gets **every** tag
   that matches, with the exact phrase and its position in the text.
2. Decide:

| The filing has | Decision | Reason stored |
|---|---|---|
| at least one commercial tag | surfaced | `commercial_tag` |
| no tag at all | surfaced, because the rules cannot say what kind of agreement it is | `no_tag` |
| only noise tags | held back | `noise_only` |

A noise tag never cancels a commercial tag. A supply agreement stays visible even
if the filing also mentions a loan or sells some shares.

A filing whose text could not be fetched is surfaced too. You can check what was held
back: `harbinger recent --all` shows it, and the weekly scan stores it with its tags.

## The tags

Wording is matched in any letter case, with spaces, dashes or nothing between the words. The
last word can be singular or plural. A noise name has to end at the end of a word, so
"registered directly" and "noteholders" do not count. Characters that do not show on the
page, such as soft hyphens, are ignored.

A commercial name is also found if the only gap between two words is a zero-width space, or if
a page number stands between two words on a line of its own, such as "2", "- 2 -", "(2)", "2."
or "Page 2 of 5", also with "Table of Contents" behind it. Such a number can also belong to a
list, and then the words on both sides are not one name. So a noise name counts only if it is
found in both ways: with the number or the space, and without it.

"Example" is a filing in `data/funnel_log.db`.

The cover page of a form 8-K lists the company's securities, such as "8.50% Senior Notes due
2028". So noise wording does not count in front of the first heading with an item number, such
as "Item 1.01". "This Item 1.01" is not a heading, and neither is an item number after in, to,
of, under or see. In a text without such a heading, all of it counts. Commercial wording counts
everywhere.

### Joined names

A contract can have a joined name. "Manufacturing and Supply Agreement" gets the tags
`manufacturing` and `supply`, and "license and royalty agreement" gets `license`. This holds
for the commercial wordings that end in "agreement". A comma, a slash, "and", "and/or" or "&"
has to follow the wording (", and" and ", &" count too), and then one to seven more words and
"agreement". The letter case does not matter. Noise names are found only as they stand in the
table, so "Credit, Pledge and Security Agreement" gets no tag.

If one of these comes before "agreement", it is not a joined name:

- small words and verbs, in small letters: a, an, the, this, that, these, those, it, its,
  they, their, his, her, we, our, which, who, whose, such, certain, any, all, each, other,
  both, no, not, or, but, as, at, by, for, from, in, into, on, per, to, under, upon, with,
  between, among, through, pursuant, is, are, was, were, be, been, has, have, had, will,
  would, shall, should, may, might, can, could, must, including, enter, enters, entered,
  entering, sign, signs, signed, signing, execute, executes, executed, executing, amend,
  amends, amended, amending, terminate, terminates, terminated, terminating. So "provides
  services and entered into a Credit Agreement" is only a credit agreement. "Right to" and
  "option to" can be part of a name, and so can all of these words with a capital letter:
  "Supply and All Risk Agreement"
- the first word of a noise name, in small letters: credit, loan, lease, merger, employment,
  separation, severance, underwriting, security. So "license and loan agreements" is no
  licence. But if the name ends in "agreement" (not "agreements"), such a word is part of it
  straight after "and", "and/or", "&" or a slash, as in "a supply and loan facility
  agreement". Straight after a comma it is part of the name if "and" or "&" follows later, as
  in "a supply, lease and technical support agreement"
- a company suffix. So "ABC Distribution, LLC Credit Agreement" is only a credit agreement.
  The suffixes are: LLC, LLP, LP, PLC, Inc, Incorporated, Corp, Corporation, Ltd, GmbH, AG, SA,
  NV, BV, SE, SRL, Pte, Pty. Of the words with full stops, only U.S., U.K. and E.U. can
  be part of a name, so "S.p.A." ends it too. Straight after "and" these letters are not a
  suffix, as in "Supply and PLC Integration Agreement"
- "Limited", "Company", "Co", "Holding" or "Holdings" in front of credit, loan, lease, merger,
  employment, or securities, stock, share, asset or note purchase, with up to three words
  between them but no "and". Elsewhere they are ordinary words, so "Supply and Limited Warranty
  Agreement" is a supply agreement

### Commercial

| Tag | Wording | Example |
|---|---|---|
| `supply` | supply agreement, supplier agreement, supply contract, capacity reservation agreement, off-take agreement, power purchase agreement, LNG sale and purchase agreement, LNG purchase and sale agreement, natural gas sale and purchase agreement, natural gas purchase and sale agreement | AXTI `0001437749-26-020978` |
| `license` | license agreement, licence agreement, licensing agreement, patent license agreement, cross-license agreement, sublicense agreement, cross-license, media rights agreement, naming rights agreement, marketing rights agreement | VPRB `0001213900-26-080635` |
| `distribution` | distribution agreement, distributor agreement, distributorship agreement, reseller agreement | WST `0000105770-26-000093` |
| `collaboration` | collaboration agreement, partnership agreement, strategic agreement, joint venture agreement, joint development agreement, master development agreement, co-development agreement, development and commercialization agreement, strategic collaboration, strategic cooperation, strategic partnership, strategic alliance, strategic commercial relationship | VVOS `0001493152-26-028775` |
| `customer_services` | service agreement, services agreement, master service agreement, customer agreement, commercial agreement, purchasing agreement, product sales agreement, equipment sales agreement, master subscription agreement, software subscription agreement, SaaS subscription agreement, hosting agreement, co-location agreement, data center lease, data centre lease, statement of work, statements of work | OM `0001193125-26-274135` |
| `manufacturing` | manufacturing agreement, manufacturing services agreement | KRMD `0001161697-26-000139` |

### Noise

| Tag | Wording | Example |
|---|---|---|
| `debt` | credit agreement, loan agreement, financing agreement, loan and security agreement, loan and guaranty agreement, loan and guarantee agreement, credit and security agreement, credit and guaranty agreement, credit and guarantee agreement, credit facility, credit line, credit increase, line of credit, lines of credit, senior note, senior secured note, senior unsecured note, convertible note, convertible promissory note, promissory note, bridge note, bridge loan, note purchase agreement, notes offering, indenture, debenture, delayed draw, securitization facility | CRWV `0001769628-26-000236` |
| `equity_financing` | underwriting agreement, securities purchase agreement, common stock purchase agreement, preferred stock purchase agreement, common stock sales agreement, equity distribution agreement, any market purchase agreement, registration rights agreement, investor rights agreement, stockholder rights agreement, shareholder rights agreement, private placement, registered direct, placement agent, placement agency, pre-funded warrant, equity line, at market issuance, at-the-market offering, at-the-market sale, at-the-market equity, at-the-market issuance, at-the-market program, at-the-market facility, at-the-market transaction | QTI `0001628280-26-037242` |
| `merger_acquisition` | merger agreement, plan of merger, plan of reorganization, reorganization agreement, business combination agreement, asset purchase agreement, share purchase agreement, stock purchase agreement, intellectual property purchase agreement, membership interest purchase, share exchange agreement, stock exchange agreement, share sale deed, put option agreement | SKIL `0001437749-26-017991` |
| `spac` | sponsor earnout, sponsor letter agreement, sponsor support agreement, founder shares | NVTS `0001104659-26-065731` |
| `lease` | lease agreement, office lease, sublease, lease amendment, amendment to lease | SIBN `0001459839-26-000059` |
| `employment` | employment agreement, separation agreement, severance agreement | STSS `0001493152-26-026381` |
| `warrant_exchange` | inducement letter, inducement agreement, inducement offer, warrant inducement, warrant exercise agreement | SMSI `0001437749-26-020391` |

### Names that need a sign

Some names are used for share sales and company purchases, and for commercial contracts
too. A "Subscription Agreement" can sell shares or software. Such a name is noise only if
a sign follows within 400 characters.

| Name | Tag | Sign |
|---|---|---|
| subscription agreement, rights agreement | `equity_financing` | a word from the list below |
| sale and purchase agreement, purchase and sale agreement, acquisition agreement, unit purchase agreement | `merger_acquisition` | a word from the list below |
| exchange agreement | `warrant_exchange` | a word from the list below |
| sales agreement | `equity_financing` | "registration statement" |
| equity purchase agreement | `equity_financing` | "investor"; without it the tag is `merger_acquisition` |
| offer letter | `employment` | "employment" or "salary" |

An underwriting agreement works the other way round. It is `equity_financing` unless
"insurance" stands directly in front, or a word such as insurance, insure or reinsurer follows
within 400 characters.

A filing that names a data center (or centre) anywhere gets no `lease` tag. The company that
runs the data center often signs a lease with its customer. A "Data Center Lease" or a "Data
Center Lease Agreement" is tagged `customer_services`.

The list for the first three rows of the table:

- shares after a number or after million, all, any, the, its, such, of, outstanding, issued,
  ordinary, common, preferred, sell, sold, buy, purchase or issue; "shares of"; "Shares" with a
  capital letter. In "each party shares its data" the word is a verb and does not count
- share capital; common, preferred or capital stock
- equity, membership, partnership or limited liability company interests; common,
  preferred, membership or partnership units
- promissory, convertible, senior or secured notes; warrants to purchase; "Notes",
  "Warrant" or "Warrants" with a capital letter
- investors, registration rights, rights agent. Not "Investor" in front of Relations,
  Presentation, Conference, Call, Day or Website, not a "call for investors" or "call with
  investors", and not "investors are" or "investors should"
- an investment firm, such as "Example Capital, LLC" or "Example Fund, L.P."
- "certain" or "all" of the assets
- to acquire, buy, purchase or sell the (or its) business or subsidiary, or the sale of it.
  "To purchase the gas for its business" does not count
- real property, oil and gas properties, acres

For the first three rows, a word directly in front of the name is a sign too, as in "Securities
Exchange Agreement": share, stock, equity, securities, asset, note, debt or warrant.

Without a sign the name gets no tag. If the filing has no other tag, it is surfaced as
`no_tag`. That is right for "a Railcar Purchase and Sale Agreement". It also happens to a
share sale or a company purchase if the sign stands further in front ("sold 5,000 shares
under a Subscription Agreement"), or if the text uses other words ("an Acquisition Agreement
to acquire 100% of Target GmbH").

### Wordings that were not seen in a filing

These do not appear word for word in the log or in the 18 full texts that are stored
here, so they have only been tried on made-up sentences:
supply contract, capacity reservation agreement, off-take agreement, power purchase
agreement, LNG sale and purchase agreement, LNG purchase and sale agreement, natural gas
sale and purchase agreement, natural gas purchase and sale agreement, licence agreement,
licensing agreement, sublicense agreement, media rights agreement, naming rights
agreement, marketing rights agreement, distributor agreement, reseller agreement,
partnership agreement, joint venture agreement, joint development agreement, master
development agreement, co-development agreement, development and commercialization
agreement, strategic collaboration, strategic cooperation, strategic partnership, strategic alliance, strategic commercial
relationship, master service agreement, customer agreement, commercial agreement,
product sales agreement, equipment sales agreement, master subscription agreement,
software subscription agreement, SaaS subscription agreement, hosting agreement,
co-location agreement, data center lease, data centre lease, statements of work,
manufacturing agreement, manufacturing services agreement, loan and guaranty agreement,
loan and guarantee agreement, credit and security agreement, credit and guarantee
agreement, lines of credit, senior secured note, senior unsecured note, stockholder
rights agreement, shareholder rights agreement, at-the-market equity, at-the-market
issuance, at-the-market program, at-the-market facility, at-the-market transaction,
stock exchange agreement, sponsor support agreement, founder shares, sublease,
separation agreement, severance agreement, warrant exercise agreement.
KRMD has a "Manufacturing and Supply Agreement", which counts as a manufacturing agreement.

### Names that look alike

| Text | What it is | How it is handled |
|---|---|---|
| Equity Distribution Agreement | a share sale program | `equity_financing`, not `distribution` |
| Separation and Distribution Agreement | the split of a company | no tag, not `distribution` |
| Transition or Transitional Service(s) Agreement | a side agreement of a merger | no tag, not `customer_services` |
| Employment, Executive or Director's Service Agreement | the contract of a manager | no tag, not `customer_services` |
| Limited Partnership Agreement | the contract that sets up a partnership | no tag, not `collaboration` |
| Share or Stock Exchange Agreement | an acquisition | `merger_acquisition`, not `warrant_exchange` |
| Release Agreement | a settlement | not `lease` |
| Stock Purchase Agreement | in the log, usually the purchase of a company | `merger_acquisition`; `equity_financing` if it says common or preferred stock |
| at the market price | a price for goods | no tag |
| Equity Line of Credit | a share sale program | `equity_financing`, not `debt` |
| Renewable Energy or Carbon Credit Agreement | the sale of certificates | no tag, not `debt` |
| Inducement Offer Letter | an offer to warrant holders | `warrant_exchange`, not `employment` |
| Customer contracts | a general mention, as in the CoreWeave loan filing | no tag |

Filings often shorten the first six names: 'an Equity Distribution Agreement (the
"Distribution Agreement")'. The name in quotes belongs to the look-alike, and does not
count, if the look-alike ends in the same words. So a "Services Agreement" does not belong to
an "Executive Service Agreement". The name in quotes also counts if one of these stands between
the two:

- the word agreement, contract, arrangement, deal or distributorship, but not as the last
  word of another name in quotes
- "entered into", "signed" or "executed", unless on, as of, by, with, between, among or in
  follows, as in "originally entered into on May 1"
- the start of a new sentence. A period after an initial or "& Co", as in "J.P. Morgan" or
  "Example & Co. LLC", does not end one

If the name in quotes belongs to the look-alike, "the Distribution Agreement" after it (or
this, such, said, each) does not count either, if it has a capital letter. Every other
mention counts as a contract of its own: "an exclusive Distribution Agreement", "the
distribution agreement with Acme", "Master Services Agreement". So does "the Services
Agreement" if the name in quotes is "Service Agreement". Three limits:

- A heading that only says "Distribution Agreement" counts too. So a share sale filing
  with such a heading is surfaced.
- If a filing writes "the Distribution Agreement" for the share sale and also for a second
  contract, the second one is only found where it is named in another way.
- A real contract is missed if one sentence names it right after the look-alike in other
  words: 'an Equity Distribution Agreement with a bank and appointed Acme as its distributor
  (the "Distribution Agreement")'.

## Market-cap limit

Only the weekly scan has one, and it is off by default. `--max-market-cap-mm 5000`
holds back companies worth $5 billion or more, with the reason `over_market_cap`. If
the market cap is unknown, the filing is still surfaced. The old version always
applied this limit. It dropped the distribution and cross-licence agreements of West
Pharmaceutical (WST) and a capacity agreement between AXT and Lumentum (AXTI
`0001437749-26-024883`).

## What changed from the old version

The old version (`rule_engine_v1`) gave each filing one label and stopped at the
first match. One mention of a loan or a share sale was enough to reject a filing.
That dropped real deals:

- **Netlist and Samsung** (`0001104659-26-090641`): a patent cross-licence and a
  supply agreement, rejected as "financing" because the filing also has a share
  purchase. The stored excerpt is now tagged `license` and surfaced. It names only the
  licence. Netlist's
  [press release](https://www.prnewswire.com/news-releases/netlist-announces-strategic-alliance-with-samsung-for-advanced-memory-technology-302843325.html)
  names the supply agreement too. The full text of the filing is not in this repository,
  because SEC refused a download without a contact. The test for all three tags uses a
  synthetic text with the same shape.
- **Nexalin** (`0001829126-26-005453`): see the next table.

### The 18 filings labelled by hand

All 18 were rejected in the first week. `tests/test_rule_engine_regression.py`
runs their full texts through the current rules.

| Old label | Filings | Now |
|---|---|---|
| `debt_marker` | ATHR, BDX, BNZI, CRWV, RDNW, SABR, SITM | `debt`, held back |
| `financing_marker` | CODX, EXYN, ICHR, IPWR, MOBX, QTI, RPID | `equity_financing`, held back |
| `financing_marker` | **NXL** | **changed: surfaced**, with `collaboration`, `license` and `merger_acquisition` |
| `ma_marker` | SKIL | `merger_acquisition`, held back |
| `ip_acquisition_marker` | RMXI | `merger_acquisition`, held back; this tag now includes the purchase of intellectual property |
| `spac_marker` | NVTS | `spac`, held back |

NXL changed because the filing announces a new Collaboration Agreement next to a
Stock Purchase Agreement. The purchase buys another company, so it is tagged as an
acquisition and no longer as a financing. Some of the others now carry a second
noise tag. For example, BNZI has `debt` and `equity_financing`.

### The other 242 filings in the log

Only their opening lines are stored, up to about 300 characters, and two have no
text at all. So this shows where the rules differ. It does not measure accuracy.

| In the old version | Commercial tag | Noise tags only | No tag, or no text |
|---|---|---|---|
| surfaced (68) | 9 | 28 | 31 |
| rejected (174) | 3 (Netlist, West, Data443) | 132 | 39 |

## Known limits

- **No result does not mean no contract.** A company does not have to file a contract that is
  part of its normal business, with some exceptions, such as a contract that the business
  depends on ([Form 8-K](https://www.sec.gov/files/form8-k.pdf), Item 1.01, instruction 1).
  Many foreign companies report on form 6-K, which is not read.
- **A mention counts the same as a signature.** A loan filing that names an old
  licence agreement is surfaced with a `license` tag. Read the phrase in its place
  before you rely on it.
- **A commercial deal under a name the rules do not know can be held back** if the
  filing also has noise wording. "An agreement to supply wafers", "a manufacturing
  contract" or "a Master Purchase Agreement" next to a loan is held back. Without noise
  wording it is surfaced as `no_tag`.
- **Some joined names are not found**, and then the same happens: a part in brackets or
  quotes ("License (Non-Exclusive) Agreement"), a word with a full stop other than U.S., U.K.
  and E.U. ("License and Version 2.0 Support Agreement"), a dash with spaces around it
  ("License – Technology Transfer Agreement"), more than seven more words, a name without a
  joining word ("Supply Framework Agreement"), a name that ends in a look-alike ("Joint Venture
  and Limited Partnership Agreement"), and in small letters a loan or similar with a
  word in front of it. "A supply and equipment lease agreement" is held back as a lease, also
  without other noise wording.
- **Running text can look like a joined name.** A loan filing that says "cash management
  services and swap agreements" is tagged `customer_services` and surfaced. So is one in all
  capitals: "PROVIDES SERVICES AND ENTERED INTO A CREDIT AGREEMENT".
- **A sign can belong to something else.** "A Technology Exchange Agreement", followed by
  a sentence about newly issued shares, is tagged `warrant_exchange`.
- **A noise name can be part of a commercial name.** The rules know Renewable Energy and
  Carbon Credit Agreements. An "Emission Credit Agreement" is still tagged `debt`.
- **A company name can look like a contract.** "Example Supply and Logistics Loan
  Agreement" is tagged `supply`, because the name has no suffix such as LLC or Inc.
- **A share sale can use a commercial name.** "A Distribution Agreement" with a bank that
  sells shares for the company is tagged `distribution`. An "Agreement of Limited Partnership
  (the "Partnership Agreement")" is tagged `collaboration`.
- **The filer can be the landlord or the lessor.** "An Equipment Lease Agreement" is tagged
  `lease` and held back, also if the company rents out its trucks to a customer. A filing that
  names a data center gets no `lease` tag, but next to a loan or a share sale it is still held back,
  unless it says "data center lease" or has another commercial name.
- **Tags follow contract names, not substance.** Backblaze's Master Strategic
  Agreement with CoreWeave is tagged `collaboration`, although it may be closer to
  a customer contract.
- **Only the filing itself is tagged.** The weekly scan also stores press releases
  (Exhibit 99) for the reader. The contract itself (Exhibit 10) is not read.
- **Accuracy has not been measured.** `data/eval/README.md` explains how to do it.
- The wording was written from Item 1.01 filings in a few technology and
  medical-device industries (`config/sic_filters.yaml`). Other items and industries
  were not looked at.
