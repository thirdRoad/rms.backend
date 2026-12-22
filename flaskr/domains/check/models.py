from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Dict, List

from sqlalchemy import DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import ForeignKey, Index, Integer, Numeric, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from flaskr.core.base.models import BaseModel, mapped_foreign_key
from flaskr.core.utils import to_iso, utc_now
from flaskr.domains.order.models import OrderStatus

if TYPE_CHECKING:
    from flaskr.domains.order.models import Order, OrderItem
    from flaskr.domains.product.models import Product
    from flaskr.domains.table.models import Table


class CheckStatus(Enum):
    OPEN = "open"
    PAID = "paid"
    CANCELLED = "cancelled"


class Check(BaseModel):
    __tablename__ = "checks"
    __table_args__ = (  # at most one open check per table
        Index(
            "uq_checks_open_table_id",
            "table_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
            sqlite_where=text("status = 'OPEN'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[CheckStatus] = mapped_column(
        SQLEnum(CheckStatus), default=CheckStatus.OPEN, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    table_id: Mapped[int] = mapped_foreign_key("tables.id")
    table: Mapped["Table"] = relationship(back_populates="checks")
    orders: Mapped[list["Order"]] = relationship(back_populates="check")

    # removed items are deleted (delete-orphan)
    items: Mapped[list["CheckItem"]] = relationship(
        back_populates="check",
        cascade="all, delete-orphan",
        order_by="CheckItem.id",
    )

    @staticmethod
    def merge_by_product(items: List["CheckItem"]) -> List[Dict]:
        # receipt lines: one per product, priced with the latest line's unit price
        lines: Dict[int, Dict] = {}
        for item in sorted(items, key=lambda i: i.id):
            line = lines.setdefault(
                item.product_id,
                {
                    "product_id": item.product_id,
                    "product_name": item.product.name if item.product else None,
                    "quantity": 0,
                },
            )
            line["quantity"] += item.quantity
            line["unit_price"] = item.unit_price
        for line in lines.values():
            line["line_total"] = line["quantity"] * line["unit_price"]
        return list(lines.values())

    @staticmethod
    def serialize_lines(lines: List[Dict]) -> List[Dict]:
        return [
            {
                **line,
                "unit_price": float(line["unit_price"]),
                "line_total": float(line["line_total"]),
            }
            for line in lines
        ]

    @property
    def billable_items(self) -> List["CheckItem"]:
        return [item for item in self.items if not item.is_cancelled]

    @property
    def cancelled_items(self) -> List["CheckItem"]:
        return [item for item in self.items if item.is_cancelled]

    @property
    def products(self) -> List[Dict]:
        return self.merge_by_product(self.billable_items)

    @property
    def total(self) -> Decimal:
        return sum((line["line_total"] for line in self.products), Decimal(0))

    @property
    def cancelled_orders(self) -> List["Order"]:
        orders = {item.order_item.order for item in self.cancelled_items}
        return sorted(orders, key=lambda order: order.id)

    @property
    def serialize(self) -> Dict:
        return {
            "id": self.id,
            "table_id": self.table_id,
            "status": self.status.value,
            "created_at": to_iso(self.created_at),
            "closed_at": to_iso(self.closed_at),
            "total": float(self.total),
        }

    @property
    def serialize_detail(self) -> Dict:
        return {
            **self.serialize,
            "products": self.serialize_lines(self.products),
            "cancelled": {
                "products": self.serialize_lines(
                    self.merge_by_product(self.cancelled_items)
                ),
                "orders": [
                    {
                        "id": order.id,
                        "status": order.status.value,
                        "created_at": to_iso(order.created_at),
                        "user": {"id": order.user_id, "username": order.user.username},
                    }
                    for order in self.cancelled_orders
                ],
            },
        }


class CheckItem(BaseModel):
    __tablename__ = "check_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    check_id: Mapped[int] = mapped_foreign_key("checks.id")
    check: Mapped["Check"] = relationship(back_populates="items")
    product_id: Mapped[int] = mapped_foreign_key("product.id")
    product: Mapped["Product"] = relationship(back_populates="check_items")
    # set when the item comes from an order; empty when added at the cash desk
    order_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), nullable=True
    )
    order_item: Mapped["OrderItem | None"] = relationship(back_populates="check_items")

    @property
    def is_from_order(self) -> bool:
        return self.order_item_id is not None

    @property
    def is_cancelled(self) -> bool:  # its order was cancelled; kept, not billed
        return (
            self.order_item is not None
            and self.order_item.order.status == OrderStatus.CANCELLED
        )
