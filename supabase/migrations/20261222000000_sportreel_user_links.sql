-- Idempotent. Completes 20261218000000_sportreel_app_users.sql: every user-owned link must reference
-- public.app_users, and none may still reference the retired Supabase auth.users.
--   * purchases.user_id        -> SET NULL (financial record is kept, the person is detached)
--   * athlete_follows.user_id  -> CASCADE  (a deleted account must stop being notified)
--   * the other four keep the behaviour the earlier migration defined, also when it found an old
--     constraint with the same name and therefore skipped them.
-- Constraints are NOT VALID so legacy Supabase user ids already stored in these tables do not block the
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
