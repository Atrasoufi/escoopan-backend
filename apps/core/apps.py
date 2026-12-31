# This AppConfig gives Django the core app path and its Persian Admin menu label.
from django.apps import AppConfig


class CoreConfig(AppConfig):
    # Django displays this name in the Admin application list.
    name = "apps.core"
    verbose_name = "تنظیمات و هسته"
