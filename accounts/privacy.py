import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import StreamingHttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import CustomerProfile, DataDeletionRequest, User
from accounts.permissions import IsGarageCustomer
from accounts.serializers import CustomerDataDeletionRequestSerializer
from api.pagination import DefaultPagination
from crm.models import AuditLog, Feedback, Notification, SupportTicket
from engagement.models import (
    CouponRedemption,
    LoyaltyAccount,
    LoyaltyTransaction,
    Referral,
    ReferralCode,
    Wallet,
    WalletTransaction,
)
from workshop.models import (
    Appointment,
    Estimate,
    EstimateLineItem,
    Invoice,
    JobCard,
    JobStatusLog,
    Payment,
    Vehicle,
)


_JSON_ENCODER = DjangoJSONEncoder(separators=(",", ":"))


def _json_array(queryset):
    yield "["
    first = True
    for row in queryset.iterator(chunk_size=500):
        if not first:
            yield ","
        first = False
        yield from _JSON_ENCODER.iterencode(row)
    yield "]"


@method_decorator(never_cache, name="dispatch")
class CustomerDataExportView(APIView):
    permission_classes = (IsGarageCustomer,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "privacy_export"

    def get(self, request):
        user = request.user
        profile = CustomerProfile.objects.filter(user_id=user.pk).values(
            "customer_type",
            "preferred_language",
            "whatsapp_number",
            "marketing_email_consent",
            "marketing_sms_consent",
            "marketing_whatsapp_consent",
            "consent_updated_at",
            "created_at",
            "updated_at",
        ).first()
        customer = {
            "id": user.pk,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "phone_number": user.phone_number,
            "date_joined": user.date_joined,
        }
        sections = (
            ("vehicles", Vehicle.objects.filter(owner_id=user.pk).order_by("id").values(
                "id", "make", "model", "variant", "year", "colour", "fuel", "plate_number", "emirate",
                "current_odometer_km", "registration_expiry", "insurance_expiry", "warranty_expiry",
                "next_service_due_on", "next_service_due_km", "created_at", "updated_at",
            )),
            ("appointments", Appointment.objects.filter(customer_id=user.pk).order_by("id").values(
                "id", "vehicle_id", "vehicle__make", "vehicle__model", "vehicle__plate_number", "service_id",
                "service__name", "scheduled_for", "mode", "status", "customer_notes", "created_at", "updated_at",
            )),
            ("job_cards", JobCard.objects.filter(appointment__customer_id=user.pk).order_by("id").values(
                "id", "appointment_id", "assigned_technician_id", "status", "progress_percent", "expected_completion",
                "customer_visible_note", "created_at", "updated_at",
            )),
            ("job_status_history", JobStatusLog.objects.filter(job_card__appointment__customer_id=user.pk).order_by("id").values(
                "id", "job_card_id", "status", "created_at",
            )),
            ("estimates", Estimate.objects.filter(job_card__appointment__customer_id=user.pk).order_by("id").values(
                "id", "job_card_id", "status", "version_number", "subtotal_aed", "discount_aed", "tax_aed",
                "total_aed", "approved_subtotal_aed", "approved_discount_aed", "approved_tax_aed",
                "approved_total_aed", "customer_approved_at", "customer_decided_at", "created_at", "updated_at",
            )),
            ("estimate_items", EstimateLineItem.objects.filter(estimate__job_card__appointment__customer_id=user.pk).order_by("id").values(
                "id", "estimate_id", "description", "quantity", "unit_price_aed", "discount_aed", "tax_aed",
                "is_labour", "customer_approved",
            )),
            ("invoices", Invoice.objects.filter(job_card__appointment__customer_id=user.pk).order_by("id").values(
                "id", "job_card_id", "invoice_number", "status", "subtotal_aed", "discount_aed", "tax_aed",
                "total_aed", "issued_at", "created_at",
            )),
            ("payments", Payment.objects.filter(invoice__job_card__appointment__customer_id=user.pk).order_by("id").values(
                "id", "invoice_id", "method", "status", "amount_aed", "created_at",
            )),
            ("support_tickets", SupportTicket.objects.filter(customer_id=user.pk).order_by("id").values(
                "id", "subject", "description", "status", "created_at", "updated_at",
            )),
            ("feedback", Feedback.objects.filter(customer_id=user.pk).order_by("id").values(
                "id", "job_card_id", "rating", "comment", "created_at",
            )),
            ("loyalty_account", LoyaltyAccount.objects.filter(customer_id=user.pk).values(
                "tier", "points_balance", "updated_at",
            )),
            ("loyalty_transactions", LoyaltyTransaction.objects.filter(account__customer_id=user.pk).order_by("id").values(
                "kind", "points", "reason", "created_at",
            )),
            ("wallet", Wallet.objects.filter(customer_id=user.pk).values("balance_aed", "updated_at")),
            ("wallet_transactions", WalletTransaction.objects.filter(wallet__customer_id=user.pk).order_by("id").values(
                "kind", "amount_aed", "reason", "expires_at", "created_at",
            )),
            ("referral_code", ReferralCode.objects.filter(referrer_id=user.pk).values("code", "created_at")),
            ("referrals", Referral.objects.filter(referrer_id=user.pk).order_by("id").values(
                "referral_code__code", "rewarded_at", "created_at",
            )),
            ("coupon_redemptions", CouponRedemption.objects.filter(customer_id=user.pk).order_by("id").values(
                "coupon__code", "invoice__invoice_number", "discount_aed", "created_at",
            )),
            ("notifications", Notification.objects.filter(recipient_id=user.pk).order_by("id").values(
                "channel", "event", "status", "sent_at", "created_at",
            )),
            ("deletion_requests", DataDeletionRequest.objects.filter(customer_id=user.pk).order_by("id").values(
                "status", "requested_at", "resolved_at",
            )),
        )

        def stream_document():
            yield '{"schema_version":1,"generated_at":'
            yield from _JSON_ENCODER.iterencode(timezone.now())
            yield ',"customer":'
            yield from _JSON_ENCODER.iterencode(customer)
            yield ',"profile":'
            yield from _JSON_ENCODER.iterencode(profile)
            for name, queryset in sections:
                yield ","
                yield from _JSON_ENCODER.iterencode(name)
                yield ":"
                yield from _json_array(queryset)
            yield "}"

        response = StreamingHttpResponse(stream_document(), content_type="application/json; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="syamz-garage-data-export-{user.pk}.json"'
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["X-Content-Type-Options"] = "nosniff"
        return response


@method_decorator(never_cache, name="dispatch")
class CustomerDeletionRequestListCreateView(generics.ListAPIView):
    serializer_class = CustomerDataDeletionRequestSerializer
    permission_classes = (IsGarageCustomer,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "privacy_request"
    pagination_class = DefaultPagination

    def get_queryset(self):
        return DataDeletionRequest.objects.filter(customer_id=self.request.user.pk).order_by("-requested_at", "-id")

    def post(self, request, *args, **kwargs):
        if request.data:
            return Response({"detail": "A deletion request does not accept additional fields."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            active_statuses = (
                DataDeletionRequest.Status.REQUESTED,
                DataDeletionRequest.Status.IN_REVIEW,
                DataDeletionRequest.Status.APPROVED,
            )
            deletion_request = DataDeletionRequest.objects.filter(
                customer_id=request.user.pk,
                status__in=active_statuses,
            ).first()
            created = deletion_request is None
            if created:
                deletion_request = DataDeletionRequest.objects.create(customer=request.user)
                AuditLog.objects.create(
                    actor=request.user,
                    action="privacy.data_deletion_requested",
                    resource_type="data_deletion_request",
                    resource_id=str(deletion_request.pk),
                    summary="Customer requested account data deletion review.",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )

        response_status = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(self.get_serializer(deletion_request).data, status=response_status)
