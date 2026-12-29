from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile, is_zipfile

from curl_cffi import requests as cf_requests

from .financial_filings import Filing

XBRLI = "http://www.xbrl.org/2003/instance"
XBRLDI = "http://xbrl.org/2006/xbrldi"
ISO = "http://www.xbrl.org/2003/iso4217"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS = {"x": XBRLI}
MAX_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 128
INSTANT = {
    "Assets": "total_assets",
    "Liabilities": "total_liabilities",
    "Equity": "total_equity",
    "CashAndCashEquivalents": "cash_and_cash_equivalents",
}
DURATION = {
    "SalesAndRevenue": "revenue",
    "GrossProfit": "gross_profit",
    "ProfitLoss": "net_income",
    "ProfitLossAttributableToParentEntity": "net_income_attributable_to_parent",
    "NetCashFlowsReceivedFromUsedInOperatingActivities": "operating_cash_flow",
    "NetCashFlowsReceivedFromUsedInInvestingActivities": "investing_cash_flow",
    "NetCashFlowsReceivedFromUsedInFinancingActivities": "financing_cash_flow",
}
SCOPE_MEMBERS = {"consolidated": "ConsolidatedMember", "standalone": "SeparateMember"}


def check_source_url(url: str) -> None:
    target = urlsplit(url)
    host = target.hostname or ""
    if (
        target.scheme != "https"
        or not (host == "idx.co.id" or host.endswith(".idx.co.id"))
        or target.port not in (None, 443)
        or target.username is not None
        or target.password is not None
    ):
        raise ValueError("Gunakan tautan HTTPS lampiran resmi IDX")


def download(url: str) -> bytes:
    check_source_url(url)
    response = cf_requests.get(url, timeout=25, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f"Unduhan IDX gagal dengan HTTP {response.status_code}")
    data = response.content
    if len(data) > MAX_BYTES:
        raise ValueError("Lampiran IDX melebihi batas ukuran")
    return data


def _xml(data: bytes) -> tuple[ET.Element, dict[str, str]]:
    text = data.decode("utf-8-sig")
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("Deklarasi DTD atau entitas XML tidak didukung")
    prefix_map: dict[str, str] = {}
    parser = ET.iterparse(StringIO(text), events=("start-ns", "end"))
    for event, value in parser:
        if event == "start-ns":
            prefix, uri = value
            if prefix in prefix_map and prefix_map[prefix] != uri:
                raise ValueError("Definisi prefiks XML berubah di dalam dokumen")
            prefix_map[prefix] = uri
    return parser.root, prefix_map


def _instance(data: bytes) -> tuple[ET.Element, dict[str, str]]:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Ukuran lampiran XBRL tidak valid")
    if not is_zipfile(BytesIO(data)):
        root, prefixes = _xml(data)
        if root.tag != f"{{{XBRLI}}}xbrl":
            raise ValueError("Lampiran bukan instance XBRL XML")
        return root, prefixes
    try:
        with ZipFile(BytesIO(data)) as archive:
            files = archive.infolist()
            if len(files) > MAX_ARCHIVE_ENTRIES or sum(f.file_size for f in files) > MAX_BYTES:
                raise ValueError("Arsip XBRL melebihi batas ukuran")
            instances = []
            for entry in files:
                if entry.is_dir() or PurePosixPath(entry.filename).suffix.lower() not in {
                    ".xml",
                    ".xbrl",
                }:
                    continue
                root, prefixes = _xml(archive.read(entry))
                if root.tag == f"{{{XBRLI}}}xbrl":
                    instances.append((root, prefixes))
    except BadZipFile as exc:
        raise ValueError("Arsip XBRL rusak") from exc
    if len(instances) != 1:
        raise ValueError("Arsip harus berisi tepat satu instance XBRL XML")
    return instances[0]


