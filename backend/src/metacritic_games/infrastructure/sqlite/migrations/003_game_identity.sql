ALTER TABLE games ADD COLUMN source_id TEXT;

CREATE UNIQUE INDEX games_source_id ON games(source_id) WHERE source_id IS NOT NULL;

CREATE TABLE game_source_slugs (
    source_slug TEXT PRIMARY KEY,
    game_slug TEXT NOT NULL REFERENCES games(slug)
);

INSERT INTO game_source_slugs(source_slug, game_slug)
SELECT slug, slug FROM games;

INSERT OR IGNORE INTO game_source_slugs(source_slug, game_slug)
SELECT discovered.slug, discovered.canonical_slug
FROM discovered_games AS discovered
JOIN games ON games.slug = discovered.canonical_slug
WHERE discovered.state IN ('done', 'duplicate')
ORDER BY discovered.id DESC;
