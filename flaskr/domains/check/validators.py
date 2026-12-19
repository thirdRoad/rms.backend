from marshmallow import fields, validate

from flaskr.core.base.filters import Lookup
from flaskr.core.base.validators import (
    BaseFilterValidator,
    BaseSortValidator,
    BaseValidator,
    FieldOption,
)
from flaskr.domains.check.models import CheckStatus


class CheckValidator(BaseValidator):
    table_id = fields.Int(required=True, validate=validate.Range(min=1))


class CheckCreateValidator(CheckValidator):
    pass


class CheckProductValidator(BaseValidator):
    quantity = fields.Int(required=True, validate=validate.Range(min=1))


class CheckProductCreateValidator(CheckProductValidator):
    product_id = fields.Int(required=True, validate=validate.Range(min=1))


class CheckProductUpdateValidator(CheckProductValidator):  # product_id is in the URL
    pass


class CheckFilterValidator(BaseFilterValidator):
    table_id = fields.Int(validate=validate.Range(min=1))
    status = fields.Enum(CheckStatus, by_value=True)
    created_from = fields.AwareDateTime(
        metadata={FieldOption.COLUMN: "created_at", FieldOption.LOOKUP: Lookup.GTE},
    )
    created_to = fields.AwareDateTime(
        metadata={FieldOption.COLUMN: "created_at", FieldOption.LOOKUP: Lookup.LT},
    )
    closed_from = fields.AwareDateTime(
        metadata={FieldOption.COLUMN: "closed_at", FieldOption.LOOKUP: Lookup.GTE},
    )
    closed_to = fields.AwareDateTime(
        metadata={FieldOption.COLUMN: "closed_at", FieldOption.LOOKUP: Lookup.LT},
    )


class CheckSortValidator(BaseSortValidator):
    SORT_FIELDS = {"status", "created_at", "closed_at"}
