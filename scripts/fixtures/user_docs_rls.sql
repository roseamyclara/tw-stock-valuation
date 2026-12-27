-- 由 test_user_docs_rls.sh 執行；任何一項不符就 raise 失敗
insert into auth.users values
  ('00000000-0000-0000-0000-00000000000a', 'a@example.com'),
  ('00000000-0000-0000-0000-00000000000b', 'b@example.com'),
  ('00000000-0000-0000-0000-00000000000c', 'admin@example.com');
insert into public.login_admins (user_id) values ('00000000-0000-0000-0000-00000000000c');

create function public.must_fail(label text, stmt text, want text) returns void language plpgsql as $$
begin
  begin
    execute stmt;
  exception when others then
    if sqlstate <> want then raise exception '%: 錯誤碼 %（預期 %）%', label, sqlstate, want, sqlerrm; end if;
    raise notice 'ok  %', label; return;
  end;
  raise exception '%: 應該失敗卻成功', label;
end $$;
create function public.must_eq(label text, stmt text, want text) returns void language plpgsql as $$
declare got text;
begin
  execute stmt into got;
  if got is distinct from want then raise exception '%: 得到 %（預期 %）', label, got, want; end if;
  raise notice 'ok  %', label;
end $$;

-- 未登入
set role anon;
select public.must_fail('未登入不能讀', 'select * from public.user_docs', '42501');
select public.must_fail('未登入不能寫', $$insert into public.user_docs(kind,data) values ('sim','{}')$$, '42501');
select public.must_fail('未登入不能刪帳號', 'select public.delete_my_account()', '42501');

-- A
set role authenticated;
set request.jwt.claim.sub = '00000000-0000-0000-0000-00000000000a';
insert into public.user_docs(kind, data) values ('sim', '{"v":1}');
insert into public.user_docs(user_id, kind, data) values ('00000000-0000-0000-0000-00000000000a', 'backtest', '{"v":1}');
select public.must_fail('不能用別人的身分新增', $$insert into public.user_docs(user_id,kind,data) values ('00000000-0000-0000-0000-00000000000b','sim','{}')$$, '42501');
select public.must_fail('同一類不能有兩列', $$insert into public.user_docs(kind,data) values ('sim','{}')$$, '23505');
select public.must_fail('未知類別', $$insert into public.user_docs(kind,data) values ('other','{}')$$, '23514');
select public.must_fail('不是物件', $$update public.user_docs set data='[]' where kind='sim'$$, '23514');
select public.must_fail('超過大小上限', $$update public.user_docs set data=jsonb_build_object('x', repeat('a', 262200)) where kind='sim'$$, '23514');
select public.must_fail('不能自己改 rev', $$update public.user_docs set rev=99$$, '42501');
select public.must_fail('不能把列轉給別人', $$update public.user_docs set user_id='00000000-0000-0000-0000-00000000000b'$$, '42501');
select public.must_eq('更新後 rev 遞增', $$with u as (update public.user_docs set data='{"v":2}' where kind='sim' and rev=1 returning rev) select rev::text from u$$, '2');
select public.must_eq('舊的 rev 更新不到', $$with u as (update public.user_docs set data='{"v":3}' where kind='sim' and rev=1 returning rev) select count(*)::text from u$$, '0');

-- B 看不到也改不到 A 的
set request.jwt.claim.sub = '00000000-0000-0000-0000-00000000000b';
select public.must_eq('B 讀不到 A 的', 'select count(*)::text from public.user_docs', '0');
select public.must_eq('B 改不到 A 的', $$with u as (update public.user_docs set data='{"hacked":1}' returning 1) select count(*)::text from u$$, '0');
select public.must_eq('B 刪不到 A 的', $$with d as (delete from public.user_docs returning 1) select count(*)::text from d$$, '0');
insert into public.user_docs(kind, data) values ('sim', '{"b":1}');

-- 登入角色但沒有身分
set request.jwt.claim.sub = '';
select public.must_eq('沒有身分讀不到任何列', 'select count(*)::text from public.user_docs', '0');
select public.must_fail('沒有身分不能刪帳號', 'select public.delete_my_account()', '42501');

-- 管理員不能誤刪自己；管理員也看不到別人的個人資料
set request.jwt.claim.sub = '00000000-0000-0000-0000-00000000000c';
select public.must_eq('管理員讀不到別人的', 'select count(*)::text from public.user_docs', '0');
select public.must_fail('管理員不能從網站刪帳號', 'select public.delete_my_account()', 'P0001');

-- B 刪自己：只少 B 的，A 的還在
set request.jwt.claim.sub = '00000000-0000-0000-0000-00000000000b';
select public.delete_my_account();
select public.must_fail('刪除後用舊憑證寫不進去', $$insert into public.user_docs(kind,data) values ('sim','{}')$$, '23503');
reset role;
select public.must_eq('B 的資料與帳號都不在了', $$select (select count(*) from public.user_docs where user_id::text like '%b')::text || (select count(*) from auth.users where email='b@example.com')::text$$, '00');
select public.must_eq('A 的資料還在且沒被改', $$select data::text from public.user_docs where kind='sim'$$, '{"v": 2}');
