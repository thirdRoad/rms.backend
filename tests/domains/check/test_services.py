import pytest
from werkzeug.exceptions import BadRequest, Conflict, NotFound

from flaskr.core.extensions import db
from flaskr.domains.category.models import Category
from flaskr.domains.check.models import Check, CheckProductSource
from flaskr.domains.check.services import CheckService
from flaskr.domains.order.models import Order
from flaskr.domains.order_item.models import OrderItem
from flaskr.domains.product.models import Product
from flaskr.domains.role.models import Role
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.user.models import User
from tests.base import BaseTestCase


class TestCheckService(BaseTestCase):
    domain_class = CheckService
    domain: CheckService

    def setup_case(self):
        role = Role(name="admin")
        db.session.add(role)
        db.session.commit()
        user = User(
            username="efe",
            password="efe123",
            display_name="efe12",
            email="efe@gmail.com",
            role_id=role.id,
        )
        table = Table()
        category = Category(name="Drinks")
        db.session.add_all([user, table, category])
        db.session.commit()
        product = Product(name="Cola", price=40.0, stock=5, category_id=category.id)
        db.session.add(product)
        db.session.commit()

        self.user_id = user.id
        self.table_id = table.id
        self.product_id = product.id

    def seed_order(self, quantity: int = 2) -> int:
        order = Order(user_id=self.user_id, table_id=self.table_id)
        db.session.add(order)
        db.session.commit()
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=self.product_id,
                quantity=quantity,
                unit_price=1.0,
            )
        )
        db.session.commit()
        db.session.expire_all()
        return order.id

    # a check can only be opened on a table with unbilled orders
    def open_check(self, with_order: bool = True) -> int:
        if with_order:
            self.seed_order()
        return self.domain.create_new_check({"table_id": self.table_id})["id"]

    def test_create_new_check_occupies_table(self):
        with self.app.test_request_context():
            result = self.open_check()

        assert db.session.get(Check, result).table_id == self.table_id
        assert db.session.get(Table, self.table_id).status == TableStatus.OCCUPIED

    def test_create_new_check_with_open_check_raises_400(self):
        with self.app.test_request_context():
            self.open_check()
            with pytest.raises(BadRequest) as exc_info:
                self.open_check()

        assert (
            exc_info.value.description
            == f"Table {self.table_id} already has an open check"
        )

    def test_create_new_check_without_orders_raises_400(self):
        with self.app.test_request_context():
            with pytest.raises(BadRequest) as exc_info:
                self.open_check(with_order=False)

        assert exc_info.value.description == f"Table {self.table_id} has no orders"
        assert db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_get_by_id_returns_serialized_check(self):
        with self.app.test_request_context():
            check_id = self.open_check()
            result = self.domain.get_by_id(item_id=check_id)

        assert result["id"] == check_id
        assert result["status"] == "open"

    def test_add_product_uses_current_product_price(self):
        with self.app.test_request_context():
            check_id = self.open_check()
            result = self.domain.add_product(
                check_id, {"product_id": self.product_id, "quantity": 3}
            )

        assert result["products"][0]["unit_price"] == 40.0
        assert result["total"] == 200.0  # 3 added + 2 from the order

    def test_add_product_unknown_check_raises_404(self):
        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.add_product(
                    999, {"product_id": self.product_id, "quantity": 1}
                )

        assert exc_info.value.description == "Check not found: 999"

    def test_update_order_product_raises_409(self):
        with self.app.test_request_context():
            check_id = self.open_check()
            self.seed_order()
            with pytest.raises(Conflict):
                self.domain.update_product(check_id, self.product_id, quantity=1)

    def test_close_check_stores_order_products_and_total(self):
        with self.app.test_request_context():
            order_id = self.seed_order(quantity=2)
            check_id = self.open_check(with_order=False)
            result = self.domain.update_check_status(check_id, "paid")

        assert result["total"] == 80.0
        stored = db.session.get(Check, check_id).products
        assert [(p.source, p.order_id) for p in stored] == [
            (CheckProductSource.ORDER, order_id)
        ]
        assert db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_cancel_check_does_not_store_order_products(self):
        with self.app.test_request_context():
            check_id = self.open_check()
            self.seed_order()
            result = self.domain.update_check_status(check_id, "cancelled")

        assert result["total"] == 0.0
        assert result["products"] == []

    def test_order_given_before_check_is_opened_is_shown(self):
        with self.app.test_request_context():
            order_id = self.seed_order()
            check_id = self.open_check(with_order=False)
            result = self.domain.get_by_id(item_id=check_id)

        assert [p["order_id"] for p in result["products"]] == [order_id]
        assert result["total"] == 80.0

    def test_orders_of_paid_check_are_not_shown_on_next_check(self):
        with self.app.test_request_context():
            self.domain.update_check_status(self.open_check(), "paid")
            next_order_id = self.seed_order()
            db.session.expire_all()
            result = self.domain.get_by_id(item_id=self.open_check(with_order=False))

        assert [p["order_id"] for p in result["products"]] == [next_order_id]