PERIOD_KIND_BY_PERIODE = {"audit": "annual", "TW1": "q1", "TW2": "h1", "TW3": "9m"}
MONTHS_BY_KIND = {"annual": 12, "q1": 3, "h1": 6, "9m": 9}
DEI_PERIOD_BY_KIND = {
    "annual": "tahunan",
    "q1": "kuartal i",
    "h1": "kuartal ii",
    "9m": "kuartal iii",
}


def metadata_from_instance(
    data: bytes, code: str, periode: str, published_at: str, source_url: str
) -> dict:
    root, _ = _instance(data)
    dei: dict[str, str] = {}
    for element in root:
        namespace, _, name = element.tag.rpartition("}")
        taxonomy = urlsplit(namespace.removeprefix("{"))
        if taxonomy.hostname not in {"idx.co.id", "www.idx.co.id"} or not taxonomy.path.endswith(
            ("/dei", "/dei/m")
        ):
            continue
        value = (element.text or "").strip()
        if name in dei and dei[name] != value:
            raise ValueError(f"Metadata DEI {name} memiliki nilai berbeda")
        dei[name] = value
    kind = PERIOD_KIND_BY_PERIODE.get(periode)
    if kind is None:
        raise ValueError(f"Periode IDX {periode} tidak dikenal")
    if dei.get("EntityCode", "").upper() != code:
        raise ValueError(f"Kode dei {dei.get('EntityCode')} tidak sama dengan {code}")
    period_start = dei.get("CurrentPeriodStartDate", "")
    period_end = dei.get("CurrentPeriodEndDate", "")
    start = date.fromisoformat(period_start)
    end = date.fromisoformat(period_end)
    reported_period = (
        dei.get("PeriodOfFinancialStatementsSubmissions", "").split("/", 1)[0].strip().casefold()
    )
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if (
        start.day != 1
        or end.day != monthrange(end.year, end.month)[1]
        or months != MONTHS_BY_KIND[kind]
        or (reported_period and reported_period != DEI_PERIOD_BY_KIND[kind])
        or (start.month != 1 and not reported_period)
    ):
        raise ValueError(f"Akhir periode {period_end} tidak sesuai {periode}")
    identifiers = {
        (context.findtext("x:entity/x:identifier", namespaces=NS) or "").strip()
        for context in root.findall("x:context", NS)
    }
    if len(identifiers) != 1 or not next(iter(identifiers)):
        raise ValueError("Instance XBRL harus memakai tepat satu identitas entitas")
    currency_description = dei.get("DescriptionOfPresentationCurrency", "")
    currency = currency_description.rsplit("/", 1)[-1].strip()
    if currency not in {"IDR", "USD"}:
        raise ValueError(f"Mata uang laporan {currency_description} belum didukung")
    report_type = dei.get("TypeOfReportOnFinancialStatements", "")
    if report_type.startswith("Tidak"):
        audit_status = "unaudited"
    elif "Diaudit" in report_type:
        audit_status = "audited"
    else:
        audit_status = "unknown"
    group = dei.get("WhetherTheFinancialStatementsAreOfAnIndividualEntityOrAGroupOfEntities", "")
    return {
        "code": code,
        "period_start": period_start,
        "period_end": period_end,
        "period_kind": kind,
        "scope": "standalone" if group.startswith("Entitas tunggal") else "consolidated",
        "currency": currency,
        "audit_status": audit_status,
        "published_at": published_at,
        "source": "idx",
        "source_url": source_url,
        "entity_identifier": next(iter(identifiers)),
    }


def _scope_matches(context: ET.Element, scope: str) -> bool:
    qualifiers = context.findall("x:entity/x:segment/*", NS) + context.findall("x:scenario/*", NS)
    if not qualifiers:
        return True
    if len(qualifiers) != 1:
        return False
    dim = qualifiers[0]
    return (
        dim.tag == f"{{{XBRLDI}}}explicitMember"
        and dim.get("dimension", "").split(":")[-1]
        == "ConsolidatedAndSeparateFinancialStatementsAxis"
        and (dim.text or "").strip().split(":")[-1] == SCOPE_MEMBERS[scope]
    )


