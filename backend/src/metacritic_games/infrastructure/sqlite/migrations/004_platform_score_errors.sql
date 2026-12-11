ALTER TABLE platforms ADD COLUMN metascore_error INTEGER NOT NULL DEFAULT 0 CHECK (metascore_error IN (0, 1));
ALTER TABLE platforms ADD COLUMN user_score_error INTEGER NOT NULL DEFAULT 0 CHECK (user_score_error IN (0, 1));
