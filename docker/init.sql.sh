#!/bin/sh
# 由 PostgreSQL 17 初始化器在空卷首次创建时执行。
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_password APP_PASSWORD
CREATE ROLE jianmi LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
ALTER SCHEMA public OWNER TO jianmi;
SQL
