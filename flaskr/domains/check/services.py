from typing import Any, Dict, List

from flask import abort

from flaskr.core.base.services import BaseService
from flaskr.core.errors import not_found
from flaskr.core.utils import utc_now
from flaskr.domains.check.models import Check, CheckItem, CheckStatus
from flaskr.domains.check.repositories import CheckRepository
from flaskr.domains.order.models import Order
from flaskr.domains.product.models import Product
from flaskr.domains.product.repositories import ProductRepository
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.table.repositories import TableRepository


class CheckService(BaseService):
    repository: CheckRepository
    repository = CheckRepository()
    domain = "Check"
    product_repo = ProductRepository()
    table_repo = TableRepository()

    def get_table_or_404(self, table_id: int) -> Table:
        table = self.table_repo.get_by_id(table_id)
        if table is None:
            not_found("Table")
        return table

    def get_open_check(self, check_id: int) -> Check:
        check = self.get_or_404(check_id)
        if check.status != CheckStatus.OPEN:
            abort(409, description=f"Check is already {check.status.value}")
        return check

    def get_open_check_of_table_or_404(self, table_id: int) -> Check:
        check = self.repository.get_open_by_table(table_id)
        if check is None:
            abort(404, description=f"Table {table_id} has no open check")
        return check

    def get_open_check_of_table(self, table_id: int) -> Dict[str, Any]:
        self.get_table_or_404(table_id)
        return self.get_open_check_of_table_or_404(table_id).serialize_detail

    # not committed: saved together with what the caller adds to it
    def get_or_open_check(self, table: Table) -> Check:
        check = self.repository.get_open_by_table(table.id)
        if check is None:
            check = Check(table=table)
            table.set_status(TableStatus.OCCUPIED)
        return check

    def create_new_check(self, data: Dict[str, Any]) -> Dict[str, Any]:
        table = self.get_table_or_404(data["table_id"])
        if self.repository.get_open_by_table(table.id):
            abort(409, description=f"Table {table.id} already has an open check")

        check = self.repository.add(self.get_or_open_check(table))
        return check.serialize_detail

    # called on order creation; the order's items become lines of the open check
    def add_order(self, table: Table, order: Order) -> None:
        check = self.get_or_open_check(table)
        for order_item in order.items:
            check.items.append(
                CheckItem(
                    product_id=order_item.product_id,
                    quantity=order_item.quantity,
                    unit_price=order_item.unit_price,
                    order_item=order_item,
                )
            )

    # an order of a paid or cancelled check must not change the closed receipt
    @staticmethod
    def ensure_order_check_open(order: Order) -> None:
        for order_item in order.items:
            for check_item in order_item.check_items:
                if check_item.check.status != CheckStatus.OPEN:
                    abort(
                        409,
                        description=f"Order {order.id} belongs to a "
                        f"{check_item.check.status.value} check",
                    )

    def get_products(self, product_ids: List[int]) -> Dict[int, Product]:
        duplicates = sorted({pid for pid in product_ids if product_ids.count(pid) > 1})
        if duplicates:
            abort(400, description=f"Duplicate product_id in products: {duplicates}")

        products = {pid: self.product_repo.get_by_id(pid) for pid in product_ids}
        missing = [pid for pid, product in products.items() if product is None]
        if missing:
            not_found("Product", missing)
        return products

    @staticmethod
    def set_product_quantity(check: Check, product: Product, quantity: int) -> None:
        items = [item for item in check.billable_items if item.product_id == product.id]
        diff = quantity - sum(item.quantity for item in items)

        if diff > 0:  # added at the cash desk
            item = next((i for i in items if not i.is_from_order), None)
            if item is None:
                check.items.append(
                    CheckItem(
                        product_id=product.id, quantity=diff, unit_price=product.price
                    )
                )
            else:
                item.quantity += diff
            return

        # removed: cash desk items first, then the newest order items
        remaining = -diff
        for item in sorted(items, key=lambda i: (i.is_from_order, -i.id)):
            if remaining == 0:
                break
            taken = min(item.quantity, remaining)
            item.quantity -= taken
            remaining -= taken
            if item.quantity == 0:
                check.items.remove(item)  # delete-orphan

    # sets the final quantity of each given product; the others are not touched
    def update_products(
        self, check_id: int, products: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        check = self.get_open_check(check_id)
        found = self.get_products([p["product_id"] for p in products])

        for p in products:
            self.set_product_quantity(check, found[p["product_id"]], p["quantity"])

        self.repository.add(check)
        return self.get_by_id(item_id=check_id)

    # the open check and the orders on it move as they are; closed checks stay
    def move_to_table(self, table_id: int, target_table_id: int) -> Dict[str, Any]:
        if table_id == target_table_id:
            abort(400, description="Target table must be a different table")
        source = self.get_table_or_404(table_id)
        target = self.get_table_or_404(target_table_id)
        check = self.get_open_check_of_table_or_404(source.id)
        if self.repository.get_open_by_table(target.id):
            abort(409, description=f"Table {target.id} already has an open check")

        check.table = target
        for order in {i.order_item.order for i in check.items if i.is_from_order}:
            order.table = target
        source.set_status(TableStatus.AVAILABLE)
        target.set_status(TableStatus.OCCUPIED)

        self.repository.add(check)  # check, orders and tables in one commit
        return self.get_by_id(item_id=check.id)

    def update_check_status(self, check_id: int, status: str) -> Dict[str, Any]:
        check = self.get_open_check(check_id)

        check.status = CheckStatus(status)
        check.closed_at = utc_now()
        check.table.set_status(TableStatus.AVAILABLE)

        self.repository.add(check)  # check and table in one commit
        return self.get_by_id(item_id=check_id)
