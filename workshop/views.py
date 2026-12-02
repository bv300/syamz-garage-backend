from django.db import transaction
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, time, timedelta
import secrets

from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.db.models import Avg, Count, DecimalField, OuterRef, Prefetch, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils.dateparse import parse_date
from django.utils import timezone
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsCustomerManager, IsEstimateManager, IsGarageCustomer, IsInvoiceManager, IsWorkshopStaff
from api.pagination import DefaultPagination
from accounts.models import User
from crm.models import AuditLog, Campaign, Feedback, Lead
from crm.notifications import notify_customer
from engagement.models import Referral
from workshop.models import (
    Appointment,
    Estimate,
    EstimateLineItem,
    Invoice,
    JobCard,
    JobStatusLog,
    Payment,
    Service,
    ServiceCategory,
    Vehicle,
)
from workshop.permissions import IsVehicleOwnerOrGarageStaff
from workshop.serializers import (
    AppointmentSerializer,
    AppointmentRescheduleSerializer,
    AppointmentStatusUpdateSerializer,
    CustomerInvoicePaymentSerializer,
    CustomerEstimateSerializer,
    CustomerInvoiceSerializer,
    CustomerServiceHistorySerializer,
    EstimateDecisionSerializer,
    EstimateWriteSerializer,
    JobCardSerializer,
    JobStatusUpdateSerializer,
    ServiceCategorySerializer,
    ServiceSerializer,
    StaffPaymentCreateSerializer,
    VehicleSerializer,
    VehicleScheduleUpdateSerializer,
)

CURRENCY_QUANTUM = Decimal("0.01")


def money(value):
    return value.quantize(CURRENCY_QUANTUM, rounding=ROUND_HALF_UP)


class ServiceCategoryViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = ServiceCategorySerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "public"

    def get_queryset(self):
        return ServiceCategory.objects.filter(is_active=True).order_by("position", "name")


class ServiceViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = ServiceSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "public"
    filterset_fields = ("category__slug",)

    def get_queryset(self):
        return Service.objects.filter(is_active=True, category__is_active=True).select_related("category")


