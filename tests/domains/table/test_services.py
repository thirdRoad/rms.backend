import pytest
from werkzeug.exceptions import Conflict, NotFound

from flaskr.domains.check.models import Check
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.table.services import TableService
from tests.base import BaseTestCase


class TestTableService(BaseTestCase):
    domain_class = TableService
    domain: TableService

    def seed_table(self, status: TableStatus = TableStatus.AVAILABLE) -> int:
        table = Table(status=status)
        self.db.session.add(table)
        self.db.session.commit()
        return table.id

    def test_create_new_table(self):
        with self.app.test_request_context():
            new_table = self.domain.create_new_table(data={})

            assert isinstance(new_table, Table)
            assert new_table.id == 1
            assert new_table.status == TableStatus.AVAILABLE
            assert new_table.last_updated is None

    def test_create_new_table_persists_to_db(self):
        with self.app.test_request_context():
            new_table = self.domain.create_new_table(data={})

            assert self.db.session.get(Table, new_table.id) is not None

    def test_create_new_table_with_status(self):
        with self.app.test_request_context():
            new_table = self.domain.create_new_table(
                data={"status": TableStatus.RESERVED}
            )

            assert new_table.status == TableStatus.RESERVED

    def test_update_item_changes_status(self):
        table_id = self.seed_table()

        with self.app.test_request_context():
            test_response = self.domain.update_item(
                item_id=table_id, data={"status": TableStatus.OCCUPIED}
            )

            assert test_response["id"] == table_id
            assert test_response["status"] == "occupied"
            assert test_response["last_updated"] is not None

    def test_update_item_not_found(self):
        with self.app.test_request_context():
            with pytest.raises(NotFound) as exc_info:
                self.domain.update_item(
                    item_id=55, data={"status": TableStatus.RESERVED}
                )

            assert exc_info.value.code == 404
            assert "There is no item" in exc_info.value.description

    def test_update_status_changes_status(self):
        table_id = self.seed_table()

        with self.app.test_request_context():
            result = self.domain.update_status(table_id, TableStatus.RESERVED)

        assert result["status"] == "reserved"

    def test_update_status_with_open_check_raises_409(self):
        table_id = self.seed_table(status=TableStatus.OCCUPIED)
        self.db.session.add(Check(table_id=table_id))
        self.db.session.commit()

        with self.app.test_request_context():
            for status in (TableStatus.AVAILABLE, TableStatus.RESERVED):
                with pytest.raises(Conflict) as exc_info:
                    self.domain.update_status(table_id, status)

                assert (
                    exc_info.value.description == f"Table {table_id} has an open check"
                )

    def test_update_status_not_found(self):
        with self.app.test_request_context():
            with pytest.raises(NotFound):
                self.domain.update_status(55, TableStatus.AVAILABLE)
