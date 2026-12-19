from typing import Any, Dict, List

from flask import abort

from flaskr.core.base.services import BaseService
from flaskr.core.errors import not_found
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
    domain = "Check"
    product_repo = ProductRepository()
    table_repo = TableRepository()

    def get_or_404(self, item_id: int) -> Check:
        check = self.repository.get_by_id(item_id=item_id)
        if check is None:
            not_found(self.domain, item_id)
        return check

    def get_by_id(self, item_id: int) -> Dict[str, Any]:
        return self.serialize_check(self.get_or_404(item_id))

    def list_items(
        self, filters: None | Dict[str, Any] = None, sort: None | List[str] = None
    ) -> List[Dict[str, Any]]:
        checks = self.repository.get_all(filters=filters, sort=sort)
        return [self.serialize_check(check) for check in checks]

    # live while the check is open; stored as check products when it is paid
    @staticmethod
    def get_order_products(check: Check) -> List[Dict[str, Any]]:
        return [
            {
                "product_id": item.product_id,
                "product_name": item.product.name if item.product else None,
                "quantity": item.quantity,
                "unit_price": item.product.price if item.product else item.unit_price,
                "source": CheckProductSource.ORDER.value,
                "order_id": order.id,
            }
            for order in check.orders
            for item in order.items
        ]

    def serialize_check(self, check: Check) -> Dict[str, Any]:
        response = check.serialize
        response["products"] = [product.serialize for product in check.products]
        if check.status == CheckStatus.OPEN:
            response["products"] += self.get_order_products(check)
            response["total"] = sum(
                (p["quantity"] * p["unit_price"] for p in response["products"]), 0.0
            )
        return response

    def get_open_check(self, check_id: int) -> Check:
        check = self.get_or_404(check_id)
        if check.status != CheckStatus.OPEN:
            abort(409, description=f"Check {check_id} is already {check.status.value}")
        return check

    # products of an open check are only the ones added directly
    def get_check_product(self, check: Check, product_id: int) -> CheckProduct:
        item = next((p for p in check.products if p.product_id == product_id), None)
        if item is None:
            order_products = self.get_order_products(check)
            if any(p["product_id"] == product_id for p in order_products):
                abort(
                    409,
                    description=f"Product {product_id} comes from an order, "
                    "update it via /orders",
                )
            abort(404, description=f"Product {product_id} is not in check {check.id}")
        return item

    def create_new_check(self, data: Dict[str, Any]) -> Dict[str, Any]:
        table = self.table_repo.get_by_id(data["table_id"])
        if table is None:
            not_found("Table", data["table_id"])
        if self.repository.get_open_by_table(table.id):
            abort(400, description=f"Table {table.id} already has an open check")
        if not self.repository.has_unbilled_orders(table.id):
            abort(400, description=f"Table {table.id} has no orders")

        check = self.repository.add(Check(table_id=table.id))
        self.table_repo.update(item_id=table.id, data={"status": TableStatus.OCCUPIED})
        return self.serialize_check(check)

    def add_product(self, check_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
        check = self.get_open_check(check_id)

        product = self.product_repo.get_by_id(data["product_id"])
        if product is None:
            not_found("Product", data["product_id"])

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
        return self.serialize_check(self.repository.add(check))

    def update_product(
        self, check_id: int, product_id: int, quantity: int
    ) -> Dict[str, Any]:
        check = self.get_open_check(check_id)
        self.get_check_product(check, product_id).quantity = quantity
        return self.serialize_check(self.repository.add(check))

    def delete_product(self, check_id: int, product_id: int) -> bool:
        check = self.get_open_check(check_id)
        return self.repository.delete_product(self.get_check_product(check, product_id))

    def update_check_status(self, check_id: int, status: str) -> Dict[str, Any]:
        check = self.get_open_check(check_id)

        new_status = CheckStatus(status)
        if new_status == CheckStatus.PAID:
            order_products = self.get_order_products(check)
            check.total = self.serialize_check(check)["total"]
            check.products += [
                CheckProduct(
                    product_id=p["product_id"],
                    quantity=p["quantity"],
                    unit_price=p["unit_price"],
                    source=CheckProductSource.ORDER,
                    order_id=p["order_id"],
                )
                for p in order_products
            ]
        check.status = new_status
        check.closed_at = utc_now()

        # commits the check changes together with the table status
        self.table_repo.update(
            item_id=check.table_id, data={"status": TableStatus.AVAILABLE}
        )
        return self.serialize_check(check)
