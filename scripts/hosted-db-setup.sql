-- Run once in the hosted database's SQL editor (Supabase), before the first
-- deploy. Replace CHANGE_ME with a long random password that you keep to
-- yourself, and do not save the edited copy anywhere.
--
-- Two roles, as in development:
--   postgres       runs the migrations and owns the tables
--   kinshift_app   what the app connects as: it owns nothing, so row-level
--                  security applies to everything it does

CREATE ROLE kinshift_app WITH LOGIN PASSWORD 'CHANGE_ME';

-- Supabase gives its own web-API roles access to every new table in the public
-- schema. Kinshift does not use that API, and two of its tables (tenants, jobs)
-- have no row-level security, so that access is taken away before any table exists.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated;
