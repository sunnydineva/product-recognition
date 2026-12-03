"""Optional primary product image storage and durable publication queue."""
import logging
import os
import re
import threading
import time
import uuid

import cv2
import numpy as np
import psycopg

log = logging.getLogger(__name__)
_worker_started = False
_IMAGE_PREFIX_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


def _image_key_prefix() -> str:
    prefix = os.environ.get("R2_PRODUCT_IMAGE_PREFIX", "stovkvision-products")
    parts = prefix.split("/")
    if not prefix or any(part in ("", ".", "..") or not _IMAGE_PREFIX_PART.fullmatch(part)
                         for part in parts):
        raise ValueError("Invalid R2_PRODUCT_IMAGE_PREFIX")
    return prefix


def optimize_webp(source: bytes) -> bytes:
    image = cv2.imdecode(np.frombuffer(source, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ValueError("Invalid image")
    h, w = image.shape[:2]
    scale = min(1.0, 512 / max(h, w))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                           interpolation=cv2.INTER_AREA)
    smallest = None
    while max(image.shape[:2]) >= 32:
        for quality in range(82, 34, -5):
            ok, data = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, quality])
            if not ok:
                continue
            encoded = data.tobytes()
            smallest = encoded
            if len(encoded) <= 50_000:
                return encoded
        h, w = image.shape[:2]
        resized = cv2.resize(
            image,
            (max(1, round(w * 0.9)), max(1, round(h * 0.9))),
            interpolation=cv2.INTER_AREA,
        )
        if resized.shape == image.shape:
            break
        image = resized
    if smallest is not None and len(smallest) <= 50_000:
        return smallest
    raise ValueError("Image could not be optimized below 50KB")


def _db():
    return psycopg.connect(os.environ["DATABASE_URL"])


def initialize_outbox() -> None:
    with _db() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS product_image_outbox (
            id TEXT PRIMARY KEY, sku TEXT NOT NULL, image_bytes BYTEA NOT NULL,
            image_key TEXT NOT NULL, version TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            processing_until TIMESTAMPTZ, completed BOOLEAN NOT NULL DEFAULT FALSE)""")
        cur.execute("ALTER TABLE product_image_outbox ADD COLUMN IF NOT EXISTS processing_until TIMESTAMPTZ")
        conn.commit()


def queue_image(sku: str, data: bytes) -> None:
    """Persist image bytes and SKU before attempting any network side effects."""
    with _db() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS product_image_outbox (
            id TEXT PRIMARY KEY, sku TEXT NOT NULL, image_bytes BYTEA NOT NULL,
            image_key TEXT NOT NULL, version TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            processing_until TIMESTAMPTZ, completed BOOLEAN NOT NULL DEFAULT FALSE)""")
        key = f"{_image_key_prefix()}/{uuid.uuid4().hex}.webp"
        version = f"v{time.time_ns():020d}-{uuid.uuid4().hex}"
        cur.execute("INSERT INTO product_image_outbox(id,sku,image_bytes,image_key,version) VALUES (%s,%s,%s,%s,%s)",
                    (uuid.uuid4().hex, sku, data, key, version))
        conn.commit()
    _ensure_worker()


def _ensure_worker():
    global _worker_started
    if not _worker_started:
        _worker_started = True
        threading.Thread(target=_worker, daemon=True, name="product-image-outbox").start()


def start_outbox_worker():
    """Start background delivery at service startup; DB outages are retried."""
    _ensure_worker()


def _worker():
    initialized = False
    while True:
        ident = None
        try:
            if not initialized:
                initialize_outbox()
                initialized = True
            with _db() as conn, conn.cursor() as cur:
                cur.execute("""SELECT id,sku,image_bytes,image_key,version
                    FROM product_image_outbox WHERE NOT completed AND next_attempt <= now()
                    AND (processing_until IS NULL OR processing_until <= now())
                 ORDER BY next_attempt LIMIT 1 FOR UPDATE SKIP LOCKED""")
                row = cur.fetchone()
                if row is None:
                    time.sleep(3)
                    continue
                ident, sku, body, key, version = row
                cur.execute("UPDATE product_image_outbox SET processing_until=now()+interval '5 minutes' WHERE id=%s", (ident,))
                conn.commit()
            _upload_and_publish(sku, bytes(body), key, version)
            with _db() as conn, conn.cursor() as cur:
                cur.execute("UPDATE product_image_outbox SET completed=TRUE,image_bytes=decode('', 'hex'),processing_until=NULL WHERE id=%s", (ident,))
                conn.commit()
        except Exception:
            log.exception("Product image outbox attempt failed")
            try:
                if ident is not None:
                    with _db() as conn, conn.cursor() as cur:
                        cur.execute("""UPDATE product_image_outbox SET attempts=attempts+1,processing_until=NULL,
                          next_attempt=now() + (LEAST(3600, power(2,LEAST(attempts,11))::int) * interval '1 second')
                          WHERE id=%s""", (ident,))
                        conn.commit()
            except Exception:
                log.exception("Could not reschedule product image outbox")
            time.sleep(3)


def _upload_and_publish(sku, body, key, version):
    # Resolve asynchronous product creation by SKU; retry until available.
    import requests
    base = os.environ.get("INVENTORY_SERVICE_URL", "http://localhost:8080/api/inventory").rstrip("/")
    response = requests.get(f"{base}/v1/products/by-sku", params={"sku": sku}, timeout=5)
    response.raise_for_status()
    product = response.json()
    endpoint = os.environ["R2_ENDPOINT_URL"]
    import boto3
    from botocore.config import Config
    client = boto3.client("s3", endpoint_url=endpoint,
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("R2_REGION", "auto"),
        config=Config(connect_timeout=5, read_timeout=20,
                      retries={"max_attempts": 1, "mode": "standard"}))
    client.put_object(Bucket=os.environ["R2_BUCKET"], Key=key, Body=body, ContentType="image/webp")
    log.info(
        "Primary product image uploaded to R2: product_id=%s key=%s version=%s size_bytes=%d",
        product["id"], key, version, len(body),
    )
    from events.kafka_producer import get_producer
    get_producer().send_product_image_updated(product["id"], key, version)
