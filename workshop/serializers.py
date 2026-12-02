from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta

from django.utils import timezone
from django.db import transaction
from rest_framework import serializers

from workshop.models import (
    Appointment,
    Estimate,
    EstimateLineItem,
    EstimateRevision,
    Invoice,
    InventoryAdjustment,
    JobCard,
    Part,
    Payment,
    PurchaseOrder,
    PurchaseOrderLine,
    Service,
    ServiceCategory,
    Supplier,
    Vehicle,
)


class ServiceCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceCategory
        fields = ("id", "name", "slug", "summary")


class ServiceSerializer(serializers.ModelSerializer):
    category = ServiceCategorySerializer(read_only=True)
    category_slug = serializers.SlugRelatedField(
        source="category", slug_field="slug", queryset=ServiceCategory.objects.filter(is_active=True), write_only=True
    )

    class Meta:
        model = Service
        fields = (
            "id",
            "name",
            "slug",
            "category",
            "category_slug",
            "description",
            "starting_price_aed",
            "estimated_minutes",
            "warranty_days",
        )
        read_only_fields = ("id",)


class VehicleSerializer(serializers.ModelSerializer):
    last_service_at = serializers.SerializerMethodField()
    health_status = serializers.SerializerMethodField()

    class Meta:
        model = Vehicle
        fields = (
            "id",
            "make",
            "model",
            "variant",
            "year",
            "colour",
            "fuel",
            "plate_number",
            "emirate",
            "current_odometer_km",
            "registration_expiry",
            "insurance_expiry",
            "warranty_expiry",
            "next_service_due_on",
            "next_service_due_km",
            "last_service_at",
            "health_status",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def get_last_service_at(self, obj):
        return getattr(obj, "last_service_at", None)

    def get_health_status(self, obj):
        due_on = obj.next_service_due_on
        due_km = obj.next_service_due_km
        if due_on is None and due_km is None:
            return "unknown"
        today = timezone.localdate()
        if (due_on is not None and due_on <= today) or (
            due_km is not None and obj.current_odometer_km >= due_km
        ):
            return "overdue"
        if due_on is not None and due_on <= today + timedelta(days=30):
            return "due_soon"
        return "ok"


class VehicleScheduleUpdateSerializer(serializers.ModelSerializer):
    current_odometer_km = serializers.IntegerField(min_value=0, max_value=2147483647, required=False)
    registration_expiry = serializers.DateField(required=False, allow_null=True)
    insurance_expiry = serializers.DateField(required=False, allow_null=True)
    warranty_expiry = serializers.DateField(required=False, allow_null=True)
    next_service_due_on = serializers.DateField(required=False, allow_null=True)
    next_service_due_km = serializers.IntegerField(min_value=0, max_value=2147483647, required=False, allow_null=True)

    class Meta:
        model = Vehicle
        fields = (
            "current_odometer_km",
            "registration_expiry",
            "insurance_expiry",
            "warranty_expiry",
            "next_service_due_on",
            "next_service_due_km",
        )

    def validate_current_odometer_km(self, value):
        if self.instance and value < self.instance.current_odometer_km:
            raise serializers.ValidationError("Odometer readings cannot go backwards.")
        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one vehicle schedule field to update.")
        return attrs


class AppointmentSerializer(serializers.ModelSerializer):
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    vehicle_summary = serializers.SerializerMethodField()
    service_name = serializers.CharField(source="service.name", read_only=True)
    estimated_minutes = serializers.IntegerField(source="service.estimated_minutes", read_only=True)
    has_job_card = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = (
            "id",
            "customer_email",
            "vehicle",
            "vehicle_summary",
            "service",
            "service_name",
            "estimated_minutes",
            "scheduled_for",
            "mode",
            "status",
            "has_job_card",
            "customer_notes",
            "created_at",
        )
        read_only_fields = (
            "id",
            "customer_email",
            "vehicle_summary",
            "service_name",
            "status",
            "has_job_card",
            "created_at",
        )

    def get_vehicle_summary(self, obj):
        vehicle = obj.vehicle
        return f"{vehicle.make} {vehicle.model} · {vehicle.plate_number}"

    def get_has_job_card(self, obj):
        return hasattr(obj, "job_card")

    def validate(self, attrs):
        scheduled_for = attrs.get("scheduled_for")
        if scheduled_for and scheduled_for <= timezone.now():
            raise serializers.ValidationError({"scheduled_for": "Choose a future appointment time."})
        vehicle = attrs.get("vehicle")
        if vehicle and vehicle.owner_id != self.context["request"].user.id:
            raise serializers.ValidationError({"vehicle": "Choose one of your own vehicles."})
        service = attrs.get("service")
        if service and not service.is_active:
            raise serializers.ValidationError({"service": "This service is currently unavailable."})
        return attrs

    def create(self, validated_data):
        validated_data["customer"] = self.context["request"].user
        return super().create(validated_data)


class JobCardSerializer(serializers.ModelSerializer):
    customer_email = serializers.EmailField(source="appointment.customer.email", read_only=True)
    vehicle_summary = serializers.SerializerMethodField()
    service_name = serializers.CharField(source="appointment.service.name", read_only=True)
    assigned_technician_name = serializers.SerializerMethodField()
    invoice_status = serializers.SerializerMethodField()
    invoice_number = serializers.SerializerMethodField()

    class Meta:
        model = JobCard
        fields = (
            "id",
            "customer_email",
            "vehicle_summary",
            "service_name",
            "assigned_technician_name",
            "status",
            "progress_percent",
            "expected_completion",
            "customer_visible_note",
            "invoice_status",
            "invoice_number",
            "updated_at",
        )

    def get_vehicle_summary(self, obj):
        vehicle = obj.appointment.vehicle
        return f"{vehicle.make} {vehicle.model} · {vehicle.plate_number}"

    def get_assigned_technician_name(self, obj):
        technician = obj.assigned_technician
        if technician is None:
            return None
        return technician.get_full_name() or technician.email

    def _invoice(self, obj):
        try:
            return obj.invoice
        except Invoice.DoesNotExist:
            return None

    def get_invoice_status(self, obj):
        invoice = self._invoice(obj)
        return invoice.status if invoice else None

    def get_invoice_number(self, obj):
        invoice = self._invoice(obj)
        return invoice.invoice_number if invoice else None


class CustomerServiceHistorySerializer(serializers.ModelSerializer):
    vehicle = serializers.IntegerField(source="appointment.vehicle_id", read_only=True)
    service_name = serializers.CharField(source="appointment.service.name", read_only=True)
    vehicle_summary = serializers.SerializerMethodField()
    delivered_at = serializers.DateTimeField(source="customer_delivered_at", read_only=True, allow_null=True)
    timeline = serializers.SerializerMethodField()

    class Meta:
        model = JobCard
        fields = ("id", "vehicle", "service_name", "vehicle_summary", "delivered_at", "timeline")

    def get_vehicle_summary(self, obj):
        vehicle = obj.appointment.vehicle
        return f"{vehicle.make} {vehicle.model} · {vehicle.plate_number}"

    def get_timeline(self, obj):
        timeline = []
        previous_status = None
        for entry in getattr(obj, "customer_timeline", ()):
            if entry.status == previous_status:
                continue
            timeline.append({"status": entry.get_status_display(), "created_at": entry.created_at})
            previous_status = entry.status
        return timeline


class AppointmentStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=(Appointment.Status.CONFIRMED, Appointment.Status.CANCELLED),
    )


