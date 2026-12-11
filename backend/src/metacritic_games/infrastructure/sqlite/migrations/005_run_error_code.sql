ALTER TABLE runs ADD COLUMN error_code TEXT CHECK (
    error_code IN ('game_fetch_failed', 'discovery_failed', 'consecutive_failures')
);

UPDATE runs
SET error_code = CASE
    WHEN error LIKE '%Stopped after%' THEN 'consecutive_failures'
    WHEN error LIKE '%Discovery failed%' THEN 'discovery_failed'
    WHEN error LIKE '%Game fetch failed%' THEN 'game_fetch_failed'
    ELSE NULL
END
WHERE error IS NOT NULL;
