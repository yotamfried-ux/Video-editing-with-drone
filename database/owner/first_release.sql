begin;

        create table if not exists public.sportreel_release_migrations (
          filename text primary key,
          content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
          applied_at timestamptz not null default now(),
          applied_by_commit text not null
        );
        alter table public.sportreel_release_migrations enable row level security;
        revoke all on table public.sportreel_release_migrations from public;
        
do $check$ begin if exists (select 1 from public.sportreel_release_migrations where filename = '20261218000000_sportreel_app_users.sql' and content_sha256 not in ('823d9e69e6c72bac597dd7f3d56d59242a46d8a609df828d5bc9d4ec8cbc6b28', 'ce11368d0430c00926a1d78b6099cdf94b029a78fa3ee1c0d58fa582596b8876')) then raise exception 'Migration checksum drift for 20261218000000_sportreel_app_users.sql'; end if; end $check$;
-- Idempotent migration: SportReel Firebase Identity Platform app_users + FK restoration
-- Replaces the retired auth.users references with public.app_users(id).

CREATE TABLE IF NOT EXISTS public.app_users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  firebase_uid text NOT NULL,
  email text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, firebase_uid)
);

ALTER TABLE public.app_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.app_users FORCE ROW LEVEL SECURITY;

-- Policies for SportReel application roles (only created when roles exist).
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sportreel_app') THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname = 'public' AND tablename = 'app_users' AND policyname = 'app_users_sportreel_app_all'
    ) THEN
      EXECUTE $pol$
        CREATE POLICY app_users_sportreel_app_all
          ON public.app_users
          FOR ALL
          TO sportreel_app
          USING (true)
          WITH CHECK (true)
      $pol$;
    END IF;
  END IF;

  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sportreel_user') THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname = 'public' AND tablename = 'app_users' AND policyname = 'app_users_sportreel_user_self'
    ) THEN
      EXECUTE $pol$
        CREATE POLICY app_users_sportreel_user_self
          ON public.app_users
          FOR SELECT
          TO sportreel_user
          USING (id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)
      $pol$;
    END IF;
  END IF;
END
$$;

-- push_tokens was created by hand on the original database and had no migration.
CREATE TABLE IF NOT EXISTS public.push_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  token text NOT NULL,
  platform text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, platform)
);
ALTER TABLE public.push_tokens ENABLE ROW LEVEL SECURITY;

-- Re-add the 4 foreign keys previously pointing at auth.users, now referencing public.app_users(id).
-- Added NOT VALID first to avoid long locks, then validated.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'athlete_profiles' AND column_name = 'user_id'
  ) AND NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'athlete_profiles_user_id_fkey'
      AND conrelid = 'public.athlete_profiles'::regclass
  ) THEN
    ALTER TABLE public.athlete_profiles
      ADD CONSTRAINT athlete_profiles_user_id_fkey
      FOREIGN KEY (user_id) REFERENCES public.app_users(id)
      ON DELETE CASCADE NOT VALID;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'athlete_profiles_user_id_fkey'
      AND conrelid = 'public.athlete_profiles'::regclass
      AND NOT convalidated
  ) AND NOT EXISTS (
    SELECT 1 FROM public.athlete_profiles t
    LEFT JOIN public.app_users u ON u.id = t.user_id
    WHERE t.user_id IS NOT NULL AND u.id IS NULL
  ) THEN
    ALTER TABLE public.athlete_profiles
      VALIDATE CONSTRAINT athlete_profiles_user_id_fkey;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'push_tokens' AND column_name = 'user_id'
  ) AND NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'push_tokens_user_id_fkey'
      AND conrelid = 'public.push_tokens'::regclass
  ) THEN
    ALTER TABLE public.push_tokens
      ADD CONSTRAINT push_tokens_user_id_fkey
      FOREIGN KEY (user_id) REFERENCES public.app_users(id)
      ON DELETE CASCADE NOT VALID;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'push_tokens_user_id_fkey'
      AND conrelid = 'public.push_tokens'::regclass
      AND NOT convalidated
  ) AND NOT EXISTS (
    SELECT 1 FROM public.push_tokens t
    LEFT JOIN public.app_users u ON u.id = t.user_id
    WHERE t.user_id IS NOT NULL AND u.id IS NULL
  ) THEN
    ALTER TABLE public.push_tokens
      VALIDATE CONSTRAINT push_tokens_user_id_fkey;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'support_tickets' AND column_name = 'user_id'
  ) AND NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'support_tickets_user_id_fkey'
      AND conrelid = 'public.support_tickets'::regclass
  ) THEN
    ALTER TABLE public.support_tickets
      ADD CONSTRAINT support_tickets_user_id_fkey
      FOREIGN KEY (user_id) REFERENCES public.app_users(id)
      ON DELETE SET NULL NOT VALID;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'support_tickets_user_id_fkey'
      AND conrelid = 'public.support_tickets'::regclass
      AND NOT convalidated
  ) AND NOT EXISTS (
    SELECT 1 FROM public.support_tickets t
    LEFT JOIN public.app_users u ON u.id = t.user_id
    WHERE t.user_id IS NOT NULL AND u.id IS NULL
  ) THEN
    ALTER TABLE public.support_tickets
      VALIDATE CONSTRAINT support_tickets_user_id_fkey;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'suggestions' AND column_name = 'user_id'
  ) AND NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'suggestions_user_id_fkey'
      AND conrelid = 'public.suggestions'::regclass
  ) THEN
    ALTER TABLE public.suggestions
      ADD CONSTRAINT suggestions_user_id_fkey
      FOREIGN KEY (user_id) REFERENCES public.app_users(id)
      ON DELETE SET NULL NOT VALID;
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'suggestions_user_id_fkey'
      AND conrelid = 'public.suggestions'::regclass
      AND NOT convalidated
  ) AND NOT EXISTS (
    SELECT 1 FROM public.suggestions t
    LEFT JOIN public.app_users u ON u.id = t.user_id
    WHERE t.user_id IS NOT NULL AND u.id IS NULL
  ) THEN
    ALTER TABLE public.suggestions
      VALIDATE CONSTRAINT suggestions_user_id_fkey;
  END IF;
