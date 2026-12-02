import secrets

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsCustomerManager, IsEngagementManager, IsGarageCustomer
from accounts.models import User
from api.pagination import DefaultPagination
from crm.models import AuditLog, Feedback, SupportTicket
from crm.notifications import notify_customer
from engagement.models import Coupon, LoyaltyAccount, LoyaltyTransaction, Offer, Referral, ReferralCode, Wallet
from engagement.serializers import (
    CustomerFeedbackSerializer,
    CustomerOfferSerializer,
    CustomerSupportTicketSerializer,
    LoyaltyTransactionSerializer,
    ReferralSerializer,
    StaffSupportTicketSerializer,
    StaffSupportAssigneeSerializer,
    StaffOfferCouponSerializer,
    StaffOfferSerializer,
    StaffLoyaltyAdjustmentSerializer,
    StaffRewardCustomerSerializer,
    WalletTransactionSerializer,
)


def _matches_loyalty_adjustment(entry, customer_id, points, reason, actor_id):
    return (
        entry.account.customer_id == customer_id
        and entry.kind == LoyaltyTransaction.Kind.ADJUSTED
        and entry.points == points
        and entry.reason == reason
        and entry.created_by_id == actor_id
    )


@method_decorator(never_cache, name="dispatch")
class CustomerRewardsView(APIView):
    permission_classes = (IsGarageCustomer,)

    def get(self, request):
        loyalty, _ = LoyaltyAccount.objects.get_or_create(customer=request.user)
        wallet, _ = Wallet.objects.get_or_create(customer=request.user)
        return Response({
            "loyalty": {
                "tier": loyalty.tier,
                "points_balance": loyalty.points_balance,
                "updated_at": loyalty.updated_at,
                "transactions": LoyaltyTransactionSerializer(
                    loyalty.transactions.all()[:10], many=True
                ).data,
            },
            "wallet": {
                "balance_aed": wallet.balance_aed,
                "updated_at": wallet.updated_at,
                "transactions": WalletTransactionSerializer(
                    wallet.transactions.all()[:10], many=True
                ).data,
            },
        })


