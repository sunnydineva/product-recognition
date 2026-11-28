package org.sunnydineva.inventory.events;

import com.aipr.events.StockAdjustmentRequested;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.sunnydineva.inventory.common.exception.ConflictException;
import org.sunnydineva.inventory.dto.StockAdjustmentRequest;
import org.sunnydineva.inventory.enums.StockOperation;
import org.sunnydineva.inventory.product.ProductService;

@Service
public class StockAdjustmentEventService {
    private final StockEventReceiptRepository receipts;
    private final ProductService products;
    private static final ObjectMapper PAYLOAD_MAPPER = new ObjectMapper();

    public StockAdjustmentEventService(StockEventReceiptRepository receipts, ProductService products) {
        this.receipts = receipts;
        this.products = products;
    }

    @Transactional
    public void apply(StockAdjustmentRequested event) {
        if (event.getEventId() == null || event.getEventId().isBlank()) {
            throw new IllegalArgumentException("Missing stock adjustment eventId");
        }
        // Legacy records must not be mapped by the originating service's productId.
        // Their remediation/replay policy is a deployment decision, not a successful no-op.
        if (event.getSku() == null || event.getSku().isBlank()) {
            throw new IllegalArgumentException("Missing SKU for stock adjustment: " + event.getEventId());
        }
        if (event.getOperation() == null || event.getQuantity() <= 0) {
            throw new IllegalArgumentException("Stock operation and positive quantity are required");
        }
        String payload = payload(event);
        if (!receipts.claim(event.getEventId(), payload)) {
            if (!payload.equals(receipts.payload(event.getEventId()))) {
                throw new ConflictException("Stock eventId reused with a different payload");
            }
            return;
        }
        // Receipt, movement, stock and alert changes commit or roll back together.
        products.adjustStockBySku(event.getSku(), new StockAdjustmentRequest(
                StockOperation.valueOf(event.getOperation().name()),
                event.getQuantity(), "AI", event.getNote()));
    }

    private String payload(StockAdjustmentRequested event) {
        try {
            // Explicit ordered fields avoid dependence on Avro toString/schema ordering.
            // Include origin ID and timestamp for conflict detection, never for lookup.
            return PAYLOAD_MAPPER.writeValueAsString(java.util.Arrays.asList(
                    event.getProductId(), event.getSku(), event.getQuantity(),
                    event.getOperation().name(), event.getTimestamp(), event.getNote()));
        } catch (JsonProcessingException exception) {
            throw new IllegalStateException("Cannot serialize stock event payload", exception);
        }
    }
}
