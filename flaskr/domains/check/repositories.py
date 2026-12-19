from typing import Any, Dict, List, Optional

from sqlalchemy import Select, exists, select
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption

from flaskr.core.base.repositories import BaseRepository
from flaskr.core.extensions import db
from flaskr.domains.check.models import (
    Check,
    CheckProduct,
    CheckStatus,
    unbilled_order_condition,
)
from flaskr.domains.order.models import Order
from flaskr.domains.order_item.models import OrderItem


class CheckRepository(BaseRepository[Check]):
    model = Check

    # products and orders are read for every check; load them in bulk to avoid N+1
    @staticmethod
    def load_options() -> List[LoaderOption]:
        return [
            selectinload(Check.products).selectinload(CheckProduct.product),
            selectinload(Check.orders)
            .selectinload(Order.items)
            .selectinload(OrderItem.product),
        ]

    def build_query(
        self, filters: None | Dict[str, Any] = None, sort: None | List[str] = None
    ) -> Select:
        return super().build_query(filters, sort).options(*self.load_options())

    def get_by_id(self, item_id: int) -> Optional[Check]:
        return db.session.get(Check, item_id, options=self.load_options())

    def get_open_by_table(self, table_id: int) -> Optional[Check]:
        query = select(Check).filter_by(table_id=table_id, status=CheckStatus.OPEN)
        return db.session.scalars(query).first()

    def has_unbilled_orders(self, table_id: int) -> bool:
        query = select(
            exists().where(Order.table_id == table_id, unbilled_order_condition())
        )
        return bool(db.session.scalar(query))

    def delete_product(self, product: CheckProduct) -> bool:
        db.session.delete(product)
        db.session.commit()
        return True
