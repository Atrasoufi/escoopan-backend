from django.urls import path, re_path

from .views import (
    CategoryDetailAPIView,
    CategoryListAPIView,
    ProductDetailAPIView,
    ProductListAPIView,
    SiteAPIView,
    SitemapAPIView,
    SupportTicketCreateAPIView,
)

# Restrict locale segments in the URL pattern instead of accepting unsupported languages.
urlpatterns = [
    path("sitemap/", SitemapAPIView.as_view(), name="api-sitemap"),
    re_path(r"^(?P<lang>fa|en|ar)/site/$", SiteAPIView.as_view(), name="api-site"),
    re_path(r"^(?P<lang>fa|en|ar)/categories/$", CategoryListAPIView.as_view(), name="api-category-list"),
    # Match any non-slash Unicode slug so native-language URLs resolve without ASCII slug conversion.
    re_path(r"^(?P<lang>fa|en|ar)/categories/(?P<slug>[^/]+)/$", CategoryDetailAPIView.as_view(), name="api-category-detail"),
    re_path(r"^(?P<lang>fa|en|ar)/products/$", ProductListAPIView.as_view(), name="api-product-list"),
    # Keep the detail regex open to Unicode while ensuring a slug cannot cross a path boundary.
    re_path(r"^(?P<lang>fa|en|ar)/products/(?P<slug>[^/]+)/$", ProductDetailAPIView.as_view(), name="api-product-detail"),
    re_path(r"^(?P<lang>fa|en|ar)/support/tickets/$", SupportTicketCreateAPIView.as_view(), name="api-support-ticket"),
]
