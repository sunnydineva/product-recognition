# Optional private primary product images

The enrollment review lets the operator select one extracted crop as primary or upload a separate image. Primary image storage is independent of embeddings/stock enrollment. The AI API limits uploads, optimizes to WebP (maximum 512×512, target 20–50 KB), then persists bytes in the AI PostgreSQL outbox before attempting external calls.

Configure `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_REGION` in the ignored root `.env`. Set `R2_PRODUCT_IMAGE_PREFIX` there to configure the object-key folder; it defaults to `stovkvision-products`. YOLO reads this setting from `.env`, and Compose passes the same value to Inventory so event validation and image reads agree. `.env.example` contains placeholders only. Do not configure `CLOUDFLARE_API_TOKEN`, expose R2 credentials to a browser, or make the bucket public.

The AI outbox retries product lookup by exact inventory SKU, private R2 upload, and Avro event delivery with backoff. Inventory consumes `ai.product.image-updated` transactionally, validates the object key, deduplicates by product/version, and returns image bytes only from its API. Image URLs include a version; Inventory serves an ETag and private immutable cache headers. Replacements use the separate AI image endpoint and do not rerun enrollment.

Build/install the generated Avro contract before compiling Inventory:

```sh
cd ai-pr-event-contracts/java && mvn clean install
cd ../../inventory-service && mvn test
```

Register the `ProductImageUpdated` schema with Schema Registry or enable the existing producer's auto-registration before enabling the AI outbox. Real R2/Kafka/database integration remains deployment verification.