END
$$;

-- Required when imported as postgres so the application role can access public.app_users.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sportreel_app') THEN
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.app_users TO sportreel_app;
  END IF;
END
$$;


insert into public.sportreel_release_migrations(filename, content_sha256, applied_by_commit) values ('20261218000000_sportreel_app_users.sql', '823d9e69e6c72bac597dd7f3d56d59242a46d8a609df828d5bc9d4ec8cbc6b28', 'owner') on conflict (filename) do update set content_sha256 = excluded.content_sha256, applied_at = now(), applied_by_commit = excluded.applied_by_commit;
do $check$ begin if exists (select 1 from public.sportreel_release_migrations where filename = '20261222000000_sportreel_user_links.sql' and content_sha256 not in ('81e51d7709f293ec5259870ae2285c5ade7e81e2c9d30d902c34b71b4396c4ed')) then raise exception 'Migration checksum drift for 20261222000000_sportreel_user_links.sql'; end if; end $check$;
-- Idempotent. Completes 20261218000000_sportreel_app_users.sql: every user-owned link must reference
-- public.app_users, and none may still reference the retired auth.users.
--   * purchases.user_id        -> SET NULL (financial record is kept, the person is detached)
--   * athlete_follows.user_id  -> CASCADE  (a deleted account must stop being notified)
--   * the other four keep the behaviour the earlier migration defined, also when it found an old
--     constraint with the same name and therefore skipped them.
-- Constraints are NOT VALID so legacy user ids already stored in these tables do not block the
-- migration; new and changed rows are checked immediately.

DO $$
DECLARE
  link record;
BEGIN
  FOR link IN
    SELECT * FROM (VALUES
      ('purchases', 'purchases_user_id_fkey', 'SET NULL'),
      ('athlete_follows', 'athlete_follows_user_id_fkey', 'CASCADE'),
      ('athlete_profiles', 'athlete_profiles_user_id_fkey', 'CASCADE'),
      ('push_tokens', 'push_tokens_user_id_fkey', 'CASCADE'),
      ('support_tickets', 'support_tickets_user_id_fkey', 'SET NULL'),
      ('suggestions', 'suggestions_user_id_fkey', 'SET NULL')
    ) AS v(table_name, constraint_name, on_delete)
  LOOP
    IF to_regclass('public.' || link.table_name) IS NULL THEN
      CONTINUE;
    END IF;
    -- Drop only a constraint that still points somewhere else (the retired auth.users).
    IF EXISTS (
      SELECT 1 FROM pg_constraint
      WHERE conname = link.constraint_name
        AND conrelid = to_regclass('public.' || link.table_name)
        AND confrelid <> 'public.app_users'::regclass
    ) THEN
      EXECUTE format('ALTER TABLE public.%I DROP CONSTRAINT %I', link.table_name, link.constraint_name);
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_constraint
      WHERE conname = link.constraint_name
        AND conrelid = to_regclass('public.' || link.table_name)
    ) THEN
      EXECUTE format(
        'ALTER TABLE public.%I ADD CONSTRAINT %I FOREIGN KEY (user_id) REFERENCES public.app_users(id) ON DELETE %s NOT VALID',
        link.table_name, link.constraint_name, link.on_delete);
    END IF;
  END LOOP;
