from django.contrib import admin

from crm.models import AuditLog, Campaign, Feedback, Lead, Notification, SupportTicket


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "source", "stage", "assigned_to", "follow_up_at", "created_at")
    list_filter = ("stage", "source", "created_at")
    search_fields = ("name", "email", "phone")


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("subject", "customer", "priority", "status", "assigned_to", "updated_at")
    list_filter = ("status", "priority", "updated_at")
    search_fields = ("subject", "customer__email", "description")


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ("customer", "job_card", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("customer__email", "comment")


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "channel", "segment", "is_active", "starts_at", "created_at")
    list_filter = ("channel", "is_active", "starts_at")
    search_fields = ("name", "segment")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "event", "channel", "status", "sent_at", "created_at")
    list_filter = ("channel", "status", "created_at")
    search_fields = ("recipient__email", "event")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "actor", "resource_type", "resource_id", "source_ip", "created_at")
    list_filter = ("action", "resource_type", "created_at")
    search_fields = ("actor__email", "resource_id", "summary")
    readonly_fields = ("actor", "action", "resource_type", "resource_id", "summary", "source_ip", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
