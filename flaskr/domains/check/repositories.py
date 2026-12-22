from typing import Any, Dict, List

from sqlalchemy import Select, select
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption
from typing_extensions import override

from flaskr.core.base.repositories import BaseRepository
from flaskr.core.extensions import db
from flaskr.domains.check.models import Check, CheckItem, CheckStatus
from flaskr.domains.order.models import Order, OrderItem


class CheckRepository(BaseRepository[Check]):
    model = Check

    # total and receipt read every item with its product and order; load in bulk
    @staticmethod
    def load_options() -> List[LoaderOption]:
        return [
            selectinload(Check.items).options(
                selectinload(CheckItem.product),
                selectinload(CheckItem.order_item)
                .selectinload(OrderItem.order)
                .selectinload(Order.user),
            )
        ]

    @override
    def build_query(
        self, filters: None | Dict[str, Any] = None, sort: None | List[str] = None
    ) -> Select:
        return super().build_query(filters, sort).options(*self.load_options())

    @override
    def get_by_id(self, item_id: int) -> None | Check:
        return db.session.get(Check, item_id, options=self.load_options())

    def get_open_by_table(self, table_id: int) -> None | Check:
        query = (
            select(Check)
            .filter_by(table_id=table_id, status=CheckStatus.OPEN)
            .options(*self.load_options())
        )
        return db.session.scalars(query).one_or_none()