class AppointmentRescheduleSerializer(serializers.Serializer):
    scheduled_for = serializers.DateTimeField()

    def validate_scheduled_for(self, value):
        if value <= timezone.now():
            raise serializers.ValidationError("Choose a future appointment time.")
        return value


class JobStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=JobCard.Status.choices)
    progress_percent = serializers.IntegerField(min_value=0, max_value=100, required=False)
    customer_visible_note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class EstimateLineItemSerializer(serializers.ModelSerializer):
    line_total_aed = serializers.SerializerMethodField()

    class Meta:
        model = EstimateLineItem
        fields = (
            "id",
            "description",
            "quantity",
            "unit_price_aed",
            "discount_aed",
            "tax_aed",
            "line_total_aed",
            "is_labour",
            "customer_approved",
        )

    def get_line_total_aed(self, obj):
        line_subtotal = (obj.quantity * obj.unit_price_aed).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return line_subtotal - obj.discount_aed + obj.tax_aed


class EstimateLineItemInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=240)
    quantity = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal("0.01"))
    unit_price_aed = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.00"))
    discount_aed = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    tax_aed = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    is_labour = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        line_subtotal = (attrs["quantity"] * attrs["unit_price_aed"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if attrs["discount_aed"] > line_subtotal:
            raise serializers.ValidationError({"discount_aed": "A line discount cannot exceed its subtotal."})
        return attrs


class EstimateWriteSerializer(serializers.Serializer):
    items = EstimateLineItemInputSerializer(many=True, allow_empty=False, max_length=100)

    def validate(self, attrs):
        items = attrs["items"]
        subtotal = sum(
            (
                (item["quantity"] * item["unit_price_aed"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                for item in items
            ),
            Decimal("0.00"),
        )
        discount = sum((item["discount_aed"] for item in items), Decimal("0.00"))
        tax = sum((item["tax_aed"] for item in items), Decimal("0.00"))
        maximum = Decimal("9999999999.99")
        if subtotal > maximum or discount > maximum or tax > maximum or subtotal - discount + tax > maximum:
            raise serializers.ValidationError("Estimate totals exceed the supported AED amount.")
        attrs["subtotal_aed"] = subtotal
        attrs["discount_aed"] = discount
        attrs["tax_aed"] = tax
        attrs["total_aed"] = subtotal - discount + tax
        return attrs


class CustomerEstimateSerializer(serializers.ModelSerializer):
    job_card_id = serializers.IntegerField(read_only=True)
    service_name = serializers.CharField(source="job_card.appointment.service.name", read_only=True)
    vehicle_summary = serializers.SerializerMethodField()
    items = EstimateLineItemSerializer(many=True, read_only=True)
    revisions = serializers.SerializerMethodField()

    class Meta:
        model = Estimate
        fields = (
            "id",
            "job_card_id",
            "service_name",
            "vehicle_summary",
            "status",
            "version_number",
            "subtotal_aed",
            "discount_aed",
            "tax_aed",
            "total_aed",
            "approved_subtotal_aed",
            "approved_discount_aed",
            "approved_tax_aed",
            "approved_total_aed",
            "items",
            "revisions",
            "created_at",
            "updated_at",
            "customer_approved_at",
            "customer_decided_at",
        )
        read_only_fields = fields

    def get_vehicle_summary(self, obj):
        vehicle = obj.job_card.appointment.vehicle
        return f"{vehicle.make} {vehicle.model} · {vehicle.plate_number}"

    def get_revisions(self, obj):
        return EstimateRevisionSerializer(obj.revisions.all(), many=True).data


class EstimateDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=(Estimate.Status.APPROVED, Estimate.Status.REJECTED))
    approved_item_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False
    )

    def validate(self, attrs):
        item_ids = attrs.get("approved_item_ids", [])
        if len(item_ids) != len(set(item_ids)):
            raise serializers.ValidationError({"approved_item_ids": "Each line item may appear only once."})
        if attrs["decision"] == Estimate.Status.REJECTED and item_ids:
            raise serializers.ValidationError({"approved_item_ids": "A rejected estimate cannot include approved items."})
        return attrs


class EstimateRevisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = EstimateRevision
        fields = (
            "id",
            "version_number",
            "subtotal_aed",
            "discount_aed",
            "tax_aed",
            "total_aed",
            "items_snapshot",
            "created_at",
        )
        read_only_fields = fields


class StaffPaymentCreateSerializer(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    method = serializers.ChoiceField(choices=(Payment.Method.CASH, Payment.Method.CARD, Payment.Method.BANK_TRANSFER))
    amount_aed = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    provider_reference = serializers.CharField(max_length=120, required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["method"] in {Payment.Method.CARD, Payment.Method.BANK_TRANSFER} and not attrs.get("provider_reference", "").strip():
            raise serializers.ValidationError({"provider_reference": "Enter the terminal or transfer receipt reference."})
        attrs["provider_reference"] = attrs.get("provider_reference", "").strip()
        return attrs


class CustomerInvoicePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ("id", "method", "status", "amount_aed", "created_at")


class CustomerInvoiceSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="job_card.appointment.service.name", read_only=True)
    vehicle_summary = serializers.SerializerMethodField()
    payments = CustomerInvoicePaymentSerializer(many=True, read_only=True)
    amount_paid_aed = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    balance_due_aed = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = (
            "id",
            "invoice_number",
            "service_name",
            "vehicle_summary",
            "status",
            "subtotal_aed",
            "discount_aed",
            "tax_aed",
            "total_aed",
            "amount_paid_aed",
            "balance_due_aed",
            "issued_at",
            "payments",
        )
        read_only_fields = fields

    def get_vehicle_summary(self, obj):
        vehicle = obj.job_card.appointment.vehicle
        return f"{vehicle.make} {vehicle.model} · {vehicle.plate_number}"

    def get_balance_due_aed(self, obj):
        return max(obj.total_aed - obj.amount_paid_aed, Decimal("0.00"))


class PartSerializer(serializers.ModelSerializer):
    needs_reorder = serializers.SerializerMethodField()
    cost_aed = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.00"))
    selling_price_aed = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.00"))

    class Meta:
        model = Part
        fields = (
            "id", "sku", "name", "compatible_vehicles", "cost_aed", "selling_price_aed",
            "stock_quantity", "reorder_level", "needs_reorder", "is_active", "updated_at",
        )
        read_only_fields = ("id", "stock_quantity", "needs_reorder", "updated_at")

    def get_needs_reorder(self, obj):
        return obj.stock_quantity <= obj.reorder_level


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = ("id", "name", "contact_email", "contact_phone", "is_active", "created_at")
        read_only_fields = ("id", "created_at")


class InventoryAdjustmentCreateSerializer(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    quantity_delta = serializers.IntegerField(min_value=-100000, max_value=100000)
    reason = serializers.CharField(max_length=240, trim_whitespace=True)

    def validate_quantity_delta(self, value):
        if value == 0:
            raise serializers.ValidationError("Quantity change must not be zero.")
        return value

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("Enter why the stock is changing.")
        return value


class InventoryAdjustmentSerializer(serializers.ModelSerializer):
    part_sku = serializers.CharField(source="part.sku", read_only=True)
    performed_by = serializers.EmailField(source="created_by.email", read_only=True)

    class Meta:
        model = InventoryAdjustment
        fields = ("id", "part", "part_sku", "purchase_order", "quantity_delta", "stock_quantity_after", "reason", "idempotency_key", "performed_by", "created_at")
        read_only_fields = fields


class PurchaseOrderLineInputSerializer(serializers.Serializer):
    part = serializers.PrimaryKeyRelatedField(queryset=Part.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    unit_cost_aed = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))


class PurchaseOrderLineSerializer(serializers.ModelSerializer):
    part_sku = serializers.CharField(source="part.sku", read_only=True)
    part_name = serializers.CharField(source="part.name", read_only=True)

    class Meta:
        model = PurchaseOrderLine
        fields = ("id", "part", "part_sku", "part_name", "quantity", "unit_cost_aed")
        read_only_fields = fields


class PurchaseOrderCreateSerializer(serializers.ModelSerializer):
    supplier = serializers.PrimaryKeyRelatedField(queryset=Supplier.objects.filter(is_active=True))
    created_by = serializers.HiddenField(default=serializers.CurrentUserDefault())
    items = PurchaseOrderLineInputSerializer(many=True, min_length=1, max_length=100)

    class Meta:
        model = PurchaseOrder
        fields = ("id", "supplier", "created_by", "expected_at", "items")
        read_only_fields = ("id",)

    def validate_items(self, items):
        part_ids = [line["part"].pk for line in items]
        if len(part_ids) != len(set(part_ids)):
            raise serializers.ValidationError("Add each part once and combine its quantity into one line.")
        return items

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop("items")
        order = PurchaseOrder.objects.create(**validated_data)
        PurchaseOrderLine.objects.bulk_create([
            PurchaseOrderLine(purchase_order=order, **line) for line in items
        ])
        return order


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True)
    items = PurchaseOrderLineSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseOrder
        fields = ("id", "supplier", "supplier_name", "status", "created_by_email", "ordered_at", "expected_at", "created_at", "items")
        read_only_fields = fields
