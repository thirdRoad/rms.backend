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


class CheckCreateValidator(CheckValidator):  # opens an empty check for the table
    pass


class CheckProductValidator(BaseValidator):
    product_id = fields.Int(required=True, validate=validate.Range(min=1))
    # the product's final quantity on the check; 0 removes it
    quantity = fields.Int(required=True, validate=validate.Range(min=0))


class CheckProductsUpdateValidator(BaseValidator):
    products = fields.List(
        fields.Nested(CheckProductValidator),
        required=True,
        validate=validate.Length(min=1),
    )


class CheckFilterValidator(BaseFilterValidator):
    table_id = fields.Int(validate=validate.Range(min=1))
    status = fields.Enum(CheckStatus, by_value=True)  # ?status=open
    # ?created_from=2026-11-01T00:00:00Z&created_to=2026-11-22T00:00:00Z (UTC)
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
    SORT_FIELDS = {"status", "created_at", "closed_at", "table_id"}
