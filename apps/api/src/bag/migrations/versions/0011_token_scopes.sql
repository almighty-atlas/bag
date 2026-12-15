-- Token scopes and expiry (ADR-0034). Existing tokens keep every right.
ALTER TABLE api_token
    ADD COLUMN scopes text[] NOT NULL DEFAULT '{capture,read,write}',
    ADD COLUMN expires_at timestamptz;
ALTER TABLE api_token ADD CONSTRAINT api_token_scopes_known
    CHECK (cardinality(scopes) >= 1 AND scopes <@ ARRAY['capture', 'read', 'write']::text[]);
