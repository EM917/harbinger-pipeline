# The rules

This page explains how `src/harbinger/rule_engine.py` reads a filing and why it
surfaces some filings and holds others back.

## What it reads

US public companies file a form 8-K when something important happens. The form
has numbered items. **Item 1.01 means "we just signed an important contract
outside our normal business".** Supply deals and licences are filed there. So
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
| no tag at all | surfaced, because the rules do not know this agreement | `no_tag` |
| only noise tags | held back | `noise_only` |

A noise tag never cancels a commercial tag. A supply agreement stays visible even
if the filing also mentions a loan or sells some shares.

A filing whose text could not be fetched is surfaced too. You can check what was held
back: `harbinger recent --all` shows it, and the weekly scan stores it with its tags.

## The tags

Wording is matched in any letter case, singular or plural, with spaces or dashes.
Joined names count for each part: "Manufacturing and Supply Agreement" gets
`manufacturing` and `supply`. "Example" is a filing in `data/funnel_log.db`.

### Commercial

| Tag | Wording | Example |
|---|---|---|
| `supply` | supply agreement, supplier agreement, supply contract, capacity reservation agreement, offtake agreement | AXTI `0001437749-26-020978` |
| `license` | license or licensing agreement, also cross-, sub- and patent license; "cross-license" on its own | VPRB `0001213900-26-080635` |
| `distribution` | distribution, distributor, distributorship or reseller agreement | WST `0000105770-26-000093` |
| `collaboration` | collaboration, partnership, strategic, joint venture, joint / master / co-development agreement; strategic collaboration, cooperation, partnership, alliance or commercial relationship | VVOS `0001493152-26-028775` |
| `customer_services` | (master) services, customer, commercial, purchasing, product sales or equipment sales agreement; statement of work | OM `0001193125-26-274135` |
| `manufacturing` | manufacturing or manufacturing services agreement | KRMD `0001161697-26-000139` |

### Noise

| Tag | Wording | Example |
|---|---|---|
| `debt` | credit, loan or financing agreement; credit facility, credit line, credit increase, line of credit; senior, convertible, promissory or bridge notes; note purchase agreement, notes offering, indenture, debenture, delayed draw, securitization facility | CRWV `0001769628-26-000236` |
| `equity_financing` | underwriting, securities purchase, common or preferred stock purchase, subscription, equity distribution or rights agreement; private placement, registered direct, placement agent, pre-funded warrant, at-the-market, equity line | QTI `0001628280-26-037242` |
| `merger_acquisition` | merger agreement, plan of merger or reorganization, business combination agreement; asset, share, stock, unit, membership interest or intellectual property purchase; acquisition, share exchange, sale and purchase, put option agreement | SKIL `0001437749-26-017991` |
| `spac` | sponsor earnout, sponsor letter agreement, sponsor support agreement, founder shares | NVTS `0001104659-26-065731` |
| `lease` | lease agreement, office lease, sublease, lease amendment | SIBN `0001459839-26-000059` |
| `employment` | employment, separation or severance agreement, offer letter | STSS `0001493152-26-026381` |
| `warrant_exchange` | exchange agreement, inducement letter or agreement, warrant exercise agreement | SMSI `0001437749-26-020391` |

Some wordings are ordinary contract names that do not appear in the stored text of
the log, so they have not been tried on a real filing: supply contract, offtake,
reseller, partnership, joint venture, joint development, co-development, customer,
commercial, product sales, equipment sales, severance, separation and warrant
exercise agreement; strategic collaboration, cooperation, partnership and alliance;
sublease, founder shares and sponsor support agreement.

### Names that look alike

| Text | What it is | How it is handled |
|---|---|---|
| Equity Distribution Agreement | a share sale program | `equity_financing`, not `distribution`, even when the filing shortens it to "the Distribution Agreement" |
| Sales Agreement | often a share sale program | `equity_financing` only if a registration statement is named within 300 characters |
| Transition Services Agreement | a side agreement of a merger | not `customer_services` |
| Share Exchange Agreement | an acquisition | `merger_acquisition`, not `warrant_exchange` |
| Release Agreement | a settlement | not `lease` |
| Stock Purchase Agreement | in the log, usually the purchase of a company | `merger_acquisition`; `equity_financing` if it says common or preferred stock |
| Equity Purchase Agreement | either | `equity_financing` if an "Investor" is named within 300 characters, else `merger_acquisition` |
| Customer contracts | a general mention, as in the CoreWeave loan filing | no tag |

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
  purchase. The stored excerpt is now tagged `license` and surfaced. The full text
  is not in this repository, because SEC refused a download without a contact. The
  test for all three tags uses a synthetic text with the same shape.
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
| surfaced (68) | 9 | 31 | 28 |
| rejected (174) | 2 (Netlist, West) | 133 | 39 |

## Known limits

- **A mention counts the same as a signature.** A loan filing that names an old
  licence agreement is surfaced with a `license` tag. Read the phrase in its place
  before you rely on it.
- **A commercial deal under a name the rules do not know can be held back** if the
  filing also has noise wording. Without noise wording it is surfaced as `no_tag`.
- **Tags follow contract names, not substance.** Backblaze's Master Strategic
  Agreement with CoreWeave is tagged `collaboration`, although it may be closer to
  a customer contract.
- **Only the filing itself is tagged.** The weekly scan also stores press releases
  (Exhibit 99) for the reader. The contract itself (Exhibit 10) is not read.
- **Accuracy has not been measured.** `data/eval/README.md` explains how to do it.
- The wording was written from Item 1.01 filings in a few technology and
  medical-device industries (`config/sic_filters.yaml`). Other items and industries
  were not looked at.
