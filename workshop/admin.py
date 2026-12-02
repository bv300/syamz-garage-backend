from django.contrib import admin

from crm.models import AuditLog
from workshop.models import (
    Appointment,
    Estimate,
    EstimateLineItem,
    EstimateRevision,
    Invoice,
    InventoryAdjustment,
    JobCard,
    JobStatusLog,
    Part,
    Payment,
    PurchaseOrder,
    PurchaseOrderLine,
    Service,
    ServiceCategory,
    Supplier,
    Vehicle,
)


class EstimateLineItemInline(admin.TabularInline):
    model = EstimateLineItem
    extra = 0
    readonly_fields = ("customer_approved",)


class PurchaseOrderLineInline(admin.TabularInline):
    model = PurchaseOrderLine
    extra = 0


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "position", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "starting_price_aed", "estimated_minutes", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name", "category__name")
    list_select_related = ("category",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("make", "model", "plate_number", "emirate", "owner")
    list_filter = ("make", "fuel", "emirate")
    search_fields = ("make", "model", "plate_number", "owner__email")
    list_select_related = ("owner",)
    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        tracked_fields = (
            "current_odometer_km",
            "registration_expiry",
            "insurance_expiry",
            "warranty_expiry",
            "next_service_due_on",
            "next_service_due_km",
        )
        previous = None
        if change:
            previous = Vehicle.objects.filter(pk=obj.pk).values(*tracked_fields).first()
        super().save_model(request, obj, form, change)
        if previous is not None:
            changed = [field for field in tracked_fields if previous[field] != getattr(obj, field)]
            if changed:
                AuditLog.objects.create(
                    actor=request.user,
                    action="workshop.vehicle.schedule.updated",
                    resource_type="vehicle",
                    resource_id=str(obj.pk),
                    summary="Vehicle schedule updated: " + ", ".join(changed) + ".",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "vehicle", "service", "scheduled_for", "status")
    list_filter = ("status", "mode", "scheduled_for")
    search_fields = ("customer__email", "vehicle__plate_number", "service__name")
    list_select_related = ("customer", "vehicle", "service")
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "scheduled_for"


@admin.register(JobCard)
class JobCardAdmin(admin.ModelAdmin):
    list_display = ("id", "appointment", "assigned_technician", "status", "progress_percent", "updated_at")
    list_filter = ("status", "updated_at")
    search_fields = ("appointment__customer__email", "appointment__vehicle__plate_number")
    list_select_related = ("appointment__customer", "appointment__vehicle", "appointment__service", "assigned_technician")
    readonly_fields = ("status", "progress_percent", "created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        previous_status = None
        if change:
            previous_status = JobCard.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
        super().save_model(request, obj, form, change)
        if previous_status != obj.status:
            JobStatusLog.objects.create(
                job_card=obj,
                status=obj.status,
                actor=request.user,
                note=obj.customer_visible_note,
            )


@admin.register(JobStatusLog)
class JobStatusLogAdmin(admin.ModelAdmin):
    list_display = ("job_card", "status", "actor", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("job_card__appointment__customer__email", "note")
    list_select_related = ("job_card", "actor")
    readonly_fields = ("job_card", "status", "actor", "note", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Estimate)
class EstimateAdmin(admin.ModelAdmin):
    list_display = ("id", "job_card", "status", "total_aed", "updated_at")
    list_filter = ("status", "created_at")
    list_select_related = ("job_card__appointment__customer",)
    readonly_fields = (
        "job_card", "status", "version_number", "subtotal_aed", "discount_aed", "tax_aed", "total_aed",
        "approved_subtotal_aed", "approved_discount_aed", "approved_tax_aed", "approved_total_aed",
        "customer_approved_at", "customer_decided_at", "created_at", "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EstimateRevision)
class EstimateRevisionAdmin(admin.ModelAdmin):
    list_display = ("estimate", "version_number", "actor", "created_at")
    list_filter = ("created_at",)
    list_select_related = ("estimate", "actor")
    readonly_fields = ("estimate", "version_number", "subtotal_aed", "discount_aed", "tax_aed", "total_aed", "items_snapshot", "actor", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "job_card", "status", "total_aed", "issued_at")
    list_filter = ("status", "issued_at")
    search_fields = ("invoice_number", "job_card__appointment__customer__email")
    list_select_related = ("job_card__appointment__customer", "job_card__appointment__vehicle")
    readonly_fields = (
        "job_card", "invoice_number", "status", "subtotal_aed", "discount_aed", "tax_aed", "total_aed",
        "issued_at", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice", "method", "status", "amount_aed", "created_at")
    list_filter = ("method", "status", "created_at")
    search_fields = ("provider_reference", "invoice__invoice_number")
    list_select_related = ("invoice",)
    readonly_fields = ("invoice", "method", "status", "amount_aed", "provider_reference", "idempotency_key", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "contact_email", "contact_phone", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "contact_email")


@admin.register(Part)
class PartAdmin(admin.ModelAdmin):
    list_display = ("sku", "name", "stock_quantity", "reorder_level", "selling_price_aed", "is_active")
    list_filter = ("is_active",)
    search_fields = ("sku", "name", "compatible_vehicles")
    readonly_fields = ("stock_quantity", "updated_at")


@admin.register(InventoryAdjustment)
class InventoryAdjustmentAdmin(admin.ModelAdmin):
    list_display = ("part", "quantity_delta", "stock_quantity_after", "purchase_order", "created_by", "created_at")
    list_filter = ("created_at",)
    search_fields = ("part__sku", "part__name", "reason", "idempotency_key")
    list_select_related = ("part", "purchase_order", "created_by")
    readonly_fields = ("part", "purchase_order", "quantity_delta", "stock_quantity_after", "reason", "idempotency_key", "created_by", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("id", "supplier", "status", "created_by", "created_at")
    list_filter = ("status", "created_at")
    list_select_related = ("supplier", "created_by")
    inlines = (PurchaseOrderLineInline,)
    readonly_fields = ("supplier", "created_by", "status", "ordered_at", "expected_at", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
