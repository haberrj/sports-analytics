from django.conf import settings

PRIVATE = {"admin", "auth", "contenttypes", "sessions", "vault"}


class Accounts:
    def db_for_read(self, model, **hints):
        return settings.ACCOUNT_DB if model._meta.app_label in PRIVATE else "default"

    db_for_write = db_for_read

    def allow_relation(self, obj1, obj2, **hints):
        return self.db_for_read(type(obj1)) == self.db_for_read(type(obj2))

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == "betting" and model_name in {"preferences", "trackedbet"} and settings.ACCOUNT_DB != "default":
            return False
        return db == (settings.ACCOUNT_DB if app_label in PRIVATE else "default")
