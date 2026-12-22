from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Dict

from sqlalchemy import DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from flaskr.core.base.models import BaseModel, mapped_foreign_key
from flaskr.core.utils import to_iso, utc_now

if TYPE_CHECKING:
    from flaskr.domains.category.models import Category
    from flaskr.domains.check.models import CheckItem
    from flaskr.domains.order.models import OrderItem


class Product(BaseModel):
    __tablename__ = "product"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    stock: Mapped[int | None] = mapped_column(Integer, default=None, nullable=True)

    category_id: Mapped[int] = mapped_foreign_key("category.id")
    category: Mapped["Category"] = relationship(back_populates="products")

    order_items: Mapped[list["OrderItem"]] = relationship(back_populates="product")
    check_items: Mapped[list["CheckItem"]] = relationship(back_populates="product")

    @property
    def serialize(self) -> Dict:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": to_iso(self.created_at),
            "price": float(self.price),
            "stock": self.stock,
        }

    @property
    def serialize_detail(self) -> Dict:
        return {
            **self.serialize,
            "category": {"id": self.category.id, "name": self.category.name},
        }
