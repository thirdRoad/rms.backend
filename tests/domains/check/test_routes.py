from sqlalchemy import event

from flaskr.core.extensions import db
from flaskr.core.security import hash_password
from flaskr.domains.category.models import Category
from flaskr.domains.check.models import Check
from flaskr.domains.check.services import CheckService
from flaskr.domains.order.models import Order, OrderStatus
from flaskr.domains.order_item.models import OrderItem
from flaskr.domains.product.models import Product
from flaskr.domains.role.models import Role
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.user.models import User
from tests.base import BaseTestCase


class TestCheckAPI(BaseTestCase):
    domain_class = CheckService
    domain: CheckService

    def setup_case(self):
        admin_role = Role(name="admin")
        staff_role = Role(name="service_staff")
        kitchen_role = Role(name="kitchen_staff")
        db.session.add_all([admin_role, staff_role, kitchen_role])
        db.session.commit()

        users = [
            User(
                username="testadmin",
                password=hash_password("adminpass"),
                display_name="Admin",
                email="admin@test.com",
                role_id=admin_role.id,
            ),
            User(
                username="teststaff",
                password=hash_password("staffpass"),
                display_name="Staff",
                email="staff@test.com",
                role_id=staff_role.id,
            ),
            User(
                username="testkitchen",
                password=hash_password("kitchenpass"),
                display_name="Kitchen",
                email="kitchen@test.com",
                role_id=kitchen_role.id,
            ),
        ]
        db.session.add_all(users)
        db.session.commit()
        self.user_id = users[0].id

        self.table_id = self.seed_table()
        self.water_id = self.seed_product(name="Su", price=30.0)
        self.kofte_id = self.seed_product(name="Köfte", price=180.0)
        self.bread_id = self.seed_product(name="Ekmek", price=10.0)

    def get_auth_headers(
        self, username: str = "testadmin", password: str = "adminpass"
    ) -> dict:
        res = self.client.post(
            "/auth/login",
            json={"username": username, "password": password},
        )
        token = res.json["data"]["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def seed_table(self) -> int:
        table = Table()
        db.session.add(table)
        db.session.commit()
        return table.id

    def seed_product(self, name: str, price: float) -> int:
        category = Category(name=f"Cat for {name}")
        db.session.add(category)
        db.session.commit()

        product = Product(name=name, price=price, stock=10, category_id=category.id)
        db.session.add(product)
        db.session.commit()
        return product.id

    def seed_order(
        self, product_id: int, quantity: int, status=OrderStatus.PREPARATION
    ) -> int:
        order = Order(user_id=self.user_id, table_id=self.table_id, status=status)
        db.session.add(order)
        db.session.commit()
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product_id,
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
            self.seed_order(self.bread_id, quantity=1)
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )
        return res.json["data"]["id"]

    def add_product(self, check_id: int, product_id: int, quantity: int = 1):
        return self.client.post(
            f"/checks/{check_id}/products",
            json={"product_id": product_id, "quantity": quantity},
            headers=self.get_auth_headers(),
        )

    # POST /checks/
    def test_create_check_returns_201_and_occupies_table(self):
        order_id = self.seed_order(self.kofte_id, quantity=1)

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 201
        data = res.json["data"]
        assert data["status"] == "open"
        assert data["closed_at"] is None
        assert data["total"] == 180.0
        assert [p["order_id"] for p in data["products"]] == [order_id]
        assert db.session.get(Table, self.table_id).status == TableStatus.OCCUPIED

    def test_create_check_without_orders_returns_400(self):
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == f"Table {self.table_id} has no orders"
        assert db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_create_check_with_only_cancelled_orders_returns_400(self):
        self.seed_order(self.kofte_id, quantity=1, status=OrderStatus.CANCELLED)

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == f"Table {self.table_id} has no orders"

    def test_create_check_when_orders_are_already_paid_returns_400(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/close", headers=self.get_auth_headers())

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == f"Table {self.table_id} has no orders"

    def test_create_check_after_cancel_keeps_orders_on_table(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/cancel", headers=self.get_auth_headers())

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 201
        assert [p["product_id"] for p in res.json["data"]["products"]] == [
            self.bread_id
        ]

    def test_create_check_when_table_has_open_check_returns_400(self):
        self.open_check()

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == f"Table {self.table_id} already has an open check"

    def test_create_check_after_close_returns_201(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/close", headers=self.get_auth_headers())
        self.seed_order(self.kofte_id, quantity=1)

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 201
        assert res.json["data"]["id"] != check_id

    def test_create_check_unknown_table_returns_404(self):
        res = self.client.post(
            "/checks/", json={"table_id": 999}, headers=self.get_auth_headers()
        )

        assert res.status_code == 404
        assert res.json["message"] == "Table not found: 999"

    def test_create_check_without_table_id_returns_400(self):
        res = self.client.post("/checks/", json={}, headers=self.get_auth_headers())

        assert res.status_code == 400
        assert "table_id" in res.json["message"]

    def test_create_check_as_kitchen_staff_returns_403(self):
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 403

    def test_create_check_without_token_returns_401(self):
        res = self.client.post("/checks/", json={"table_id": self.table_id})

        assert res.status_code == 401

    # POST /checks/<id>/products
    def test_add_product_returns_201_with_products(self):
        check_id = self.open_check()

        res = self.add_product(check_id, self.water_id, quantity=2)

        assert res.status_code == 201
        data = res.json["data"]
        assert data["total"] == 70.0
        assert data["products"][0] == {
            "product_id": self.water_id,
            "product_name": "Su",
            "quantity": 2,
            "unit_price": 30.0,
            "source": "check",
            "order_id": None,
        }

    def test_add_same_product_increases_quantity(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id, quantity=2)

        res = self.add_product(check_id, self.water_id, quantity=1)

        check_products = [
            p for p in res.json["data"]["products"] if p["source"] == "check"
        ]
        assert [p["quantity"] for p in check_products] == [3]

    def test_add_product_with_zero_quantity_returns_400(self):
        check_id = self.open_check()

        res = self.add_product(check_id, self.water_id, quantity=0)

        assert res.status_code == 400
        assert res.json["message"] == {
            "quantity": ["Must be greater than or equal to 1."]
        }

    def test_add_unknown_product_returns_404(self):
        check_id = self.open_check()

        res = self.add_product(check_id, 999)

        assert res.status_code == 404
        assert res.json["message"] == "Product not found: 999"

    def test_add_product_to_unknown_check_returns_404(self):
        res = self.add_product(999, self.water_id)

        assert res.status_code == 404
        assert res.json["message"] == "Check not found: 999"

    def test_add_product_to_paid_check_returns_409(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/close", headers=self.get_auth_headers())

        res = self.add_product(check_id, self.water_id)

        assert res.status_code == 409
        assert res.json["message"] == f"Check {check_id} is already paid"

    # GET /checks/<id>
    def test_get_open_check_includes_live_order_products(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id, quantity=2)
        order_id = self.seed_order(self.kofte_id, quantity=2)

        res = self.client.get(f"/checks/{check_id}", headers=self.get_auth_headers())

        assert res.status_code == 200
        data = res.json["data"]
        assert data["total"] == 430.0
        assert data["products"][2] == {
            "product_id": self.kofte_id,
            "product_name": "Köfte",
            "quantity": 2,
            "unit_price": 180.0,
            "source": "order",
            "order_id": order_id,
        }

    def test_get_open_check_skips_cancelled_orders(self):
        check_id = self.open_check()
        self.seed_order(self.kofte_id, quantity=2, status=OrderStatus.CANCELLED)

        res = self.client.get(f"/checks/{check_id}", headers=self.get_auth_headers())

        assert [p["product_id"] for p in res.json["data"]["products"]] == [
            self.bread_id
        ]
        assert res.json["data"]["total"] == 10.0

    def test_get_check_as_kitchen_staff_returns_200(self):
        check_id = self.open_check()

        res = self.client.get(
            f"/checks/{check_id}",
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 200

    def test_get_unknown_check_returns_404(self):
        res = self.client.get("/checks/999", headers=self.get_auth_headers())

        assert res.status_code == 404

    # PATCH /checks/<id>/products/<product_id>
    def test_update_product_quantity_returns_200(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id, quantity=2)

        res = self.client.patch(
            f"/checks/{check_id}/products/{self.water_id}",
            json={"quantity": 5},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 200
        assert res.json["data"]["products"][0]["quantity"] == 5
        assert res.json["data"]["total"] == 160.0

    def test_update_product_with_zero_quantity_returns_400(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id)

        res = self.client.patch(
            f"/checks/{check_id}/products/{self.water_id}",
            json={"quantity": 0},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400

    def test_update_product_not_in_check_returns_404(self):
        check_id = self.open_check()

        res = self.client.patch(
            f"/checks/{check_id}/products/{self.water_id}",
            json={"quantity": 2},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 404
        assert (
            res.json["message"] == f"Product {self.water_id} is not in check {check_id}"
        )

    def test_update_order_product_returns_409(self):
        check_id = self.open_check()
        self.seed_order(self.kofte_id, quantity=2)

        res = self.client.patch(
            f"/checks/{check_id}/products/{self.kofte_id}",
            json={"quantity": 1},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 409
        assert res.json["message"] == (
            f"Product {self.kofte_id} comes from an order, update it via /orders"
        )

    def test_update_product_on_cancelled_check_returns_409(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id)
        self.client.post(f"/checks/{check_id}/cancel", headers=self.get_auth_headers())

        res = self.client.patch(
            f"/checks/{check_id}/products/{self.water_id}",
            json={"quantity": 2},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 409
        assert res.json["message"] == f"Check {check_id} is already cancelled"

    # DELETE /checks/<id>/products/<product_id>
    def test_delete_product_returns_204(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id)

        res = self.client.delete(
            f"/checks/{check_id}/products/{self.water_id}",
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 204
        assert db.session.get(Check, check_id).products == []

    def test_delete_order_product_returns_409(self):
        check_id = self.open_check()
        self.seed_order(self.kofte_id, quantity=1)

        res = self.client.delete(
            f"/checks/{check_id}/products/{self.kofte_id}",
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 409

    def test_delete_product_not_in_check_returns_404(self):
        check_id = self.open_check()

        res = self.client.delete(
            f"/checks/{check_id}/products/{self.water_id}",
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 404

    # POST /checks/<id>/close
    def test_close_check_snapshots_order_products(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id, quantity=2)
        self.seed_order(self.kofte_id, quantity=2)

        res = self.client.post(
            f"/checks/{check_id}/close", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        data = res.json["data"]
        assert data["status"] == "paid"
        assert data["closed_at"] is not None
        assert data["total"] == 430.0
        assert [p["source"] for p in data["products"]] == ["check", "order", "order"]
        assert db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_closed_check_ignores_later_price_changes(self):
        check_id = self.open_check()
        self.seed_order(self.kofte_id, quantity=1)
        self.client.post(f"/checks/{check_id}/close", headers=self.get_auth_headers())
        db.session.get(Product, self.kofte_id).price = 999.0
        db.session.commit()

        res = self.client.get(f"/checks/{check_id}", headers=self.get_auth_headers())

        assert res.json["data"]["total"] == 190.0
        kofte = next(
            p for p in res.json["data"]["products"] if p["product_id"] == self.kofte_id
        )
        assert kofte["unit_price"] == 180.0

    def test_closed_check_orders_do_not_move_to_next_check(self):
        first_id = self.open_check()
        self.seed_order(self.kofte_id, quantity=1)
        self.client.post(f"/checks/{first_id}/close", headers=self.get_auth_headers())

        second_id = self.open_check()
        res = self.client.get(f"/checks/{second_id}", headers=self.get_auth_headers())

        assert [p["product_id"] for p in res.json["data"]["products"]] == [
            self.bread_id
        ]

    def test_close_paid_check_returns_409(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/close", headers=self.get_auth_headers())

        res = self.client.post(
            f"/checks/{check_id}/close", headers=self.get_auth_headers()
        )

        assert res.status_code == 409
        assert res.json["message"] == f"Check {check_id} is already paid"

    def test_close_unknown_check_returns_404(self):
        res = self.client.post("/checks/999/close", headers=self.get_auth_headers())

        assert res.status_code == 404

    def test_close_as_kitchen_staff_returns_403(self):
        check_id = self.open_check()

        res = self.client.post(
            f"/checks/{check_id}/close",
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 403

    # POST /checks/<id>/cancel
    def test_cancel_check_returns_200_with_zero_total(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id, quantity=2)

        res = self.client.post(
            f"/checks/{check_id}/cancel", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        data = res.json["data"]
        assert data["status"] == "cancelled"
        assert data["total"] == 0.0
        assert len(data["products"]) == 1
        assert db.session.get(Table, self.table_id).status == TableStatus.AVAILABLE

    def test_cancel_cancelled_check_returns_409(self):
        check_id = self.open_check()
        self.client.post(f"/checks/{check_id}/cancel", headers=self.get_auth_headers())

        res = self.client.post(
            f"/checks/{check_id}/cancel", headers=self.get_auth_headers()
        )

        assert res.status_code == 409
        assert res.json["message"] == f"Check {check_id} is already cancelled"

    # GET /checks/
    def test_list_checks_returns_products(self):
        check_id = self.open_check()
        self.add_product(check_id, self.water_id)

        res = self.client.get("/checks/", headers=self.get_auth_headers())

        assert res.status_code == 200
        assert res.json["count"] == 1
        assert res.json["data"][0]["products"][0]["product_name"] == "Su"

    def test_list_checks_filters_by_table_and_status(self):
        first_id = self.open_check()
        self.client.post(f"/checks/{first_id}/close", headers=self.get_auth_headers())
        self.open_check()

        res = self.client.get(
            f"/checks/?table_id={self.table_id}&status=paid",
            headers=self.get_auth_headers(),
        )

        assert [c["id"] for c in res.json["data"]] == [first_id]

    def test_list_checks_filters_by_created_at(self):
        self.open_check()

        inside = self.client.get(
            "/checks/?created_from=2000-01-01T00:00:00Z",
            headers=self.get_auth_headers(),
        )
        outside = self.client.get(
            "/checks/?created_to=2000-01-01T00:00:00Z",
            headers=self.get_auth_headers(),
        )

        assert inside.json["count"] == 1
        assert outside.json["count"] == 0

    def test_list_checks_filters_by_closed_at(self):
        closed_id = self.open_check()
        self.client.post(f"/checks/{closed_id}/close", headers=self.get_auth_headers())
        self.open_check()

        res = self.client.get(
            "/checks/?closed_from=2000-01-01T00:00:00Z",
            headers=self.get_auth_headers(),
        )

        assert [c["id"] for c in res.json["data"]] == [closed_id]

    def test_list_checks_invalid_filters_returns_400(self):
        res = self.client.get(
            "/checks/?status=foo&created_from=abc", headers=self.get_auth_headers()
        )

        assert res.status_code == 400
        assert set(res.json["message"]) == {"status", "created_from"}

    def test_list_checks_sort_by_created_at_desc(self):
        first_id = self.open_check()
        self.client.post(f"/checks/{first_id}/close", headers=self.get_auth_headers())
        second_id = self.open_check()

        res = self.client.get(
            "/checks/?sort=-created_at", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert [c["id"] for c in res.json["data"]] == [second_id, first_id]

    def test_list_checks_query_count_does_not_grow_with_checks(self):
        headers = self.get_auth_headers()
        queries = []
        event.listen(db.engine, "before_cursor_execute", lambda *a: queries.append(1))

        def count_list_queries(table_count: int) -> int:
            for _ in range(table_count):
                self.table_id = self.seed_table()
                self.seed_order(self.kofte_id, quantity=1)
                self.seed_order(self.water_id, quantity=2)
                self.add_product(self.open_check(), self.water_id)
            db.session.expire_all()
            queries.clear()
            self.client.get("/checks/", headers=headers)
            return len(queries)

        assert count_list_queries(1) == count_list_queries(3)

    def test_get_check_query_count_does_not_grow_with_orders(self):
        headers = self.get_auth_headers()
        check_id = self.open_check()
        queries = []
        event.listen(db.engine, "before_cursor_execute", lambda *a: queries.append(1))

        def count_detail_queries(order_count: int) -> int:
            for _ in range(order_count):
                self.seed_order(self.kofte_id, quantity=1)
            db.session.expire_all()
            queries.clear()
            self.client.get(f"/checks/{check_id}", headers=headers)
            return len(queries)

        assert count_detail_queries(1) == count_detail_queries(3)

    def test_list_checks_sort_by_invalid_field_returns_400(self):
        res = self.client.get("/checks/?sort=total", headers=self.get_auth_headers())

        assert res.status_code == 400
