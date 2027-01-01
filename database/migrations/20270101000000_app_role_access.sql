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
