-- Configuration only: process state is deliberately not persisted or auto-resumed.
CREATE TABLE camera_configurations (
    id UUID PRIMARY KEY,
    name VARCHAR(120) NOT NULL CHECK (length(trim(name)) > 0),
    kind VARCHAR(7) NOT NULL CHECK (kind IN ('BROWSER', 'USB', 'RTSP')),
    usb_index INTEGER,
    rtsp_host VARCHAR(253),
    rtsp_port INTEGER,
    source_ciphertext TEXT,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (kind = 'BROWSER' AND usb_index IS NULL AND rtsp_host IS NULL
            AND rtsp_port IS NULL AND source_ciphertext IS NULL)
        OR
        (kind = 'USB' AND usb_index >= 0 AND usb_index IS NOT NULL
            AND rtsp_host IS NULL AND rtsp_port IS NULL AND source_ciphertext IS NULL)
        OR
        (kind = 'RTSP' AND usb_index IS NULL AND rtsp_host IS NOT NULL
            AND length(rtsp_host) > 0 AND rtsp_port BETWEEN 1 AND 65535
            AND rtsp_port IS NOT NULL AND source_ciphertext IS NOT NULL
            AND length(source_ciphertext) > 0)
    )
);
