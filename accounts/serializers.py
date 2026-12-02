from django.contrib.auth import authenticate
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.settings import api_settings

from accounts.models import CustomerProfile, DataDeletionRequest, User
from engagement.models import Referral, ReferralCode


class CustomerRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=12)
    full_name = serializers.CharField(write_only=True, max_length=150)
    phone_number = serializers.CharField(required=False, allow_blank=True, max_length=32)
    referral_code = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=24)
    company_website = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=200)

    class Meta:
        model = User
        fields = ("id", "email", "password", "full_name", "phone_number", "referral_code", "company_website")
        read_only_fields = ("id",)

    def validate_password(self, value):
        full_name = str(self.initial_data.get("full_name", "")).strip()
        first_name, _, last_name = full_name.partition(" ")
        candidate = User(
            email=str(self.initial_data.get("email", "")).strip().lower(),
            first_name=first_name,
            last_name=last_name,
        )
        try:
            validate_password(value, user=candidate)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.messages) from error
        return value

    def validate(self, attrs):
        if attrs.pop("company_website", "").strip():
            raise serializers.ValidationError({"detail": "Unable to process registration."})
        code = attrs.pop("referral_code", "").strip().upper()
        if code:
            referral_code = ReferralCode.objects.select_related("referrer").filter(code=code).first()
            if referral_code is None:
                raise serializers.ValidationError({"referral_code": "This referral code is not valid."})
            if referral_code.referrer.email.lower() == attrs["email"].strip().lower():
                raise serializers.ValidationError({"referral_code": "You cannot use your own referral code."})
            attrs["_referral_code"] = referral_code
        return attrs

    def create(self, validated_data):
        referral_code = validated_data.pop("_referral_code", None)
        full_name = validated_data.pop("full_name")
        first_name, _, last_name = full_name.partition(" ")
        with transaction.atomic():
            user = User.objects.create_user(
                email=validated_data["email"].strip().lower(),
                password=validated_data["password"],
                first_name=first_name,
                last_name=last_name,
                phone_number=validated_data.get("phone_number", ""),
                role=User.Role.CUSTOMER,
            )
            CustomerProfile.objects.create(user=user)
            if referral_code:
                Referral.objects.create(
                    referral_code=referral_code,
                    referrer=referral_code.referrer,
                    referred_customer=user,
                )
        return user


class StaffAwareTokenObtainPairSerializer(TokenObtainPairSerializer):
    otp_code = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=8)

    def validate(self, attrs):
        credentials = {
            User.USERNAME_FIELD: attrs[User.USERNAME_FIELD].strip().lower(),
            "password": attrs["password"],
        }
        self.user = authenticate(request=self.context.get("request"), **credentials)
        if not self.user or not api_settings.USER_AUTHENTICATION_RULE(self.user):
            raise AuthenticationFailed("Unable to sign in with those credentials.")

        if self.user.role != User.Role.CUSTOMER or self.user.is_staff:
            otp_code = attrs.get("otp_code", "").strip()
            devices = TOTPDevice.objects.filter(user=self.user, confirmed=True)
            if not otp_code or not any(device.verify_token(otp_code) for device in devices):
                raise AuthenticationFailed("A valid staff authenticator code is required.")

        refresh = self.get_token(self.user)
        return {"refresh": str(refresh), "access": str(refresh.access_token)}


class CurrentUserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "role", "phone_number")
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.email


class CustomerProfileNameField(serializers.Field):
    def to_representation(self, obj):
        return obj.user.get_full_name() or obj.user.email

    def to_internal_value(self, data):
        full_name = str(data).strip()
        if not full_name:
            raise serializers.ValidationError("Enter your name.")
        if len(full_name) > 150:
            raise serializers.ValidationError("Your name must be 150 characters or fewer.")
        first_name, _, last_name = full_name.partition(" ")
        return {"first_name": first_name, "last_name": last_name}


class CustomerProfileSerializer(serializers.ModelSerializer):
    full_name = CustomerProfileNameField(source="*", required=False)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone_number = serializers.CharField(source="user.phone_number", required=False, allow_blank=True, max_length=32)

    class Meta:
        model = CustomerProfile
        fields = (
            "full_name",
            "email",
            "phone_number",
            "whatsapp_number",
            "preferred_language",
            "marketing_email_consent",
            "marketing_sms_consent",
            "marketing_whatsapp_consent",
            "consent_updated_at",
            "updated_at",
        )
        read_only_fields = ("email", "consent_updated_at", "updated_at")

    def update(self, instance, validated_data):
        consent_fields = (
            "marketing_email_consent",
            "marketing_sms_consent",
            "marketing_whatsapp_consent",
        )
        consent_changed = any(
            field in validated_data and getattr(instance, field) != validated_data[field]
            for field in consent_fields
        )
        if consent_changed:
            validated_data["consent_updated_at"] = timezone.now()

        user = instance.user
        user_updated = False
        for field in ("first_name", "last_name"):
            if field in validated_data:
                setattr(user, field, validated_data.pop(field))
                user_updated = True
        user_data = validated_data.pop("user", {})
        if "phone_number" in user_data:
            user.phone_number = user_data["phone_number"]
            user_updated = True
        if user_updated:
            user.save(update_fields=["first_name", "last_name", "phone_number"])
        return super().update(instance, validated_data)


class StaffCustomerSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    vehicle_count = serializers.IntegerField(read_only=True)
    appointment_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "phone_number", "date_joined", "vehicle_count", "appointment_count")

    def get_full_name(self, obj):
        return obj.get_full_name() or "Customer"


class TokenSessionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    user_email = serializers.EmailField(source="user.email", allow_null=True)
    jti = serializers.CharField()
    created_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()
    state = serializers.SerializerMethodField()

    def get_state(self, obj):
        if obj.is_blacklisted:
            return "blacklisted"
        if obj.expires_at and obj.expires_at <= timezone.now():
            return "expired"
        return "outstanding"


class CustomerDataDeletionRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = DataDeletionRequest
        fields = ("id", "status", "requested_at", "resolved_at")
        read_only_fields = fields
