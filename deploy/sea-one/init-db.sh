#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv password MARKET_LABS_DB_PASSWORD
CREATE ROLE marketlabs LOGIN PASSWORD :'password';
ALTER DATABASE market_labs OWNER TO marketlabs;
SQL
