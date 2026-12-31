# These forms validate catalog data entered through the Django Admin.
# They turn slug, ownership, and value-type problems into messages beside the fields.
# Cross-row rules are checked before saving so invalid submissions can be shown safely.
# The Admin uses the catalog services for writes that must update related rows together.
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import validate_unicode_slug

from apps.core.models import LanguageChoices
from apps.catalog.models import (
    Attribute,
    ProductImage,
    ProductSlugRedirect,
    ProductTranslation,
    ProductVariant,
    VariantAttributeValue,
)


# The built-in browser slug helper can remove non-ASCII Persian and Arabic characters.
SLUG_HELP = "نشانی کوتاه و خوانا را به فارسی، انگلیسی یا عربی وارد کنید."


# This model form adds Unicode slug guidance to category translation fields.
class CategoryTranslationForm(forms.ModelForm):
    class Meta:
        from apps.catalog.models import CategoryTranslation

        model = CategoryTranslation
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        # Create the usual model fields, then show the shared slug guidance.
        super().__init__(*args, **kwargs)
        self.fields["slug"].help_text = SLUG_HELP


# This form validates product names, language, slug ownership, and redirect conflicts.
class ProductTranslationForm(forms.ModelForm):
    class Meta:
        model = ProductTranslation
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        # Add the same Unicode slug hint used by the category translation form.
        super().__init__(*args, **kwargs)
        self.fields["slug"].help_text = SLUG_HELP

    def clean_slug(self):
        # Trim and validate a slug, then enforce the model field's maximum length.
        slug = self.cleaned_data["slug"].strip()
        if not slug:
            raise ValidationError("نشانی نمی‌تواند خالی باشد.")
        validate_unicode_slug(slug)
        if len(slug) > ProductTranslation._meta.get_field("slug").max_length:
            raise ValidationError("طول نشانی بیش از حد مجاز است.")
        return slug

    def clean(self):
        # Check language changes, active slug conflicts, and old redirect ownership together.
        cleaned = super().clean()
        language = cleaned.get("language")
        slug = cleaned.get("slug")
        if not language or not slug:
            return cleaned
        # Changing language and slug together can attach an old URL to the wrong language.
        if self.instance.pk and {"language", "slug"}.issubset(self.changed_data):
            self.add_error("language", "زبان و نشانی را هم‌زمان تغییر ندهید.")
        # Search for another translation with this language and slug, excluding this row itself.
        if ProductTranslation.objects.filter(language=language, slug=slug).exclude(
            pk=self.instance.pk
        ).exists():
            self.add_error("slug", "این نشانی در همین زبان برای محصول دیگری ثبت شده است.")
        redirect = ProductSlugRedirect.objects.filter(
            language=language, old_slug=slug
        ).first()
        product = cleaned.get("product")
        product_id = product.pk if product else self.instance.product_id
        if redirect and redirect.product_id != product_id:
            self.add_error("slug", "این نشانی در سوابق محصول دیگری استفاده شده است.")
        if self.instance.pk and "slug" in self.changed_data:
            previous_redirect = ProductSlugRedirect.objects.filter(
                language=self.instance.language, old_slug=self.instance.slug
            ).first()
            if previous_redirect and previous_redirect.product_id != product_id:
                self.add_error("slug", "نشانی فعلی با سابقه‌ای متعلق به محصول دیگری تداخل دارد.")
        return cleaned


# This form edits variant fields and rejects an inactive row marked as the default.
class ProductVariantForm(forms.ModelForm):
    class Meta:
        model = ProductVariant
        fields = "__all__"

    def clean(self):
        # Check the default/active combination and return the cleaned field values.
        cleaned = super().clean()
        if cleaned.get("is_default") and not cleaned.get("is_active"):
            raise ValidationError("تنوع پیش‌فرض باید فعال باشد.")
        return cleaned

    def validate_constraints(self):
        # Delay the database-level partial-unique check because the Admin service switches defaults safely.
        exclude = self._get_validation_exclusions()
        exclude.add("is_default")
        try:
            self.instance.validate_constraints(exclude=exclude)
        except ValidationError as error:
            self._update_errors(error)


# This form limits variant choices and checks product-image ownership rules.
class ProductImageForm(forms.ModelForm):
    class Meta:
        model = ProductImage
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        # Show only variants belonging to the current product; show none before a product is selected.
        super().__init__(*args, **kwargs)
        product_id = self.instance.product_id
        if "variant" in self.fields:
            self.fields["variant"].queryset = (
                ProductVariant.objects.filter(product_id=product_id)
                if product_id
                else ProductVariant.objects.none()
            )

    def clean(self):
        # Reject a variant image as primary and reject a variant owned by another product.
        cleaned = super().clean()
        variant = cleaned.get("variant")
        product = cleaned.get("product") or getattr(self.instance, "product", None)
        if cleaned.get("is_primary") and variant is not None:
            self.add_error("variant", "تصویر اصلی باید در سطح محصول باشد.")
        if variant and product and variant.product_id != product.pk:
            self.add_error("variant", "تنوع باید متعلق به همین محصول باشد.")
        return cleaned

    def validate_constraints(self):
        # Let the Admin save hook switch the partial-unique primary flag without an early form error.
        exclude = self._get_validation_exclusions()
        exclude.add("is_primary")
        try:
            self.instance.validate_constraints(exclude=exclude)
        except ValidationError as error:
            self._update_errors(error)


