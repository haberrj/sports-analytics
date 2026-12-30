from django.contrib import admin

from portal.models import Budget, Flag, Incident, Job, Quarantine

admin.site.register(Flag)


@admin.register(Job, Incident, Quarantine, Budget)
class Operator(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
