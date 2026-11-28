package org.sunnydineva.inventory.events;

import jakarta.persistence.EntityManager;
import org.springframework.stereotype.Repository;

@Repository
public class StockEventReceiptRepository {
    private final EntityManager entityManager;

    public StockEventReceiptRepository(EntityManager entityManager) {
        this.entityManager = entityManager;
    }

    public boolean claim(String eventId, String payload) {
        // PostgreSQL waits for concurrent claimants. Unlike catching a unique-key
        // violation, ON CONFLICT leaves the current transaction usable.
        return entityManager.createNativeQuery("""
                INSERT INTO stock_event_receipts (event_id, payload)
                VALUES (:eventId, :payload) ON CONFLICT (event_id) DO NOTHING
                """)
                .setParameter("eventId", eventId)
                .setParameter("payload", payload)
                .executeUpdate() == 1;
    }

    public String payload(String eventId) {
        return (String) entityManager.createNativeQuery(
                "SELECT payload FROM stock_event_receipts WHERE event_id = :eventId")
                .setParameter("eventId", eventId).getSingleResult();
    }
}
