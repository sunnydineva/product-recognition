package org.sunnydineva.inventory.events;

import com.aipr.events.ProductImageUpdated;
import jakarta.persistence.EntityManager;
import jakarta.persistence.Query;
import org.junit.jupiter.api.Test;
import org.sunnydineva.inventory.product.Product;
import org.sunnydineva.inventory.product.ProductRepository;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class ProductImageEventTest {
    private final ProductRepository products = mock(ProductRepository.class);
    private final EntityManager entityManager = mock(EntityManager.class);
    private final Query query = mock(Query.class);
    private final ProductImageEventService service =
            new ProductImageEventService(products, entityManager, "stovkvision-products");

    @Test
    void appliesValidatedEventAndUsesVersionReceiptAtomically() {
        when(entityManager.createNativeQuery(anyString())).thenReturn(query);
        when(query.setParameter(anyString(), any())).thenReturn(query);
        when(query.executeUpdate()).thenReturn(1);
        Product product = new Product();
        product.setId(8L);
        when(products.findById(8L)).thenReturn(Optional.of(product));
        ProductImageUpdated event = new ProductImageUpdated(8L, "stovkvision-products/abc123.webp", version(123));
        service.apply(event);
        assertEquals("stovkvision-products/abc123.webp", product.getImageKey());
        assertEquals(version(123), product.getImageVersion());
        verify(products).save(product);
        verify(entityManager).createNativeQuery(contains("product_image_event_receipts"));
    }

    @Test
    void rejectsUnsafeKeysAndVersionsBeforeDatabaseAccess() {
        assertThrows(IllegalArgumentException.class,
                () -> service.apply(new ProductImageUpdated(1L, "../private.webp", "v1")));
        assertThrows(IllegalArgumentException.class,
                () -> service.apply(new ProductImageUpdated(1L, "stovkvision-products/good.webp", "bad/version")));
        verifyNoInteractions(entityManager, products);
    }

    @Test
    void acceptsConfiguredPrefixAndRejectsOtherPrefixes() {
        assertTrue(ProductImageEventService.validKey("catalog/primary/image.webp", "catalog/primary"));
        assertFalse(ProductImageEventService.validKey("other/image.webp", "catalog/primary"));
        assertFalse(ProductImageEventService.validKey("catalog/../image.webp", "catalog/.."));
    }

    @Test
    void duplicateReceiptIsNoOpAndPayloadMismatchFails() {
        when(entityManager.createNativeQuery(anyString())).thenReturn(query);
        when(query.setParameter(anyString(), any())).thenReturn(query);
        when(query.executeUpdate()).thenReturn(0);
        when(query.getSingleResult()).thenReturn("stovkvision-products/abc123.webp");
        ProductImageUpdated event = new ProductImageUpdated(8L, "stovkvision-products/abc123.webp", version(123));
        assertDoesNotThrow(() -> service.apply(event));
        verifyNoInteractions(products);
        when(query.getSingleResult()).thenReturn("stovkvision-products/other.webp");
        assertThrows(org.sunnydineva.inventory.common.exception.ConflictException.class,
                () -> service.apply(event));
    }

    @Test
    void newerImageEventCannotBeOverwrittenByDelayedOlderEvent() {
        when(entityManager.createNativeQuery(anyString())).thenReturn(query);
        when(query.setParameter(anyString(), any())).thenReturn(query);
        when(query.executeUpdate()).thenReturn(1);
        Product product = new Product();
        product.setId(8L);
        when(products.findById(8L)).thenReturn(Optional.of(product));

        service.apply(new ProductImageUpdated(8L, "stovkvision-products/new.webp", version(200)));
        service.apply(new ProductImageUpdated(8L, "stovkvision-products/old.webp", version(100)));

        assertEquals("stovkvision-products/new.webp", product.getImageKey());
        assertEquals(version(200), product.getImageVersion());
        verify(products, times(1)).save(product);
        verify(entityManager, times(2)).createNativeQuery(contains("product_image_event_receipts"));
    }

    private static String version(long nanos) {
        return "v%020d-%s".formatted(nanos, "a".repeat(32));
    }
}
