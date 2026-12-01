from typing import Any, Dict

from flask import abort

from flaskr.core.base.services import BaseService
from flaskr.core.utils import utc_now
from flaskr.domains.check.models import (
    Check,
    CheckProduct,
    CheckProductSource,
    CheckStatus,
)
from flaskr.domains.check.repositories import CheckRepository
from flaskr.domains.product.repositories import ProductRepository
from flaskr.domains.table.models import TableStatus
from flaskr.domains.table.repositories import TableRepository


class CheckService(BaseService):
    repository: CheckRepository
    repository = CheckRepository()
    product_repo = ProductRepository()
    table_repo = TableRepository()

    def get_open_check(self, check_id: int) -> Check:
        check = self.repository.get_by_id(check_id)
        if check is None:
            abort(404, description="Check not found")
        if check.status != CheckStatus.OPEN:
            abort(409, description=f"Check is already {check.status.value}")
        return check

    # products of an open check are only the ones added directly
    def get_check_product(self, check: Check, product_id: int) -> CheckProduct:
        item = next((p for p in check.products if p.product_id == product_id), None)
        if item is None:
            if any(p["product_id"] == product_id for p in check.order_products):
                abort(409, description="Order items must be updated via /orders")
            abort(404, description="Product is not in this check")
        return item

    def create_new_check(self, data: Dict[str, Any]) -> Dict[str, Any]:
        table = self.table_repo.get_by_id(data["table_id"])
        if table is None:
            abort(404, description="Table not found")
        if self.repository.get_open_by_table(table.id):
            abort(400, description="Table already has an open check")

        check = self.repository.add(Check(table_id=table.id))
        self.table_repo.update(item_id=table.id, data={"status": TableStatus.OCCUPIED})
        return check.serialize

    def add_product(self, check_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        check = self.get_open_check(check_id)

        product = self.product_repo.get_by_id(data["product_id"])
        if product is None:
            abort(404, description="Product not found")

        item = next((p for p in check.products if p.product_id == product.id), None)
        if item:
            item.quantity += data["quantity"]
        else:
            check.products.append(
                CheckProduct(
                    product_id=product.id,
                    quantity=data["quantity"],
                    unit_price=product.price,
                    source=CheckProductSource.CHECK,
                )
            )
        return self.repository.add(check).serialize

    def update_product(
        self, check_id: int, product_id: int, quantity: int
    ) -> Dict[str, Any]:
        check = self.get_open_check(check_id)
        self.get_check_product(check, product_id).quantity = quantity
        return self.repository.add(check).serialize

    def delete_product(self, check_id: int, product_id: int) -> bool:
        check = self.get_open_check(check_id)
        check.products.remove(self.get_check_product(check, product_id))
        self.repository.add(check)
        return True

    def update_check_status(self, check_id: int, status: str) -> Dict[str, Any]:
        check = self.get_open_check(check_id)

        new_status = CheckStatus(status)
        if new_status == CheckStatus.PAID:
            check.total = check.serialize["total"]  # before the snapshot is added
            check.products += [
                CheckProduct(
                    product_id=p["product_id"],
                    quantity=p["quantity"],
                    unit_price=p["unit_price"],
                    source=CheckProductSource.ORDER,
                    order_id=p["order_id"],
                )
                for p in check.order_products
            ]
        check.status = new_status
        check.closed_at = utc_now()

        # commits the check changes together with the table status
        self.table_repo.update(
            item_id=check.table_id, data={"status": TableStatus.AVAILABLE}
        )
        return check.serialize
