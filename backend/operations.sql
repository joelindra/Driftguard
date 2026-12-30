CREATE TABLE IF NOT EXISTS imports (
  id TEXT PRIMARY KEY, feed TEXT NOT NULL, batch TEXT NOT NULL, synthetic INTEGER NOT NULL,
  created TEXT NOT NULL, observed TEXT NOT NULL, source TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL,
  actor TEXT NOT NULL, UNIQUE(feed,batch)
);
CREATE TABLE IF NOT EXISTS references_in (
  run TEXT NOT NULL REFERENCES imports(id), kind TEXT NOT NULL, revision INTEGER NOT NULL, created TEXT NOT NULL,
  actor TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL, PRIMARY KEY(run,kind,revision)
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY REFERENCES imports(id), status TEXT NOT NULL, stage TEXT NOT NULL,
  updated TEXT NOT NULL, lease TEXT, due REAL NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT NOT NULL REFERENCES jobs(id),
  at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stage_import (
  run TEXT NOT NULL REFERENCES jobs(id), transaction_id TEXT NOT NULL, merchant TEXT NOT NULL,
  currency TEXT NOT NULL, amount_cents INTEGER NOT NULL, commission_cents INTEGER NOT NULL, PRIMARY KEY(run,transaction_id)
);
CREATE TABLE IF NOT EXISTS releases (
  id TEXT PRIMARY KEY REFERENCES jobs(id), feed TEXT NOT NULL, parent TEXT REFERENCES releases(id),
  created TEXT NOT NULL, mapping TEXT NOT NULL, declaration TEXT NOT NULL, summary TEXT NOT NULL, lineage TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feed_heads (feed TEXT PRIMARY KEY, release TEXT REFERENCES releases(id));
CREATE TABLE IF NOT EXISTS settled_import (
  run TEXT NOT NULL REFERENCES releases(id), transaction_id TEXT NOT NULL, merchant TEXT NOT NULL,
  currency TEXT NOT NULL, amount_cents INTEGER NOT NULL, commission_cents INTEGER NOT NULL, PRIMARY KEY(run,transaction_id)
);
CREATE TABLE IF NOT EXISTS service_status (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_due ON jobs(status,due,updated);
CREATE INDEX IF NOT EXISTS by_job ON journal(run,seq);
CREATE INDEX IF NOT EXISTS settled_identity ON settled_import(transaction_id,run);
CREATE VIEW IF NOT EXISTS feed_history AS
  WITH RECURSIVE history(feed,release) AS (
    SELECT feed,release FROM feed_heads WHERE release IS NOT NULL
    UNION ALL SELECT h.feed,r.parent FROM history h JOIN releases r ON r.id=h.release WHERE r.parent IS NOT NULL
  ) SELECT * FROM history;
CREATE VIEW IF NOT EXISTS feed_transactions AS
  SELECT h.feed,s.* FROM settled_import s JOIN feed_history h ON h.release=s.run;
CREATE VIEW IF NOT EXISTS feed_revenue AS
  SELECT feed,merchant,currency,SUM(amount_cents) AS revenue_cents,COUNT(*) AS transactions
  FROM feed_transactions GROUP BY feed,merchant,currency;
CREATE VIEW IF NOT EXISTS feed_commissions AS
  SELECT feed,merchant,currency,SUM(commission_cents) AS commission_cents
  FROM feed_transactions GROUP BY feed,merchant,currency;
CREATE VIEW IF NOT EXISTS feed_dashboard AS
  SELECT r.*, c.commission_cents FROM feed_revenue r JOIN feed_commissions c USING(feed,merchant,currency);