# This form protects existing typed values when an editor changes an attribute definition.
class AttributeAdminForm(forms.ModelForm):
    class Meta:
        model = Attribute
        fields = "__all__"

    def clean(self):
        # Query for saved values and block a type change that would make them invalid.
        cleaned = super().clean()
        data_type = cleaned.get("data_type")
        if (
            self.instance.pk
            and data_type
            and data_type != self.instance.data_type
            and self.instance.variant_values.exists()
        ):
            self.add_error(
                "data_type",
                "نوع این ویژگی به‌دلیل وجود مقدارهای ثبت‌شده قابل تغییر نیست.",
            )
        return cleaned


# This unified form presents scalar fields plus one virtual text input for each language.
class VariantAttributeValueAdminForm(forms.ModelForm):
    text_fa = forms.CharField(
        required=False,
        max_length=255,
        label="مقدار متنی (فارسی)",
        help_text="برای ویژگی متنی وارد شود.",
    )
    text_en = forms.CharField(
        required=False,
        max_length=255,
        label="مقدار متنی (انگلیسی)",
        help_text="برای ویژگی متنی وارد شود.",
    )
    text_ar = forms.CharField(
        required=False,
        max_length=255,
        label="مقدار متنی (عربی)",
        help_text="برای ویژگی متنی وارد شود.",
    )
    boolean_value = forms.TypedChoiceField(
        required=False,
        choices=(("", "---------"), ("true", "بله"), ("false", "خیر")),
        coerce=lambda value: {"true": True, "false": False}.get(value),
        empty_value=None,
        label="مقدار بولی",
        help_text="فقط برای ویژگی بولی استفاده شود.",
    )

    class Meta:
        model = VariantAttributeValue
        fields = ("variant", "attribute", "numeric_value", "boolean_value")
        labels = {"numeric_value": "مقدار عددی"}
        help_texts = {
            "numeric_value": "فقط برای ویژگی عددی استفاده شود.",
        }

    def __init__(self, *args, **kwargs):
        # On edit, load translation rows and fill the matching virtual text inputs.
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # Build a language-to-text map from the related translation rows.
            translations = {
                item.language: item.text_value
                for item in self.instance.translations.all()
            }
            for language in LanguageChoices.values:
                self.initial[f"text_{language}"] = translations.get(language, "")

    def clean(self):
        # Validate the pair, reject duplicates, and require fields matching the attribute's data type.
        cleaned = super().clean()
        variant = cleaned.get("variant")
        attribute = cleaned.get("attribute")
        if not variant or not attribute:
            return cleaned
        if self.instance.pk and (
            variant.pk != self.instance.variant_id
            or attribute.pk != self.instance.attribute_id
        ):
            raise ValidationError("تنوع یا ویژگی را در مقدار ثبت‌شده تغییر ندهید؛ ردیف تازه‌ای بسازید.")

        # Exclude this saved row so an edit does not conflict with itself.
        duplicate = VariantAttributeValue.objects.filter(
            variant=variant, attribute=attribute
        ).exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise ValidationError("برای این تنوع و ویژگی، مقدار دیگری ثبت شده است.")

        numeric = cleaned.get("numeric_value")
        boolean = cleaned.get("boolean_value")
        # Strip each virtual text input so whitespace-only values count as empty.
        text_fields = {
            language: (cleaned.get(f"text_{language}") or "").strip()
            for language in LanguageChoices.values
        }
        kind = attribute.data_type
        if kind == Attribute.DataType.NUMBER:
            # Numeric attributes require only a number and cannot retain text translations.
            if numeric is None or boolean is not None or any(text_fields.values()):
                raise ValidationError("برای ویژگی عددی فقط مقدار عددی وارد کنید.")
            if self.instance.pk and self.instance.translations.exists():
                raise ValidationError("این مقدار ترجمه متنی دارد و قابل تبدیل نیست.")
        elif kind == Attribute.DataType.BOOLEAN:
            # Boolean attributes require only the true/false choice and no text translations.
            if numeric is not None or boolean is None or any(text_fields.values()):
                raise ValidationError("برای ویژگی بولی فقط یکی از گزینه‌های بله یا خیر را انتخاب کنید.")
            if self.instance.pk and self.instance.translations.exists():
                raise ValidationError("این مقدار ترجمه متنی دارد و قابل تبدیل نیست.")
        elif kind == Attribute.DataType.TEXT:
            # Text attributes require at least one non-empty language and no scalar values.
            if numeric is not None or boolean is not None or not any(text_fields.values()):
                raise ValidationError("برای ویژگی متنی دست‌کم یک مقدار زبانی وارد کنید.")
        else:
            raise ValidationError("نوع ویژگی پشتیبانی نمی‌شود.")
        return cleaned
