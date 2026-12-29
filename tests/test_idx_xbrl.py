from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from idx_scraper.idx_xbrl import metadata_from_instance, normalize

META = {
    "code": "ZZZZ",
    "period_start": "2025-01-01",
    "period_end": "2025-12-31",
    "period_kind": "annual",
    "scope": "consolidated",
    "currency": "IDR",
    "audit_status": "audited",
    "published_on": "2026-03-01",
    "source_url": "https://www.idx.co.id/example/instance.zip",
}
XML = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
 xmlns:idx="https://www.idx.co.id/taxonomy"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xmlns:c="http://www.xbrl.org/2003/iso4217">
 <xbrli:context id="now"><xbrli:entity><xbrli:identifier scheme="urn:test">ZZZZ</xbrli:identifier>
 </xbrli:entity><xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>
 <xbrli:context id="before"><xbrli:entity><xbrli:identifier scheme="urn:test">ZZZZ</xbrli:identifier>
 </xbrli:entity><xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></xbrli:context>
 <xbrli:context id="year"><xbrli:entity><xbrli:identifier scheme="urn:test">ZZZZ</xbrli:identifier>
 </xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate>
 <xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:unit id="rupiah"><xbrli:measure>c:IDR</xbrli:measure></xbrli:unit>
 <xbrli:unit id="dollar"><xbrli:measure>c:USD</xbrli:measure></xbrli:unit>
 <idx:Assets contextRef="now" unitRef="rupiah" decimals="-6">12000000000</idx:Assets>
 <idx:Assets contextRef="before" unitRef="rupiah">11000000000</idx:Assets>
 <idx:Assets contextRef="now" unitRef="dollar">100</idx:Assets>
 <idx:ProfitLoss contextRef="year" unitRef="rupiah">-7500000.25</idx:ProfitLoss>
 <idx:Equity contextRef="now" unitRef="rupiah" xsi:nil="true"/>
 </xbrli:xbrl>"""


def test_normalizes_zip_without_scaling_or_using_prior_period_or_other_currency():
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("instance.xml", XML)
        archive.writestr("presentation.xml", "<linkbase/>")
    filing = normalize(buffer.getvalue(), META)
    assert filing.facts == {
        "total_assets": Decimal("12000000000"),
        "net_income": Decimal("-7500000.25"),
    }
    assert filing.publication_time.isoformat() == "2026-03-01T16:59:59.999999+00:00"


DEI_XML = b"""<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
 xmlns:dei="http://www.idx.co.id/xbrl/taxonomy/2020-01-01/dei"
 xmlns:idx="https://www.idx.co.id/taxonomy">
 <dei:EntityCode>ZZZZ</dei:EntityCode>
 <dei:CurrentPeriodStartDate>2025-01-01</dei:CurrentPeriodStartDate>
 <dei:CurrentPeriodEndDate>2025-12-31</dei:CurrentPeriodEndDate>
 <dei:DescriptionOfPresentationCurrency>Rupiah / IDR</dei:DescriptionOfPresentationCurrency>
 <dei:TypeOfReportOnFinancialStatements>Diaudit / Audited</dei:TypeOfReportOnFinancialStatements>
 <dei:WhetherTheFinancialStatementsAreOfAnIndividualEntityOrAGroupOfEntities>Entitas grup / Group entity</dei:WhetherTheFinancialStatementsAreOfAnIndividualEntityOrAGroupOfEntities>
 <xbrli:context id="now"><xbrli:entity><xbrli:identifier scheme="urn:test">zzzz_maker</xbrli:identifier>
 </xbrli:entity><xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>
