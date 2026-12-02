from rest_framework.permissions import BasePermission


class IsVehicleOwnerOrGarageStaff(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        user = request.user
        return bool(
            user.is_superuser
            or obj.owner_id == user.id
            or user.role in {"owner", "advisor", "store_manager"}
        )
