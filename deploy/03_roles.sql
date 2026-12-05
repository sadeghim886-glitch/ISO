-- Application role: NOT owner, NOT superuser, NO BYPASSRLS  → Row-Level Security is enforced.
CREATE ROLE enms_app LOGIN PASSWORD 'enms_app' NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO enms_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO enms_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO enms_app;
-- audit_log is append-only for the application
REVOKE UPDATE, DELETE ON audit_log FROM enms_app;
-- Demo tenant used when AUTH_DISABLED=true (development only)
INSERT INTO organization(id, name, industry) VALUES ('00000000-0000-0000-0000-000000000001','Demo Org','manufacturing')
ON CONFLICT DO NOTHING;
