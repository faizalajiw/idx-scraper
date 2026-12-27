from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from idx_scraper.idx_xbrl import normalize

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
