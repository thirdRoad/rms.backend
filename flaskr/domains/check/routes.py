from flask import request

from flaskr.core.base.routes import BaseRoutes
from flaskr.core.decorators import role_required
from flaskr.domains.check.models import CheckStatus
from flaskr.domains.check.services import CheckService
from flaskr.domains.check.validators import (
    CheckCreateValidator,
    CheckFilterValidator,
    CheckProductCreateValidator,
    CheckProductUpdateValidator,
    CheckSortValidator,
)

from . import bp


class CheckListAPI(BaseRoutes):
    service = CheckService()
    validator = CheckCreateValidator()
    filter_validator = CheckFilterValidator()
    sort_validator = CheckSortValidator()

    @role_required("admin", "service_staff", "kitchen_staff")
    def get(self):  # List checks with their products, filtered by query params
        checks_data = self.service.list_items(
            filters=self.get_filters(), sort=self.get_sorting()
        )
        return self.format_plural_response(data=checks_data)

    @role_required("admin", "service_staff")
    def post(self):  # Open a check for the table
        data = self.validator.validate_data(request.get_json())
        new_check = self.service.create_new_check(data=data)
        return self.format_response(data=new_check), 201


class CheckDetailAPI(BaseRoutes):
    service = CheckService()

    @role_required("admin", "service_staff", "kitchen_staff")
    def get(self, check_id: int):  # Get check with its products and total
        check = self.service.get_by_id(item_id=check_id)
        return self.format_response(data=check)


class CheckProductListAPI(BaseRoutes):
    service = CheckService()
    validator = CheckProductCreateValidator()

    @role_required("admin", "service_staff")
    def post(self, check_id: int):  # Add a product to the check
        data = self.validator.validate_data(request.get_json())
        response = self.service.add_product(check_id=check_id, data=data)
        return self.format_response(data=response), 201


class CheckProductDetailAPI(BaseRoutes):
    service = CheckService()
    validator = CheckProductUpdateValidator()

    @role_required("admin", "service_staff")
    def patch(self, check_id: int, product_id: int):  # Update product quantity
        data = self.validator.validate_data(request.get_json())
        response = self.service.update_product(
            check_id=check_id, product_id=product_id, quantity=data["quantity"]
        )
        return self.format_response(data=response)

    @role_required("admin", "service_staff")
    def delete(self, check_id: int, product_id: int):  # Remove product from the check
        self.service.delete_product(check_id=check_id, product_id=product_id)
        return "", 204


class CheckStatusAPI(BaseRoutes):
    service = CheckService()

    @role_required("admin", "service_staff")
    def post(self, check_id: int, status: str):  # Close or cancel, no body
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
    view_func=CheckProductListAPI.as_view("check_product_list_api"),
    methods=["POST"],
)

bp.add_url_rule(
    "/<int:check_id>/products/<int:product_id>",
    view_func=CheckProductDetailAPI.as_view("check_product_detail_api"),
    methods=["PATCH", "DELETE"],
)

bp.add_url_rule(
    "/<int:check_id>/close",
    view_func=CheckStatusAPI.as_view("check_close_api"),
    methods=["POST"],
    defaults={"status": CheckStatus.PAID.value},
)

bp.add_url_rule(
    "/<int:check_id>/cancel",
    view_func=CheckStatusAPI.as_view("check_cancel_api"),
    methods=["POST"],
    defaults={"status": CheckStatus.CANCELLED.value},
)
