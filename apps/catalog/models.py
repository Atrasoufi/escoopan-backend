from django.core.exceptions import ValidationError
from django.db import models
from apps.core.models import IsActiveModel, LanguageChoices, OrderedModel, SEOModel, TimeStampedModel, TranslationModel


class Category(TimeStampedModel, IsActiveModel, OrderedModel):
    code = models.SlugField(max_length=64, unique=True, verbose_name="شناسه")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "دسته‌بندی"
        verbose_name_plural = "دسته‌بندی‌ها"


class CategoryTranslation(TimeStampedModel, TranslationModel, SEOModel):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="translations", verbose_name="دسته‌بندی")
    name = models.CharField(max_length=120, verbose_name="نام")
    slug = models.SlugField(max_length=140, allow_unicode=True, verbose_name="نشانی")
    description = models.TextField(blank=True, default="", verbose_name="توضیحات")
    class Meta:
        verbose_name = "ترجمه دسته‌بندی"
        verbose_name_plural = "ترجمه‌های دسته‌بندی"
        constraints = [models.UniqueConstraint(fields=["category", "language"], name="uniq_category_language"), models.UniqueConstraint(fields=["language", "slug"], name="uniq_category_language_slug"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="category_translation_language_valid")]


class Product(TimeStampedModel, IsActiveModel, OrderedModel):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products", verbose_name="دسته‌بندی")
    code = models.SlugField(max_length=64, unique=True, verbose_name="شناسه")
    is_featured = models.BooleanField(default=False, verbose_name="ویژه")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "محصول"
        verbose_name_plural = "محصولات"
        indexes = [models.Index(fields=["category", "is_active", "display_order"], name="product_cat_active_order_idx")]


class ProductTranslation(TimeStampedModel, TranslationModel, SEOModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="translations", verbose_name="محصول")
    name = models.CharField(max_length=160, verbose_name="نام")
    slug = models.SlugField(max_length=180, allow_unicode=True, verbose_name="نشانی")
    badge_text = models.CharField(max_length=50, blank=True, default="", verbose_name="نشان")
    short_description = models.CharField(max_length=300, blank=True, default="", verbose_name="توضیح کوتاه")
    full_description = models.TextField(blank=True, default="", verbose_name="توضیحات کامل")
    class Meta:
        verbose_name = "ترجمه محصول"
        verbose_name_plural = "ترجمه‌های محصول"
        constraints = [models.UniqueConstraint(fields=["product", "language"], name="uniq_product_language"), models.UniqueConstraint(fields=["language", "slug"], name="uniq_product_language_slug"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="product_translation_language_valid")]


class ProductSlugRedirect(TimeStampedModel, TranslationModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="slug_redirects", verbose_name="محصول")
    old_slug = models.SlugField(max_length=180, allow_unicode=True, verbose_name="نشانی قبلی")
    class Meta:
        verbose_name = "تغییرمسیر نشانی محصول"
        verbose_name_plural = "تغییرمسیرهای نشانی محصول"
        constraints = [models.UniqueConstraint(fields=["language", "old_slug"], name="uniq_redirect_language_slug"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="redirect_language_valid")]


