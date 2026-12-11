CREATE TABLE games (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    developer TEXT,
    description TEXT,
    cover_url TEXT,
    video_url TEXT,
    source_url TEXT,
    related_slugs TEXT NOT NULL DEFAULT '[]',
    genres TEXT NOT NULL DEFAULT '[]',
    series TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE platforms (
    slug TEXT NOT NULL REFERENCES games(slug),
    name_key TEXT NOT NULL,
    name TEXT NOT NULL,
    metascore INTEGER CHECK (metascore BETWEEN 0 AND 100),
    user_score REAL CHECK (user_score BETWEEN 0 AND 10),
    PRIMARY KEY (slug, name_key)
);

CREATE TABLE enrichments (
    slug TEXT NOT NULL REFERENCES games(slug),
    kind TEXT NOT NULL CHECK (kind IN ('critic_reviews', 'user_reviews', 'letsplay')),
    generation INTEGER NOT NULL,
    payload TEXT NOT NULL,
    queued_at REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'ready', 'unavailable', 'error')),
    result TEXT,
    PRIMARY KEY (slug, kind)
);

CREATE INDEX pending_enrichments ON enrichments(kind, queued_at, slug) WHERE status = 'pending';

CREATE TABLE discovery_days (
    day TEXT PRIMARY KEY,
    next_page INTEGER NOT NULL DEFAULT 0,
    exhausted INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE runs (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL REFERENCES discovery_days(day),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'error')),
    processed INTEGER NOT NULL DEFAULT 0,
    failures INTEGER NOT NULL DEFAULT 0,
    target INTEGER NOT NULL,
    error TEXT
);

CREATE UNIQUE INDEX one_active_run ON runs((1)) WHERE status IN ('queued', 'running');

CREATE TABLE discovered_games (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL REFERENCES discovery_days(day),
    slug TEXT NOT NULL,
    run_id INTEGER REFERENCES runs(id),
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'done', 'error', 'duplicate')),
    canonical_slug TEXT,
    UNIQUE (day, slug)
);

CREATE INDEX collection_queue ON discovered_games(day, id) WHERE state = 'queued';
CREATE INDEX collected_games ON discovered_games(day, canonical_slug) WHERE state = 'done';

CREATE TABLE worker_leases (
    name TEXT PRIMARY KEY,
    token TEXT NOT NULL,
    expires_at REAL NOT NULL,
    game TEXT
);

CREATE TABLE scheduler (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    interval_seconds INTEGER NOT NULL,
    next_at INTEGER NOT NULL
);
