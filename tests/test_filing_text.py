"""The text of a filing has every word of its main document, in order and with the gaps between them."""

from __future__ import annotations

import re
from itertools import count

import pytest

from harbinger.edgar_search import read_filing
from harbinger.filing_text import html_text, submission_text

ACCESSION = "0000000001-26-000001"
_numbers = count(1)


def w(n: int) -> str:
    """n words that appear nowhere else, so that a missing or misplaced one is noticed."""
    return " ".join(f"word{next(_numbers)}" for _ in range(n))


def table(*rows: list[str]) -> str:
    return "<table>" + "".join(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in rows) + "</table>"


def page(body: str) -> str:
    return f"<html><head><title>8-K</title></head><body><p>Start.</p>{body}<p>End.</p></body></html>"


LAYOUTS = {
    "bullets": table(["&#8226;", w(300)], ["&#8226;", w(200)]),
    "two columns": table([w(300), w(200)]),
    "paragraphs in a cell": table([f"<p>{w(100)}</p><p>{w(120)}</p><p>{w(90)}</p>"]),
    "paragraphs side by side": table([f"<p>{w(10)}</p><p>{w(12)}</p>", f"<p>{w(9)}</p><p>{w(9)}</p>"]),
    "line breaks side by side": table([f"{w(3)}<br>{w(3)}", f"{w(3)}<br/>{w(3)}"]),
    "nested tables": table([w(3) + table([w(200), w(3)], [w(5)]) + w(4), w(5)]),
    "table in a table": table([table([table([w(200), w(3)])])]),
    "several table bodies": f"<table><tbody><tr><td>{w(5)}</td></tr></tbody><tbody><tr><td>{w(5)}</td></tr></tbody></table>",
    "all parts of a table": f"<table><caption>{w(3)}</caption><thead><tr><th>{w(2)}</th><th>{w(2)}</th></tr></thead>"
                            f"<tbody><tr><td>{w(2)}</td></tr></tbody><tfoot><tr><td>{w(3)}</td></tr></tfoot></table>",
    "cells over several rows": f"<table><tr><td rowspan=2>{w(3)}</td><td colspan=2>{w(3)}</td></tr><tr><td>{w(2)}</td></tr></table>",
    "tags that are never closed": f"<TABLE><TR><TD>{w(3)}<TD>{w(3)}<TR><TD>{w(3)}</TABLE><P>{w(3)}<P>{w(3)}",
    "text between the cells": f"<table><tr>{w(2)}<td>{w(2)}</td>{w(2)}</tr>{w(2)}</table>",
    "list in a cell": table([f"{w(3)}<ul><li>{w(3)}</li><li>{w(3)}</li></ul>", w(3)]),
    "heading with a sentence": f"<div style='font-weight:bold'>Item 1.01 {w(2)} <span>{w(4)}</span> {w(4)}</div>",
    "columns without a table": f"<div style='display:inline-block'>{w(4)} <p>{w(4)}</p></div><div>{w(4)} <b>{w(4)}</b></div>",
    "blocks in a font": f"<font>{w(3)}<p>{w(3)}</p>{table([w(3), w(3)])}{w(3)}</font>",
    "text after the end": f"<p>{w(3)}</p></td></table></body></html><p>{w(3)}</p><html><body><p>{w(3)}</p>",
    "page breaks in a table": f"<table><tr style='page-break-after:always'><td>{w(2)}</td><td>{w(1)}<hr></td></tr>"
                              f"<tr><td style='break-before:page'>{w(2)}</td></tr></table>",
    "XBRL": f"<ix:nonNumeric name='a:b' contextRef='c'>{table([w(3)])}<p>{w(2)} <ix:nonFraction>{w(1)}</ix:nonFraction> {w(2)}</p></ix:nonNumeric>",
}


@pytest.mark.parametrize("start", ["", "<?xml version='1.0' encoding='ASCII'?>\n", "<!DOCTYPE html>\n"])
@pytest.mark.parametrize("body", LAYOUTS.values(), ids=LAYOUTS)
def test_every_word_is_there_in_order(body, start):
    text = html_text(start + page(body))
    assert re.findall(r"\bword\d+\b", text) == re.findall(r"word\d+", body)
    assert text.startswith("Start.\n") and text.endswith("\nEnd.")