class ProductVariant(TimeStampedModel, IsActiveModel, OrderedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants", verbose_name="محصول")
    sku = models.CharField(max_length=64, unique=True, verbose_name="شناسه تنوع")
    is_default = models.BooleanField(default=False, verbose_name="پیش‌فرض")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "تنوع محصول"
        verbose_name_plural = "تنوع‌های محصول"
        constraints = [models.UniqueConstraint(fields=["product"], condition=models.Q(is_default=True), name="uniq_default_variant_product"), models.CheckConstraint(condition=models.Q(is_default=False) | models.Q(is_active=True), name="default_variant_active")]


class ProductVariantTranslation(TimeStampedModel, TranslationModel):
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="translations", verbose_name="تنوع محصول")
    label = models.CharField(max_length=160, blank=True, default="", verbose_name="برچسب")
    class Meta:
        verbose_name = "ترجمه تنوع محصول"
        verbose_name_plural = "ترجمه‌های تنوع محصول"
        constraints = [models.UniqueConstraint(fields=["variant", "language"], name="uniq_variant_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="variant_translation_language_valid")]


class ProductImage(TimeStampedModel, OrderedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images", verbose_name="محصول")
    variant = models.ForeignKey(ProductVariant, on_delete=models.SET_NULL, null=True, blank=True, related_name="images", verbose_name="تنوع")
    image = models.ImageField(upload_to="catalog/products/%Y/%m/", verbose_name="تصویر")
    is_primary = models.BooleanField(default=False, verbose_name="تصویر اصلی")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "تصویر محصول"
        verbose_name_plural = "تصاویر محصول"
        constraints = [models.UniqueConstraint(fields=["product"], condition=models.Q(is_primary=True), name="uniq_primary_image_product"), models.CheckConstraint(condition=~(models.Q(is_primary=True) & models.Q(variant__isnull=False)), name="primary_image_product_level")]
    def clean(self):
        """Validate ownership; save() and QuerySet.update() do not run clean(), so the Service Layer and Admin forms must enforce this too."""
        super().clean()
        if self.variant_id and self.product_id and self.variant.product_id != self.product_id:
            raise ValidationError({"variant": "تنوع باید متعلق به همین محصول باشد."})


class ProductImageTranslation(TranslationModel):
    image = models.ForeignKey(ProductImage, on_delete=models.CASCADE, related_name="translations", verbose_name="تصویر")
    alt_text = models.CharField(max_length=255, blank=True, default="", verbose_name="متن جایگزین")
    class Meta:
        verbose_name = "ترجمه تصویر محصول"
        verbose_name_plural = "ترجمه‌های تصویر محصول"
        constraints = [models.UniqueConstraint(fields=["image", "language"], name="uniq_image_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="image_translation_language_valid")]


class Attribute(TimeStampedModel, OrderedModel):
    class DataType(models.TextChoices):
        TEXT = "TEXT", "متنی"
        NUMBER = "NUMBER", "عددی"
        BOOLEAN = "BOOLEAN", "بولی (دارد/ندارد)"
    code = models.SlugField(max_length=64, unique=True, verbose_name="شناسه")
    data_type = models.CharField(max_length=16, choices=DataType.choices, verbose_name="نوع داده")
    unit_code = models.CharField(max_length=20, blank=True, default="", verbose_name="شناسه واحد")
    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = "ویژگی"
        verbose_name_plural = "ویژگی‌ها"
        constraints = [models.CheckConstraint(condition=models.Q(data_type__in=["TEXT", "NUMBER", "BOOLEAN"]), name="attribute_data_type_valid")]


class AttributeTranslation(TranslationModel):
    attribute = models.ForeignKey(Attribute, on_delete=models.CASCADE, related_name="translations", verbose_name="ویژگی")
    name = models.CharField(max_length=120, verbose_name="نام")
    unit_label = models.CharField(max_length=40, blank=True, default="", verbose_name="عنوان واحد")
    class Meta:
        verbose_name = "ترجمه ویژگی"
        verbose_name_plural = "ترجمه‌های ویژگی"
        constraints = [models.UniqueConstraint(fields=["attribute", "language"], name="uniq_attribute_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="attribute_translation_language_valid")]


class VariantAttributeValue(TimeStampedModel):
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="attribute_values", verbose_name="تنوع")
    attribute = models.ForeignKey(Attribute, on_delete=models.PROTECT, related_name="variant_values", verbose_name="ویژگی")
    numeric_value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True, verbose_name="مقدار عددی")
    boolean_value = models.BooleanField(null=True, blank=True, verbose_name="مقدار بولی")
    class Meta:
        verbose_name = "مقدار ویژگی تنوع"
        verbose_name_plural = "مقادیر ویژگی تنوع"
        constraints = [models.UniqueConstraint(fields=["variant", "attribute"], name="uniq_variant_attribute_value"), models.CheckConstraint(condition=~(models.Q(numeric_value__isnull=False) & models.Q(boolean_value__isnull=False)), name="attribute_value_single_scalar")]
        indexes = [models.Index(fields=["attribute", "numeric_value"], condition=models.Q(numeric_value__isnull=False), name="attr_numeric_value_idx")]
    def clean(self):
        """Validate value shape; save() and QuerySet.update() do not run clean(), so the Service Layer and Admin forms must enforce this too."""
        super().clean()
        if not self.attribute_id:
            return
        kind = self.attribute.data_type
        valid = ((kind == Attribute.DataType.TEXT and self.numeric_value is None and self.boolean_value is None) or (kind == Attribute.DataType.NUMBER and self.numeric_value is not None and self.boolean_value is None) or (kind == Attribute.DataType.BOOLEAN and self.boolean_value is not None and self.numeric_value is None))
        if not valid:
            raise ValidationError("مقدار با نوع ویژگی سازگار نیست.")
        if kind != Attribute.DataType.TEXT and self.pk and self.translations.exists():
            raise ValidationError("ویژگی غیرمتنی نمی‌تواند ترجمه مقدار متنی داشته باشد.")


class VariantAttributeValueTranslation(TranslationModel):
    attribute_value = models.ForeignKey(VariantAttributeValue, on_delete=models.CASCADE, related_name="translations", verbose_name="مقدار ویژگی")
    text_value = models.CharField(max_length=255, verbose_name="مقدار متنی")
    class Meta:
        verbose_name = "ترجمه مقدار ویژگی"
        verbose_name_plural = "ترجمه‌های مقدار ویژگی"
        constraints = [models.UniqueConstraint(fields=["attribute_value", "language"], name="uniq_attribute_value_language"), models.CheckConstraint(condition=models.Q(language__in=LanguageChoices.values), name="attribute_value_translation_language_valid")]
    def clean(self):
        """Validate text-only values; save() and QuerySet.update() do not run clean(), so the Service Layer and Admin forms must enforce this too."""
        super().clean()
        if self.attribute_value_id and self.attribute_value.attribute.data_type != Attribute.DataType.TEXT:
            raise ValidationError({"attribute_value": "ترجمه متنی فقط برای ویژگی متنی مجاز است."})
