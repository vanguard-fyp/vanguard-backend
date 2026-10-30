-- Guest creation goes through the API; private SOS reads use verified ownership.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'assistance_requests' AND column_name = 'reporter_user_id') THEN
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                       AND table_name = 'assistance_requests' AND column_name = 'reported_by_user_id') THEN
            ALTER TABLE public.assistance_requests RENAME COLUMN reporter_user_id TO reported_by_user_id;
        ELSE
            IF EXISTS (SELECT 1 FROM public.assistance_requests
                       WHERE reporter_user_id IS NOT NULL AND reported_by_user_id IS NOT NULL
                       AND reporter_user_id::text <> reported_by_user_id::text) THEN
                RAISE EXCEPTION 'Conflicting SOS ownership columns require review';
            END IF;
            UPDATE public.assistance_requests SET reported_by_user_id = reporter_user_id::uuid
            WHERE reported_by_user_id IS NULL AND reporter_user_id IS NOT NULL;
            ALTER TABLE public.assistance_requests DROP COLUMN reporter_user_id;
        END IF;
    END IF;
END $$;

ALTER TABLE public.assistance_requests ALTER COLUMN reported_by_user_id DROP NOT NULL;
ALTER TABLE public.assistance_requests ALTER COLUMN reporter_contact TYPE text;
ALTER TABLE public.assistance_requests ENABLE ROW LEVEL SECURITY;

DO $$ DECLARE p record;
BEGIN
    FOR p IN SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = 'assistance_requests'
    LOOP
        EXECUTE format('DROP POLICY %I ON public.assistance_requests', p.policyname);
    END LOOP;
END $$;

REVOKE ALL ON public.assistance_requests FROM anon, authenticated;
GRANT SELECT ON public.assistance_requests TO authenticated;
GRANT ALL ON public.assistance_requests TO service_role;
CREATE POLICY sos_owner_read ON public.assistance_requests FOR SELECT TO authenticated
    USING (reported_by_user_id = (SELECT auth.uid()));
CREATE POLICY sos_server_access ON public.assistance_requests FOR ALL TO service_role
    USING (true) WITH CHECK (true);

-- Application roles must not be self-assigned through public.users.
CREATE OR REPLACE FUNCTION public.protect_user_authority() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Account deletion requires the account service' USING ERRCODE = '42501';
        END IF;
        IF NEW.id IS DISTINCT FROM auth.uid() THEN
            RAISE EXCEPTION 'Cannot modify another account' USING ERRCODE = '42501';
        END IF;
        IF TG_OP = 'INSERT' THEN
            IF NEW.role <> 'Citizen Reporter' OR NEW.status <> 'Active' THEN
                RAISE EXCEPTION 'Account authority is server-managed' USING ERRCODE = '42501';
            END IF;
        ELSIF NEW.id IS DISTINCT FROM OLD.id OR NEW.role IS DISTINCT FROM OLD.role
              OR NEW.status IS DISTINCT FROM OLD.status THEN
            RAISE EXCEPTION 'Account authority is server-managed' USING ERRCODE = '42501';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS protect_user_authority ON public.users;
CREATE TRIGGER protect_user_authority BEFORE INSERT OR UPDATE OR DELETE ON public.users
    FOR EACH ROW EXECUTE FUNCTION public.protect_user_authority();

COMMIT;
