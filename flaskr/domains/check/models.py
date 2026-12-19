from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Dict

from sqlalchemy import ColumnElement, DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import Float, Integer, and_, exists
from sqlalchemy.orm import Mapped, foreign, mapped_column, relationship

from flaskr.core.base.models import BaseModel, mapped_foreign_key
from flaskr.core.utils import to_iso, utc_now
from flaskr.domains.order.models import Order, OrderStatus

if TYPE_CHECKING:
    from flaskr.domains.product.models import Product
    from flaskr.domains.table.models import Table


class CheckStatus(Enum):
    OPEN = "open"
    PAID = "paid"
    CANCELLED = "cancelled"


class CheckProductSource(Enum):
    CHECK = "check"
    ORDER = "order"


def unbilled_order_condition() -> ColumnElement[bool]:
    # orders not cancelled and not yet billed by any check
    return and_(
        Order.status != OrderStatus.CANCELLED,
        ~exists().where(CheckProduct.order_id == Order.id),
    )


class Check(BaseModel):
    __tablename__ = "checks"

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
    total: Mapped[float] = mapped_column(Float, default=0.0)

    table_id: Mapped[int] = mapped_foreign_key("tables.id")
    table: Mapped["Table"] = relationship()

    products: Mapped[list["CheckProduct"]] = relationship(
        back_populates="check", cascade="all, delete-orphan"
    )
    # unbilled orders of the table; read-only
    orders: Mapped[list["Order"]] = relationship(
        primaryjoin=lambda: and_(
            foreign(Order.table_id) == Check.table_id, unbilled_order_condition()
        ),
        viewonly=True,
    )

    @property
    def serialize(self) -> Dict:
        return {
            "id": self.id,
            "table_id": self.table_id,
            "status": self.status.value,
            "created_at": to_iso(self.created_at),
            "closed_at": to_iso(self.closed_at),
            "total": self.total,
        }


class CheckProduct(BaseModel):
    __tablename__ = "check_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[CheckProductSource] = mapped_column(
        SQLEnum(CheckProductSource), nullable=False
    )

    check_id: Mapped[int] = mapped_foreign_key("checks.id")
    check: Mapped["Check"] = relationship(back_populates="products")
    product_id: Mapped[int] = mapped_foreign_key("product.id")
    product: Mapped["Product"] = relationship()
    order_id: Mapped[int | None] = mapped_foreign_key("orders.id", nullable=True)

    @property
    def serialize(self) -> Dict:
        return {
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else None,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "source": self.source.value,
            "order_id": self.order_id,
        }
