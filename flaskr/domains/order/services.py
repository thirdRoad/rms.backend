from typing import Any, Dict, List

from flask import abort

from flaskr.core.base.services import BaseService
from flaskr.core.errors import not_found
from flaskr.domains.check.services import CheckService
from flaskr.domains.order.models import Order, OrderItem, OrderStatus
from flaskr.domains.order.repositories import OrderRepository
from flaskr.domains.product.models import Product
from flaskr.domains.product.repositories import ProductRepository
from flaskr.domains.table.repositories import TableRepository
from flaskr.domains.user.repositories import UserRepository


class OrderService(BaseService):
    repository: OrderRepository
    repository = OrderRepository()
    domain = "Order"
    product_repo = ProductRepository()
    table_repo = TableRepository()
    user_repo = UserRepository()
    check_service = CheckService()

    def update_order_status(self, order_id: int, status: str) -> Dict[str, Any]:
        order = self.get_or_404(order_id)

        new_status = OrderStatus(status)
        if order.status == new_status:
            abort(409, description=f"Order is already {new_status.value}")
        if new_status == OrderStatus.CANCELLED:
            self.check_service.ensure_order_check_open(order)

        self.repository.update(item_id=order_id, data={"status": new_status})
        return self.get_by_id(item_id=order_id)

    # validates the item list and returns its products by id
    def get_products(self, items: List[Dict[str, Any]]) -> Dict[int, Product]:
        product_ids = [item["product_id"] for item in items]

        duplicates = sorted({pid for pid in product_ids if product_ids.count(pid) > 1})
        if duplicates:
            abort(400, description=f"Duplicate product_id in items: {duplicates}")

        products = {pid: self.product_repo.get_by_id(pid) for pid in product_ids}
        missing = [pid for pid, product in products.items() if product is None]
        if missing:
            not_found("Product", missing)
        return products

    def get_order_items(self, order_id: int) -> List[Dict[str, Any]]:
        order = self.get_or_404(order_id)
        return [item.serialize for item in order.items]  # empty order -> []

    def create_new_order(self, data: Dict[str, Any]) -> Dict[str, Any]:

        if self.user_repo.get_by_id(data["user_id"]) is None:
            not_found("User")

        table = self.table_repo.get_by_id(data["table_id"])
        if table is None:
            not_found("Table")

        products = self.get_products(data["items"])

        order = Order(
            user_id=data["user_id"],
            table_id=data["table_id"],
            items=[
                OrderItem(
                    product_id=item["product_id"],
                    quantity=item["quantity"],
                    unit_price=products[item["product_id"]].price,
                )
                for item in data["items"]
            ],
        )
        # the items are written to the table's open check in the same commit
        self.check_service.add_order(table=table, order=order)
        return self.repository.add(order).serialize

    # body is the final item list: update existing, add new, remove the missing ones
    def update_order_items(
        self, order_id: int, items: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        order = self.get_or_404(order_id)
        self.check_service.ensure_order_check_open(order)
        products = self.get_products(items)

        existing = {item.product_id: item for item in order.items}
        new_items = []
        for item in items:
            order_item = existing.get(item["product_id"]) or OrderItem(
                product_id=item["product_id"],
                unit_price=products[item["product_id"]].price,
            )
            order_item.quantity = item["quantity"]
            new_items.append(order_item)

        self.repository.update(item_id=order_id, data={"items": new_items})
        return self.get_order_items(order_id=order_id)

    def delete_order_products(self, item_id: int) -> bool:
        order = self.get_or_404(item_id)
        self.check_service.ensure_order_check_open(order)
        return self.repository.update(item_id=item_id, data={"items": []})

    def delete_item(self, item_id: int) -> bool:
        order = self.get_or_404(item_id)
        self.check_service.ensure_order_check_open(order)
        return self.repository.delete(item_id=item_id)
