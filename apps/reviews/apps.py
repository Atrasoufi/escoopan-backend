# This AppConfig gives Django the reviews app path and its Persian Admin menu label.
from django.apps import AppConfig


class ReviewsConfig(AppConfig):
    # Django displays this name in the Admin application list.
    name = 'apps.reviews'
    verbose_name = "نظرات و تأییدیه‌ها"
