-- Retain receipts for as long as stock events can be replayed.
CREATE TABLE stock_event_receipts (
    event_id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
