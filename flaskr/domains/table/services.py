from typing import Any, Dict

from flask import abort

from flaskr.core.base.services import BaseService
from flaskr.domains.check.repositories import CheckRepository
from flaskr.domains.table.models import Table, TableStatus
from flaskr.domains.table.repositories import TableRepository


class TableService(BaseService):
    repository: TableRepository
    repository = TableRepository()
    check_repo = CheckRepository()

    def create_new_table(self, data: Dict[str, Any]) -> Table:
        return self.repository.add(Table(**data))

    # a table with an open check stays occupied until the check is closed
    def update_status(self, table_id: int, status: TableStatus) -> Dict | None:
        self.get_or_404(table_id)
        if status != TableStatus.OCCUPIED and self.check_repo.get_open_by_table(
            table_id
        ):
            abort(409, description=f"Table {table_id} has an open check")
        return self.update_item(item_id=table_id, data={"status": status})
