from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Dict

from sqlalchemy import DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import Integer, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, relationship

from flaskr.core.base.models import BaseModel, mapped_column, mapped_foreign_key
from flaskr.core.utils import to_iso, utc_now

if TYPE_CHECKING:
    from flaskr.domains.check.models import Check, CheckItem
    from flaskr.domains.product.models import Product
    from flaskr.domains.table.models import Table
    from flaskr.domains.user.models import User


class OrderStatus(Enum):
    PREPARATION = "preparation"
    DONE = "done"
    CANCELLED = "cancelled"


class Order(BaseModel):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[OrderStatus] = mapped_column(
        SQLEnum(OrderStatus),
        default=OrderStatus.PREPARATION,
        server_default=OrderStatus.PREPARATION.name,  # for existing rows (NOT NULL)
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    user_id: Mapped[int] = mapped_foreign_key("users.id")
    user: Mapped["User"] = relationship(back_populates="orders")
    table_id: Mapped[int] = mapped_foreign_key("tables.id")
    table: Mapped["Table"] = relationship(back_populates="orders")
    check_id: Mapped[int] = mapped_foreign_key("checks.id")
    check: Mapped["Check"] = relationship(back_populates="orders")

    # items are managed through this list; removed ones are deleted (delete-orphan)
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderItem.id",
    )

    @property
    def serialize(self) -> Dict:
        return {
            "id": self.id,
            "status": self.status.value if self.status else None,
            "created_at": to_iso(self.created_at),
            "table": {
                "id": self.table_id,
            },
            "user": {"id": self.user_id, "username": self.user.username},
            "items": [item.serialize for item in self.items],
        }

    @property
    def serialize_detail(self) -> Dict:
        return {
            **self.serialize,
            "user": self.user.serialize,
            "table": self.table.serialize,
        }


class OrderItem(BaseModel):
    __tablename__ = "order_items"
    __table_args__ = (  # a product appears once per order; quantity is increased
        UniqueConstraint(
            "order_id", "product_id", name="uq_order_items_order_id_product_id"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(  # price at order
        Numeric(10, 2), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    order_id: Mapped[int] = mapped_foreign_key("orders.id")
    order: Mapped["Order"] = relationship(back_populates="items")
    product_id: Mapped[int] = mapped_foreign_key("product.id")
    product: Mapped["Product"] = relationship(back_populates="order_items")
    # its lines on the check; deleted together with the order item
    check_items: Mapped[list["CheckItem"]] = relationship(
        back_populates="order_item", cascade="all"
    )

    @property
    def serialize(self) -> Dict:
        return {
            "order_id": self.order_id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else None,
            "quantity": self.quantity,
            "unit_price": float(self.unit_price),
            "created_at": to_iso(self.created_at),
        }
