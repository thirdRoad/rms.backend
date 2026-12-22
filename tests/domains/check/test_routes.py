from datetime import UTC, datetime
from typing import List, Tuple

from sqlalchemy import event

from flaskr.core.extensions import db
from flaskr.core.security import hash_password
from flaskr.domains.category.models import Category
from flaskr.domains.check.models import Check
from flaskr.domains.check.services import CheckService
from flaskr.domains.product.models import Product
from flaskr.domains.role.models import Role
from flaskr.domains.table.models import Table
from flaskr.domains.user.models import User
from tests.base import BaseTestCase

PASSWORDS = {
    "testadmin": "adminpass",
    "teststaff": "staffpass",
    "testkitchen": "kitchenpass",
}


class TestCheckAPI(BaseTestCase):
    domain_class = CheckService
    domain: CheckService

    def setup_case(self):
        role_names = ("admin", "service_staff", "kitchen_staff")
        roles = {name: Role(name=name) for name in role_names}
        db.session.add_all(roles.values())
        db.session.commit()

        db.session.add_all(
            [
                User(
                    username=username,
                    password=hash_password(PASSWORDS[username]),
                    display_name=username,
                    email=f"{username}@test.com",
                    role_id=roles[role].id,
                )
                for username, role in (
                    ("testadmin", "admin"),
                    ("teststaff", "service_staff"),
                    ("testkitchen", "kitchen_staff"),
                )
            ]
        )
        category = Category(name="Menu")
        db.session.add(category)
        db.session.commit()

        cola = Product(name="Kola", price=40.0, category_id=category.id)
        kofte = Product(name="Köfte", price=110.0, category_id=category.id)
        db.session.add_all([cola, kofte])
        db.session.commit()

        self.admin_id = db.session.query(User).filter_by(username="testadmin").one().id
        self.cola_id = cola.id
        self.kofte_id = kofte.id
        self.table_id = self.seed_table()

    # --- helpers ---

    def get_auth_headers(self, username: str = "testadmin") -> dict:
        res = self.client.post(
            "/auth/login",
            json={"username": username, "password": PASSWORDS[username]},
        )
        return {"Authorization": f"Bearer {res.json['data']['access_token']}"}

    def seed_table(self) -> int:
        table = Table()
        db.session.add(table)
        db.session.commit()
        return table.id

    def create_order(self, items: List[Tuple[int, int]], table_id: int = 0) -> int:
        res = self.client.post(
            "/orders/",
            json={
                "user_id": self.admin_id,
                "table_id": table_id or self.table_id,
                "items": [{"product_id": p, "quantity": q} for p, q in items],
            },
            headers=self.get_auth_headers(),
        )
        assert res.status_code == 201
        return res.json["data"]["id"]

    def open_check(self, table_id: int = 0) -> int:
        res = self.client.post(
            "/checks/",
            json={"table_id": table_id or self.table_id},
            headers=self.get_auth_headers(),
        )
        assert res.status_code == 201
        return res.json["data"]["id"]

    def table_check_id(self, table_id: int = 0) -> int:
        res = self.client.get(
            f"/tables/{table_id or self.table_id}/check",
            headers=self.get_auth_headers(),
        )
        return res.json["data"]["id"]

    def close(self, check_id: int, status: str = "paid"):
        return self.client.post(
            f"/checks/{check_id}/{status}", headers=self.get_auth_headers()
        )

    def set_products(self, check_id: int, products: list, username: str = "testadmin"):
        return self.client.patch(
            f"/checks/{check_id}/products",
            json={"products": products},
            headers=self.get_auth_headers(username),
        )

    # --- POST /checks/ ---

    def test_open_check_returns_201_with_empty_receipt(self):
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 201
        data = res.json["data"]
        assert data["table_id"] == self.table_id
        assert data["status"] == "open"
        assert data["closed_at"] is None
        assert data["total"] == 0.0
        assert data["products"] == []
        assert data["cancelled"] == {"products": [], "orders": []}

    def test_open_check_as_service_staff_returns_201(self):
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers("teststaff"),
        )

        assert res.status_code == 201

    def test_open_check_when_table_has_open_check_returns_409(self):
        self.open_check()

        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 409
        assert res.json["message"] == f"Table {self.table_id} already has an open check"

    def test_open_check_unknown_table_returns_404(self):
        res = self.client.post(
            "/checks/", json={"table_id": 999}, headers=self.get_auth_headers()
        )

        assert res.status_code == 404
        assert res.json["message"] == "Table not found"

    def test_open_check_without_table_id_returns_400(self):
        res = self.client.post("/checks/", json={}, headers=self.get_auth_headers())

        assert res.status_code == 400

    def test_open_check_as_kitchen_staff_returns_403(self):
        res = self.client.post(
            "/checks/",
            json={"table_id": self.table_id},
            headers=self.get_auth_headers("testkitchen"),
        )

        assert res.status_code == 403

    def test_open_check_without_token_returns_401(self):
        res = self.client.post("/checks/", json={"table_id": self.table_id})

        assert res.status_code == 401

    # --- GET /checks/<id> ---

    def test_get_check_returns_receipt(self):
        self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])
        self.create_order([(self.cola_id, 1)])
        check_id = self.table_check_id()

        res = self.client.get(f"/checks/{check_id}", headers=self.get_auth_headers())

        assert res.status_code == 200
        data = res.json["data"]
        assert data["id"] == check_id
        assert data["total"] == 230.0
        assert data["products"] == [
            {
                "product_id": self.cola_id,
                "product_name": "Kola",
                "quantity": 3,
                "unit_price": 40.0,
                "line_total": 120.0,
            },
            {
                "product_id": self.kofte_id,
                "product_name": "Köfte",
                "quantity": 1,
                "unit_price": 110.0,
                "line_total": 110.0,
            },
        ]

    def test_get_check_lists_cancelled_order_separately(self):
        self.create_order([(self.cola_id, 2)])
        cancelled_id = self.create_order([(self.kofte_id, 1)])
        self.client.post(
            f"/orders/{cancelled_id}/cancelled", headers=self.get_auth_headers()
        )

        res = self.client.get(
            f"/checks/{self.table_check_id()}", headers=self.get_auth_headers()
        )

        data = res.json["data"]
        assert data["total"] == 80.0
        assert [p["product_id"] for p in data["products"]] == [self.cola_id]
        assert [p["product_id"] for p in data["cancelled"]["products"]] == [
            self.kofte_id
        ]
        cancelled_order = data["cancelled"]["orders"][0]
        assert set(cancelled_order) == {"id", "status", "created_at", "user"}
        assert cancelled_order["id"] == cancelled_id
        assert cancelled_order["user"] == {"id": self.admin_id, "username": "testadmin"}

    def test_get_unknown_check_returns_404(self):
        res = self.client.get("/checks/999", headers=self.get_auth_headers())

        assert res.status_code == 404
        assert res.json["message"] == "Check not found"

    def test_get_check_as_kitchen_staff_returns_403(self):
        check_id = self.open_check()

        res = self.client.get(
            f"/checks/{check_id}", headers=self.get_auth_headers("testkitchen")
        )

        assert res.status_code == 403

    # --- GET /checks/ ---

    def test_list_checks_returns_summaries(self):
        self.create_order([(self.cola_id, 2)])

        res = self.client.get("/checks/", headers=self.get_auth_headers())

        assert res.status_code == 200
        assert res.json["count"] == 1
        check = res.json["data"][0]
        assert set(check) == {
            "id",
            "table_id",
            "status",
            "created_at",
            "closed_at",
            "total",
        }
        assert check["total"] == 80.0

    def test_list_checks_filters_by_table_and_status(self):
        first_id = self.open_check()
        self.close(first_id)
        second_id = self.open_check()
        other_table_id = self.seed_table()
        self.open_check(other_table_id)

        res = self.client.get(
            f"/checks/?table_id={self.table_id}&status=open",
            headers=self.get_auth_headers(),
        )

        assert [c["id"] for c in res.json["data"]] == [second_id]

    def test_list_checks_filters_by_closed_at(self):
        closed_id = self.open_check()
        self.close(closed_id)
        self.open_check()

        res = self.client.get(
            "/checks/?closed_from=2000-01-01T00:00:00Z",
            headers=self.get_auth_headers(),
        )

        assert [c["id"] for c in res.json["data"]] == [closed_id]

    def test_list_checks_sort_by_created_at_desc(self):
        first_id = self.open_check()
        second_id = self.open_check(self.seed_table())
        # make the order explicit; both may be created in the same microsecond
        db.session.get(Check, first_id).created_at = datetime(2026, 1, 1, tzinfo=UTC)
        db.session.commit()

        res = self.client.get(
            "/checks/?sort=-created_at", headers=self.get_auth_headers()
        )

        assert [c["id"] for c in res.json["data"]] == [second_id, first_id]

    def test_list_checks_invalid_status_returns_400(self):
        res = self.client.get(
            "/checks/?status=unknown", headers=self.get_auth_headers()
        )

        assert res.status_code == 400

    def test_list_checks_sort_by_invalid_field_returns_400(self):
        res = self.client.get("/checks/?sort=total", headers=self.get_auth_headers())

        assert res.status_code == 400

    def test_list_checks_as_kitchen_staff_returns_403(self):
        res = self.client.get("/checks/", headers=self.get_auth_headers("testkitchen"))

        assert res.status_code == 403

    def test_list_checks_without_token_returns_401(self):
        res = self.client.get("/checks/")

        assert res.status_code == 401

    def test_list_checks_query_count_does_not_grow_with_checks(self):
        headers = self.get_auth_headers()
        queries = []
        event.listen(db.engine, "before_cursor_execute", lambda *a: queries.append(1))

        def count_list_queries(table_count: int) -> int:
            for _ in range(table_count):
                table_id = self.seed_table()
                self.create_order([(self.cola_id, 1)], table_id)
                self.create_order([(self.kofte_id, 2)], table_id)
            db.session.expire_all()
            queries.clear()
            self.client.get("/checks/", headers=headers)
            return len(queries)

        assert count_list_queries(1) == count_list_queries(3)

    # --- PATCH /checks/<id>/products ---

    def test_set_products_returns_200_with_receipt(self):
        self.create_order([(self.cola_id, 2)])
        check_id = self.table_check_id()

        res = self.set_products(
            check_id,
            [
                {"product_id": self.cola_id, "quantity": 3},
                {"product_id": self.kofte_id, "quantity": 1},
            ],
        )

        assert res.status_code == 200
        data = res.json["data"]
        assert [(p["product_id"], p["quantity"]) for p in data["products"]] == [
            (self.cola_id, 3),
            (self.kofte_id, 1),
        ]
        assert data["total"] == 230.0

    def test_set_products_zero_removes_product(self):
        self.create_order([(self.cola_id, 2), (self.kofte_id, 1)])

        res = self.set_products(
            self.table_check_id(), [{"product_id": self.cola_id, "quantity": 0}]
        )

        assert [p["product_id"] for p in res.json["data"]["products"]] == [
            self.kofte_id
        ]

    def test_set_products_as_service_staff_returns_200(self):
        check_id = self.open_check()

        res = self.set_products(
            check_id, [{"product_id": self.cola_id, "quantity": 1}], "teststaff"
        )

        assert res.status_code == 200

    def test_set_products_as_kitchen_staff_returns_403(self):
        check_id = self.open_check()

        res = self.set_products(
            check_id, [{"product_id": self.cola_id, "quantity": 1}], "testkitchen"
        )

        assert res.status_code == 403

    def test_set_products_negative_quantity_returns_400(self):
        check_id = self.open_check()

        res = self.set_products(
            check_id, [{"product_id": self.cola_id, "quantity": -1}]
        )

        assert res.status_code == 400

    def test_set_products_empty_list_returns_400(self):
        check_id = self.open_check()

        res = self.set_products(check_id, [])

        assert res.status_code == 400

    def test_set_products_duplicate_product_returns_400(self):
        check_id = self.open_check()

        res = self.set_products(
            check_id,
            [
                {"product_id": self.cola_id, "quantity": 1},
                {"product_id": self.cola_id, "quantity": 2},
            ],
        )

        assert res.status_code == 400

    def test_set_products_unknown_product_returns_404(self):
        check_id = self.open_check()

        res = self.set_products(check_id, [{"product_id": 999, "quantity": 1}])

        assert res.status_code == 404
        assert res.json["message"] == "Product not found: [999]"

    def test_set_products_unknown_check_returns_404(self):
        res = self.set_products(999, [{"product_id": self.cola_id, "quantity": 1}])

        assert res.status_code == 404

    def test_set_products_on_paid_check_returns_409(self):
        check_id = self.open_check()
        self.close(check_id)

        res = self.set_products(check_id, [{"product_id": self.cola_id, "quantity": 1}])

        assert res.status_code == 409
        assert res.json["message"] == "Check is already paid"

    # --- POST /checks/<id>/paid and /cancelled ---

    def test_pay_check_returns_200_and_frees_table(self):
        self.create_order([(self.cola_id, 2)])
        check_id = self.table_check_id()

        res = self.close(check_id, "paid")

        assert res.status_code == 200
        assert res.json["data"]["status"] == "paid"
        assert res.json["data"]["closed_at"] is not None
        assert res.json["data"]["total"] == 80.0
        table = self.client.get(
            f"/tables/{self.table_id}", headers=self.get_auth_headers()
        )
        assert table.json["data"]["status"] == "available"

    def test_cancel_check_returns_200(self):
        check_id = self.open_check()

        res = self.close(check_id, "cancelled")

        assert res.status_code == 200
        assert res.json["data"]["status"] == "cancelled"

    def test_pay_paid_check_returns_409(self):
        check_id = self.open_check()
        self.close(check_id, "paid")

        res = self.close(check_id, "paid")

        assert res.status_code == 409
        assert res.json["message"] == "Check is already paid"

    def test_cancel_paid_check_returns_409(self):
        check_id = self.open_check()
        self.close(check_id, "paid")

        res = self.close(check_id, "cancelled")

        assert res.status_code == 409

    def test_pay_unknown_check_returns_404(self):
        res = self.close(999, "paid")

        assert res.status_code == 404

    def test_unknown_status_url_returns_404(self):
        check_id = self.open_check()

        res = self.close(check_id, "open")

        assert res.status_code == 404

    def test_pay_check_as_kitchen_staff_returns_403(self):
        check_id = self.open_check()

        res = self.client.post(
            f"/checks/{check_id}/paid", headers=self.get_auth_headers("testkitchen")
        )

        assert res.status_code == 403

    def test_next_order_after_payment_opens_new_check(self):
        self.create_order([(self.cola_id, 2)])
        first_id = self.table_check_id()
        self.close(first_id, "paid")

        self.create_order([(self.kofte_id, 1)])

        second_id = self.table_check_id()
        assert second_id != first_id
        res = self.client.get(f"/checks/{second_id}", headers=self.get_auth_headers())
        assert [p["product_id"] for p in res.json["data"]["products"]] == [
            self.kofte_id
        ]
