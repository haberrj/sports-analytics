from django.contrib import admin

from vault.models import Bulletin, Case, Proposal

admin.site.register([Bulletin, Proposal])


@admin.register(Case)
class CaseAdmin(admin.ModelAdmin):
    list_display = ("id", "category", "created", "resolved")
    readonly_fields = ("owner", "category", "body", "created")

    def has_add_permission(self, request):
        return False
