from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import ColumnElement, func, select

from flaskr.core.base.repositories import BaseRepository
from flaskr.core.extensions import db
from flaskr.domains.check.models import Check, CheckStatus


class CheckRepository(BaseRepository[Check]):
    model = Check

    def get_open_by_table(self, table_id: int) -> Optional[Check]:
        query = select(Check).filter_by(table_id=table_id, status=CheckStatus.OPEN)
        return db.session.scalars(query).first()

    # open checks are dated by created_at, closed ones by closed_at
    def filter_start(self, value: date) -> ColumnElement[bool]:
        start = datetime.combine(value, time.min, tzinfo=timezone.utc)
        return func.coalesce(Check.closed_at, Check.created_at) >= start

    def filter_end(self, value: date) -> ColumnElement[bool]:  # end day included
        end = datetime.combine(value + timedelta(days=1), time.min, tzinfo=timezone.utc)
        return func.coalesce(Check.closed_at, Check.created_at) < end
