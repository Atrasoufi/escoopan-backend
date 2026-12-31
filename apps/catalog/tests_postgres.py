# These integration tests use separate PostgreSQL connections to verify database locking.
# SQLite skips this module because it does not implement the row-lock behavior under test.
import base64
import threading
import time
import tempfile
from unittest import skipUnless

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase, override_settings

from apps.catalog.models import (
    Attribute,
    Category,
    Product,
    ProductImage,
    ProductSlugRedirect,
    ProductTranslation,
    ProductVariant,
    VariantAttributeValue,
)
from apps.catalog.services import (
    resolve_product_page,
    set_default_variant,
    set_primary_product_image,
    update_product_slug,
)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL only")
class PostgreSQLCatalogTests(TransactionTestCase):
    # Each test starts with one translated product and two usable variants.
    reset_sequences = True

    def setUp(self):
        self.category = Category.objects.create(code=f"pg-category-{time.time_ns()}")
        self.product = Product.objects.create(category=self.category, code=f"PG-{time.time_ns()}")
        self.translation = ProductTranslation.objects.create(
            product=self.product,
            language="fa",
            name="نمونه اتصال نما",
            slug=f"نمونه-نما-{time.time_ns()}",
        )
        self.variant_one = ProductVariant.objects.create(
            product=self.product, sku=f"PG-{time.time_ns()}-A", is_active=True, is_default=True
        )
        self.variant_two = ProductVariant.objects.create(
            product=self.product, sku=f"PG-{time.time_ns()}-B", is_active=True, is_default=False
        )

    def _make_png(self, filename):
        # A valid one-pixel PNG is enough because these tests check database constraints.
        png_data = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        return SimpleUploadedFile(filename, png_data, content_type="image/png")

    def _assert_insert_rejected(self, create_row):
        # A savepoint keeps one expected database error from breaking the surrounding test.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                create_row()

    def _set_local_lock_timeout(self):
        # Bound row-lock waits in a worker so a failure cannot hang the test database teardown.
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '5s'")

    def _wait_until_backend_waits_for_lock(self, backend_pid, finished_event):
        # Inspect PostgreSQL's activity view instead of relying on a timing-only race.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not finished_event.is_set():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                    [backend_pid],
                )
                row = cursor.fetchone()
            if row and row[0] == "Lock":
                return True
            time.sleep(0.01)
        return False

    def _join_workers(self, workers):
        # Always put a clear upper bound on worker shutdown before inspecting results.
        for worker in workers:
            worker.join(timeout=8)
            self.assertFalse(worker.is_alive(), f"Worker {worker.name} did not stop.")

    def test_partial_unique_and_check_constraints_enforced_by_postgres(self):
        # The partial unique index allows only one default variant per product.
        self._assert_insert_rejected(lambda: ProductVariant.objects.create(
            product=self.product, sku=f"PG-DUP-{time.time_ns()}", is_active=True, is_default=True
        ))

        # The check constraint rejects an inactive row marked as the default.
        self._assert_insert_rejected(lambda: ProductVariant.objects.create(
            product=self.product, sku=f"PG-INACTIVE-{time.time_ns()}", is_active=False, is_default=True
        ))

        # The partial unique image index allows one product-level cover only.
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            ProductImage.objects.create(
                product=self.product, image=self._make_png("first-cover.png"), is_primary=True
            )
            self._assert_insert_rejected(lambda: ProductImage.objects.create(
                product=self.product, image=self._make_png("second-cover.png"), is_primary=True
            ))

            # A primary image cannot point to a variant, even when no other cover exists.
            another_product = Product.objects.create(
                category=self.category, code=f"PG-IMAGE-CHECK-{time.time_ns()}"
            )
            another_variant = ProductVariant.objects.create(
                product=another_product, sku=f"PG-IMAGE-VARIANT-{time.time_ns()}"
            )
            self._assert_insert_rejected(lambda: ProductImage.objects.create(
                product=another_product,
                variant=another_variant,
                image=self._make_png("variant-cover.png"),
                is_primary=True,
            ))

        # Unicode slugs are unique within a language, but may be reused by another language.
        common_slug = f"پیوند-نما-{time.time_ns()}"
        other_product = Product.objects.create(
            category=self.category, code=f"PG-TRANSLATION-{time.time_ns()}"
        )
        ProductTranslation.objects.create(
            product=other_product,
            language="en",
            name="Example connection",
            slug=self.translation.slug,
        )
        self._assert_insert_rejected(lambda: ProductTranslation.objects.create(
            product=other_product,
            language="fa",
            name="Duplicate Persian address",
            slug=self.translation.slug,
        ))
        ProductTranslation.objects.create(
            product=other_product, language="ar", name="وصلة تجريبية", slug=common_slug
        )
        ProductTranslation.objects.create(
            product=other_product, language="fa", name="نشانی تازه", slug=common_slug
        )

        # Redirect identity is also unique per language and supports native Unicode text.
        old_slug = f"نشانی-قبلی-{time.time_ns()}"
        ProductSlugRedirect.objects.create(
            product=self.product, language="fa", old_slug=old_slug
        )
        self._assert_insert_rejected(lambda: ProductSlugRedirect.objects.create(
            product=other_product, language="fa", old_slug=old_slug
        ))

        # Direct model inserts bypass clean(), so database language checks must reject this value.
        invalid_language_product = Product.objects.create(
            category=self.category, code=f"PG-LANGUAGE-{time.time_ns()}"
        )
        self._assert_insert_rejected(lambda: ProductTranslation.objects.create(
            product=invalid_language_product, language="de", name="Invalid language", slug=f"bad-{time.time_ns()}"
        ))

        # Scalar and data-type checks protect direct inserts independently of model validation.
        invalid_attribute = Attribute.objects.create(
            code=f"PG-ATTRIBUTE-{time.time_ns()}", data_type="TEXT"
        )
        self._assert_insert_rejected(lambda: Attribute.objects.create(
            code=f"PG-BAD-TYPE-{time.time_ns()}", data_type="OTHER"
        ))
        self._assert_insert_rejected(lambda: VariantAttributeValue.objects.create(
            variant=self.variant_one,
            attribute=invalid_attribute,
            numeric_value="1.000",
            boolean_value=True,
        ))

    def test_select_for_update_nowait_blocks_second_connection(self):
        # Thread A holds a translation row lock until the test releases its event.
        lock_acquired = threading.Event()
        release_lock = threading.Event()
        second_started = threading.Event()
        second_finished = threading.Event()
        failures = []
        blocked_errors = []

        def lock_row():
            connections.close_all()
            try:
                with transaction.atomic():
                    self._set_local_lock_timeout()
                    ProductTranslation.objects.select_for_update().get(pk=self.translation.pk)
                    lock_acquired.set()
                    if not release_lock.wait(timeout=7):
                        raise AssertionError("The row-lock release event was not set.")
            except BaseException as exc:
                failures.append(exc)
            finally:
                connections.close_all()

        def try_nowait():
            connections.close_all()
            try:
                with transaction.atomic():
                    self._set_local_lock_timeout()
                    second_started.set()
                    try:
                        ProductTranslation.objects.select_for_update(nowait=True).get(
                            pk=self.translation.pk
                        )
                    except DatabaseError as exc:
                        blocked_errors.append(exc)
            except BaseException as exc:
                failures.append(exc)
            finally:
                second_finished.set()
                connections.close_all()

        first = threading.Thread(target=lock_row, name="pg-lock-holder")
        second = threading.Thread(target=try_nowait, name="pg-nowait-reader")
        first.start()
        try:
            self.assertTrue(lock_acquired.wait(timeout=5))
            second.start()
            self.assertTrue(second_started.wait(timeout=5))
            self.assertTrue(second_finished.wait(timeout=5))
        finally:
            release_lock.set()
            self._join_workers([first, second] if second.ident is not None else [first])

        self.assertEqual(failures, [])
        self.assertEqual(len(blocked_errors), 1)
        cause = blocked_errors[0].__cause__
        sqlstate = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
        if sqlstate is not None:
            self.assertEqual(sqlstate, "55P03")

    def test_update_product_slug_waits_and_serializes_without_stale_redirect(self):
        # Both workers begin from the same old Python object to exercise the service re-read.
        stale_copy = ProductTranslation.objects.get(pk=self.translation.pk)
        first_entered = threading.Event()
        release_first = threading.Event()
        second_started = threading.Event()
        second_finished = threading.Event()
        second_pid = []
        failures = []

        def first_rename():
            connections.close_all()
            try:
                with transaction.atomic():
                    self._set_local_lock_timeout()
                    update_product_slug(self.translation, "slug-step-a")
                    first_entered.set()
                    if not release_first.wait(timeout=7):
                        raise AssertionError("The first slug update was not released.")
            except BaseException as exc:
                failures.append(exc)
            finally:
                connections.close_all()

        def second_rename():
            connections.close_all()
            try:
                with transaction.atomic():
                    self._set_local_lock_timeout()
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_backend_pid()")
                        second_pid.append(cursor.fetchone()[0])
                    second_started.set()
                    update_product_slug(stale_copy, "slug-step-b")
            except BaseException as exc:
                failures.append(exc)
            finally:
                second_finished.set()
                connections.close_all()

        first = threading.Thread(target=first_rename, name="pg-slug-step-a")
        second = threading.Thread(target=second_rename, name="pg-slug-step-b")
        first.start()
        try:
            self.assertTrue(first_entered.wait(timeout=5))
            second.start()
            self.assertTrue(second_started.wait(timeout=5))
            self.assertTrue(self._wait_until_backend_waits_for_lock(second_pid[0], second_finished))
        finally:
            release_first.set()
            self._join_workers([first, second] if second.ident is not None else [first])

        self.assertEqual(failures, [])
        current = ProductTranslation.objects.get(pk=self.translation.pk)
        self.assertEqual(current.slug, "slug-step-b")
        for historical_slug in (self.translation.slug, "slug-step-a"):
            result = resolve_product_page("fa", historical_slug)
            self.assertIsNotNone(result)
            self.assertEqual(result.redirect_slug, "slug-step-b")

    def test_concurrent_set_default_variant_serializes_cleanly(self):
        # A barrier makes both independent database connections request the parent lock together.
        start_together = threading.Barrier(2)
        failures = []

        def choose_default(variant):
            connections.close_all()
            try:
                with transaction.atomic():
                    self._set_local_lock_timeout()
                    start_together.wait(timeout=5)
                    set_default_variant(variant)
            except BaseException as exc:
                failures.append(exc)
            finally:
                connections.close_all()

        workers = [
            threading.Thread(target=choose_default, args=(variant,), name=f"pg-default-{index}")
            for index, variant in enumerate((self.variant_one, self.variant_two))
        ]
        for worker in workers:
            worker.start()
        self._join_workers(workers)
        self.assertEqual(failures, [])
        self.assertEqual(
            ProductVariant.objects.filter(product=self.product, is_active=True, is_default=True).count(), 1
        )

    def test_concurrent_set_primary_product_image_serializes_cleanly(self):
        # The image files live in a temporary directory and workers only update database rows.
        failures = []
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            image_one = ProductImage.objects.create(
                product=self.product, image=self._make_png("cover-one.png"), is_primary=False
            )
            image_two = ProductImage.objects.create(
                product=self.product, image=self._make_png("cover-two.png"), is_primary=False
            )
            start_together = threading.Barrier(2)

            def choose_primary(image):
                connections.close_all()
                try:
                    with transaction.atomic():
                        self._set_local_lock_timeout()
                        start_together.wait(timeout=5)
                        set_primary_product_image(image)
                except BaseException as exc:
                    failures.append(exc)
                finally:
                    connections.close_all()

            workers = [
                threading.Thread(target=choose_primary, args=(image,), name=f"pg-primary-{index}")
                for index, image in enumerate((image_one, image_two))
            ]
            for worker in workers:
                worker.start()
            self._join_workers(workers)
            self.assertEqual(failures, [])
            self.assertEqual(ProductImage.objects.filter(product=self.product, is_primary=True).count(), 1)
