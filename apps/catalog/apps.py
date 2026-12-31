# This AppConfig gives Django the catalog app path and its Persian Admin menu label.
from django.apps import AppConfig


class CatalogConfig(AppConfig):
    # Django displays this name in the Admin application list.
    name = "apps.catalog"
    verbose_name = "کاتالوگ محصولات"
