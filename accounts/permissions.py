from rest_framework.permissions import BasePermission


class IsGarageOwner(BasePermission):
    message = "Only garage owners can manage platform security."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_superuser or user.role == "owner")
        )


class IsWorkshopStaff(BasePermission):
    allowed_roles = {"advisor", "technician", "store_manager", "accountant", "marketing_manager", "owner"}

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in self.allowed_roles))


class IsCustomerManager(BasePermission):
    message = "Only owners, service advisors, and store managers can browse customer records."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_superuser or user.role in {"owner", "advisor", "store_manager"})
        )


class IsGarageCustomer(BasePermission):
    message = "This resource is available to customer accounts only."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == "customer")


class IsEstimateManager(BasePermission):
    message = "Only owners and service advisors can prepare estimates."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in {"owner", "advisor"}))


class IsInvoiceManager(BasePermission):
    message = "Only owners and accountants can issue invoices."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in {"owner", "accountant"}))


class IsInventoryManager(BasePermission):
    message = "Only owners and store managers can manage inventory."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in {"owner", "store_manager"}))


class IsEngagementManager(BasePermission):
    message = "Only owners and marketing managers can manage offers."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in {"owner", "marketing_manager"}))


class IsLeadManager(BasePermission):
    message = "Only owners, service advisors, and marketing managers can manage leads."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user.role in {"owner", "advisor", "marketing_manager"}))
