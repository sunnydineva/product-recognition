package org.sunnydineva.inventory.events;

import com.aipr.events.ProductImageUpdated;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.sunnydineva.inventory.common.exception.ConflictException;
import org.sunnydineva.inventory.product.Product;
import org.sunnydineva.inventory.product.ProductRepository;

import jakarta.persistence.EntityManager;
import java.util.regex.Pattern;

@Service
public class ProductImageEventService {
    private static final java.util.regex.Pattern SORTABLE_VERSION =
            java.util.regex.Pattern.compile("v[0-9]{20}-[a-f0-9]{32}");
    private static final java.util.regex.Pattern LEGACY_VERSION =
            java.util.regex.Pattern.compile("[a-f0-9]{32}");
    private final ProductRepository products;
    private final EntityManager entityManager;
    private final String imagePrefix;

    public ProductImageEventService(ProductRepository products, EntityManager entityManager,
            @org.springframework.beans.factory.annotation.Value(
                    "${app.r2.product-image-prefix:stovkvision-products}") String imagePrefix) {
        this.products = products;
        this.entityManager = entityManager;
        this.imagePrefix = imagePrefix;
    }

    @Transactional
    public void apply(ProductImageUpdated event) {
        if (event == null || event.getProductId() <= 0 || !validKey(event.getImageKey(), imagePrefix)
                || !validVersion(event.getImageVersion())) {
            throw new IllegalArgumentException("Invalid ProductImageUpdated payload");
        }
        String identity = event.getProductId() + ":" + event.getImageVersion();
        String payload = event.getImageKey();
        int claimed = entityManager.createNativeQuery("""
                INSERT INTO product_image_event_receipts(event_id, payload)
                VALUES (:id, :payload) ON CONFLICT(event_id) DO NOTHING
                """).setParameter("id", identity).setParameter("payload", payload).executeUpdate();
        if (claimed == 0) {
            Object existing = entityManager.createNativeQuery(
                    "SELECT payload FROM product_image_event_receipts WHERE event_id=:id")
                    .setParameter("id", identity).getSingleResult();
            if (!payload.equals(existing)) throw new ConflictException("Image version reused with different key");
            return;
        }
        Product product = products.findById(event.getProductId())
                .orElseThrow(() -> new IllegalArgumentException("Unknown inventory product"));
        String currentVersion = product.getImageVersion();
        if (currentVersion != null && isStale(event.getImageVersion(), currentVersion)) {
            // Record the receipt even for stale deliveries so retries remain a no-op.
            return;
        }
        product.setImageKey(event.getImageKey());
        product.setImageVersion(event.getImageVersion());
        products.save(product);
    }

    static boolean validKey(String key, String prefix) {
        return key != null && validPrefix(prefix)
                && key.matches(Pattern.quote(prefix) + "/[A-Za-z0-9_-]{1,128}\\.webp");
    }

    private static boolean validPrefix(String prefix) {
        return prefix != null && prefix.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
                + "(/([A-Za-z0-9][A-Za-z0-9._-]{0,127}))*");
    }

    private boolean validVersion(String version) {
        return version != null && (SORTABLE_VERSION.matcher(version).matches()
                || LEGACY_VERSION.matcher(version).matches());
    }

    private boolean isStale(String incoming, String current) {
        boolean incomingSortable = SORTABLE_VERSION.matcher(incoming).matches();
        boolean currentSortable = SORTABLE_VERSION.matcher(current).matches();
        if (incomingSortable != currentSortable) {
            // New sortable versions supersede UUID-only versions produced by the
            // earlier implementation; legacy deliveries cannot overwrite them.
            return !incomingSortable;
        }
        // There is no ordering information in legacy UUID versions. Keep the
        // first one applied rather than guessing and permitting stale overwrite.
        if (!incomingSortable) return true;
        return incoming.compareTo(current) <= 0;
    }
}
