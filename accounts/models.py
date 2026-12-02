from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.db import models


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email).strip().lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", User.Role.OWNER)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        ADVISOR = "advisor", "Service advisor"
        TECHNICIAN = "technician", "Technician"
        STORE_MANAGER = "store_manager", "Store manager"
        ACCOUNTANT = "accountant", "Accountant"
        MARKETING_MANAGER = "marketing_manager", "Marketing manager"
        OWNER = "owner", "Owner"

    username = None
    email = models.EmailField(unique=True)
    role = models.CharField(max_length=24, choices=Role.choices, default=Role.CUSTOMER, db_index=True)
    phone_number = models.CharField(max_length=32, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    def __str__(self):
        return self.email


class CustomerProfile(models.Model):
    class CustomerType(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        FLEET = "fleet", "Fleet"
        VIP = "vip", "VIP"

    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        ARABIC = "ar", "Arabic"
        MALAYALAM = "ml", "Malayalam"
        HINDI = "hi", "Hindi"

    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="customer_profile")
    customer_type = models.CharField(max_length=16, choices=CustomerType.choices, default=CustomerType.INDIVIDUAL)
    preferred_language = models.CharField(max_length=2, choices=Language.choices, default=Language.ENGLISH)
    whatsapp_number = models.CharField(max_length=32, blank=True)
    marketing_email_consent = models.BooleanField(default=False)
    marketing_sms_consent = models.BooleanField(default=False)
    marketing_whatsapp_consent = models.BooleanField(default=False)
    consent_updated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Customer profile: {self.user.email}"


class DataDeletionRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        IN_REVIEW = "in_review", "In review"
        APPROVED = "approved", "Approved for processing"
        FULFILLED = "fulfilled", "Fulfilled"
        REJECTED = "rejected", "Rejected"

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="data_deletion_requests",
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    requested_at = models.DateTimeField(auto_now_add=True, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_data_deletion_requests",
    )
    resolution_note = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ("-requested_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("customer",),
                condition=models.Q(status__in=("requested", "in_review", "approved")),
                name="data_deletion_active_once",
            ),
        ]
        indexes = [models.Index(fields=("status", "requested_at"), name="data_delete_status_date")]
