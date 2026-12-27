CREATE SCHEMA IF NOT EXISTS research;

CREATE TABLE IF NOT EXISTS research.financial_filings (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL CHECK (code ~ '^[A-Z0-9]{4}$'),
    period_start date NOT NULL,
    period_end date NOT NULL CHECK (period_end > period_start),
    period_kind text NOT NULL CHECK (period_kind IN ('q1', 'h1', '9m', 'annual')),
    scope text NOT NULL CHECK (scope IN ('consolidated', 'standalone')),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    audit_status text NOT NULL CHECK (audit_status IN ('audited', 'reviewed', 'unaudited', 'unknown')),
    published_at timestamptz NOT NULL,
    publication_precision text NOT NULL CHECK (publication_precision IN ('date', 'timestamp')),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    source text NOT NULL CHECK (source IN ('idx', 'issuer')),
    source_url text NOT NULL CHECK (source_url ~ '^https://[^/]+'),
    content_hash char(64) NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CHECK ((published_at AT TIME ZONE 'Asia/Jakarta')::date >= period_end),
    UNIQUE (code, period_start, period_end, period_kind, scope, published_at)
);

CREATE TABLE IF NOT EXISTS research.financial_facts (
    filing_id bigint NOT NULL REFERENCES research.financial_filings(id) ON DELETE RESTRICT,
    metric text NOT NULL CHECK (metric ~ '^[a-z][a-z0-9_]{0,63}$'),
    value numeric(38, 8) NOT NULL CHECK (value <> 'NaN'::numeric),
    PRIMARY KEY (filing_id, metric)
);

CREATE INDEX IF NOT EXISTS financial_filings_history_idx
    ON research.financial_filings (code, period_end DESC, published_at DESC);

CREATE OR REPLACE FUNCTION research.financial_filings_as_of(
    issuer_code text,
    public_as_of timestamptz,
    recorded_as_of timestamptz DEFAULT 'infinity'
)
RETURNS SETOF research.financial_filings
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT ON (f.period_end, f.period_start, f.period_kind, f.scope) f.*
    FROM research.financial_filings f
    WHERE f.code = issuer_code
      AND f.published_at <= public_as_of
      AND f.recorded_at <= recorded_as_of
    ORDER BY f.period_end DESC, f.period_start DESC, f.period_kind, f.scope, f.published_at DESC
$$;
