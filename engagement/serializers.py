from rest_framework import serializers

from accounts.models import User
from crm.models import Feedback, SupportTicket
from engagement.models import Coupon, LoyaltyAccount, LoyaltyTransaction, Offer, ReferralCode, Wallet, WalletTransaction
from workshop.models import JobCard


class LoyaltyTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoyaltyTransaction
        fields = ("kind", "points", "reason", "created_at")
        read_only_fields = fields


class StaffRewardCustomerSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    points_balance = serializers.SerializerMethodField()
    loyalty_tier = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "full_name", "email", "points_balance", "loyalty_tier")
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.email

    def get_points_balance(self, obj):
        return obj.loyalty_account.points_balance if hasattr(obj, "loyalty_account") else 0

    def get_loyalty_tier(self, obj):
        return obj.loyalty_account.tier if hasattr(obj, "loyalty_account") else "silver"


class StaffLoyaltyAdjustmentSerializer(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    points = serializers.IntegerField(min_value=-1000000, max_value=1000000)
    reason = serializers.CharField(max_length=240, trim_whitespace=True)

    def validate_points(self, value):
        if value == 0:
            raise serializers.ValidationError("Points adjustment cannot be zero.")
        return value

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A reason is required.")
        return value


class WalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WalletTransaction
        fields = ("kind", "amount_aed", "reason", "expires_at", "created_at")
        read_only_fields = fields


class OfferCouponSerializer(serializers.ModelSerializer):
    class Meta:
        model = Coupon
        fields = ("code", "minimum_bill_aed", "maximum_discount_aed")
        read_only_fields = fields


class CustomerOfferSerializer(serializers.ModelSerializer):
    coupons = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        fields = ("id", "title", "description", "kind", "value", "starts_at", "ends_at", "coupons")
        read_only_fields = fields

    def get_coupons(self, obj):
        active_coupons = [coupon for coupon in obj.coupons.all() if coupon.is_active]
        return OfferCouponSerializer(active_coupons, many=True).data


class ReferralSerializer(serializers.ModelSerializer):
    referral_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = ReferralCode
        fields = ("code", "referral_count", "created_at")
        read_only_fields = fields


class CustomerSupportTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupportTicket
        fields = ("id", "subject", "description", "priority", "status", "created_at", "updated_at")
        read_only_fields = ("id", "priority", "status", "created_at", "updated_at")


class StaffSupportTicketSerializer(serializers.ModelSerializer):
    customer_name = serializers.SerializerMethodField()
    customer_email = serializers.EmailField(source="customer.email", read_only=True)
    customer_phone = serializers.CharField(source="customer.phone_number", read_only=True)
    assigned_to_name = serializers.SerializerMethodField()
    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True, allow_null=True)
    priority = serializers.IntegerField(min_value=1, max_value=3, required=False)
    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True, role__in=("owner", "advisor", "technician", "store_manager", "accountant", "marketing_manager")),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = SupportTicket
        fields = (
            "id", "customer", "customer_name", "customer_email", "customer_phone", "subject", "description",
            "priority", "status", "assigned_to", "assigned_to_name", "assigned_to_email", "created_at", "updated_at",
        )
        read_only_fields = ("id", "customer", "customer_name", "customer_email", "customer_phone", "subject", "description", "assigned_to_name", "assigned_to_email", "created_at", "updated_at")

    def get_customer_name(self, obj):
        return obj.customer.get_full_name() or obj.customer.email

    def get_assigned_to_name(self, obj):
        return (obj.assigned_to.get_full_name() or obj.assigned_to.email) if obj.assigned_to_id else None


class StaffSupportAssigneeSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "full_name", "email", "role")
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.email


class StaffOfferCouponSerializer(serializers.ModelSerializer):
    code = serializers.CharField(max_length=40, trim_whitespace=True)

    class Meta:
        model = Coupon
        fields = (
            "id", "code", "minimum_bill_aed", "maximum_discount_aed", "total_redemptions_limit",
            "per_customer_limit", "is_active", "created_at",
        )
        read_only_fields = ("id", "created_at")
        extra_kwargs = {
            "minimum_bill_aed": {"min_value": 0},
            "maximum_discount_aed": {"min_value": 0, "required": False, "allow_null": True},
            "total_redemptions_limit": {"min_value": 1, "required": False, "allow_null": True},
            "per_customer_limit": {"min_value": 1},
        }

    def validate_code(self, value):
        code = value.strip().upper()
        if not code or not all(character.isalnum() or character in "-_" for character in code):
            raise serializers.ValidationError("Use letters, numbers, hyphens, or underscores in coupon codes.")
        if Coupon.objects.filter(code=code).exists():
            raise serializers.ValidationError("That coupon code already exists.")
        return code


class StaffOfferSerializer(serializers.ModelSerializer):
    coupons = StaffOfferCouponSerializer(many=True, read_only=True)
    value = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)

    class Meta:
        model = Offer
        fields = (
            "id", "title", "description", "kind", "value", "starts_at", "ends_at", "is_active", "created_at", "coupons",
        )
        read_only_fields = ("id", "created_at", "coupons")

    def validate(self, attrs):
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends_at = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts_at is not None and ends_at is not None and starts_at >= ends_at:
            raise serializers.ValidationError({"ends_at": "The offer end time must be later than the start time."})
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        value = attrs.get("value", getattr(self.instance, "value", None))
        if kind == Offer.Kind.PERCENTAGE and value is not None and value > 100:
            raise serializers.ValidationError({"value": "Percentage offers cannot exceed 100%."})
        return attrs


class CustomerFeedbackSerializer(serializers.ModelSerializer):
    job_card = serializers.PrimaryKeyRelatedField(queryset=JobCard.objects.all())

    class Meta:
        model = Feedback
        fields = ("id", "job_card", "rating", "comment", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_job_card(self, job_card):
        request = self.context["request"]
        if job_card.appointment.customer_id != request.user.id:
            raise serializers.ValidationError("You can review only your own workshop jobs.")
        if job_card.status != JobCard.Status.DELIVERED:
            raise serializers.ValidationError("You can review a job after the vehicle has been delivered.")
        if Feedback.objects.filter(customer=request.user, job_card=job_card).exists():
            raise serializers.ValidationError("You have already reviewed this job.")
        return job_card
