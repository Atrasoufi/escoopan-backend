from django.apps import AppConfig


# This app contains HTTP serializers and views only, with no database models.
class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.api"
