from django.contrib import admin
from django.core.exceptions import ValidationError
from django.contrib.auth.forms import UserChangeForm as DjangoUserChangeForm
from django.contrib.auth.forms import UserCreationForm as DjangoUserCreationForm
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from accounts.models import CustomerProfile, DataDeletionRequest, User
from crm.models import AuditLog


# SimpleJWT registers both models with editable admin classes. Replace those
# defaults so an admin user can review metadata without exposing JWT strings.
admin.site.unregister(OutstandingToken)
admin.site.unregister(BlacklistedToken)


class GarageUserCreationForm(DjangoUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "role")


class GarageUserChangeForm(DjangoUserChangeForm):
    class Meta:
        model = User
        fields = (
            "email",
            "password",
            "first_name",
            "last_name",
            "phone_number",
            "role",
            "is_active",
            "is_staff",
            "is_superuser",
            "groups",
            "user_permissions",
            "last_login",
            "date_joined",
        )


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = GarageUserChangeForm
    add_form = GarageUserCreationForm
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    search_fields = ("email", "first_name", "last_name", "phone_number")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "phone_number")}),
        ("Garage role", {"fields": ("role",)}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "password1", "password2", "role")}),
    )
    filter_horizontal = ("groups", "user_permissions")


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "customer_type", "preferred_language", "marketing_email_consent")
    list_filter = ("customer_type", "preferred_language")
    search_fields = ("user__email", "user__phone_number", "whatsapp_number")
    readonly_fields = ("created_at", "updated_at", "consent_updated_at")


@admin.register(DataDeletionRequest)
class DataDeletionRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "status", "requested_at", "reviewed_by", "resolved_at")
    list_filter = ("status", "requested_at")
    search_fields = ("customer__email", "customer__phone_number")
    readonly_fields = ("customer", "requested_at", "reviewed_by", "resolved_at")
    fields = ("customer", "status", "requested_at", "reviewed_by", "resolved_at", "resolution_note")

    def has_module_permission(self, request):
        return request.user.is_superuser or getattr(request.user, "role", None) == User.Role.OWNER

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        previous = None
        if change:
            previous = DataDeletionRequest.objects.filter(pk=obj.pk).values("status", "resolution_note").first()
            previous_status = previous["status"] if previous else None
            allowed_transitions = {
                DataDeletionRequest.Status.REQUESTED: {
                    DataDeletionRequest.Status.REQUESTED,
                    DataDeletionRequest.Status.IN_REVIEW,
                    DataDeletionRequest.Status.APPROVED,
                    DataDeletionRequest.Status.FULFILLED,
                    DataDeletionRequest.Status.REJECTED,
                },
                DataDeletionRequest.Status.IN_REVIEW: {
                    DataDeletionRequest.Status.IN_REVIEW,
                    DataDeletionRequest.Status.APPROVED,
                    DataDeletionRequest.Status.FULFILLED,
                    DataDeletionRequest.Status.REJECTED,
                },
                DataDeletionRequest.Status.APPROVED: {
                    DataDeletionRequest.Status.APPROVED,
                    DataDeletionRequest.Status.FULFILLED,
                    DataDeletionRequest.Status.REJECTED,
                },
                DataDeletionRequest.Status.FULFILLED: {DataDeletionRequest.Status.FULFILLED},
                DataDeletionRequest.Status.REJECTED: {DataDeletionRequest.Status.REJECTED},
            }
            if previous_status is not None and obj.status not in allowed_transitions[previous_status]:
                raise ValidationError("A resolved data request cannot be reopened or changed.")

        if obj.status != DataDeletionRequest.Status.REQUESTED:
            obj.reviewed_by = request.user
        else:
            obj.reviewed_by = None
        if obj.status in {DataDeletionRequest.Status.FULFILLED, DataDeletionRequest.Status.REJECTED}:
            obj.resolved_at = timezone.now()
        else:
            obj.resolved_at = None

        with transaction.atomic():
            super().save_model(request, obj, form, change)
            previous_status = previous["status"] if previous else None
            previous_note = previous["resolution_note"] if previous else None
            if previous_status != obj.status or previous_note != obj.resolution_note:
                summary = (
                    f"Data deletion request status changed to {obj.status}."
                    if previous_status != obj.status
                    else "Internal data deletion review note updated."
                )
                AuditLog.objects.create(
                    actor=request.user,
                    action="privacy.data_deletion_request.reviewed",
                    resource_type="data_deletion_request",
                    resource_id=str(obj.pk),
                    summary=summary,
                    source_ip=request.META.get("REMOTE_ADDR"),
                )


class SafeReadOnlyTokenAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OutstandingTokenAdmin(SafeReadOnlyTokenAdmin):
    list_display = ("user", "jti", "created_at", "expires_at")
    list_filter = ("created_at", "expires_at")
    search_fields = ("user__email", "jti")
    readonly_fields = ("user", "jti", "created_at", "expires_at")
    exclude = ("token",)


class BlacklistedTokenAdmin(SafeReadOnlyTokenAdmin):
    list_display = ("get_user", "get_jti", "blacklisted_at")
    search_fields = ("token__user__email", "token__jti")
    readonly_fields = ("blacklisted_at",)
    exclude = ("token",)

    @admin.display(description="User")
    def get_user(self, obj):
        return obj.token.user

    @admin.display(description="Token ID")
    def get_jti(self, obj):
        return obj.token.jti


admin.site.register(OutstandingToken, OutstandingTokenAdmin)
admin.site.register(BlacklistedToken, BlacklistedTokenAdmin)