@pytest.mark.parametrize("length", [100, 499, 500, 501, 1_000, 3_000, 10_000])
def test_a_long_cell_is_not_cut(length):
    cell = w(length // 8)[:length].rstrip()
    assert html_text(page(table(["(a)", cell, "x"], ["(b)", cell[::-1], "y"]))).split("\n") == [
        "Start.", "(a)", cell, "x", "(b)", cell[::-1], "y", "End."]


@pytest.mark.parametrize("html, text", [
    ("<p><b>S</b>upply <i>Agree</i>ment</p>", "Supply Agreement"),
    ("<p>Supply\n      Agreement</p>", "Supply Agreement"),
    ("<p>Supply&nbsp;Agree&shy;ment</p>", "Supply Agreement"),
    ("<p>Sup<!-- <title> -->ply Agreement</p><title>x</title>", "Supply Agreement"),
    ("<!-- never closed\n<p>Supply Agreement</p>", "Supply Agreement"),
    ("<p>Supply</p><p>Agreement</p>", "Supply\nAgreement"),
    ("<table><tr><td>a Supply Agreement</td><td>Agreement B</td></tr></table>", "a Supply Agreement\nAgreement B"),
    ("<ix:header><ix:hidden>0001282631</ix:hidden></ix:header><p>AT&amp;T, R&D &lt;5%</p>", "AT&T, R&D <5%"),
    ("<style>p {}</style><script>var x = '<p>'</script><p>Supply Agreement</p>", "Supply Agreement"),
])
def test_words_are_neither_split_nor_glued(html, text):
    assert html_text(html) == text


@pytest.mark.parametrize("tag", ["address", "article", "blockquote", "center", "dd", "div", "dl", "dt", "h1", "h6", "li", "ol",
                                 "p", "pre", "section", "table", "td", "th", "tr", "ul"])
def test_two_blocks_side_by_side_are_two_lines(tag):
    assert html_text(f"<{tag}>its Credit Agreement</{tag}><{tag}>a Supply Agreement</{tag}>") == (
        "its Credit Agreement\na Supply Agreement")


RULE = "<hr style='page-break-after:always'/>"
WORKIVA = ("<div style='height:42.75pt'><div style='bottom:0;position:absolute'><div style='text-align:center'><span>2</span></div>"
           f"</div></div>{RULE}<div style='min-height:42.75pt'><div><span><br/></span></div></div>")


@pytest.mark.parametrize("page_end", [
    f"<p>2</p>{RULE}", f"<p>- 2 -</p><p>&nbsp;</p>{RULE}", f"<p>Page 2 of 5</p>{RULE}", f"<hr><p>2</p>{RULE}", WORKIVA,
    f"<table><tr><td></td><td>2</td></tr></table>{RULE}", "<P ALIGN=CENTER>2</P><HR SIZE=3 NOSHADE>",
    "<p>2</p><p style='page-break-before: always'></p><hr/>", "<p style='page-break-after:always'>2</p>",
    "<div>2</div><div style='break-before: page; margin: 6pt'><p>&#160;</p></div>", f"{RULE}<p>3</p>", RULE,
])
def test_a_page_number_does_not_split_a_sentence(page_end):
    assert html_text(f"<p>a Supply</p>{page_end}<p>Agreement with</p>") == "a Supply\nAgreement with"


@pytest.mark.parametrize("before, number, after", [
    ("Total $", "500", "Next row"), ("It ended.", "2", "Next page"), ("Total", "500", "$"), ("Shares sold", "1,500", "Next row"),
    ("the year", "2026", "was good"),
])
def test_other_numbers_at_a_page_break_stay(before, number, after):
    assert html_text(f"<p>{before}</p><p>{number}</p>{RULE}<p>{after}</p>").split("\n") == [before, number, after]


def test_a_number_away_from_a_page_break_stays():
    assert html_text(f"{table(['Shares sold', '5'], ['Price', '$2'])}<p>Text</p>{RULE}") == "Shares sold\n5\nPrice\n$2\nText"


@pytest.mark.parametrize("html", [
    "<p>Credit Agreement</p>" + "<div>" * 20_000 + "Supply Agreement",
    "<p>Credit Agreement</p><script>var x = 1; <p>Supply Agreement</p>",
    "<p>Credit Agreement</p><div class='<p>Supply Agreement</p>",
], ids=["too deep", "script", "tag"])
def test_a_document_that_can_be_read_only_in_part_is_an_error(html):
    with pytest.raises(ValueError, match="only in part"):
        html_text(html)


def test_a_large_table_does_not_grow():
    # edgartools' own table layout pads every row to the widest cell.
    rows = [["Revenue", "$", "1,234"]] * 5_000 + [["note " * 2_000, "$", "1"]]
    assert len(html_text(page(table(*rows)))) == len("Start.\nEnd.\n") + 5_000 * len("Revenue\n$\n1,234\n") + 9_999 + len("\n$\n1")


def test_a_contract_deep_in_a_table_cell_is_surfaced(sec):
    sec.add_filing(ACCESSION, table(["Item 1.01", "The Company amended its Credit Agreement. " + "Terms follow. " * 40
                                     + "The Company also entered into a Supply Agreement."]))
    record, text = read_filing(ACCESSION)
    assert record.surfaced
    assert [text[tag.start:tag.end] for tag in record.tags] == ["Credit Agreement", "Supply Agreement"]


def submission(name: str, content: str) -> str:
    return (f"<SEC-DOCUMENT>{ACCESSION}.txt : 20260805\n<SEC-HEADER>{ACCESSION}.hdr.sgml : 20260805\n"
            f"ACCESSION NUMBER:\t\t{ACCESSION}\nCONFORMED SUBMISSION TYPE:\t8-K\n</SEC-HEADER>\n"
            f"<DOCUMENT>\n<TYPE>8-K\n<SEQUENCE>1\n<FILENAME>{name}\n<TEXT>\n{content}\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n")


WORD_PROCESSOR = ('<HTML xmlns="http://www.w3.org/TR/REC-html40">\n<BODY BGCOLOR="WHITE">\n'
                  '<P STYLE="margin:0">Item 1.01</P>\n<P STYLE="margin:0">A <B>S</B>upply <B>A</B>greement.</P></BODY></HTML>')
FRAGMENT = '<P ALIGN="JUSTIFY">Item 1.01</P>\n<P ALIGN="JUSTIFY">A Supply&nbsp;Agreement.</P>'


@pytest.mark.parametrize("name", ["body.htm", "BODY.HTML", "body.txt", ""])
@pytest.mark.parametrize("content", [
    WORD_PROCESSOR, FRAGMENT, "Item 1.01<br />A Supply&nbsp;Agreement.", "<TABLE><TR><TD>Item 1.01<TD NOWRAP>A Supply Agreement.</TABLE>",
], ids=["word processor", "fragment", "line break", "table"])
def test_html_is_never_returned_with_its_tags(name, content):
    assert submission_text(submission(name, content)) == "Item 1.01\nA Supply Agreement."


def test_bold_type_alone_makes_a_document_html():
    assert submission_text(submission("body.txt", "A <B>S</B>upply <B>A</B>greement.")) == "A Supply Agreement."


def test_a_document_with_an_html_name_and_no_tags_is_html():
    assert submission_text(submission("body.htm", "A Supply&nbsp;Agreement for R&amp;D")) == "A Supply Agreement for R&D"


@pytest.mark.parametrize("lines", [
    "Item 1.01\n\n   The Company entered into a Supply\n   Agreement with R&D <5% of sales.",
    "Item 1.01\n\n   Sales <p and q> of a Supply\n   Agreement, see <a@test.invalid>.",
])
def test_a_plain_text_filing_keeps_its_lines(lines):
    assert submission_text(submission("body.txt", lines)).strip() == lines


def test_the_table_marks_of_a_plain_text_filing_are_left_out():
    table = "<TABLE>\n<CAPTION>\n  Year    Price\n<S>       <C>\n  2026    $1<F1>\n</TABLE>"
    assert submission_text(submission("body.txt", table)).split() == ["Year", "Price", "2026", "$1[F1]"]


def test_a_filing_that_is_only_a_pdf_has_no_text():
    assert submission_text(submission("body.pdf", "<PDF>\nbegin 644 body.pdf\n#0V%T\n`\nend\n</PDF>")) == ""
