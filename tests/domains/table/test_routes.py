from datetime import datetime, timezone

from flaskr.core.extensions import db
from flaskr.core.security import hash_password
from flaskr.domains.check.models import Check, CheckStatus
from flaskr.domains.role.models import Role
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.table.services import TableService
from flaskr.domains.user.models import User
from tests.base import BaseTestCase


class TestTableListAPI(BaseTestCase):
    domain_class = TableService
    domain: TableService

    def setup_case(self):
        admin_role = Role(name="admin")
        service_role = Role(name="service_staff")
        kitchen_role = Role(name="kitchen_staff")
        waiter_role = Role(name="waiter")
        db.session.add_all([admin_role, service_role, kitchen_role, waiter_role])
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
                username="testservice",
                password=hash_password("servicepass"),
                display_name="Service",
                email="service@test.com",
                role_id=service_role.id,
            ),
            User(
                username="testkitchen",
                password=hash_password("kitchenpass"),
                display_name="Kitchen",
                email="kitchen@test.com",
                role_id=kitchen_role.id,
            ),
            User(
                username="testwaiter",
                password=hash_password("waiterpass"),
                display_name="Waiter",
                email="waiter@test.com",
                role_id=waiter_role.id,
            ),
        ]
        db.session.add_all(users)
        db.session.commit()

    def get_auth_headers(
        self, username: str = "testadmin", password: str = "adminpass"
    ) -> dict:
        res = self.client.post(
            "/auth/login",
            json={"username": username, "password": password},
        )
        token = res.json["data"]["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def create_table(self, status: TableStatus = TableStatus.AVAILABLE) -> int:
        table = Table(status=status)
        db.session.add(table)
        db.session.commit()
        return table.id

    def test_create_table_returns_201(self):
        res = self.client.post("/tables/", json={}, headers=self.get_auth_headers())

        assert res.status_code == 201
        assert res.json["data"]["status"] == "available"
        assert isinstance(res.json["data"]["id"], int)
        assert res.json["data"]["created_at"]
        assert res.json["data"]["last_updated"] is None

    def test_create_table_persists_to_db(self):
        res = self.client.post("/tables/", json={}, headers=self.get_auth_headers())
        created_table_id = res.json["data"]["id"]

        assert db.session.get(Table, created_table_id) is not None

    def test_create_table_with_status_returns_201(self):
        res = self.client.post(
            "/tables/", json={"status": "reserved"}, headers=self.get_auth_headers()
        )

        assert res.status_code == 201
        assert res.json["data"]["status"] == "reserved"

    def test_create_table_invalid_status_returns_400(self):
        res = self.client.post(
            "/tables/", json={"status": "flying"}, headers=self.get_auth_headers()
        )

        assert res.status_code == 400
        assert res.json["message"] == {
            "status": ["Must be one of: available, reserved, occupied."]
        }

    def test_create_table_without_token_returns_401(self):
        res = self.client.post("/tables/")

        assert res.status_code == 401

    def test_create_table_as_service_staff_returns_403(self):
        res = self.client.post(
            "/tables/",
            headers=self.get_auth_headers("testservice", "servicepass"),
        )

        assert res.status_code == 403

    def test_get_all_tables(self):
        self.create_table()
        self.create_table(status=TableStatus.OCCUPIED)

        res = self.client.get("/tables/", headers=self.get_auth_headers())

        assert res.status_code == 200
        assert res.json["count"] == 2
        assert {item["status"] for item in res.json["data"]} == {
            "available",
            "occupied",
        }

    def test_get_all_tables_empty_returns_zero_count(self):
        res = self.client.get("/tables/", headers=self.get_auth_headers())

        assert res.status_code == 200
        assert res.json["count"] == 0
        assert res.json["data"] == []

    def test_get_all_tables_as_kitchen_staff_returns_200(self):
        res = self.client.get(
            "/tables/",
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 200

    def test_get_all_tables_as_waiter_returns_403(self):
        res = self.client.get(
            "/tables/",
            headers=self.get_auth_headers("testwaiter", "waiterpass"),
        )

        assert res.status_code == 403

    def test_get_all_tables_without_token_returns_401(self):
        res = self.client.get("/tables/")

        assert res.status_code == 401

    def seed_list_tables(self) -> None:
        tables = [
            Table(
                status=TableStatus.AVAILABLE,
                created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            ),
            Table(
                status=TableStatus.OCCUPIED,
                created_at=datetime(2026, 11, 10, tzinfo=timezone.utc),
            ),
            Table(
                status=TableStatus.RESERVED,
                created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
            ),
        ]
        db.session.add_all(tables)
        db.session.commit()

    def test_filter_by_status(self):
        self.seed_list_tables()

        res = self.client.get(
            "/tables/?status=occupied", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert [item["status"] for item in res.json["data"]] == ["occupied"]

    def test_filter_by_invalid_status_returns_400(self):
        res = self.client.get("/tables/?status=flying", headers=self.get_auth_headers())

        assert res.status_code == 400
        assert res.json["message"] == {
            "status": ["Must be one of: available, reserved, occupied."]
        }

    def test_filter_by_created_range(self):
        self.seed_list_tables()

        res = self.client.get(
            "/tables/?created_from=2026-11-05T00:00:00Z&created_to=2026-11-20T00:00:00Z",
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 200
        assert [item["status"] for item in res.json["data"]] == ["occupied"]

    def test_sort_by_created_at_desc(self):
        self.seed_list_tables()

        res = self.client.get(
            "/tables/?sort=-created_at", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert [item["status"] for item in res.json["data"]] == [
            "reserved",
            "occupied",
            "available",
        ]

    def test_sort_by_invalid_field_returns_400(self):
        res = self.client.get("/tables/?sort=id", headers=self.get_auth_headers())

        assert res.status_code == 400

    def test_get_specified_table(self):
        table_id = self.create_table(status=TableStatus.RESERVED)

        res = self.client.get(f"/tables/{table_id}", headers=self.get_auth_headers())

        assert res.status_code == 200
        assert res.json["data"]["id"] == table_id
        assert res.json["data"]["status"] == "reserved"

    def test_get_nonexistent_table_returns_404(self):
        res = self.client.get("/tables/55", headers=self.get_auth_headers())

        assert res.status_code == 404
        assert "There is no item" in res.json["message"]

    def test_get_specified_table_as_waiter_returns_403(self):
        table_id = self.create_table()

        res = self.client.get(
            f"/tables/{table_id}",
            headers=self.get_auth_headers("testwaiter", "waiterpass"),
        )

        assert res.status_code == 403

    def test_patch_table_status_in_body_returns_400(self):
        table_id = self.create_table()

        res = self.client.patch(
            f"/tables/{table_id}",
            json={"status": "occupied"},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == {"status": ["Unknown field."]}

    def test_patch_table_empty_body_returns_400(self):
        table_id = self.create_table()

        res = self.client.patch(
            f"/tables/{table_id}",
            json={},
            headers=self.get_auth_headers(),
        )

        assert res.status_code == 400
        assert res.json["message"] == {
            "_schema": ["At least one field must be provided."]
        }

    def test_patch_table_as_kitchen_staff_returns_403(self):
        table_id = self.create_table()

        res = self.client.patch(
            f"/tables/{table_id}",
            json={},
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 403

    def test_patch_table_without_token_returns_401(self):
        table_id = self.create_table()

        res = self.client.patch(f"/tables/{table_id}", json={})

        assert res.status_code == 401

    def test_set_table_occupied(self):
        table_id = self.create_table()

        res = self.client.post(
            f"/tables/{table_id}/occupied", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert res.json["data"]["id"] == table_id
        assert res.json["data"]["status"] == "occupied"
        assert res.json["data"]["last_updated"] is not None

    def test_set_table_reserved_as_service_staff(self):
        table_id = self.create_table()

        res = self.client.post(
            f"/tables/{table_id}/reserved",
            headers=self.get_auth_headers("testservice", "servicepass"),
        )

        assert res.status_code == 200
        assert res.json["data"]["status"] == "reserved"

    def test_set_table_available(self):
        table_id = self.create_table(status=TableStatus.OCCUPIED)

        res = self.client.post(
            f"/tables/{table_id}/available", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert res.json["data"]["status"] == "available"

    def test_set_status_nonexistent_table_returns_404(self):
        res = self.client.post("/tables/55/occupied", headers=self.get_auth_headers())

        assert res.status_code == 404

    def test_set_status_as_kitchen_staff_returns_403(self):
        table_id = self.create_table()

        res = self.client.post(
            f"/tables/{table_id}/occupied",
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 403

    def test_set_status_without_token_returns_401(self):
        table_id = self.create_table()

        res = self.client.post(f"/tables/{table_id}/occupied")

        assert res.status_code == 401

    def test_delete_table(self):
        table_id = self.create_table()

        res = self.client.delete(f"/tables/{table_id}", headers=self.get_auth_headers())

        assert res.status_code == 204

        get_res = self.client.get(
            f"/tables/{table_id}", headers=self.get_auth_headers()
        )
        assert get_res.status_code == 404

    def test_delete_nonexistent_table_returns_404(self):
        res = self.client.delete("/tables/55", headers=self.get_auth_headers())

        assert res.status_code == 404

    def test_delete_table_as_service_staff_returns_403(self):
        table_id = self.create_table()

        res = self.client.delete(
            f"/tables/{table_id}",
            headers=self.get_auth_headers("testservice", "servicepass"),
        )

        assert res.status_code == 403

    def test_delete_table_without_token_returns_401(self):
        table_id = self.create_table()

        res = self.client.delete(f"/tables/{table_id}")

        assert res.status_code == 401

    # --- tables with an open check ---

    def create_open_check(self, table_id: int) -> int:
        check = Check(table_id=table_id)
        db.session.add(check)
        db.session.commit()
        return check.id

    def test_set_table_available_with_open_check_returns_409(self):
        table_id = self.create_table(status=TableStatus.OCCUPIED)
        self.create_open_check(table_id)

        res = self.client.post(
            f"/tables/{table_id}/available", headers=self.get_auth_headers()
        )

        assert res.status_code == 409
        assert res.json["message"] == f"Table {table_id} has an open check"
        assert db.session.get(Table, table_id).status == TableStatus.OCCUPIED

    def test_set_table_reserved_with_open_check_returns_409(self):
        table_id = self.create_table(status=TableStatus.OCCUPIED)
        self.create_open_check(table_id)

        res = self.client.post(
            f"/tables/{table_id}/reserved", headers=self.get_auth_headers()
        )

        assert res.status_code == 409

    def test_set_table_occupied_with_open_check_returns_200(self):
        table_id = self.create_table(status=TableStatus.OCCUPIED)
        self.create_open_check(table_id)

        res = self.client.post(
            f"/tables/{table_id}/occupied", headers=self.get_auth_headers()
        )

        assert res.status_code == 200

    def test_set_table_available_after_check_is_closed_returns_200(self):
        table_id = self.create_table(status=TableStatus.OCCUPIED)
        check_id = self.create_open_check(table_id)
        db.session.get(Check, check_id).status = CheckStatus.PAID
        db.session.commit()

        res = self.client.post(
            f"/tables/{table_id}/available", headers=self.get_auth_headers()
        )

        assert res.status_code == 200

    def test_get_table_check_returns_open_check(self):
        table_id = self.create_table()
        check_id = self.create_open_check(table_id)

        res = self.client.get(
            f"/tables/{table_id}/check", headers=self.get_auth_headers()
        )

        assert res.status_code == 200
        assert res.json["data"]["id"] == check_id
        assert res.json["data"]["status"] == "open"
        assert res.json["data"]["products"] == []

    def test_get_table_check_without_open_check_returns_404(self):
        table_id = self.create_table()

        res = self.client.get(
            f"/tables/{table_id}/check", headers=self.get_auth_headers()
        )

        assert res.status_code == 404
        assert res.json["message"] == f"Table {table_id} has no open check"

    def test_get_check_of_nonexistent_table_returns_404(self):
        res = self.client.get("/tables/55/check", headers=self.get_auth_headers())

        assert res.status_code == 404
        assert res.json["message"] == "Table not found"

    def test_get_table_check_as_service_staff_returns_200(self):
        table_id = self.create_table()
        self.create_open_check(table_id)

        res = self.client.get(
            f"/tables/{table_id}/check",
            headers=self.get_auth_headers("testservice", "servicepass"),
        )

        assert res.status_code == 200

    def test_get_table_check_as_kitchen_staff_returns_403(self):
        table_id = self.create_table()

        res = self.client.get(
            f"/tables/{table_id}/check",
            headers=self.get_auth_headers("testkitchen", "kitchenpass"),
        )

        assert res.status_code == 403

    # --- moving a table's open check ---

    def move(self, table_id: int, body: dict, *credentials: str):
        return self.client.post(
            f"/tables/{table_id}/move",
            json=body,
            headers=self.get_auth_headers(*credentials),
        )

    def test_move_table_returns_200_with_moved_check(self):
        source_id = self.create_table(status=TableStatus.OCCUPIED)
        target_id = self.create_table()
        check_id = self.create_open_check(source_id)

        res = self.move(source_id, {"target_table_id": target_id})

        assert res.status_code == 200
        assert res.json["data"]["id"] == check_id
        assert res.json["data"]["table_id"] == target_id
        assert db.session.get(Table, source_id).status == TableStatus.AVAILABLE
        assert db.session.get(Table, target_id).status == TableStatus.OCCUPIED

    def test_move_table_as_service_staff_returns_200(self):
        source_id = self.create_table()
        target_id = self.create_table()
        self.create_open_check(source_id)

        res = self.move(
            source_id, {"target_table_id": target_id}, "testservice", "servicepass"
        )

        assert res.status_code == 200

    def test_move_table_as_kitchen_staff_returns_403(self):
        source_id = self.create_table()
        target_id = self.create_table()
        self.create_open_check(source_id)

        res = self.move(
            source_id, {"target_table_id": target_id}, "testkitchen", "kitchenpass"
        )

        assert res.status_code == 403

    def test_move_table_without_target_returns_400(self):
        source_id = self.create_table()

        res = self.move(source_id, {})

        assert res.status_code == 400

    def test_move_table_to_itself_returns_400(self):
        source_id = self.create_table()
        self.create_open_check(source_id)

        res = self.move(source_id, {"target_table_id": source_id})

        assert res.status_code == 400

    def test_move_table_without_open_check_returns_404(self):
        source_id = self.create_table()
        target_id = self.create_table()

        res = self.move(source_id, {"target_table_id": target_id})

        assert res.status_code == 404
        assert res.json["message"] == f"Table {source_id} has no open check"

    def test_move_table_to_unknown_table_returns_404(self):
        source_id = self.create_table()
        self.create_open_check(source_id)

        res = self.move(source_id, {"target_table_id": 999})

        assert res.status_code == 404

    def test_move_table_to_table_with_open_check_returns_409(self):
        source_id = self.create_table()
        target_id = self.create_table()
        self.create_open_check(source_id)
        self.create_open_check(target_id)

        res = self.move(source_id, {"target_table_id": target_id})

        assert res.status_code == 409
        assert res.json["message"] == f"Table {target_id} already has an open check"