END
$$;

insert into public.sportreel_release_migrations(filename, content_sha256, applied_by_commit) values ('20261222000000_sportreel_user_links.sql', '81e51d7709f293ec5259870ae2285c5ade7e81e2c9d30d902c34b71b4396c4ed', 'owner') on conflict (filename) do update set content_sha256 = excluded.content_sha256, applied_at = now(), applied_by_commit = excluded.applied_by_commit;
do $check$ begin if exists (select 1 from public.sportreel_release_migrations where filename = '20261222010000_pricing_agorot.sql' and content_sha256 not in ('004fb54eb1f649ad178239329414ae4c1d80db1affb9ecc82f9cca6045f9df45')) then raise exception 'Migration checksum drift for 20261222010000_pricing_agorot.sql'; end if; end $check$;
-- pricing.price_ils is an integer number of agorot (the web API, Stripe and the app all read it that way), but the
-- first seed stored whole shekels: 79 was shown and charged as 0.79 ILS. Stripe refuses charges under 2 ILS (200), so
-- a stored value below 200 can only be a shekel amount. Running this twice changes nothing.
update public.pricing set price_ils = price_ils * 100, updated_at = now() where price_ils > 0 and price_ils < 200;

insert into public.sportreel_release_migrations(filename, content_sha256, applied_by_commit) values ('20261222010000_pricing_agorot.sql', '004fb54eb1f649ad178239329414ae4c1d80db1affb9ecc82f9cca6045f9df45', 'owner') on conflict (filename) do update set content_sha256 = excluded.content_sha256, applied_at = now(), applied_by_commit = excluded.applied_by_commit;
do $check$ begin if exists (select 1 from public.sportreel_release_migrations where filename = '20270101000000_app_role_access.sql' and content_sha256 not in ('fdbb3cba30d926fc18b17e35b0e11bfd411bb4830fbbb0518459cf6b59282868')) then raise exception 'Migration checksum drift for 20270101000000_app_role_access.sql'; end if; end $check$;
-- The web service and the pipeline connect as sportreel_app, which does not own the tables. Row-level security therefore
-- applies to it, and a table without a policy for it refuses every new row and reads as empty, without an error.
-- The old host's server role was exempt, so the earlier migrations never needed these policies.
-- Idempotent. Gives access to the server only: nothing changes for any other role.
DO $$
DECLARE
  item record;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sportreel_app') THEN
    RETURN;
  END IF;

  FOR item IN
    SELECT c.oid, c.relname, c.relrowsecurity
    FROM pg_class c
    WHERE c.relnamespace = 'public'::regnamespace
      AND c.relkind IN ('r', 'p')
      -- The release ledger stays read-only for the application.
      AND c.relname <> 'sportreel_release_migrations'
  LOOP
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO sportreel_app', item.relname);
    IF item.relrowsecurity AND NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname = 'public' AND tablename = item.relname AND cmd = 'ALL'
        AND permissive = 'PERMISSIVE' AND 'sportreel_app' = ANY (roles)
    ) THEN
      EXECUTE format('CREATE POLICY sportreel_app_server ON public.%I FOR ALL TO sportreel_app USING (true) WITH CHECK (true)', item.relname);
    END IF;
  END LOOP;

  FOR item IN
    SELECT p.oid::regprocedure AS signature
    FROM pg_proc p
    WHERE p.pronamespace = 'public'::regnamespace
      AND p.prokind = 'f'
      AND pg_has_role(current_user, p.proowner, 'USAGE')
      AND NOT has_function_privilege('sportreel_app', p.oid, 'EXECUTE')
  LOOP
    EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO sportreel_app', item.signature);
  END LOOP;
END
$$;

insert into public.sportreel_release_migrations(filename, content_sha256, applied_by_commit) values ('20270101000000_app_role_access.sql', 'fdbb3cba30d926fc18b17e35b0e11bfd411bb4830fbbb0518459cf6b59282868', 'owner') on conflict (filename) do update set content_sha256 = excluded.content_sha256, applied_at = now(), applied_by_commit = excluded.applied_by_commit;
do $grant$ begin if exists (select 1 from pg_roles where rolname = 'sportreel_app') then grant select on public.sportreel_release_migrations to "sportreel_app"; drop policy if exists release_migrations_read on public.sportreel_release_migrations; create policy release_migrations_read on public.sportreel_release_migrations for select to "sportreel_app" using (true); end if; end $grant$;
commit;