@method_decorator(never_cache, name="dispatch")
class StaffRewardCustomerListView(generics.ListAPIView):
    serializer_class = StaffRewardCustomerSerializer
    permission_classes = (IsEngagementManager,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "engagement_admin"

    def get_queryset(self):
        search = self.request.query_params.get("search", "").strip()
        if len(search) < 3 or len(search) > 80:
            raise ValidationError({"search": "Enter 3 to 80 characters to find a customer."})
        return User.objects.filter(role=User.Role.CUSTOMER, is_active=True).filter(
            Q(email__icontains=search) | Q(first_name__icontains=search) | Q(last_name__icontains=search)
        ).select_related("loyalty_account").order_by("email", "id")


@method_decorator(never_cache, name="dispatch")
class StaffLoyaltyAdjustmentView(APIView):
    permission_classes = (IsEngagementManager,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "engagement_admin"

    def post(self, request, customer_id):
        serializer = StaffLoyaltyAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not User.objects.filter(pk=customer_id, role=User.Role.CUSTOMER, is_active=True).exists():
            return Response({"detail": "Customer not found."}, status=status.HTTP_404_NOT_FOUND)

        key = serializer.validated_data["idempotency_key"]
        points = serializer.validated_data["points"]
        reason = serializer.validated_data["reason"]
        account = None
        entry = None
        replay = False
        try:
            with transaction.atomic():
                prior = LoyaltyTransaction.objects.select_related("account", "created_by").filter(
                    idempotency_key=key
                ).first()
                if prior is not None:
                    if not _matches_loyalty_adjustment(prior, customer_id, points, reason, request.user.id):
                        return Response(
                            {"detail": "This idempotency key was already used for another adjustment."},
                            status=status.HTTP_409_CONFLICT,
                        )
                    entry = prior
                    account = LoyaltyAccount.objects.select_for_update().get(pk=prior.account_id)
                    replay = True
                else:
                    account, created = LoyaltyAccount.objects.get_or_create(customer_id=customer_id)
                    account = LoyaltyAccount.objects.select_for_update().select_related("customer").get(pk=account.pk)
                    prior = LoyaltyTransaction.objects.select_related("account", "created_by").filter(
                        idempotency_key=key
                    ).first()
                    if prior is not None:
                        if not _matches_loyalty_adjustment(prior, customer_id, points, reason, request.user.id):
                            if created:
                                account.delete()
                            return Response(
                                {"detail": "This idempotency key was already used for another adjustment."},
                                status=status.HTTP_409_CONFLICT,
                            )
                        entry = prior
                        account = LoyaltyAccount.objects.select_for_update().get(pk=prior.account_id)
                        replay = True
                    else:
                        next_balance = account.points_balance + points
                        if next_balance < 0:
                            raise ValidationError({"points": "This adjustment cannot make the customer's points balance negative."})
                        if next_balance > 2147483647:
                            raise ValidationError({"points": "This adjustment exceeds the supported points balance."})
                        account.points_balance = next_balance
                        account.save(update_fields=("points_balance", "updated_at"))
                        entry = LoyaltyTransaction.objects.create(
                            account=account,
                            kind=LoyaltyTransaction.Kind.ADJUSTED,
                            points=points,
                            reason=reason,
                            created_by=request.user,
                            idempotency_key=key,
                        )
                        AuditLog.objects.create(
                            actor=request.user,
                            action="engagement.loyalty.adjusted",
                            resource_type="loyalty_account",
                            resource_id=str(account.pk),
                            summary="Loyalty points adjusted by " + str(points) + ".",
                            source_ip=request.META.get("REMOTE_ADDR"),
                        )
        except IntegrityError:
            with transaction.atomic():
                prior = LoyaltyTransaction.objects.select_related("account", "created_by").filter(
                    idempotency_key=key
                ).first()
                if prior is None:
                    raise
                if not _matches_loyalty_adjustment(prior, customer_id, points, reason, request.user.id):
                    return Response(
                        {"detail": "This idempotency key was already used for another adjustment."},
                        status=status.HTTP_409_CONFLICT,
                    )
                entry = prior
                account = LoyaltyAccount.objects.select_for_update().get(pk=prior.account_id)
                replay = True

        customer = User.objects.select_related("loyalty_account").get(pk=customer_id)
        return Response(
            {
                "customer": StaffRewardCustomerSerializer(customer).data,
                "transaction": {
                    "kind": entry.kind,
                    "points": entry.points,
                    "reason": entry.reason,
                    "created_at": entry.created_at,
                },
                "points_balance": account.points_balance,
                "replayed": replay,
            },
            status=status.HTTP_200_OK if replay else status.HTTP_201_CREATED,
        )


class CustomerOfferViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = CustomerOfferSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "public"

    def get_queryset(self):
        now = timezone.now()
        return Offer.objects.filter(
            is_active=True,
            starts_at__lte=now,
            ends_at__gte=now,
        ).prefetch_related("coupons").order_by("ends_at", "id")


@method_decorator(never_cache, name="dispatch")
class CustomerReferralView(APIView):
    permission_classes = (IsGarageCustomer,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "referrals"

    def get(self, request):
        referral_code = ReferralCode.objects.filter(referrer=request.user).annotate(
            referral_count=Count("referrals", filter=Q(referrals__referred_customer__isnull=False))
        ).first()
        if referral_code is None:
            return Response(None)
        return Response(ReferralSerializer(referral_code).data)

    def post(self, request):
        referral_code = ReferralCode.objects.filter(referrer=request.user).first()
        if referral_code is None:
            try:
                with transaction.atomic():
                    referral_code = ReferralCode.objects.create(
                        referrer=request.user,
                        code=secrets.token_hex(8).upper(),
                    )
            except IntegrityError:
                referral_code = ReferralCode.objects.filter(referrer=request.user).first()
                if referral_code is None:
                    raise
        referral_code = ReferralCode.objects.annotate(
            referral_count=Count("referrals", filter=Q(referrals__referred_customer__isnull=False))
        ).get(pk=referral_code.pk)
        return Response(ReferralSerializer(referral_code).data, status=status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class CustomerSupportView(generics.ListCreateAPIView):
    serializer_class = CustomerSupportTicketSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "support"

    def get_queryset(self):
        return SupportTicket.objects.filter(customer=self.request.user).order_by("-updated_at", "-id")

    def perform_create(self, serializer):
        with transaction.atomic():
            ticket = serializer.save(customer=self.request.user)
            AuditLog.objects.create(
                actor=self.request.user,
                action="support.ticket.created",
                resource_type="support_ticket",
                resource_id=str(ticket.pk),
                summary="Customer submitted a support ticket.",
                source_ip=self.request.META.get("REMOTE_ADDR"),
            )
            notify_customer(
                recipient_id=ticket.customer_id,
                event="support_ticket_received",
                title="Support request received",
                message="The garage received your support request and will follow up.",
                resource_type="support_ticket",
                resource_id=ticket.pk,
            )


@method_decorator(never_cache, name="dispatch")
class CustomerFeedbackView(generics.ListCreateAPIView):
    serializer_class = CustomerFeedbackSerializer
    permission_classes = (IsGarageCustomer,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "feedback"

    def get_queryset(self):
        return Feedback.objects.filter(customer=self.request.user).select_related("job_card").order_by("-created_at")

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                serializer.save(customer=self.request.user)
        except IntegrityError as error:
            raise ValidationError({"job_card": "You have already reviewed this job."}) from error


@method_decorator(never_cache, name="dispatch")
class StaffSupportTicketViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = StaffSupportTicketSerializer
    permission_classes = (IsCustomerManager,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "support"
    http_method_names = ("get", "patch", "head", "options")

    def get_queryset(self):
        queryset = SupportTicket.objects.select_related("customer", "assigned_to").order_by("-updated_at", "-id")
        ticket_status = self.request.query_params.get("status")
        if ticket_status:
            queryset = queryset.filter(status=ticket_status)
        return queryset

    @action(detail=False, methods=("get",), url_path="assignees")
    def assignees(self, request):
        staff = User.objects.filter(
            is_active=True,
            role__in=("owner", "advisor", "technician", "store_manager", "accountant", "marketing_manager"),
        ).order_by("first_name", "last_name", "email")
        return Response(StaffSupportAssigneeSerializer(staff, many=True).data)

    def perform_update(self, serializer):
        ticket_id = serializer.instance.pk
        with transaction.atomic():
            ticket = SupportTicket.objects.select_for_update().get(pk=ticket_id)
            previous = (ticket.status, ticket.priority, ticket.assigned_to_id)
            serializer.instance = ticket
            updated = serializer.save()
            current = (updated.status, updated.priority, updated.assigned_to_id)
            if current != previous:
                changed = []
                if current[0] != previous[0]:
                    changed.append("status")
                if current[1] != previous[1]:
                    changed.append("priority")
                if current[2] != previous[2]:
                    changed.append("assignment")
                AuditLog.objects.create(
                    actor=self.request.user,
                    action="support.ticket.updated",
                    resource_type="support_ticket",
                    resource_id=str(updated.pk),
                    summary="Support ticket updated: " + ", ".join(changed) + ".",
                    source_ip=self.request.META.get("REMOTE_ADDR"),
                )
            if current[0] != previous[0]:
                notify_customer(
                    recipient_id=updated.customer_id,
                    event="support_ticket_status",
                    title="Support request updated",
                    message=f"Your support request is now {updated.get_status_display().lower()}.",
                    resource_type="support_ticket",
                    resource_id=updated.pk,
                )


@method_decorator(never_cache, name="dispatch")
class StaffOfferViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = StaffOfferSerializer
    permission_classes = (IsEngagementManager,)
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "engagement_admin"
    http_method_names = ("get", "post", "patch", "head", "options")

    def get_queryset(self):
        return Offer.objects.prefetch_related("coupons").order_by("-created_at", "-id")

    def perform_create(self, serializer):
        with transaction.atomic():
            offer = serializer.save()
            AuditLog.objects.create(
                actor=self.request.user,
                action="engagement.offer.created",
                resource_type="offer",
                resource_id=str(offer.pk),
                summary="Offer created.",
                source_ip=self.request.META.get("REMOTE_ADDR"),
            )

    def perform_update(self, serializer):
        with transaction.atomic():
            offer = serializer.save()
            AuditLog.objects.create(
                actor=self.request.user,
                action="engagement.offer.updated",
                resource_type="offer",
                resource_id=str(offer.pk),
                summary="Offer settings updated.",
                source_ip=self.request.META.get("REMOTE_ADDR"),
            )

    @action(detail=True, methods=("post",), url_path="coupons")
    def create_coupon(self, request, pk=None):
        offer = self.get_object()
        serializer = StaffOfferCouponSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                coupon = serializer.save(offer=offer)
                AuditLog.objects.create(
                    actor=request.user,
                    action="engagement.coupon.created",
                    resource_type="coupon",
                    resource_id=str(coupon.pk),
                    summary="Coupon created for offer " + str(offer.pk) + ".",
                    source_ip=request.META.get("REMOTE_ADDR"),
                )
        except IntegrityError as error:
            raise ValidationError({"code": "That coupon code already exists."}) from error
        return Response(StaffOfferCouponSerializer(coupon).data, status=status.HTTP_201_CREATED)


class PublicOfferViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = CustomerOfferSerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    pagination_class = DefaultPagination
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "public"

    def get_queryset(self):
        now = timezone.now()
        return Offer.objects.filter(
            is_active=True,
            starts_at__lte=now,
            ends_at__gte=now,
        ).prefetch_related("coupons").order_by("ends_at", "id")
