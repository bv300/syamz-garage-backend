from django.contrib import admin

from engagement.models import (
    Coupon,
    CouponRedemption,
    LoyaltyAccount,
    LoyaltyTransaction,
    Offer,
    Referral,
    ReferralCode,
    Wallet,
    WalletTransaction,
)


@admin.register(LoyaltyAccount)
class LoyaltyAccountAdmin(admin.ModelAdmin):
    list_display = ("customer", "tier", "points_balance", "updated_at")
    list_filter = ("tier",)
    search_fields = ("customer__email",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoyaltyTransaction)
class LoyaltyTransactionAdmin(admin.ModelAdmin):
    list_display = ("account", "kind", "points", "reason", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("account__customer__email", "reason")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "value", "starts_at", "ends_at", "is_active")
    list_filter = ("kind", "is_active", "starts_at")
    search_fields = ("title",)


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ("code", "offer", "is_active", "total_redemptions_limit", "per_customer_limit")
    list_filter = ("is_active",)
    search_fields = ("code", "offer__title")


@admin.register(CouponRedemption)
class CouponRedemptionAdmin(admin.ModelAdmin):
    list_display = ("coupon", "customer", "invoice", "discount_aed", "created_at")
    list_filter = ("created_at",)
    search_fields = ("coupon__code", "customer__email", "invoice__invoice_number")


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("customer", "balance_aed", "updated_at")
    search_fields = ("customer__email",)


@admin.register(WalletTransaction)
class WalletTransactionAdmin(admin.ModelAdmin):
    list_display = ("wallet", "kind", "amount_aed", "expires_at", "created_at")
    list_filter = ("kind", "created_at")
    search_fields = ("wallet__customer__email", "reason")


@admin.register(Referral)
class ReferralAdmin(admin.ModelAdmin):
    list_display = ("referrer", "referred_customer", "rewarded_at", "created_at")
    search_fields = ("referrer__email", "referred_customer__email")
    list_select_related = ("referrer", "referred_customer", "referral_code")


@admin.register(ReferralCode)
class ReferralCodeAdmin(admin.ModelAdmin):
    list_display = ("code", "referrer", "created_at")
    search_fields = ("code", "referrer__email")
    list_select_related = ("referrer",)
