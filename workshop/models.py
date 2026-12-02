from decimal import Decimal
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class ServiceCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=110, unique=True)
    summary = models.CharField(max_length=240, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ("position", "name")

    def __str__(self):
        return self.name


class Service(models.Model):
    category = models.ForeignKey(ServiceCategory, on_delete=models.PROTECT, related_name="services")
    name = models.CharField(max_length=140)
    slug = models.SlugField(max_length=150, unique=True)
    description = models.TextField(blank=True)
    starting_price_aed = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    estimated_minutes = models.PositiveSmallIntegerField(default=60)
    warranty_days = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ("category__position", "name")
        indexes = [models.Index(fields=("is_active", "category"), name="service_active_category")]

    def __str__(self):
        return self.name


class Vehicle(models.Model):
    class Fuel(models.TextChoices):
        PETROL = "petrol", "Petrol"
        DIESEL = "diesel", "Diesel"
        HYBRID = "hybrid", "Hybrid"
        ELECTRIC = "electric", "Electric"
        OTHER = "other", "Other"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vehicles")
    make = models.CharField(max_length=80)
    model = models.CharField(max_length=80)
    variant = models.CharField(max_length=80, blank=True)
    year = models.PositiveSmallIntegerField(validators=[MinValueValidator(1950), MaxValueValidator(2100)])
    colour = models.CharField(max_length=40, blank=True)
    fuel = models.CharField(max_length=12, choices=Fuel.choices, default=Fuel.PETROL)
    plate_number = models.CharField(max_length=24, db_index=True)
    emirate = models.CharField(max_length=24, blank=True)
    current_odometer_km = models.PositiveIntegerField(default=0)
    registration_expiry = models.DateField(null=True, blank=True)
    insurance_expiry = models.DateField(null=True, blank=True)
    warranty_expiry = models.DateField(null=True, blank=True)
    next_service_due_on = models.DateField(null=True, blank=True)
    next_service_due_km = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(fields=("owner", "emirate", "plate_number"), name="vehicle_owner_plate_unique"),
        ]

    def __str__(self):
        return f"{self.make} {self.model} ({self.plate_number})"


class Appointment(models.Model):
    class Mode(models.TextChoices):
        DROPOFF = "dropoff", "Drop-off"
        PICKUP = "pickup", "Pick-up and delivery"
        MOBILE = "mobile", "Mobile service"

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No-show"
        COMPLETED = "completed", "Completed"

    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="appointments")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="appointments")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="appointments")
    scheduled_for = models.DateTimeField(db_index=True)
    mode = models.CharField(max_length=12, choices=Mode.choices, default=Mode.DROPOFF)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    customer_notes = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("scheduled_for", "id")
        indexes = [models.Index(fields=("status", "scheduled_for"), name="appointment_status_date")]

    def __str__(self):
        return f"{self.customer.email} · {self.service.name} · {self.scheduled_for:%Y-%m-%d %H:%M}"


class JobCard(models.Model):
    class Status(models.TextChoices):
        CHECKED_IN = "checked_in", "Checked-in"
        INSPECTION = "inspection", "Inspection"
        ESTIMATE_READY = "estimate_ready", "Estimate ready"
        APPROVED = "approved", "Approved"
        WAITING_FOR_PARTS = "waiting_for_parts", "Waiting for parts"
        WORK_IN_PROGRESS = "work_in_progress", "Work in progress"
        QUALITY_CHECK = "quality_check", "Quality check"
        READY = "ready", "Ready"
        INVOICE_PAYMENT = "invoice_payment", "Invoice and payment"
        DELIVERED = "delivered", "Delivered"

    appointment = models.OneToOneField(Appointment, on_delete=models.PROTECT, related_name="job_card")
    assigned_technician = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_job_cards",
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.CHECKED_IN, db_index=True)
    progress_percent = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    expected_completion = models.DateTimeField(null=True, blank=True)
    customer_visible_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at",)
        indexes = [models.Index(fields=("status", "updated_at"), name="job_status_updated")]

    def __str__(self):
        return f"Job #{self.pk} · {self.get_status_display()}"


