package org.sunnydineva.inventory;

import com.aipr.events.StockAdjustmentRequested;
import com.aipr.events.StockOperation;
import org.junit.jupiter.api.Test;
import org.sunnydineva.inventory.common.exception.BadRequestException;
import org.sunnydineva.inventory.common.exception.ConflictException;
import org.sunnydineva.inventory.dto.StockAdjustmentRequest;
import org.sunnydineva.inventory.events.*;
import org.sunnydineva.inventory.product.*;
import org.sunnydineva.inventory.stock.*;

import java.time.Clock;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class StockAdjustmentEventTest {
    private final StockEventReceiptRepository receipts = mock(StockEventReceiptRepository.class);
    private final ProductService products = mock(ProductService.class);
    private final StockAdjustmentEventService service = new StockAdjustmentEventService(receipts, products);

    static StockAdjustmentRequested event(String id, String sku, int quantity) {
        return new StockAdjustmentRequested(id, 999L, quantity, StockOperation.DECREASE, 123L, null, sku);
    }

    @Test
    void duplicateIsNoOpAndEveryPayloadFieldIsConflictChecked() {
        var original = event("e1", "SKU", 2);
        var stored = new java.util.concurrent.atomic.AtomicReference<String>();
        when(receipts.claim(eq("e1"), anyString())).thenAnswer(call -> {
            if (stored.get() != null) return false;
            stored.set(call.getArgument(1));
            return true;
        });
        when(receipts.payload("e1")).thenAnswer(call -> stored.get());
        service.apply(original);
        service.apply(original);
        verify(products, times(1)).adjustStockBySku(eq("SKU"), any());
        for (int field : new int[]{1, 2, 3, 4, 5, 6}) {
            var changed = event("e1", "SKU", 2);
            switch (field) {
                case 1 -> changed.setProductId(1000L);
                case 2 -> changed.setQuantity(3);
                case 3 -> changed.setOperation(StockOperation.INCREASE);
                case 4 -> changed.setTimestamp(124L);
                case 5 -> changed.setNote("");
                case 6 -> changed.setSku("OTHER");
            }
            assertThrows(ConflictException.class, () -> service.apply(changed));
        }
        verifyNoMoreInteractions(products);
    }

    @Test
    void invalidEventsAreRejectedBeforeClaimIncludingLegacyNullSku() {
        for (String sku : new String[]{null, "", " "}) {
            assertThrows(IllegalArgumentException.class, () -> service.apply(event("e", sku, 1)));
        }
        for (int quantity : new int[]{0, -1, Integer.MIN_VALUE}) {
            assertThrows(IllegalArgumentException.class, () -> service.apply(event("e", "SKU", quantity)));
        }
        assertThrows(IllegalArgumentException.class, () -> service.apply(event(" ", "SKU", 1)));
        verifyNoInteractions(receipts, products);
    }

    @Test
    void consumerDoesNotSwallowFailures() {
        var handler = mock(StockAdjustmentEventService.class);
        var event = event("e", "SKU", 1);
        doThrow(new IllegalStateException("database unavailable")).when(handler).apply(event);
        assertThrows(IllegalStateException.class, () -> new EventConsumer(products, handler).onStockAdjustment(event));
    }

    @Test
    void directCallsValidateQuantityAndSkuResolvesInventoryId() {
        var repository = mock(ProductRepository.class);
        var stocks = mock(StockRepository.class);
        var movements = mock(StockMovementRepository.class);
        var alerts = mock(org.sunnydineva.inventory.alert.AlertService.class);
        var actual = new ProductService(repository, stocks, movements, null, null, alerts, Clock.systemUTC());
        for (Integer quantity : new Integer[]{null, 0, -1, Integer.MIN_VALUE}) {
            assertThrows(BadRequestException.class, () -> actual.adjustStock(42L,
                    new StockAdjustmentRequest(org.sunnydineva.inventory.enums.StockOperation.DECREASE,
                            quantity, "AI", null)));
        }
        assertThrows(BadRequestException.class, () -> actual.adjustStock(42L,
                new StockAdjustmentRequest(null, 1, "AI", null)));
        verifyNoInteractions(repository, stocks, movements, alerts);
        Product product = new Product();
        product.setId(42L);
        when(repository.findBySku("SKU")).thenReturn(Optional.of(product));
        when(repository.findById(42L)).thenReturn(Optional.of(product));
        Stock stock = new Stock();
        stock.setQuantity(10L);
        when(stocks.findByProductIdForUpdate(42L)).thenReturn(Optional.of(stock));
        when(movements.save(any())).thenAnswer(call -> call.getArgument(0));
        actual.adjustStockBySku("SKU", new StockAdjustmentRequest(
                org.sunnydineva.inventory.enums.StockOperation.DECREASE, 2, "AI", null));
        assertEquals(8L, stock.getQuantity());
        verify(repository).findById(42L);
        verify(repository, never()).findById(999L);
    }
}