def _reporting_contexts(root: ET.Element, metadata: dict, identifier: str) -> dict[str, str]:
    begin = date.fromisoformat(metadata["period_start"]).isoformat()
    end = date.fromisoformat(metadata["period_end"]).isoformat()
    contexts = {}
    for context in root.findall("x:context", NS):
        key = context.get("id")
        entity = context.findtext("x:entity/x:identifier", namespaces=NS)
        if (
            not key
            or (entity or "").strip() != identifier
            or not _scope_matches(context, metadata["scope"])
        ):
            continue
        if context.findtext("x:period/x:instant", namespaces=NS) == end:
            contexts[key] = "instant"
        elif (
            context.findtext("x:period/x:startDate", namespaces=NS) == begin
            and context.findtext("x:period/x:endDate", namespaces=NS) == end
        ):
            contexts[key] = "duration"
    return contexts


def extract_facts(data: bytes, metadata: dict) -> dict[str, Decimal]:
    identifier = str(metadata.get("entity_identifier", metadata["code"])).strip()
    root, prefixes = _instance(data)
    contexts = _reporting_contexts(root, metadata, identifier)
    unit_ids = set()
    for unit in root.findall("x:unit", NS):
        children = list(unit)
        if len(children) != 1 or children[0].tag != f"{{{XBRLI}}}measure":
            continue
        prefix, _, currency = (children[0].text or "").strip().rpartition(":")
        if prefixes.get(prefix) == ISO and currency == metadata["currency"]:
            unit_ids.add(unit.get("id"))

    facts: dict[str, Decimal] = {}
    cash_flow_cash: Decimal | None = None
    for element in root:
        context = contexts.get(element.get("contextRef", ""))
        if not context or element.get("unitRef") not in unit_ids:
            continue
        namespace, _, name = element.tag.rpartition("}")
        taxonomy = urlsplit(namespace.removeprefix("{"))
        trusted_taxonomy = taxonomy.hostname in {"idx.co.id", "www.idx.co.id"} or (
            taxonomy.hostname in {"xbrl.ifrs.org", "www.xbrl.org"} and "/ifrs" in taxonomy.path
        )
        if not trusted_taxonomy or element.get(f"{{{XSI}}}nil") in {"true", "1"}:
            continue
        is_cash_flow_cash = context == "instant" and name == "CashAndCashEquivalentsCashFlows"
        metric = (INSTANT if context == "instant" else DURATION).get(name)
        if metric is None and not is_cash_flow_cash:
            continue
        try:
            value = Decimal((element.text or "").strip())
        except InvalidOperation as exc:
            raise ValueError(f"Fakta XBRL {name} bukan angka") from exc
        if not value.is_finite():
            raise ValueError(f"Fakta XBRL {name} harus berhingga")
        if is_cash_flow_cash:
            if cash_flow_cash is not None and cash_flow_cash != value:
                raise ValueError(
                    f"Fakta XBRL {name} memiliki nilai yang berbeda untuk periode yang sama"
                )
            cash_flow_cash = value
            continue
        assert metric is not None
        if metric in facts and facts[metric] != value:
            raise ValueError(
                f"Fakta XBRL {name} memiliki nilai yang berbeda untuk periode yang sama"
            )
        facts[metric] = value
    if cash_flow_cash is not None:
        facts.setdefault("cash_and_cash_equivalents", cash_flow_cash)
    if "total_assets" not in facts or not (facts.keys() & set(DURATION.values())):
        raise ValueError(
            "Tidak cukup fakta pada periode, entitas, cakupan, dan mata uang yang diminta"
        )
    return facts


def normalize(data: bytes, metadata: dict) -> Filing:
    check_source_url(str(metadata["source_url"]))
    supplied = {key: value for key, value in metadata.items() if key != "entity_identifier"}
    return Filing.model_validate(
        {**supplied, "source": "idx", "facts": extract_facts(data, metadata)}
    )
