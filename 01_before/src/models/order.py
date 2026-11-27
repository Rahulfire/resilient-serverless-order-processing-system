"""
Order model for the BEFORE version.

Represents a customer order. No idempotency or duplicate-prevention
logic is included here — that is a deliberate weakness of this version.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid


@dataclass
class Order:
    customer_id: str
    product_id: str
    quantity: int
    amount: float
    order_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "CREATED"
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "customer_id": self.customer_id,
            "product_id": self.product_id,
            "quantity": self.quantity,
            "amount": self.amount,
            "status": self.status,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Order":
        return cls(
            order_id=data.get("order_id", str(uuid.uuid4())),
            customer_id=data["customer_id"],
            product_id=data["product_id"],
            quantity=int(data["quantity"]),
            amount=float(data["amount"]),
            status=data.get("status", "CREATED"),
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
        )
