from flask import request

from flaskr.core.base.routes import BaseRoutes
from flaskr.core.decorators import role_required
from flaskr.domains.check.models import CheckStatus
from flaskr.domains.check.services import CheckService
from flaskr.domains.check.validators import (
    CheckCreateValidator,
    CheckFilterValidator,
    CheckProductsUpdateValidator,
    CheckSortValidator,
)

from . import bp


class CheckListAPI(BaseRoutes):
    service = CheckService()
    validator = CheckCreateValidator()
    filter_validator = CheckFilterValidator()
    sort_validator = CheckSortValidator()

    @role_required("admin", "service_staff")
    def get(self):  # List checks with their totals, filtered by query params
        checks_data = self.service.list_items(
            filters=self.get_filters(), sort=self.get_sorting()
        )
        return self.format_plural_response(data=checks_data)

    @role_required("admin", "service_staff")
    def post(self):  # Open an empty check for the table
        data = self.validator.validate_data(request.get_json())
        response = self.service.create_new_check(data=data)
        return self.format_response(data=response), 201


class CheckDetailAPI(BaseRoutes):
    service = CheckService()

    @role_required("admin", "service_staff")
    def get(self, check_id: int):  # Get the check as a receipt
        check = self.service.get_by_id(item_id=check_id)
        return self.format_response(data=check)


class CheckProductsAPI(BaseRoutes):
    service = CheckService()
    validator = CheckProductsUpdateValidator()

    @role_required("admin", "service_staff")
    def patch(self, check_id: int):  # Set the quantities of the given products
        data = self.validator.validate_data(request.get_json())
        response = self.service.update_products(
            check_id=check_id, products=data["products"]
        )
        return self.format_response(data=response)


class CheckStatusAPI(BaseRoutes):
    service = CheckService()

    @role_required("admin", "service_staff")
    def post(self, check_id: int, status: str):  # Change status, no body
        response = self.service.update_check_status(check_id=check_id, status=status)
        return self.format_response(data=response)


bp.add_url_rule(
    "/", view_func=CheckListAPI.as_view("check_list_api"), methods=["GET", "POST"]
)

bp.add_url_rule(
    "/<int:check_id>",
    view_func=CheckDetailAPI.as_view("check_detail_api"),
    methods=["GET"],
)

bp.add_url_rule(
    "/<int:check_id>/products",
    view_func=CheckProductsAPI.as_view("check_products_api"),
    methods=["PATCH"],
)

bp.add_url_rule(
    "/<int:check_id>/paid",
    view_func=CheckStatusAPI.as_view("check_paid_api"),
    methods=["POST"],
    defaults={"status": CheckStatus.PAID.value},
)

bp.add_url_rule(
    "/<int:check_id>/cancelled",
    view_func=CheckStatusAPI.as_view("check_cancelled_api"),
    methods=["POST"],
    defaults={"status": CheckStatus.CANCELLED.value},
)
