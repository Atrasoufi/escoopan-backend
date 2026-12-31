# This AppConfig gives Django the support app path and its Persian Admin menu label.
from django.apps import AppConfig


class SupportConfig(AppConfig):
    # Django displays this name in the Admin application list.
    name = 'apps.support'
    verbose_name = "پشتیبانی و درخواست‌ها"
