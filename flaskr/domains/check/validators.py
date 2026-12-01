from marshmallow import fields, validate

from flaskr.core.base.validators import BaseFilterValidator, BaseValidator
from flaskr.domains.check.models import CheckStatus


class CheckCreateValidator(BaseValidator):
    table_id = fields.Int(required=True, validate=validate.Range(min=1))


class CheckProductCreateValidator(BaseValidator):
    product_id = fields.Int(required=True, validate=validate.Range(min=1))
    quantity = fields.Int(required=True, validate=validate.Range(min=1))


class CheckProductUpdateValidator(BaseValidator):
    quantity = fields.Int(required=True, validate=validate.Range(min=1))


class CheckFilterValidator(BaseFilterValidator):
    table_id = fields.Int(validate=validate.Range(min=1))
    status = fields.Enum(CheckStatus, by_value=True)
    start = fields.Date()  # CheckRepository.filter_start
    end = fields.Date()  # CheckRepository.filter_end
