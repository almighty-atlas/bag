-- Restores the text vectors of 0007: the extracted text without its accent-free words.

CREATE OR REPLACE FUNCTION bag_item_vector(
    title text, filename text, tags tsvector, note text, url text, body text, language text,
    with_body boolean
) RETURNS tsvector
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT bag_join_vectors(
        CASE WHEN with_body
            THEN bag_text_vector(body, bag_language_config(language), 'D')
            ELSE ''::tsvector END,
        bag_head_vector(title, filename, tags, note, url, language))
$$;

CREATE OR REPLACE FUNCTION bag_refresh_item_search(p_owner uuid, p_item uuid) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    tags tsvector;
    head tsvector;
    body tsvector;
    has_text boolean;
BEGIN
    PERFORM 1 FROM item WHERE owner_id = p_owner AND id = p_item FOR NO KEY UPDATE;
    tags := bag_item_tags_vector(p_owner, p_item);
    SELECT bag_head_vector(title, original_filename, tags, user_note, source_url, language),
        ts_filter(coalesce(search_vector, ''::tsvector), '{d}'),
        coalesce(extracted_text, '') <> ''
    INTO head, body, has_text FROM item WHERE owner_id = p_owner AND id = p_item;
    -- No stored text part although there is text: the vector was too large before (or is
    -- missing). Parse the text again, so removing tags can bring it back.
    IF body = ''::tsvector AND has_text THEN
        SELECT bag_text_vector(extracted_text, bag_language_config(language), 'D')
        INTO body FROM item WHERE owner_id = p_owner AND id = p_item;
    END IF;
    BEGIN
        UPDATE item SET
            search_head = head,
            search_names = bag_item_names(owner_id, id, original_filename, title),
            search_vector = bag_join_vectors(body, head)
        WHERE owner_id = p_owner AND id = p_item;
    EXCEPTION WHEN program_limit_exceeded THEN
        UPDATE item SET
            search_head = head,
            search_names = bag_item_names(owner_id, id, original_filename, title),
            search_vector = bag_join_vectors(''::tsvector, head)
        WHERE owner_id = p_owner AND id = p_item;
    END;
END
$$;

DROP FUNCTION bag_body_vector(text, regconfig);

-- Rebuild every vector (trashed items too); head and names are unchanged. As in 0007, an item
-- whose vector no longer fits keeps everything but its text part.
DO $$
DECLARE
    r record;
BEGIN
    UPDATE item SET search_vector = bag_item_vector(
        title, original_filename, bag_item_tags_vector(owner_id, id), user_note, source_url,
        extracted_text, language, true);
EXCEPTION WHEN program_limit_exceeded THEN
    FOR r IN SELECT owner_id, id FROM item LOOP
        BEGIN
            UPDATE item SET search_vector = bag_item_vector(
                title, original_filename, bag_item_tags_vector(owner_id, id), user_note,
                source_url, extracted_text, language, true)
            WHERE owner_id = r.owner_id AND id = r.id;
        EXCEPTION WHEN program_limit_exceeded THEN
            UPDATE item SET search_vector = bag_join_vectors(''::tsvector, search_head)
            WHERE owner_id = r.owner_id AND id = r.id;
        END;
    END LOOP;
END
$$;
