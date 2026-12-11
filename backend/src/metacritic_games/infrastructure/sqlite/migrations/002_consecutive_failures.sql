ALTER TABLE runs ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0;

UPDATE runs
SET consecutive_failures = (
    SELECT COUNT(*)
    FROM discovered_games AS failed
    WHERE failed.run_id = runs.id
      AND failed.state = 'error'
      AND failed.id > COALESCE((
          SELECT MAX(saved.id)
          FROM discovered_games AS saved
          WHERE saved.run_id = runs.id AND saved.state = 'done'
      ), 0)
)
WHERE status IN ('queued', 'running');

UPDATE runs
SET error = 'Game fetch failed: ' || failures
WHERE failures > 0 AND error IS NULL;
