-- One-time migration for the already-deployed database. Run it BEFORE
-- deploying the worker that dedupes /log/batch by batchId, or every batch
-- from the new game build fails on the missing table.
--   wrangler d1 execute psych_log_db --remote --command "CREATE TABLE IF NOT EXISTS log_batches (batch_id TEXT PRIMARY KEY);"

CREATE TABLE IF NOT EXISTS log_batches (batch_id TEXT PRIMARY KEY);
