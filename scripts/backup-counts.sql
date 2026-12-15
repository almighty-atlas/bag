-- Row counts per table and the number of distinct stored objects, as one JSON object.
-- Written next to a backup by scripts/backup.sh and compared by scripts/restore-drill.sh.
SELECT json_build_object(
    'user', (SELECT count(*) FROM "user"),
    'api_token', (SELECT count(*) FROM api_token),
    'item', (SELECT count(*) FROM item),
    'item_trashed', (SELECT count(*) FROM item WHERE deleted_at IS NOT NULL),
    'blob', (SELECT count(*) FROM blob),
    'objects', (SELECT count(DISTINCT storage_key) FROM blob),
    'tag', (SELECT count(*) FROM tag),
    'item_tag', (SELECT count(*) FROM item_tag),
    'collection', (SELECT count(*) FROM collection),
    'item_collection', (SELECT count(*) FROM item_collection),
    'relation', (SELECT count(*) FROM relation),
    'processing_run', (SELECT count(*) FROM processing_run),
    'saved_search', (SELECT count(*) FROM saved_search),
    'job', (SELECT count(*) FROM job),
    'schema', (SELECT version_num FROM alembic_version)
);
