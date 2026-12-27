#!/usr/bin/env bash
# 在拋棄式的本機 PostgreSQL 驗證 user_docs 的權限規則（不連 Supabase）。
# 用法：PGBIN=/usr/lib/postgresql/16/bin scripts/test_user_docs_rls.sh
set -euo pipefail
PGBIN=${PGBIN:-/usr/lib/postgresql/16/bin}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
RUN=()
if [ "$(id -u)" = 0 ]; then chown postgres "$WORK"; RUN=(runuser -u postgres --); fi
trap '"${RUN[@]}" "$PGBIN/pg_ctl" -D "$WORK/data" -m immediate stop >/dev/null 2>&1 || true' EXIT
"${RUN[@]}" "$PGBIN/initdb" -D "$WORK/data" -A trust -U postgres >/dev/null
"${RUN[@]}" "$PGBIN/pg_ctl" -D "$WORK/data" -o "-k $WORK -c listen_addresses=''" -l "$WORK/log" -w start >/dev/null
Q=("${RUN[@]}" "$PGBIN/psql" -h "$WORK" -U postgres -v ON_ERROR_STOP=1 -qAt)
mkdir -p "$WORK/sql"; cp "$ROOT"/supabase/migrations/*.sql "$ROOT/scripts/fixtures/user_docs_rls.sql" "$WORK/sql/"; chmod -R a+rX "$WORK/sql"
# 仿 Supabase 的 auth 結構與角色；預設權限也比照 Supabase（新表格預設開放給 anon/authenticated）
"${Q[@]}" <<'SQL'
create role anon nologin; create role authenticated nologin;
create schema auth; grant usage on schema auth, public to anon, authenticated;
create table auth.users (id uuid primary key, email text);
create function auth.uid() returns uuid language sql stable as
  $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
alter default privileges in schema public grant all on tables to anon, authenticated;
alter default privileges in schema public grant execute on functions to anon, authenticated;
SQL
for n in 1 2; do "${Q[@]}" -c "set client_min_messages=warning" -f "$WORK/sql/20261227000000_user_docs.sql" 2>&1 | grep -v NOTICE || true; done # 沒有後台資料表也能跑，且可重複執行
"${Q[@]}" -f "$WORK/sql/20261020000000_login_analytics.sql" 2>&1 | grep -v NOTICE || true
"${Q[@]}" -f "$WORK/sql/user_docs_rls.sql"
echo "user_docs 權限測試全部通過"
