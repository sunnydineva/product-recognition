package org.sunnydineva.inventory.product;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ProductImageServiceTest {
    @Test
    void onlyAllowsManagedWebpKeysAndExpectedObjectMetadata() {
        assertTrue(ProductImageService.validStoredImageKey("stovkvision-products/aBC-123_9.webp",
                "stovkvision-products"));
        assertTrue(ProductImageService.validStoredImageKey("catalog/primary/aBC-123_9.webp", "catalog/primary"));
        assertFalse(ProductImageService.validStoredImageKey("products/aBC-123_9.webp", "stovkvision-products"));
        assertFalse(ProductImageService.validStoredImageKey("../secret.webp", "stovkvision-products"));
        assertFalse(ProductImageService.validStoredImageKey("catalog/primary/a.webp/extra", "catalog/primary"));
        assertTrue(ProductImageService.validObjectMetadata("image/webp", 25_000L));
        assertFalse(ProductImageService.validObjectMetadata("image/jpeg", 25_000L));
        assertFalse(ProductImageService.validObjectMetadata("image/webp", 50_001L));
        assertFalse(ProductImageService.validObjectMetadata("image/webp", null));
    }

    @Test
    void boundedReadMustMatchDeclaredLength() {
        assertTrue(ProductImageService.validImageLength(12, 12));
        assertFalse(ProductImageService.validImageLength(50_001, 50_001));
        assertFalse(ProductImageService.validImageLength(11, 12));
    }
}