class JobStatusLog(models.Model):
    job_card = models.ForeignKey(JobCard, on_delete=models.CASCADE, related_name="status_history")
    status = models.CharField(max_length=24, choices=JobCard.Status.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("created_at", "id")
        indexes = [models.Index(fields=("job_card", "status", "created_at"), name="job_status_history_time")]


class Estimate(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent for approval"
        APPROVED = "approved", "Approved"
        PARTIALLY_APPROVED = "partially_approved", "Partially approved"
        REJECTED = "rejected", "Rejected"

    job_card = models.OneToOneField(JobCard, on_delete=models.PROTECT, related_name="estimate")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT, db_index=True)
    version_number = models.PositiveSmallIntegerField(default=1)
    subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    tax_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    total_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    approved_subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0.00"))])
    approved_discount_aed = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0.00"))])
    approved_tax_aed = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0.00"))])
    approved_total_aed = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0.00"))])
    customer_approved_at = models.DateTimeField(null=True, blank=True)
    customer_decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(discount_aed__lte=models.F("subtotal_aed")), name="estimate_discount_limit"),
            models.CheckConstraint(
                condition=(
                    models.Q(subtotal_aed__gte=0)
                    & models.Q(discount_aed__gte=0)
                    & models.Q(tax_aed__gte=0)
                    & models.Q(total_aed__gte=0)
                ),
                name="estimate_amounts_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(total_aed=models.F("subtotal_aed") - models.F("discount_aed") + models.F("tax_aed")),
                name="estimate_total_matches_lines",
            ),
        ]

    def snapshot_revision(self, actor=None):
        line_items = [
            {
                "id": item.pk,
                "description": item.description,
                "quantity": str(item.quantity),
                "unit_price_aed": str(item.unit_price_aed),
                "discount_aed": str(item.discount_aed),
                "tax_aed": str(item.tax_aed),
                "is_labour": item.is_labour,
            }
            for item in self.items.order_by("pk")
        ]
        return EstimateRevision.objects.get_or_create(
            estimate=self,
            version_number=self.version_number,
            defaults={
                "subtotal_aed": self.subtotal_aed,
                "discount_aed": self.discount_aed,
                "tax_aed": self.tax_aed,
                "total_aed": self.total_aed,
                "items_snapshot": line_items,
                "actor": actor,
            },
        )[0]


class EstimateLineItem(models.Model):
    estimate = models.ForeignKey(Estimate, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=240)
    quantity = models.DecimalField(max_digits=8, decimal_places=2, default=1, validators=[MinValueValidator(Decimal("0.01"))])
    unit_price_aed = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
    discount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    tax_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    is_labour = models.BooleanField(default=False)
    customer_approved = models.BooleanField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(quantity__gt=0)
                    & models.Q(unit_price_aed__gte=0)
                    & models.Q(discount_aed__gte=0)
                    & models.Q(tax_aed__gte=0)
                ),
                name="estimate_line_amounts_nonnegative",
            ),
        ]


class EstimateRevision(models.Model):
    estimate = models.ForeignKey(Estimate, on_delete=models.CASCADE, related_name="revisions")
    version_number = models.PositiveSmallIntegerField()
    subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2)
    discount_aed = models.DecimalField(max_digits=12, decimal_places=2)
    tax_aed = models.DecimalField(max_digits=12, decimal_places=2)
    total_aed = models.DecimalField(max_digits=12, decimal_places=2)
    items_snapshot = models.JSONField(default=list)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("estimate_id", "version_number")
        constraints = [
            models.UniqueConstraint(fields=("estimate", "version_number"), name="estimate_rev_version_uniq"),
        ]

    def __str__(self):
        return f"Estimate #{self.estimate_id} · v{self.version_number}"


class Invoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PARTIALLY_PAID = "partially_paid", "Partially paid"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    job_card = models.OneToOneField(JobCard, on_delete=models.PROTECT, related_name="invoice")
    invoice_number = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT, db_index=True)
    subtotal_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    discount_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    tax_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    total_aed = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0.00"))])
    issued_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(discount_aed__lte=models.F("subtotal_aed")), name="invoice_discount_limit"),
            models.CheckConstraint(
                condition=(
                    models.Q(subtotal_aed__gte=0)
                    & models.Q(discount_aed__gte=0)
                    & models.Q(tax_aed__gte=0)
                    & models.Q(total_aed__gte=0)
                ),
                name="invoice_amounts_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(total_aed=models.F("subtotal_aed") - models.F("discount_aed") + models.F("tax_aed")),
                name="invoice_total_matches_lines",
            ),
        ]


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        ONLINE = "online", "Online gateway"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=16, choices=Method.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    amount_aed = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    provider_reference = models.CharField(max_length=120, blank=True)
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_aed__gt=0), name="payment_amount_positive"),
        ]
        indexes = [
            models.Index(fields=("invoice", "status", "created_at"), name="payment_invoice_status_date"),
            models.Index(fields=("status", "created_at"), name="payment_status_created"),
        ]


class Supplier(models.Model):
    name = models.CharField(max_length=160)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Part(models.Model):
    sku = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=160)
    compatible_vehicles = models.CharField(max_length=500, blank=True)
    cost_aed = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    selling_price_aed = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    stock_quantity = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name",)
        indexes = [models.Index(fields=("is_active", "stock_quantity"), name="part_stock_status")]

    def __str__(self):
        return f"{self.sku} · {self.name}"


class InventoryAdjustment(models.Model):
    part = models.ForeignKey(Part, on_delete=models.PROTECT, related_name="adjustments")
    purchase_order = models.ForeignKey(
        "workshop.PurchaseOrder", on_delete=models.PROTECT, related_name="stock_adjustments", null=True, blank=True
    )
    quantity_delta = models.IntegerField()
    stock_quantity_after = models.PositiveIntegerField()
    reason = models.CharField(max_length=240)
    idempotency_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(condition=~models.Q(quantity_delta=0), name="inventory_delta_nonzero"),
        ]
        indexes = [models.Index(fields=("part", "created_at"), name="inventory_part_created")]


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    ordered_at = models.DateTimeField(null=True, blank=True)
    expected_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PurchaseOrderLine(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    part = models.ForeignKey(Part, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost_aed = models.DecimalField(max_digits=10, decimal_places=2)
