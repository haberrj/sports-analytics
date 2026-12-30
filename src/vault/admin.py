from django.contrib import admin

from vault.models import Account, Bulletin, Case, Proposal

admin.site.register([Bulletin, Proposal])


@admin.register(Case)
class CaseAdmin(admin.ModelAdmin):
    list_display = ("id", "category", "created", "resolved")
    readonly_fields = ("owner", "category", "body", "created")

    def has_add_permission(self, request):
        return False


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("subject", "tier", "state", "paid_until", "cancel_pending")
    list_filter = ("tier", "state", "cancel_pending")
    search_fields = ("=subject",)
    fields = list_display
    readonly_fields = list_display

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
