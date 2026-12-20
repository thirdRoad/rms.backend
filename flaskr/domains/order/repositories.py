from typing import Any, Dict, List

from sqlalchemy import Select
from sqlalchemy.orm import selectinload
from typing_extensions import override

from flaskr.core.base.repositories import BaseRepository
from flaskr.domains.order.models import Order, OrderItem


class OrderRepository(BaseRepository[Order]):
    model = Order

    @override
    def build_query(
        self, filters: None | Dict[str, Any] = None, sort: None | List[str] = None
    ) -> Select:
        # eager-load what Order.serialize touches, avoiding N+1 on list
        return (
            super()
            .build_query(filters, sort)
            .options(
                selectinload(Order.user),
                selectinload(Order.items).selectinload(OrderItem.product),
            )
        )
