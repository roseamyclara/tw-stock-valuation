-- 個人資料（模擬投資、策略回測）：每個登入的人只能讀寫自己的
-- 在 Supabase SQL Editor 執行一次即可；重複執行不會出錯，也不會刪掉既有資料。
-- 不需要先執行其他 migration。
--
-- 每人每一類一列，data 是整份 JSON（格式由前端 user-store 決定）。
-- rev 由資料庫遞增；前端更新時帶上自己讀到的 rev，對不上就代表另一台裝置先寫了，要重新合併。

create table if not exists public.user_docs (
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  kind text not null check (kind in ('sim', 'backtest')),
  data jsonb not null,
  rev bigint not null default 1,
  updated_at timestamptz not null default now(),
  primary key (user_id, kind),
  constraint user_docs_is_object check (jsonb_typeof(data) = 'object'),
  -- 每人每類上限 256 KB，避免有人把免費空間（500 MB）塞滿
  constraint user_docs_size check (octet_length(data::text) <= 262144)
);

-- rev、updated_at 一律由資料庫決定，前端送什麼都不算數
create or replace function public.user_docs_stamp()
returns trigger language plpgsql set search_path = '' as $$
begin
  new.rev := case when tg_op = 'UPDATE' then old.rev + 1 else 1 end;
  new.updated_at := now();
  return new;
end;
$$;
drop trigger if exists user_docs_stamp on public.user_docs;
create trigger user_docs_stamp before insert or update on public.user_docs
  for each row execute function public.user_docs_stamp();

-- ---------------------------------------------------------------- 權限：只能碰自己的列
alter table public.user_docs enable row level security;

revoke all on public.user_docs from anon, authenticated;
grant select, delete on public.user_docs to authenticated;
grant insert (user_id, kind, data) on public.user_docs to authenticated;
grant update (data) on public.user_docs to authenticated;

drop policy if exists "own docs select" on public.user_docs;
create policy "own docs select" on public.user_docs
  for select to authenticated using ((select auth.uid()) = user_id);
drop policy if exists "own docs insert" on public.user_docs;
create policy "own docs insert" on public.user_docs
  for insert to authenticated with check ((select auth.uid()) = user_id);
drop policy if exists "own docs update" on public.user_docs;
create policy "own docs update" on public.user_docs
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
drop policy if exists "own docs delete" on public.user_docs;
create policy "own docs delete" on public.user_docs
  for delete to authenticated using ((select auth.uid()) = user_id);

-- ---------------------------------------------------------------- 使用者自己刪除帳號
-- 刪掉 auth.users 那一列，user_docs 與登入紀錄會跟著刪除（on delete cascade）。
-- 只刪得到呼叫的人自己。後台管理員不能從這裡刪，避免誤刪後進不了後台。
create or replace function public.delete_my_account()
returns void language plpgsql security definer set search_path = '' as $$
declare
  me uuid := auth.uid();
  admin boolean := false;
begin
  if me is null then
    raise exception 'not signed in' using errcode = '42501';
  end if;
  if to_regclass('public.login_admins') is not null then
    execute 'select exists (select 1 from public.login_admins where user_id = $1)' into admin using me;
  end if;
  if admin then
    raise exception 'admin account' using errcode = 'P0001';
  end if;
  delete from auth.users where id = me;
end;
$$;
revoke all on function public.delete_my_account() from public, anon;
grant execute on function public.delete_my_account() to authenticated;
