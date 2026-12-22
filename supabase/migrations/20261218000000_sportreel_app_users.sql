-- Idempotent migration: SportReel Firebase Identity Platform app_users + FK restoration
-- Replaces retired Supabase auth.users references with public.app_users(id).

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