@method_decorator(never_cache, name="dispatch")
class VehicleViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = VehicleSerializer
    permission_classes = (IsAuthenticated, IsVehicleOwnerOrGarageStaff)
    pagination_class = DefaultPagination
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_serializer_class(self):
        if self.action in {"update", "partial_update"}:
            return VehicleScheduleUpdateSerializer
        return VehicleSerializer

    def get_queryset(self):
        user = self.request.user
        last_service = JobStatusLog.objects.filter(
            job_card__appointment__vehicle_id=OuterRef("pk"),
            status=JobCard.Status.DELIVERED,
        ).order_by("-created_at").values("created_at")[:1]
        queryset = Vehicle.objects.select_related("owner").annotate(
            last_service_at=Subquery(last_service),
        ).order_by("-created_at")
        if user.is_superuser or user.role in {"owner", "advisor", "store_manager"}:
            return queryset
        return queryset.filter(owner=user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def perform_update(self, serializer):
        fields = (
            "current_odometer_km",
            "registration_expiry",
            "insurance_expiry",
            "warranty_expiry",
            "next_service_due_on",
            "next_service_due_km",
        )
        with transaction.atomic():
            vehicle = Vehicle.objects.select_for_update().get(pk=serializer.instance.pk)
            requested_odometer = serializer.validated_data.get("current_odometer_km")
            if requested_odometer is not None and requested_odometer < vehicle.current_odometer_km:
                raise ValidationError({"current_odometer_km": "Odometer readings cannot go backwards."})
            previous = {field: getattr(vehicle, field) for field in fields}
            serializer.instance = vehicle
            updated = serializer.save()
            changed = [field for field in fields if previous[field] != getattr(updated, field)]
            if changed:
                AuditLog.objects.create(
                    actor=self.request.user,
                    action="workshop.vehicle.schedule.updated",
                    resource_type="vehicle",
                    resource_id=str(updated.pk),
                    summary="Vehicle schedule updated: " + ", ".join(changed) + ".",
                    source_ip=self.request.META.get("REMOTE_ADDR"),
                )


@method_decorator(never_cache, name="dispatch")
class AppointmentViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = AppointmentSerializer
    permission_classes = (IsAuthenticated,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "booking"

    def get_permissions(self):
        if self.action in {"set_status", "create_job_card"}:
            return [IsCustomerManager()]
        route_name = getattr(getattr(self.request, "resolver_match", None), "url_name", "")
        if route_name.startswith("staff-appointment-"):
            return super().get_permissions()
        if self.action in {"list", "create", "retrieve", "customer_cancel", "customer_reschedule"}:
            return [IsGarageCustomer()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        queryset = Appointment.objects.select_related("customer", "vehicle", "service", "job_card").order_by(
            "-scheduled_for", "-id"
        )
        if user.is_superuser or user.role in {"owner", "advisor", "store_manager"}:
            return queryset
        if user.role == "accountant":
            return queryset.filter(Q(status=JobCard.Status.READY) | Q(invoice__isnull=False))
        if user.role == "technician":
            return queryset.filter(job_card__assigned_technician=user)
        if user.role == "customer":
            return queryset.filter(customer=user)
        return queryset.none()

    def perform_create(self, serializer):
        with transaction.atomic():
            appointment = serializer.save()
            notify_customer(
                recipient_id=appointment.customer_id,
                event="appointment_requested",
                title="Appointment request received",
                message="Your appointment request has been received. The garage will confirm the time.",
                resource_type="appointment",
                resource_id=appointment.pk,
            )

    @action(detail=True, methods=("post",), url_path="status")
    def set_status(self, request, pk=None):
        appointment = self.get_object()
        serializer = AppointmentStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        allowed_transitions = {
            Appointment.Status.REQUESTED: {Appointment.Status.CONFIRMED, Appointment.Status.CANCELLED},
            Appointment.Status.CONFIRMED: {Appointment.Status.CANCELLED},
        }
        if new_status == appointment.status:
            return Response(AppointmentSerializer(appointment, context=self.get_serializer_context()).data)
        if new_status not in allowed_transitions.get(appointment.status, set()):
            raise ValidationError({"status": "This appointment cannot move to the requested status."})

        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            previous_status = appointment.status
            if new_status not in allowed_transitions.get(previous_status, set()):
                raise ValidationError({"status": "This appointment changed. Reload before trying again."})
            appointment.status = new_status
            appointment.save(update_fields=("status", "updated_at"))
            AuditLog.objects.create(
                actor=request.user,
                action=f"appointment.{new_status}",
                resource_type="Appointment",
                resource_id=str(appointment.pk),
                summary=f"Appointment status changed from {previous_status} to {new_status}.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
            notify_customer(
                recipient_id=appointment.customer_id,
                event=f"appointment_{new_status}",
                title="Appointment confirmed" if new_status == Appointment.Status.CONFIRMED else "Appointment cancelled",
                message=(
                    "Your appointment has been confirmed."
                    if new_status == Appointment.Status.CONFIRMED
                    else "Your appointment has been cancelled."
                ),
                resource_type="appointment",
                resource_id=appointment.pk,
            )
        return Response(AppointmentSerializer(appointment, context=self.get_serializer_context()).data)

    @action(detail=True, methods=("post",), url_path="cancel")
    def customer_cancel(self, request, pk=None):
        appointment = self.get_object()
        with transaction.atomic():
            try:
                appointment = Appointment.objects.select_for_update().get(pk=appointment.pk, customer=request.user)
            except Appointment.DoesNotExist as exc:
                raise NotFound from exc
            if appointment.status == Appointment.Status.CANCELLED:
                return Response(AppointmentSerializer(appointment, context=self.get_serializer_context()).data)
            if appointment.status != Appointment.Status.REQUESTED:
                raise ValidationError({"status": "Only requests awaiting garage confirmation can be cancelled here."})
            appointment.status = Appointment.Status.CANCELLED
            appointment.save(update_fields=("status", "updated_at"))
            AuditLog.objects.create(
                actor=request.user,
                action="appointment.customer_cancelled",
                resource_type="Appointment",
                resource_id=str(appointment.pk),
                summary="Customer cancelled an appointment request.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
            notify_customer(
                recipient_id=appointment.customer_id,
                event="appointment_customer_cancelled",
                title="Appointment request cancelled",
                message="Your appointment request has been cancelled.",
                resource_type="appointment",
                resource_id=appointment.pk,
            )
        return Response(AppointmentSerializer(appointment, context=self.get_serializer_context()).data)

    @action(detail=True, methods=("post",), url_path="reschedule")
    def customer_reschedule(self, request, pk=None):
        appointment = self.get_object()
        serializer = AppointmentRescheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        scheduled_for = serializer.validated_data["scheduled_for"]
        with transaction.atomic():
            try:
                appointment = Appointment.objects.select_for_update().get(pk=appointment.pk, customer=request.user)
            except Appointment.DoesNotExist as exc:
                raise NotFound from exc
            if appointment.status != Appointment.Status.REQUESTED:
                raise ValidationError({"status": "Only requests awaiting garage confirmation can be rescheduled here."})
            if scheduled_for <= timezone.now():
                raise ValidationError({"scheduled_for": "Choose a future appointment time."})
            if appointment.scheduled_for != scheduled_for:
                appointment.scheduled_for = scheduled_for
                appointment.save(update_fields=("scheduled_for", "updated_at"))
                AuditLog.objects.create(
                    actor=request.user,
                    action="appointment.customer_rescheduled",
                    resource_type="Appointment",
                    resource_id=str(appointment.pk),
                    summary="Customer rescheduled an appointment request.",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )
        return Response(AppointmentSerializer(appointment, context=self.get_serializer_context()).data)

    @action(detail=True, methods=("post",), url_path="create-job")
    def create_job_card(self, request, pk=None):
        appointment = self.get_object()
        with transaction.atomic():
            appointment = Appointment.objects.select_for_update().get(pk=appointment.pk)
            if appointment.status != Appointment.Status.CONFIRMED:
                raise ValidationError({"status": "Confirm the appointment before creating a job card."})
            job_card, created = JobCard.objects.get_or_create(appointment=appointment)
            if created:
                JobStatusLog.objects.create(
                    job_card=job_card,
                    status=job_card.status,
                    actor=request.user,
                    note="Job card created from a confirmed appointment.",
                )
                AuditLog.objects.create(
                    actor=request.user,
                    action="job_card.create",
                    resource_type="JobCard",
                    resource_id=str(job_card.pk),
                    summary=f"Job card created for appointment {appointment.pk}.",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )
        response_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(JobCardSerializer(job_card, context=self.get_serializer_context()).data, status=response_status)


@method_decorator(never_cache, name="dispatch")
class JobCardViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = JobCardSerializer
    permission_classes = (IsAuthenticated,)
    pagination_class = DefaultPagination

    def get_queryset(self):
        user = self.request.user
        queryset = JobCard.objects.select_related(
            "appointment__customer", "appointment__vehicle", "appointment__service", "assigned_technician", "invoice"
        ).order_by("-updated_at")
        if user.is_superuser or user.role in {"owner", "advisor", "store_manager"}:
            return queryset
        if user.role == "technician":
            return queryset.filter(assigned_technician=user)
        if user.role == "customer":
            return queryset.filter(appointment__customer=user)
        return queryset.none()

    def get_permissions(self):
        if self.action == "set_status":
            return [IsWorkshopStaff()]
        return [IsAuthenticated()]

    @action(detail=True, methods=("post",), url_path="status")
    def set_status(self, request, pk=None):
        job_card = self.get_object()
        customer_id = job_card.appointment.customer_id
        if request.user.role == "technician" and job_card.assigned_technician_id != request.user.id:
            return Response({"detail": "You can only update jobs assigned to you."}, status=status.HTTP_403_FORBIDDEN)

        serializer = JobStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        transitions = {
            JobCard.Status.CHECKED_IN: {JobCard.Status.INSPECTION},
            JobCard.Status.INSPECTION: {JobCard.Status.ESTIMATE_READY},
            JobCard.Status.ESTIMATE_READY: {JobCard.Status.APPROVED},
            JobCard.Status.APPROVED: {JobCard.Status.WAITING_FOR_PARTS, JobCard.Status.WORK_IN_PROGRESS},
            JobCard.Status.WAITING_FOR_PARTS: {JobCard.Status.WORK_IN_PROGRESS},
            JobCard.Status.WORK_IN_PROGRESS: {JobCard.Status.QUALITY_CHECK},
            JobCard.Status.QUALITY_CHECK: {JobCard.Status.WORK_IN_PROGRESS, JobCard.Status.READY},
            JobCard.Status.READY: {JobCard.Status.INVOICE_PAYMENT},
            JobCard.Status.INVOICE_PAYMENT: {JobCard.Status.DELIVERED},
            JobCard.Status.DELIVERED: set(),
        }
        if new_status != job_card.status and new_status not in transitions.get(job_card.status, set()):
            raise ValidationError({"status": "This job cannot move to the requested status."})

        progress_defaults = {
            JobCard.Status.CHECKED_IN: 0,
            JobCard.Status.INSPECTION: 15,
            JobCard.Status.ESTIMATE_READY: 25,
            JobCard.Status.APPROVED: 35,
            JobCard.Status.WAITING_FOR_PARTS: 35,
            JobCard.Status.WORK_IN_PROGRESS: 70,
            JobCard.Status.QUALITY_CHECK: 90,
            JobCard.Status.READY: 95,
            JobCard.Status.INVOICE_PAYMENT: 98,
            JobCard.Status.DELIVERED: 100,
        }
        with transaction.atomic():
            job_card = JobCard.objects.select_for_update().get(pk=job_card.pk)
            if (
                not request.user.is_superuser
                and request.user.role == "technician"
                and job_card.assigned_technician_id != request.user.id
            ):
                raise PermissionDenied("You can only update jobs assigned to you.")
            previous_status = job_card.status
            status_changed = new_status != previous_status
            if status_changed and new_status not in transitions.get(previous_status, set()):
                raise ValidationError({"status": "This job changed. Reload before trying again."})
            requested_progress = serializer.validated_data.get(
                "progress_percent",
                progress_defaults[new_status] if status_changed else job_card.progress_percent,
            )
            requested_note = serializer.validated_data.get("customer_visible_note", job_card.customer_visible_note)
            progress_changed = requested_progress != job_card.progress_percent
            note_changed = requested_note != job_card.customer_visible_note
            if not status_changed and not progress_changed and not note_changed:
                return Response(JobCardSerializer(job_card, context=self.get_serializer_context()).data)

            if status_changed and new_status == JobCard.Status.ESTIMATE_READY and not Estimate.objects.filter(
                job_card=job_card,
                status=Estimate.Status.SENT,
            ).exists():
                raise ValidationError({"status": "Send a complete estimate before marking the job ready for approval."})
            if status_changed and new_status == JobCard.Status.APPROVED and not Estimate.objects.filter(
                job_card=job_card,
                status__in=(Estimate.Status.APPROVED, Estimate.Status.PARTIALLY_APPROVED),
            ).exists():
                raise ValidationError({"status": "The customer must approve estimate items before work can begin."})
            if status_changed and new_status == JobCard.Status.DELIVERED:
                invoice = Invoice.objects.select_for_update().filter(job_card=job_card).first()
                if invoice is None or invoice.status != Invoice.Status.PAID:
                    raise ValidationError({"status": "Record and confirm full payment before marking this vehicle delivered."})
            job_card.status = new_status
            job_card.progress_percent = requested_progress
            job_card.customer_visible_note = requested_note
            changed_fields = ["updated_at"]
            if status_changed:
                changed_fields.append("status")
            if progress_changed:
                changed_fields.append("progress_percent")
            if note_changed:
                changed_fields.append("customer_visible_note")
            job_card.save(update_fields=changed_fields)
            if status_changed:
                JobStatusLog.objects.create(
                    job_card=job_card,
                    status=new_status,
                    actor=request.user,
                    note=job_card.customer_visible_note,
                )
            AuditLog.objects.create(
                actor=request.user,
                action="job_card.status" if status_changed else "job_card.details",
                resource_type="JobCard",
                resource_id=str(job_card.pk),
                summary=(
                    f"Job status changed from {previous_status} to {new_status}."
                    if status_changed
                    else "Job " + " and ".join(
                        field
                        for changed, field in (
                            (progress_changed, "progress"),
                            (note_changed, "customer-visible note"),
                        )
                        if changed
                    ) + " updated."
                ),
                source_ip=request.META.get("REMOTE_ADDR"),
            )
            customer_messages = {
                JobCard.Status.INSPECTION: ("Inspection started", "The workshop has started inspecting your vehicle."),
                JobCard.Status.WAITING_FOR_PARTS: ("Waiting for parts", "Your service is waiting for the required parts."),
                JobCard.Status.WORK_IN_PROGRESS: ("Work in progress", "Work on your vehicle is now in progress."),
                JobCard.Status.QUALITY_CHECK: ("Quality check started", "Your vehicle has entered its final quality check."),
                JobCard.Status.READY: ("Quality check complete", "Your vehicle passed the quality check. The invoice will follow."),
                JobCard.Status.DELIVERED: ("Vehicle delivered", "Your vehicle has been marked as delivered."),
            }
            if new_status != previous_status and new_status in customer_messages:
                title, message = customer_messages[new_status]
                notify_customer(
                    recipient_id=customer_id,
                    event=f"job_{new_status}",
                    title=title,
                    message=message,
                    resource_type="job_card",
                    resource_id=job_card.pk,
                )
        return Response(JobCardSerializer(job_card, context=self.get_serializer_context()).data)


@method_decorator(never_cache, name="dispatch")
class CustomerServiceHistoryView(generics.ListAPIView):
    serializer_class = CustomerServiceHistorySerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "profile"

    def get_queryset(self):
        delivered_at = JobStatusLog.objects.filter(
            job_card_id=OuterRef("pk"),
            status=JobCard.Status.DELIVERED,
        ).order_by("created_at", "id").values("created_at")[:1]
        timeline = JobStatusLog.objects.only(
            "id", "job_card_id", "status", "created_at"
        ).order_by("created_at", "id")
        queryset = (
            JobCard.objects.filter(
                appointment__customer=self.request.user,
                status=JobCard.Status.DELIVERED,
            )
            .annotate(customer_delivered_at=Subquery(delivered_at))
            .select_related("appointment__service", "appointment__vehicle")
            .prefetch_related(Prefetch("status_history", queryset=timeline, to_attr="customer_timeline"))
        )
        vehicle_id = self.request.query_params.get("vehicle")
        if vehicle_id:
            try:
                vehicle_id = int(vehicle_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"vehicle": "Choose a valid vehicle."}) from exc
            if vehicle_id < 1:
                raise ValidationError({"vehicle": "Choose a valid vehicle."})
            queryset = queryset.filter(appointment__vehicle_id=vehicle_id)

        date_from = self._parse_date_filter("from")
        date_to = self._parse_date_filter("to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"to": "Choose an end date on or after the start date."})
        if date_from:
            queryset = queryset.filter(customer_delivered_at__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(customer_delivered_at__date__lte=date_to)
        return queryset.order_by("-customer_delivered_at", "-id")

    def _parse_date_filter(self, parameter):
        raw_value = self.request.query_params.get(parameter)
        if not raw_value:
            return None
        parsed_value = parse_date(raw_value)
        if parsed_value is None:
            raise ValidationError({parameter: "Use a valid YYYY-MM-DD date."})
        return parsed_value


@method_decorator(never_cache, name="dispatch")
class JobEstimateView(APIView):
    permission_classes = (IsEstimateManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "estimates"

    def get(self, request, job_card_id):
        estimate = (
            Estimate.objects.filter(job_card_id=job_card_id)
            .select_related("job_card__appointment__customer", "job_card__appointment__vehicle", "job_card__appointment__service")
            .prefetch_related("items", "revisions")
            .first()
        )
        if estimate is None:
            raise NotFound("Estimate not found.")
        return Response(CustomerEstimateSerializer(estimate, context={"request": request}).data)

    def post(self, request, job_card_id):
        serializer = EstimateWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        items = values.pop("items")
        totals = {
            field: values[field]
            for field in ("subtotal_aed", "discount_aed", "tax_aed", "total_aed")
        }

        with transaction.atomic():
            try:
                job_card = JobCard.objects.select_for_update().get(pk=job_card_id)
            except JobCard.DoesNotExist as error:
                raise NotFound("Job card not found.") from error
            if job_card.status not in {JobCard.Status.INSPECTION, JobCard.Status.ESTIMATE_READY}:
                raise ValidationError({"job_card": "Prepare an estimate after inspection and before work begins."})

            estimate = Estimate.objects.select_for_update().filter(job_card=job_card).first()
            created = estimate is None
            if estimate and estimate.status not in {Estimate.Status.DRAFT, Estimate.Status.REJECTED}:
                raise ValidationError({"status": "A sent or approved estimate cannot be edited. Save a new version after rejection."})

            if created:
                estimate = Estimate.objects.create(job_card=job_card, **totals)
            else:
                if estimate.version_number >= 32767:
                    raise ValidationError({"version_number": "The estimate has reached its revision limit."})
                estimate.snapshot_revision(actor=request.user)
                estimate.items.all().delete()
                estimate.version_number += 1
                estimate.status = Estimate.Status.DRAFT
                estimate.customer_approved_at = None
                estimate.customer_decided_at = None
                estimate.approved_subtotal_aed = None
                estimate.approved_discount_aed = None
                estimate.approved_tax_aed = None
                estimate.approved_total_aed = None
                for field, value in totals.items():
                    setattr(estimate, field, value)
                estimate.save(update_fields=(
                    "version_number", "status", "customer_approved_at", "customer_decided_at",
                    "approved_subtotal_aed", "approved_discount_aed", "approved_tax_aed",
                    "approved_total_aed", *totals.keys(), "updated_at",
                ))

            EstimateLineItem.objects.bulk_create(
                [EstimateLineItem(estimate=estimate, **item) for item in items]
            )
            estimate.snapshot_revision(actor=request.user)
            AuditLog.objects.create(
                actor=request.user,
                action="estimate.version.saved",
                resource_type="Estimate",
                resource_id=str(estimate.pk),
                summary=f"Estimate version {estimate.version_number} saved for job {job_card.pk}.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )

        estimate = (
            Estimate.objects.select_related("job_card__appointment__customer", "job_card__appointment__vehicle", "job_card__appointment__service")
            .prefetch_related("items", "revisions")
            .get(pk=estimate.pk)
        )
        response_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(CustomerEstimateSerializer(estimate, context={"request": request}).data, status=response_status)


@method_decorator(never_cache, name="dispatch")
class JobEstimateSendView(APIView):
    permission_classes = (IsEstimateManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "estimates"

    def post(self, request, job_card_id):
        with transaction.atomic():
            try:
                job_card = JobCard.objects.select_for_update().get(pk=job_card_id)
            except JobCard.DoesNotExist as error:
                raise NotFound("Job card not found.") from error
            estimate = Estimate.objects.select_for_update().filter(job_card=job_card).first()
            if estimate is None:
                raise NotFound("Save an estimate before sending it.")
            if estimate.status != Estimate.Status.DRAFT or not estimate.items.exists():
                raise ValidationError({"status": "Only a complete draft estimate can be sent."})
            if job_card.status not in {JobCard.Status.INSPECTION, JobCard.Status.ESTIMATE_READY}:
                raise ValidationError({"job_card": "The job is no longer at the estimate stage."})

            estimate.status = Estimate.Status.SENT
            estimate.save(update_fields=("status", "updated_at"))
            previous_status = job_card.status
            job_card.status = JobCard.Status.ESTIMATE_READY
            job_card.progress_percent = max(job_card.progress_percent, 25)
            job_card.save(update_fields=("status", "progress_percent", "updated_at"))
            JobStatusLog.objects.create(
                job_card=job_card,
                status=job_card.status,
                actor=request.user,
                note=f"Estimate version {estimate.version_number} sent for customer approval.",
            )
            AuditLog.objects.create(
                actor=request.user,
                action="estimate.sent",
                resource_type="Estimate",
                resource_id=str(estimate.pk),
                summary=f"Estimate version {estimate.version_number} sent for job {job_card.pk}; job moved from {previous_status} to {job_card.status}.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
            notify_customer(
                recipient_id=job_card.appointment.customer_id,
                event="estimate_ready",
                title="Estimate ready for review",
                message="The workshop sent an estimate. Review the itemized work and choose what to approve.",
                resource_type="estimate",
                resource_id=estimate.pk,
            )

        estimate = (
            Estimate.objects.select_related("job_card__appointment__customer", "job_card__appointment__vehicle", "job_card__appointment__service")
            .prefetch_related("items", "revisions")
            .get(pk=estimate.pk)
        )
        return Response(CustomerEstimateSerializer(estimate, context={"request": request}).data)


@method_decorator(never_cache, name="dispatch")
class JobInvoiceIssueView(APIView):
    permission_classes = (IsInvoiceManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "billing"

    def post(self, request, job_card_id):
        with transaction.atomic():
            try:
                job_card = JobCard.objects.select_for_update().get(pk=job_card_id)
            except JobCard.DoesNotExist as error:
                raise NotFound("Job card not found.") from error
            if job_card.status != JobCard.Status.READY:
                raise ValidationError({"job_card": "The job must pass quality checks and be marked Ready before invoicing."})
            estimate = Estimate.objects.select_for_update().filter(job_card=job_card).first()
            if estimate is None or estimate.status not in {Estimate.Status.APPROVED, Estimate.Status.PARTIALLY_APPROVED}:
                raise ValidationError({"estimate": "The customer must approve estimate items before an invoice can be issued."})
            if estimate.approved_total_aed is None:
                raise ValidationError({"estimate": "Approved totals are missing. Contact the service advisor."})
            if Invoice.objects.filter(job_card=job_card).exists():
                raise ValidationError({"invoice": "An invoice already exists for this job."})

            invoice = Invoice.objects.create(
                job_card=job_card,
                invoice_number=f"SG-{timezone.localdate():%Y%m%d}-{secrets.token_hex(4).upper()}",
                status=Invoice.Status.PAID if estimate.approved_total_aed == 0 else Invoice.Status.ISSUED,
                subtotal_aed=estimate.approved_subtotal_aed or Decimal("0.00"),
                discount_aed=estimate.approved_discount_aed or Decimal("0.00"),
                tax_aed=estimate.approved_tax_aed or Decimal("0.00"),
                total_aed=estimate.approved_total_aed,
                issued_at=timezone.now(),
            )
            previous_status = job_card.status
            job_card.status = JobCard.Status.INVOICE_PAYMENT
            job_card.progress_percent = max(job_card.progress_percent, 98)
            job_card.save(update_fields=("status", "progress_percent", "updated_at"))
            JobStatusLog.objects.create(
                job_card=job_card,
                status=job_card.status,
                actor=request.user,
                note=f"Invoice {invoice.invoice_number} issued.",
            )
            AuditLog.objects.create(
                actor=request.user,
                action="invoice.issue",
                resource_type="Invoice",
                resource_id=str(invoice.pk),
                summary=f"Issued invoice {invoice.invoice_number} for job {job_card.pk}, total AED {invoice.total_aed}.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )
            notify_customer(
                recipient_id=job_card.appointment.customer_id,
                event="invoice_issued",
                title="Invoice issued",
                message=f"Invoice {invoice.invoice_number} is ready. Total: AED {invoice.total_aed}.",
                resource_type="invoice",
                resource_id=invoice.pk,
            )
        return Response({
            "invoice_number": invoice.invoice_number,
            "status": invoice.status,
            "total_aed": str(invoice.total_aed),
            "issued_at": invoice.issued_at,
        }, status=status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class JobInvoiceView(APIView):
    permission_classes = (IsInvoiceManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "billing"

    def _invoice_queryset(self):
        return Invoice.objects.select_related(
            "job_card__appointment__vehicle", "job_card__appointment__service"
        ).prefetch_related("payments").annotate(
            amount_paid_aed=Coalesce(
                Sum("payments__amount_aed", filter=Q(payments__status=Payment.Status.SUCCEEDED)),
                Value(Decimal("0.00")),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            )
        )

    def get(self, request, job_card_id):
        invoice = self._invoice_queryset().filter(job_card_id=job_card_id).first()
        if invoice is None:
            raise NotFound("Invoice not found.")
        return Response(CustomerInvoiceSerializer(invoice, context={"request": request}).data)

    def post(self, request, job_card_id):
        serializer = StaffPaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        idempotency_key = values["idempotency_key"]
        with transaction.atomic():
            try:
                job_card = JobCard.objects.select_for_update().get(pk=job_card_id)
            except JobCard.DoesNotExist as error:
                raise NotFound("Job card not found.") from error
            try:
                invoice = Invoice.objects.select_for_update().get(job_card=job_card)
            except Invoice.DoesNotExist as error:
                raise NotFound("Issue an invoice before recording a payment.") from error
            prior_payment = Payment.objects.filter(idempotency_key=idempotency_key).first()
            if prior_payment:
                if (
                    prior_payment.invoice_id != invoice.pk
                    or prior_payment.method != values["method"]
                    or prior_payment.amount_aed != values["amount_aed"]
                    or prior_payment.provider_reference != values["provider_reference"]
                ):
                    raise ValidationError({"idempotency_key": "This request key was already used for a different payment."})
                payment = prior_payment
            else:
                if job_card.status == JobCard.Status.DELIVERED:
                    raise ValidationError({"job_card": "A payment cannot be recorded after the vehicle is delivered."})
                if invoice.status not in {Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID}:
                    raise ValidationError({"invoice": "This invoice cannot accept a payment in its current state."})
                paid = invoice.payments.filter(status=Payment.Status.SUCCEEDED).aggregate(total=Sum("amount_aed"))["total"] or Decimal("0.00")
                balance = max(invoice.total_aed - paid, Decimal("0.00"))
                if values["amount_aed"] > balance:
                    raise ValidationError({"amount_aed": f"Payment exceeds the remaining balance of AED {balance:.2f}."})
                payment = Payment.objects.create(
                    invoice=invoice,
                    method=values["method"],
                    status=Payment.Status.SUCCEEDED,
                    amount_aed=values["amount_aed"],
                    provider_reference=values["provider_reference"],
                    idempotency_key=idempotency_key,
                )
                paid += payment.amount_aed
                invoice.status = Invoice.Status.PAID if paid >= invoice.total_aed else Invoice.Status.PARTIALLY_PAID
                invoice.save(update_fields=("status",))
                AuditLog.objects.create(
                    actor=request.user,
                    action="invoice.payment.recorded",
                    resource_type="Payment",
                    resource_id=str(payment.pk),
                    summary=f"Recorded {payment.method} payment of AED {payment.amount_aed} for invoice {invoice.invoice_number}.",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )
                notify_customer(
                    recipient_id=job_card.appointment.customer_id,
                    event="payment_received",
                    title="Payment recorded",
                    message=f"A payment of AED {payment.amount_aed} was recorded for invoice {invoice.invoice_number}.",
                    resource_type="payment",
                    resource_id=payment.pk,
                )

        invoice = self._invoice_queryset().get(pk=invoice.pk)
        return Response({
            "payment": CustomerInvoicePaymentSerializer(payment).data,
            "invoice": CustomerInvoiceSerializer(invoice, context={"request": request}).data,
        }, status=status.HTTP_200_OK if prior_payment else status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class CustomerEstimateViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = CustomerEstimateSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "estimates"

    def get_queryset(self):
        return (
            Estimate.objects.filter(
                job_card__appointment__customer=self.request.user,
                status__in=(
                    Estimate.Status.SENT,
                    Estimate.Status.APPROVED,
                    Estimate.Status.PARTIALLY_APPROVED,
                    Estimate.Status.REJECTED,
                ),
            )
            .select_related(
                "job_card__appointment__customer",
                "job_card__appointment__vehicle",
                "job_card__appointment__service",
            )
            .prefetch_related("items", "revisions")
            .order_by("-updated_at", "-id")
        )

    @action(detail=True, methods=("post",), url_path="decision")
    def decide(self, request, pk=None):
        estimate = self.get_object()
        decision = EstimateDecisionSerializer(data=request.data)
        decision.is_valid(raise_exception=True)
        next_status = decision.validated_data["decision"]

        with transaction.atomic():
            job_card = JobCard.objects.select_for_update().get(
                pk=estimate.job_card_id,
                appointment__customer=request.user,
            )
            estimate = Estimate.objects.select_for_update().get(pk=estimate.pk, job_card=job_card)
            if estimate.status != Estimate.Status.SENT:
                raise ValidationError({"decision": "This estimate is no longer awaiting your decision."})
            if job_card.status != JobCard.Status.ESTIMATE_READY:
                raise ValidationError({"decision": "The workshop has changed this job. Contact the service team."})

            items = list(EstimateLineItem.objects.select_for_update().filter(estimate=estimate).order_by("id"))
            if not items:
                raise ValidationError({"decision": "This estimate has no items to approve."})

            approved_ids = set(decision.validated_data.get("approved_item_ids", [item.pk for item in items]))
            valid_ids = {item.pk for item in items}
            if next_status == Estimate.Status.APPROVED and not approved_ids.issubset(valid_ids):
                raise ValidationError({"approved_item_ids": "Choose items from this estimate only."})

            for item in items:
                item.customer_approved = next_status == Estimate.Status.APPROVED and item.pk in approved_ids
            EstimateLineItem.objects.bulk_update(items, ("customer_approved",))

            approved_items = [item for item in items if item.customer_approved]
            approved_subtotal = sum(
                (money(item.quantity * item.unit_price_aed) for item in approved_items),
                Decimal("0.00"),
            )
            approved_discount = sum((item.discount_aed for item in approved_items), Decimal("0.00"))
            approved_tax = sum((item.tax_aed for item in approved_items), Decimal("0.00"))
            estimate.status = next_status
            if next_status == Estimate.Status.APPROVED:
                estimate.status = (
                    Estimate.Status.APPROVED
                    if len(approved_items) == len(items)
                    else Estimate.Status.PARTIALLY_APPROVED
                )
            estimate.approved_subtotal_aed = approved_subtotal
            estimate.approved_discount_aed = approved_discount
            estimate.approved_tax_aed = approved_tax
            estimate.approved_total_aed = approved_subtotal - approved_discount + approved_tax
            estimate.customer_decided_at = timezone.now()
            estimate.customer_approved_at = estimate.customer_decided_at if approved_items else None
            estimate.save(update_fields=(
                "status", "approved_subtotal_aed", "approved_discount_aed", "approved_tax_aed",
                "approved_total_aed", "customer_approved_at", "customer_decided_at", "updated_at",
            ))
            if approved_items:
                job_card.status = JobCard.Status.APPROVED
                job_card.progress_percent = max(job_card.progress_percent, 35)
                job_card.save(update_fields=("status", "progress_percent", "updated_at"))
                JobStatusLog.objects.create(
                    job_card=job_card,
                    status=job_card.status,
                    actor=request.user,
                    note=f"Customer approved {len(approved_items)} of {len(items)} estimate items.",
                )
            AuditLog.objects.create(
                actor=request.user,
                action=f"estimate.{estimate.status}",
                resource_type="Estimate",
                resource_id=str(estimate.pk),
                summary=f"Customer {estimate.status} estimate {estimate.pk}; {len(approved_items)} of {len(items)} items accepted.",
                source_ip=request.META.get("REMOTE_ADDR"),
            )

        estimate = (
            Estimate.objects.select_related("job_card__appointment__customer", "job_card__appointment__vehicle", "job_card__appointment__service")
            .prefetch_related("items", "revisions")
            .get(pk=estimate.pk)
        )
        return Response(CustomerEstimateSerializer(estimate, context=self.get_serializer_context()).data)


@method_decorator(never_cache, name="dispatch")
class CustomerInvoiceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = CustomerInvoiceSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination

    def get_queryset(self):
        return (
            Invoice.objects.filter(
                job_card__appointment__customer=self.request.user,
                status__in=(Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.PAID),
            )
            .select_related(
                "job_card__appointment__vehicle",
                "job_card__appointment__service",
            )
            .prefetch_related(
                "payments",
            )
            .annotate(
                amount_paid_aed=Coalesce(
                    Sum("payments__amount_aed", filter=Q(payments__status=Payment.Status.SUCCEEDED)),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            )
            .order_by("-issued_at", "-id")
        )


class StaffDashboardView(APIView):
    permission_classes = (IsWorkshopStaff,)

    def get(self, request):
        today = timezone.localdate()
        role = request.user.role
        operations_roles = {"owner", "advisor", "store_manager"}
        finance_roles = {"owner", "accountant"}
        reporting_roles = operations_roles | {"marketing_manager"}
        jobs = JobCard.objects.all()
        if role == "technician" and not request.user.is_superuser:
            jobs = jobs.filter(assigned_technician=request.user)
        elif not (request.user.is_superuser or role in operations_roles or role == "marketing_manager"):
            jobs = jobs.none()

        if request.user.is_superuser or role in reporting_roles:
            today_count = Appointment.objects.filter(scheduled_for__date=today).count()
            approval_count = JobCard.objects.filter(status=JobCard.Status.ESTIMATE_READY).count()
        elif role == "technician":
            today_count = jobs.filter(appointment__scheduled_for__date=today).count()
            approval_count = jobs.filter(status=JobCard.Status.ESTIMATE_READY).count()
        else:
            today_count = 0
            approval_count = 0

        active_jobs = jobs.exclude(status=JobCard.Status.DELIVERED).count()
        year_start = timezone.make_aware(datetime.combine(today.replace(month=1, day=1), time.min))
        next_year_start = timezone.make_aware(datetime.combine(today.replace(year=today.year + 1, month=1, day=1), time.min))
        payments = Payment.objects.filter(
            status=Payment.Status.SUCCEEDED,
            created_at__gte=year_start,
            created_at__lt=next_year_start,
        )
        if not (request.user.is_superuser or role in finance_roles):
            payments = payments.none()

        monthly_revenue = [0.0] * 12
        for row in payments.values("created_at__month").annotate(total=Sum("amount_aed")):
            monthly_revenue[row["created_at__month"] - 1] = float(row["total"] or 0)
        revenue = payments.filter(created_at__month=today.month).aggregate(total=Sum("amount_aed"))["total"] or 0

        mix_rows = list(
            jobs.values("appointment__service__category__name")
            .annotate(total=Count("id"))
            .order_by("-total", "appointment__service__category__name")
        )
        mix_total = sum(row["total"] for row in mix_rows)
        service_mix = [
            {
                "label": row["appointment__service__category__name"],
                "value": round(row["total"] * 100 / mix_total),
            }
            for row in mix_rows
            if mix_total
        ]
        return Response(
            {
                "appointments_today": today_count,
                "active_jobs": active_jobs,
                "estimates_waiting_approval": approval_count,
                "month_revenue_aed": str(revenue),
                "monthly_revenue": monthly_revenue,
                "service_mix": service_mix,
                "can_view_finance": request.user.is_superuser or role in finance_roles,
                "can_view_operations": request.user.is_superuser or role in reporting_roles or role == "technician",
            }
        )


@method_decorator(never_cache, name="dispatch")
class StaffReportsView(APIView):
    permission_classes = (IsWorkshopStaff,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "reports"

    def get(self, request):
        days_by_period = {"30d": 30, "90d": 90, "365d": 365}
        period = request.query_params.get("period", "30d")
        if period not in days_by_period:
            raise ValidationError({"period": "Choose 30d, 90d, or 365d."})

        role = request.user.role
        is_superuser = request.user.is_superuser
        finance_roles = {"owner", "accountant"}
        operations_roles = {"owner", "advisor", "store_manager"}
        marketing_roles = {"owner", "marketing_manager"}
        if not is_superuser and role not in finance_roles | operations_roles | marketing_roles:
            raise PermissionDenied("Your role cannot access reports.")
        can_view_finance = is_superuser or role in finance_roles
        can_view_operations = is_superuser or role in operations_roles
        can_view_marketing = is_superuser or role in marketing_roles

        today = timezone.localdate()
        start_date = today - timedelta(days=days_by_period[period] - 1)
        start_at = timezone.make_aware(datetime.combine(start_date, time.min))
        end_at = timezone.make_aware(datetime.combine(today + timedelta(days=1), time.min))

        appointments = Appointment.objects.filter(scheduled_for__gte=start_at, scheduled_for__lt=end_at)
        jobs = JobCard.objects.filter(created_at__gte=start_at, created_at__lt=end_at)
        operations = None
        if can_view_operations:
            feedback_average = Feedback.objects.filter(
                created_at__gte=start_at, created_at__lt=end_at
            ).aggregate(average=Avg("rating"))["average"]
            operations = {
                "scheduled_visits": appointments.count(),
                "appointments_by_status": list(appointments.values("status").annotate(count=Count("id")).order_by("status")),
                "jobs_created": jobs.count(),
                "active_jobs": JobCard.objects.exclude(status=JobCard.Status.DELIVERED).count(),
                "jobs_delivered": JobStatusLog.objects.filter(
                    status=JobCard.Status.DELIVERED,
                    created_at__gte=start_at,
                    created_at__lt=end_at,
                ).values("job_card_id").distinct().count(),
                "service_mix": [
                    {"category": row["appointment__service__category__name"], "count": row["count"]}
                    for row in jobs.values("appointment__service__category__name")
                    .annotate(count=Count("id"))
                    .order_by("-count", "appointment__service__category__name")[:8]
                ],
                "feedback_average": float(feedback_average) if feedback_average is not None else None,
            }

        finance = None
        if can_view_finance:
            payments = Payment.objects.filter(
                status=Payment.Status.SUCCEEDED,
                created_at__gte=start_at,
                created_at__lt=end_at,
            )
            payment_summary = payments.aggregate(
                total=Sum("amount_aed"),
                successful_count=Count("id"),
            )
            invoice_total = Invoice.objects.filter(
                status__in=(Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID)
            ).aggregate(total=Sum("total_aed"))["total"] or Decimal("0.00")
            invoice_paid = Payment.objects.filter(
                invoice__status__in=(Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID),
                status=Payment.Status.SUCCEEDED,
            ).aggregate(total=Sum("amount_aed"))["total"] or Decimal("0.00")
            invoice_balance = max(Decimal("0.00"), invoice_total - invoice_paid)
            finance = {
                "payments_received_aed": str(payment_summary["total"] or Decimal("0.00")),
                "successful_payment_count": payment_summary["successful_count"],
                "invoices_issued": Invoice.objects.filter(issued_at__gte=start_at, issued_at__lt=end_at).count(),
                "outstanding_balance_aed": str(invoice_balance),
            }

        marketing = None
        if can_view_marketing:
            marketing = {
                "new_customers": User.objects.filter(
                    role=User.Role.CUSTOMER, date_joined__gte=start_at, date_joined__lt=end_at
                ).count(),
                "new_leads": Lead.objects.filter(created_at__gte=start_at, created_at__lt=end_at).count(),
                "campaigns_created": Campaign.objects.filter(created_at__gte=start_at, created_at__lt=end_at).count(),
                "active_campaigns": Campaign.objects.filter(is_active=True).count(),
                "referrals_attributed": Referral.objects.filter(
                    referred_customer__isnull=False, created_at__gte=start_at, created_at__lt=end_at
                ).count(),
            }

        return Response({
            "period": period,
            "start_date": start_date,
            "end_date": today,
            "operations": operations,
            "finance": finance,
            "marketing": marketing,
        })
