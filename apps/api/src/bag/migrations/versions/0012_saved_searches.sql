-- Saved searches (ADR-0038): a named query in the search language, kept per owner.
CREATE TABLE saved_search (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES "user" (id),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
    query text NOT NULL CHECK (char_length(query) BETWEEN 1 AND 500),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, id),
    UNIQUE (owner_id, name)
);