</xbrli:xbrl>"""


def test_reads_period_and_entity_from_dei():
    meta = metadata_from_instance(
        DEI_XML,
        "ZZZZ",
        "audit",
        "2026-03-01T10:00:00+07:00",
        "https://www.idx.co.id/a/instance.zip",
    )
    assert meta["period_kind"] == "annual"
    assert meta["period_end"] == "2025-12-31"
    assert meta["audit_status"] == "audited"
    assert meta["scope"] == "consolidated"
    assert meta["entity_identifier"] == "zzzz_maker"


def test_reads_idx_modular_dei_namespace():
    xml = DEI_XML.replace(b"2020-01-01/dei", b"2025-01-01/dei/m")
    meta = metadata_from_instance(
        xml, "ZZZZ", "audit", "2026-03-01T10:00:00+07:00", META["source_url"]
    )
    assert meta["code"] == "ZZZZ"
    with pytest.raises(ValueError, match="Kode dei"):
        metadata_from_instance(
            xml, "ASII", "audit", "2026-03-01T10:00:00+07:00", META["source_url"]
        )


def test_non_calendar_quarter_requires_matching_period_label_and_duration():
    xml = DEI_XML.replace(b"2025-01-01", b"2025-04-01").replace(b"2025-12-31", b"2025-06-30")
    labelled = xml.replace(
        b"</xbrli:xbrl>",
        b"<dei:PeriodOfFinancialStatementsSubmissions>Kuartal I / First Quarter"
        b"</dei:PeriodOfFinancialStatementsSubmissions></xbrli:xbrl>",
    )
    timestamp = "2025-07-30T10:00:00+07:00"
    assert (
        metadata_from_instance(labelled, "ZZZZ", "TW1", timestamp, META["source_url"])["period_end"]
        == "2025-06-30"
    )
    for invalid in [
        xml,
        labelled.replace(b"Kuartal I /", b"Kuartal II /"),
        labelled.replace(b"2025-04-01", b"2025-02-01"),
    ]:
        with pytest.raises(ValueError, match="Akhir periode"):
            metadata_from_instance(invalid, "ZZZZ", "TW1", timestamp, META["source_url"])


def test_normalizes_usd_using_only_the_report_currency():
    xml = XML.replace(
        b"xmlns:idx=", b'xmlns:dei="https://www.idx.co.id/xbrl/dei" xmlns:idx=', 1
    ).replace(
        b"</xbrli:xbrl>",
        b"""<dei:EntityCode>ZZZZ</dei:EntityCode>
        <dei:CurrentPeriodStartDate>2025-01-01</dei:CurrentPeriodStartDate>
        <dei:CurrentPeriodEndDate>2025-12-31</dei:CurrentPeriodEndDate>
        <dei:DescriptionOfPresentationCurrency>Dollar Amerika / USD</dei:DescriptionOfPresentationCurrency>
        <idx:ProfitLoss contextRef="year" unitRef="dollar">15.25</idx:ProfitLoss>
        </xbrli:xbrl>""",
    )
    meta = metadata_from_instance(
        xml, "ZZZZ", "audit", "2026-03-01T10:00:00+07:00", META["source_url"]
    )
    filing = normalize(xml, meta)
    assert filing.currency == "USD"
    assert filing.facts == {"total_assets": Decimal("100"), "net_income": Decimal("15.25")}


CASH_BALANCE = (
    b'<idx:CashAndCashEquivalents contextRef="now" unitRef="rupiah">90</idx:CashAndCashEquivalents>'
)
CASH_FLOW_BALANCE = b'<idx:CashAndCashEquivalentsCashFlows contextRef="now" unitRef="rupiah">120</idx:CashAndCashEquivalentsCashFlows>'


@pytest.mark.parametrize(
    ("cash_facts", "expected"),
    [
        (CASH_BALANCE + CASH_FLOW_BALANCE, "90"),
        (CASH_FLOW_BALANCE + CASH_BALANCE, "90"),
        (CASH_FLOW_BALANCE, "120"),
    ],
)
def test_prefers_balance_sheet_cash_when_both_concepts_are_present(cash_facts, expected):
    xml = XML.replace(b"</xbrli:xbrl>", cash_facts + b"</xbrli:xbrl>")
    assert normalize(xml, META).facts["cash_and_cash_equivalents"] == Decimal(expected)


@pytest.mark.parametrize("cash_fact", [CASH_BALANCE, CASH_FLOW_BALANCE])
def test_rejects_conflicting_values_for_the_same_cash_concept(cash_fact):
    other_value = cash_fact.replace(b">90<", b">91<").replace(b">120<", b">121<")
    xml = XML.replace(b"</xbrli:xbrl>", cash_fact + other_value + b"</xbrli:xbrl>")
    with pytest.raises(ValueError, match="nilai yang berbeda"):
        normalize(xml, META)


@pytest.mark.parametrize(
    ("xml", "metadata", "message"),
    [
        (XML, {**META, "code": "ASII"}, "Tidak cukup fakta"),
        (XML, {**META, "currency": "USD"}, "Tidak cukup fakta"),
        (XML, {**META, "source_url": "https://idx.co.id.example.org/a.zip"}, "HTTPS"),
        (b'<!DOCTYPE x [<!ENTITY a "100">]>' + XML, META, "DTD"),
        (
            XML.replace(b"11000000000", b"10").replace(b'contextRef="before"', b'contextRef="now"'),
            META,
            "nilai yang berbeda",
        ),
    ],
)
def test_rejects_unusable_or_ambiguous_metadata_and_documents(xml, metadata, message):
    with pytest.raises(ValueError, match=message):
        normalize(xml, metadata)
