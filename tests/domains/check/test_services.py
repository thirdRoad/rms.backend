from typing import List, Tuple

import pytest
from sqlalchemy import select
from werkzeug.exceptions import BadRequest, Conflict, NotFound

from flaskr.domains.category.models import Category
from flaskr.domains.check.models import Check, CheckItem, CheckStatus
from flaskr.domains.check.services import CheckService
from flaskr.domains.order.models import Order, OrderItem
from flaskr.domains.order.services import OrderService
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
        self.db.session.add(role)
        self.db.session.commit()
        user = User(
            username="efe",
            password="efe123",
            display_name="efe12",
            email="efe@gmail.com",
            role_id=role.id,
        )
        table = Table()
        category = Category(name="Menu")
        self.db.session.add_all([user, table, category])
        self.db.session.commit()

        products = {
            "cola": Product(name="Kola", price=40.0, category_id=category.id),
            "kofte": Product(name="Köfte", price=110.0, category_id=category.id),
            "water": Product(name="Su", price=20.0, category_id=category.id),
        }
        self.db.session.add_all(products.values())
        self.db.session.commit()

        self.user_id = user.id
        self.table_id = table.id
        self.cola_id = products["cola"].id
        self.kofte_id = products["kofte"].id
        self.water_id = products["water"].id
        self.order_service = OrderService()

    # --- helpers ---

    def create_order(self, items: List[Tuple[int, int]], table_id: int = 0) -> int:
        with self.app.test_request_context():
            order = self.order_service.create_new_order(
                {
                    "user_id": self.user_id,
                    "table_id": table_id or self.table_id,
                    "items": [{"product_id": p, "quantity": q} for p, q in items],
                }
            )
        return order["id"]

    def cancel_order(self, order_id: int) -> None:
        with self.app.test_request_context():
            self.order_service.update_order_status(order_id, "cancelled")

    def open_check_id(self) -> int:
        query = select(Check).filter_by(table_id=self.table_id, status=CheckStatus.OPEN)
        return self.db.session.scalars(query).one().id

    def check_items(self, check_id: int) -> List[CheckItem]:
        self.db.session.expire_all()
        return self.db.session.get(Check, check_id).items

    def set_products(self, check_id: int, *products: Tuple[int, int]) -> dict:
        with self.app.test_request_context():
            return self.domain.update_products(
                check_id, [{"product_id": p, "quantity": q} for p, q in products]
            )

    def set_price(self, product_id: int, price: float) -> None:
        self.db.session.get(Product, product_id).price = price
        self.db.session.commit()

    # --- opening a check ---

    def test_create_new_check_opens_empty_check_and_occupies_table(self):
        with self.app.test_request_context():
            result = self.domain.create_new_check({"table_id": self.table_id})

        assert result["status"] == "open"
        assert result["table_id"] == self.table_id
        assert result["products"] == []
        assert result["total"] == 0.0
        assert result["cancelled"] == {"products": [], "orders": []}
        assert self.db.session.get(Table, self.table_id).status == TableStatus.OCCUPIED

    def test_create_new_check_when_table_has_open_check_raises_409(self):
        self.create_order([(self.cola_id, 1)])

        with self.app.test_request_context():
            with pytest.raises(Conflict) as exc_info:
                self.domain.create_new_check({"table_id": self.table_id})

        assert (
            exc_info.value.description
            == f"Table {self.table_id} already has an open check"
        )

    def test_create_new_check_unknown_table_raises_404(self):
        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.create_new_check({"table_id": 999})

        assert exc_info.value.description == "Table not found"

    # --- order items written to the check ---

    def test_order_creation_opens_check_and_writes_its_items(self):
        order_id = self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])

        items = self.check_items(self.open_check_id())
        assert [(i.product_id, i.quantity, i.unit_price) for i in items] == [
            (self.cola_id, 2, 40.0),
            (self.kofte_id, 1, 110.0),
        ]
        assert {i.order_item.order_id for i in items} == {order_id}
        assert self.db.session.get(Table, self.table_id).status == TableStatus.OCCUPIED

    def test_orders_of_a_table_go_to_the_same_open_check(self):
        self.create_order([(self.cola_id, 1)])
        check_id = self.open_check_id()
        self.create_order([(self.kofte_id, 1)])

        assert self.open_check_id() == check_id
        assert len(self.check_items(check_id)) == 2

    def test_order_after_paid_check_opens_a_new_check(self):
        self.create_order([(self.cola_id, 1)])
        first_id = self.open_check_id()
        with self.app.test_request_context():
            self.domain.update_check_status(first_id, "paid")

        self.create_order([(self.water_id, 1)])

        second_id = self.open_check_id()
        assert second_id != first_id
        assert [i.product_id for i in self.check_items(second_id)] == [self.water_id]

    def test_check_keeps_the_price_at_order_time(self):
        self.create_order([(self.cola_id, 2)])
        self.set_price(self.cola_id, 99.0)

        with self.app.test_request_context():
            result = self.domain.get_by_id(self.open_check_id())

        assert result["products"][0]["unit_price"] == 40.0
        assert result["total"] == 80.0

    # --- receipt ---

    def test_receipt_merges_same_product_with_latest_price(self):
        self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])
        self.set_price(self.cola_id, 45.0)
        self.create_order([(self.cola_id, 1)])

        with self.app.test_request_context():
            result = self.domain.get_by_id(self.open_check_id())

        assert result["products"] == [
            {
                "product_id": self.cola_id,
                "product_name": "Kola",
                "quantity": 3,
                "unit_price": 45.0,
                "line_total": 135.0,
            },
            {
                "product_id": self.kofte_id,
                "product_name": "Köfte",
                "quantity": 1,
                "unit_price": 110.0,
                "line_total": 110.0,
            },
        ]
        assert result["total"] == 245.0

    def test_receipt_rounds_to_two_decimals(self):
        self.set_price(self.water_id, 0.1)
        self.create_order([(self.water_id, 3)])

        with self.app.test_request_context():
            result = self.domain.get_by_id(self.open_check_id())

        assert result["products"][0]["line_total"] == 0.3
        assert result["total"] == 0.3

    def test_cancelled_order_is_kept_but_not_billed(self):
        self.create_order([(self.cola_id, 2)])
        cancelled_id = self.create_order([(self.kofte_id, 1)])
        self.cancel_order(cancelled_id)

        with self.app.test_request_context():
            result = self.domain.get_by_id(self.open_check_id())

        assert [p["product_id"] for p in result["products"]] == [self.cola_id]
        assert result["total"] == 80.0
        assert result["cancelled"]["products"] == [
            {
                "product_id": self.kofte_id,
                "product_name": "Köfte",
                "quantity": 1,
                "unit_price": 110.0,
                "line_total": 110.0,
            }
        ]
        cancelled_order = result["cancelled"]["orders"][0]
        assert cancelled_order["id"] == cancelled_id
        assert cancelled_order["status"] == "cancelled"
        assert cancelled_order["user"] == {"id": self.user_id, "username": "efe"}

    def test_deleting_an_order_removes_its_check_items(self):
        self.create_order([(self.cola_id, 2)])
        order_id = self.create_order([(self.kofte_id, 1)])

        with self.app.test_request_context():
            self.order_service.delete_item(order_id)

        assert [i.product_id for i in self.check_items(self.open_check_id())] == [
            self.cola_id
        ]

    # --- setting product quantities at the cash desk ---

    def test_increase_adds_a_cash_desk_item_with_current_price(self):
        self.create_order([(self.cola_id, 2)])
        self.set_price(self.cola_id, 45.0)

        self.set_products(self.open_check_id(), (self.cola_id, 3))

        items = self.check_items(self.open_check_id())
        assert [(i.quantity, i.unit_price, i.order_item_id) for i in items] == [
            (2, 40.0, items[0].order_item_id),
            (1, 45.0, None),
        ]

    def test_increase_reuses_the_cash_desk_item(self):
        check_id = self.create_check()
        self.set_products(check_id, (self.water_id, 1))
        self.set_products(check_id, (self.water_id, 4))

        items = self.check_items(check_id)
        assert [(i.product_id, i.quantity) for i in items] == [(self.water_id, 4)]

    def test_decrease_takes_cash_desk_items_first(self):
        self.create_order([(self.cola_id, 2)])
        check_id = self.open_check_id()
        self.set_products(check_id, (self.cola_id, 4))  # 2 from order + 2 cash desk

        self.set_products(check_id, (self.cola_id, 3))

        items = self.check_items(check_id)
        assert [(i.quantity, i.order_item_id is None) for i in items] == [
            (2, False),
            (1, True),
        ]

    def test_decrease_takes_the_newest_order_item_next_and_keeps_orders(self):
        first_order = self.create_order([(self.cola_id, 2)])
        second_order = self.create_order([(self.cola_id, 1)])
        check_id = self.open_check_id()

        self.set_products(check_id, (self.cola_id, 1))

        items = self.check_items(check_id)
        assert [(i.quantity, i.order_item.order_id) for i in items] == [
            (1, first_order)
        ]
        # the kitchen record is not touched
        ordered = self.db.session.scalars(select(OrderItem).order_by(OrderItem.id))
        assert [(o.order_id, o.quantity) for o in ordered] == [
            (first_order, 2),
            (second_order, 1),
        ]

    def test_zero_removes_the_product(self):
        self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])
        check_id = self.open_check_id()

        result = self.set_products(check_id, (self.cola_id, 0))

        assert [p["product_id"] for p in result["products"]] == [self.kofte_id]
        assert result["total"] == 110.0

    def test_only_given_products_change(self):
        self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])

        result = self.set_products(self.open_check_id(), (self.water_id, 2))

        assert [(p["product_id"], p["quantity"]) for p in result["products"]] == [
            (self.cola_id, 2),
            (self.kofte_id, 1),
            (self.water_id, 2),
        ]

    def test_cancelled_items_are_not_touched(self):
        order_id = self.create_order([(self.cola_id, 2)])
        self.cancel_order(order_id)

        result = self.set_products(self.open_check_id(), (self.cola_id, 1))

        assert result["products"][0]["quantity"] == 1
        assert result["cancelled"]["products"][0]["quantity"] == 2

    def test_update_products_duplicate_product_raises_400(self):
        check_id = self.create_check()

        with pytest.raises(BadRequest) as exc_info:
            self.set_products(check_id, (self.cola_id, 1), (self.cola_id, 2))

        assert (
            exc_info.value.description
            == f"Duplicate product_id in products: [{self.cola_id}]"
        )

    def test_update_products_unknown_product_raises_404(self):
        check_id = self.create_check()

        with pytest.raises(NotFound) as exc_info:
            self.set_products(check_id, (999, 1))

        assert exc_info.value.description == "Product not found: [999]"

    def test_update_products_unknown_check_raises_404(self):
        with pytest.raises(NotFound) as exc_info:
            self.set_products(999, (self.cola_id, 1))

        assert exc_info.value.description == "Check not found"

    def test_update_products_on_closed_check_raises_409(self):
        check_id = self.create_check()
        with self.app.test_request_context():
            self.domain.update_check_status(check_id, "paid")

        with pytest.raises(Conflict) as exc_info:
            self.set_products(check_id, (self.cola_id, 1))

        assert exc_info.value.description == "Check is already paid"

    # --- closing ---

    def test_paid_closes_check_and_frees_table(self):
        self.create_order([(self.cola_id, 2)])
        check_id = self.open_check_id()

        with self.app.test_request_context():
            result = self.domain.update_check_status(check_id, "paid")

        assert result["status"] == "paid"
        assert result["closed_at"] is not None
        assert result["total"] == 80.0
        assert self.db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_check_with_zero_total_can_be_paid(self):
        check_id = self.create_check()

        with self.app.test_request_context():
            result = self.domain.update_check_status(check_id, "paid")

        assert result["status"] == "paid"
        assert result["total"] == 0.0

    def test_cancelled_check_keeps_its_items(self):
        self.create_order([(self.cola_id, 2)])
        check_id = self.open_check_id()

        with self.app.test_request_context():
            result = self.domain.update_check_status(check_id, "cancelled")

        assert result["status"] == "cancelled"
        assert len(self.check_items(check_id)) == 1
        assert self.db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_closing_a_closed_check_raises_409(self):
        check_id = self.create_check()
        with self.app.test_request_context():
            self.domain.update_check_status(check_id, "cancelled")

            with pytest.raises(Conflict) as exc_info:
                self.domain.update_check_status(check_id, "paid")

        assert exc_info.value.description == "Check is already cancelled"

    # --- orders of a closed check ---

    def test_order_of_closed_check_cannot_be_changed(self):
        order_id = self.create_order([(self.cola_id, 2)])
        with self.app.test_request_context():
            self.domain.update_check_status(self.open_check_id(), "paid")

        changes = [
            lambda: self.order_service.update_order_status(order_id, "cancelled"),
            lambda: self.order_service.delete_item(order_id),
        ]
        expected = f"Order {order_id} belongs to a paid check"
        for change in changes:
            with self.app.test_request_context():
                with pytest.raises(Conflict) as exc_info:
                    change()
            assert exc_info.value.description == expected

    def test_cancelled_order_cannot_change_a_paid_check(self):
        self.create_order([(self.cola_id, 1)])
        cancelled_id = self.create_order([(self.kofte_id, 1)])
        self.cancel_order(cancelled_id)
        check_id = self.open_check_id()

        with self.app.test_request_context():
            self.domain.update_check_status(check_id, "paid")
            with pytest.raises(Conflict):
                self.order_service.update_order_status(cancelled_id, "preparation")

            assert self.domain.get_by_id(check_id)["total"] == 40.0

    def test_order_whose_products_left_the_paid_check_cannot_be_cancelled(self):
        order_id = self.create_order([(self.cola_id, 1)])
        check_id = self.open_check_id()
        self.set_products(check_id, (self.cola_id, 0))

        with self.app.test_request_context():
            self.domain.update_check_status(check_id, "paid")
            with pytest.raises(Conflict):
                self.order_service.update_order_status(order_id, "cancelled")

    def test_order_of_closed_check_can_still_move_between_kitchen_statuses(self):
        order_id = self.create_order([(self.cola_id, 2)])
        with self.app.test_request_context():
            self.domain.update_check_status(self.open_check_id(), "paid")
            result = self.order_service.update_order_status(order_id, "done")

        assert result["status"] == "done"

    # --- open check of a table ---

    def test_get_open_check_of_table_returns_receipt(self):
        self.create_order([(self.cola_id, 2)])

        with self.app.test_request_context():
            result = self.domain.get_open_check_of_table(self.table_id)

        assert result["id"] == self.open_check_id()
        assert result["total"] == 80.0

    def test_get_open_check_of_table_without_open_check_raises_404(self):
        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.get_open_check_of_table(self.table_id)

        assert exc_info.value.description == f"Table {self.table_id} has no open check"

    def create_check(self) -> int:
        with self.app.test_request_context():
            return self.domain.create_new_check({"table_id": self.table_id})["id"]

    # --- moving a table's check ---

    def new_table(self, status: TableStatus = TableStatus.AVAILABLE) -> int:
        table = Table(status=status)
        self.db.session.add(table)
        self.db.session.commit()
        return table.id

    def move(self, table_id: int, target_table_id: int) -> dict:
        with self.app.test_request_context():
            return self.domain.move_to_table(table_id, target_table_id)

    def test_move_to_table_moves_check_and_its_orders(self):
        first_id = self.create_order([(self.cola_id, 2)])
        second_id = self.create_order([(self.kofte_id, 1)])
        check_id = self.open_check_id()
        target_id = self.new_table()

        result = self.move(self.table_id, target_id)

        assert result["id"] == check_id
        assert result["table_id"] == target_id
        assert result["total"] == 190.0
        self.db.session.expire_all()
        assert self.db.session.get(Check, check_id).table_id == target_id
        for order_id in (first_id, second_id):
            assert self.db.session.get(Order, order_id).table_id == target_id

    def test_move_to_table_frees_source_and_occupies_target(self):
        self.create_order([(self.cola_id, 1)])
        target_id = self.new_table(status=TableStatus.RESERVED)

        self.move(self.table_id, target_id)

        self.db.session.expire_all()
        assert self.db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE
        assert self.db.session.get(Table, target_id).status == TableStatus.OCCUPIED

    def test_move_to_table_keeps_closed_checks_and_their_orders(self):
        paid_order_id = self.create_order([(self.cola_id, 1)])
        paid_check_id = self.open_check_id()
        with self.app.test_request_context():
            self.domain.update_check_status(paid_check_id, "paid")
        open_order_id = self.create_order([(self.kofte_id, 1)])
        target_id = self.new_table()

        self.move(self.table_id, target_id)

        self.db.session.expire_all()
        assert self.db.session.get(Check, paid_check_id).table_id == self.table_id
        assert self.db.session.get(Order, paid_order_id).table_id == self.table_id
        assert self.db.session.get(Order, open_order_id).table_id == target_id

    def test_move_to_table_moves_cancelled_order_and_cash_desk_items(self):
        cancelled_id = self.create_order([(self.kofte_id, 1)])
        self.cancel_order(cancelled_id)
        self.set_products(self.open_check_id(), (self.water_id, 2))
        target_id = self.new_table()

        result = self.move(self.table_id, target_id)

        assert [p["product_id"] for p in result["products"]] == [self.water_id]
        assert [o["id"] for o in result["cancelled"]["orders"]] == [cancelled_id]
        self.db.session.expire_all()
        assert self.db.session.get(Order, cancelled_id).table_id == target_id

    def test_move_to_table_moves_order_whose_products_left_the_check(self):
        order_id = self.create_order([(self.cola_id, 1)])
        self.create_order([(self.kofte_id, 1)])
        self.set_products(self.open_check_id(), (self.cola_id, 0))
        target_id = self.new_table()

        self.move(self.table_id, target_id)

        self.db.session.expire_all()
        assert self.db.session.get(Order, order_id).table_id == target_id

    def test_move_to_table_twice_does_not_take_target_history(self):
        target_id = self.new_table()
        old_order_id = self.create_order([(self.water_id, 1)], table_id=target_id)
        with self.app.test_request_context():
            old_check = self.domain.get_open_check_of_table(target_id)
            self.domain.update_check_status(old_check["id"], "paid")
        moved_order_id = self.create_order([(self.cola_id, 1)])
        third_id = self.new_table()

        self.move(self.table_id, target_id)
        self.move(target_id, third_id)

        self.db.session.expire_all()
        assert self.db.session.get(Order, moved_order_id).table_id == third_id
        assert self.db.session.get(Order, old_order_id).table_id == target_id

    def test_new_order_after_move_goes_to_moved_check(self):
        self.create_order([(self.cola_id, 1)])
        check_id = self.open_check_id()
        target_id = self.new_table()
        self.move(self.table_id, target_id)

        self.create_order([(self.kofte_id, 1)], table_id=target_id)

        products = {item.product_id for item in self.check_items(check_id)}
        assert products == {self.cola_id, self.kofte_id}

    def test_move_to_table_same_table_raises_400(self):
        self.create_order([(self.cola_id, 1)])

        with self.app.test_request_context():
            with pytest.raises(BadRequest) as exc_info:
                self.domain.move_to_table(self.table_id, self.table_id)

        assert exc_info.value.description == "Target table must be a different table"

    def test_move_to_table_without_open_check_raises_404(self):
        target_id = self.new_table()

        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.move_to_table(self.table_id, target_id)

        assert exc_info.value.description == f"Table {self.table_id} has no open check"

    def test_move_to_unknown_table_raises_404(self):
        self.create_order([(self.cola_id, 1)])

        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.move_to_table(self.table_id, 999)

        assert exc_info.value.description == "Table not found"

    def test_move_to_table_with_open_check_raises_409(self):
        self.create_order([(self.cola_id, 1)])
        target_id = self.new_table()
        self.create_order([(self.kofte_id, 1)], table_id=target_id)

        with self.app.test_request_context():
            with pytest.raises(Conflict) as exc_info:
                self.domain.move_to_table(self.table_id, target_id)

        assert (
            exc_info.value.description == f"Table {target_id} already has an open check"
        )
