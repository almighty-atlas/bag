-- Neutral item links (ADR-0030). A related_to link is symmetric: it is stored once per
-- unordered pair, with the smaller item id as source, so the existing
-- UNIQUE (owner_id, source_item_id, target_item_id, relation_type) also rules out the
-- reverse-order duplicate. No relation of any type may link an item to itself.

-- Existing rows can only come from an import (there was no API). Self-links carry no
-- meaning and go; of a pair stored both ways the earliest row stays.
DELETE FROM relation WHERE source_item_id = target_item_id;
DELETE FROM relation r USING relation k
    WHERE r.relation_type = 'related_to' AND k.relation_type = 'related_to'
      AND r.owner_id = k.owner_id
      AND least(r.source_item_id, r.target_item_id) = least(k.source_item_id, k.target_item_id)
      AND greatest(r.source_item_id, r.target_item_id) = greatest(k.source_item_id, k.target_item_id)
      AND (k.created_at, k.id) < (r.created_at, r.id);
UPDATE relation SET source_item_id = target_item_id, target_item_id = source_item_id
    WHERE relation_type = 'related_to' AND source_item_id > target_item_id;

ALTER TABLE relation ADD CONSTRAINT relation_no_self_link
    CHECK (source_item_id <> target_item_id);
ALTER TABLE relation ADD CONSTRAINT relation_related_to_ordered
    CHECK (relation_type <> 'related_to' OR source_item_id < target_item_id);

-- The links of one item, from either side.
CREATE INDEX relation_target_idx ON relation (owner_id, target_item_id, relation_type);
