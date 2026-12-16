import tempfile
import unittest
import csv
from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import Workbook

from nasani import import_excel


class ImportExcelTests(unittest.TestCase):
    def make_excel(self, headers, rows):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        path = Path(temp_dir.name) / "products.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        workbook.save(path)
        return path

    def test_new_excel_schema_reads_required_names_and_default_price(self):
        path = self.make_excel(
            [
                "Danh mục",
                "Tên món (VN)",
                "Tên món (EN)",
                "Tên món (CN)",
                "Giá (VNĐ)",
            ],
            [["Khai vị", "Nghêu cay tê", "Spicy chili clams", "麻辣鲜蛤", None]],
        )

        with patch.object(import_excel, "EXCEL_FILE", path):
            products = import_excel.read_products()

        self.assertEqual(len(products), 1)
        product = products[0]
        self.assertEqual(product["name_vi"], "Nghêu cay tê")
        self.assertEqual(product["name_en"], "Spicy chili clams")
        self.assertEqual(product["name_cn"], "麻辣鲜蛤")
        self.assertEqual(product["slug_vi"], "ngheu-cay-te")
        self.assertEqual(product["slug_en"], "spicy-chili-clams-en")
        self.assertEqual(product["slug_cn"], "ma-la-xian-ha-cn")
        self.assertEqual(product["regular_price"], "000")
        self.assertEqual(product["sale_price"], "000")

    def test_new_excel_schema_reads_optional_shared_content(self):
        path = self.make_excel(
            [
                "Danh mục",
                "Tên món (VN)",
                "Tên món (EN)",
                "Tên món (CN)",
                "Giá (VNĐ)",
                "description",
                "content",
            ],
            [[
                "Khai vị",
                "Nghêu cay tê",
                "Spicy chili clams",
                "麻辣鲜蛤",
                123,
                "Shared description",
                "Shared content",
            ]],
        )

        with patch.object(import_excel, "EXCEL_FILE", path):
            product = import_excel.read_products()[0]

        self.assertEqual(product["description"], "Shared description")
        self.assertEqual(product["content"], "Shared content")

    def test_language_slugs_are_generated_independently(self):
        slug_vi, slug_en, slug_cn = import_excel.make_language_slugs(
            "Nghêu cay tê",
            "Spicy chili clams",
            "麻辣鲜蛤",
        )

        self.assertEqual(slug_vi, "ngheu-cay-te")
        self.assertEqual(slug_en, "spicy-chili-clams-en")
        self.assertEqual(slug_cn, "ma-la-xian-ha-cn")

    def test_new_excel_schema_rejects_missing_required_name(self):
        path = self.make_excel(
            [
                "Danh mục",
                "Tên món (VN)",
                "Tên món (EN)",
                "Tên món (CN)",
                "Giá (VNĐ)",
            ],
            [["Khai vị", "Nghêu cay tê", "", "麻辣鲜蛤", 123]],
        )

        with patch.object(import_excel, "EXCEL_FILE", path):
            with self.assertRaisesRegex(ValueError, "Tên món \\(EN\\)"):
                import_excel.read_products()

    def test_old_excel_schema_remains_supported(self):
        path = self.make_excel(
            [
                "name",
                "slug",
                "category_level_1",
                "description",
                "content",
                "regular_price",
                "sale_price",
            ],
            [["Sản phẩm", "san-pham", "CHAM SOC DA", "", "", 100, 80]],
        )

        with patch.object(import_excel, "EXCEL_FILE", path):
            products = import_excel.read_products()

        self.assertEqual(products[0]["schema"], "old")
        self.assertEqual(products[0]["name"], "Sản phẩm")
        self.assertEqual(products[0]["category_value"], "1")

    def test_fill_new_schema_uses_language_fields_and_default_sale_price(self):
        page = MagicMock()
        product = {
            "schema": "new",
            "name_vi": "Nghêu cay tê",
            "name_en": "Spicy chili clams",
            "name_cn": "麻辣鲜蛤",
            "slug": "ngheu-cay-te",
            "slug_vi": "ngheu-cay-te",
            "slug_en": "spicy-chili-clams-en",
            "slug_cn": "ma-la-xian-ha-cn",
            "description": "Shared description",
            "content": "Shared content",
            "category_name": "Khai vị",
            "category_value": None,
            "regular_price": "123",
            "sale_price": "000",
        }

        with (
            patch.object(import_excel, "fill_text") as fill_text,
            patch.object(import_excel, "fill_price") as fill_price,
            patch.object(import_excel, "switch_language_tab") as switch_tab,
            patch.object(
                import_excel,
                "fill_content_editor",
            ) as fill_content,
            patch.object(
                import_excel,
                "select_category_by_label",
            ) as select_category,
        ):
            import_excel.fill_product_form(page, product)

        page.locator.assert_any_call("#id_list")
        select_category.assert_called_once_with(page, "Khai vị")
        fill_text.assert_any_call(page, "#namevi", "Nghêu cay tê")
        fill_text.assert_any_call(page, "#nameen", "Spicy chili clams")
        fill_text.assert_any_call(page, "#namecn", "麻辣鲜蛤")
        fill_text.assert_any_call(page, "#slugvi", "ngheu-cay-te")
        fill_text.assert_any_call(page, "#slugen", "spicy-chili-clams-en")
        fill_text.assert_any_call(page, "#slugcn", "ma-la-xian-ha-cn")
        fill_text.assert_any_call(page, "#descvi", "Shared description")
        fill_text.assert_any_call(page, "#descen", "Shared description")
        fill_text.assert_any_call(page, "#desccn", "Shared description")
        self.assertEqual(
            switch_tab.call_args_list,
            [
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
                unittest.mock.call(page, "Tiếng Việt", "#slugvi"),
                unittest.mock.call(page, "Tiếng Anh", "#nameen"),
                unittest.mock.call(page, "Tiếng Anh", "#slugen"),
                unittest.mock.call(page, "Tiếng Trung", "#namecn"),
                unittest.mock.call(page, "Tiếng Trung", "#slugcn"),
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
            ],
        )
        fill_content.assert_any_call(
            page,
            "#contentvi",
            "Shared content",
        )
        fill_content.assert_any_call(
            page,
            "#contenten",
            "Shared content",
        )
        fill_content.assert_any_call(
            page,
            "#contentcn",
            "Shared content",
        )
        fill_price.assert_any_call(page, 'input[name="data[regular_price]"]', "123")
        fill_price.assert_any_call(page, 'input[name="data[sale_price]"]', "000")

    def test_select_category_uses_visible_select2_ui(self):
        page = MagicMock()
        container = MagicMock()
        search = MagicMock()
        option = MagicMock()
        search_locator = MagicMock()
        search_locator.first = search
        option_locator = MagicMock()
        option_locator.filter.return_value.first = option

        def locator(selector):
            if selector == "#select2-id_list-container":
                return container
            if selector == "input.select2-search__field:visible":
                return search_locator
            if selector == ".select2-results__option":
                return option_locator
            raise AssertionError(selector)

        page.locator.side_effect = locator

        import_excel.select_category_by_label(page, "Khai vị")

        container.wait_for.assert_called_once_with(
            state="visible",
            timeout=10000,
        )
        container.click.assert_called_once_with(timeout=5000)
        search.fill.assert_called_once_with("Khai vị")
        option.wait_for.assert_called_once_with(
            state="visible",
            timeout=10000,
        )
        option.click.assert_called_once_with(timeout=5000)

    def test_switch_language_tab_waits_for_target_field(self):
        page = MagicMock()
        tab = MagicMock()
        tab.get_attribute.return_value = "true"
        target = MagicMock()
        target_locator = MagicMock()
        target_locator.first = target
        page.locator.return_value = target_locator

        with patch.object(
            import_excel,
            "language_tab",
            return_value=tab,
        ) as language_tab:
            import_excel.switch_language_tab(
                page,
                "Tiếng Anh",
                "#nameen",
            )

        language_tab.assert_called_once_with(
            page,
            "Tiếng Anh",
            "tabs-lang-en",
        )
        tab.wait_for.assert_called_once_with(
            state="visible",
            timeout=10000,
        )
        tab.click.assert_called_once_with(timeout=5000)
        page.locator.assert_called_once_with("#nameen")
        target.wait_for.assert_called_once_with(
            state="visible",
            timeout=5000,
        )
        tab.get_attribute.assert_called_once_with("aria-selected")
        target.is_enabled.assert_called_once_with()

    def test_content_editor_uses_ckeditor_and_verifies_submit_value(self):
        page = MagicMock()
        textarea = MagicMock()
        textarea.input_value.return_value = "Shared content"
        page.locator.return_value.first = textarea
        page.evaluate.side_effect = [True, None]

        import_excel.fill_content_editor(
            page,
            "#contentvi",
            "Shared content",
        )

        self.assertEqual(page.evaluate.call_count, 2)
        page.locator.assert_called_once_with("#contentvi")
        textarea.input_value.assert_called_once_with()

    def test_failure_context_captures_url_title_and_screenshot(self):
        page = MagicMock()
        page.url = "https://example.test/admin/product/add/san-pham"
        page.title.return_value = "Thêm sản phẩm"
        product = {"excel_row": 2}
        error = import_excel.FieldOperationError(
            "Chuyển tab",
            "Tiếng Anh",
            RuntimeError("hidden"),
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                import_excel,
                "ERROR_SCREENSHOT_DIR",
                Path(temp_dir) / "errors",
            ):
                context = import_excel.capture_failure_context(
                    page,
                    product,
                    error,
                )

        self.assertEqual(
            context["browser_url"],
            "https://example.test/admin/product/add/san-pham",
        )
        self.assertEqual(context["browser_title"], "Thêm sản phẩm")
        self.assertIn("row-2-Tiếng Anh-", context["screenshot"])
        page.screenshot.assert_called_once()

    def test_field_error_is_written_with_actionable_context(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        report_path = Path(temp_dir.name) / "import_report.csv"
        product = {
            "excel_file": "products.xlsx",
            "worksheet": "Sheet",
            "excel_row": 2,
            "slug": "ngheu-cay-te",
            "name": "Nghêu cay tê",
        }
        error = import_excel.FieldOperationError(
            "Chuyển tab",
            "Tiếng Anh",
            RuntimeError("field is hidden"),
        )

        with patch.object(import_excel, "REPORT_FILE", report_path):
            import_excel.log_result(
                [],
                product,
                "LOI",
                str(error),
                error=error,
            )

        with report_path.open("r", encoding="utf-8-sig", newline="") as file:
            row = next(csv.DictReader(file))

        self.assertEqual(row["excel_file"], "products.xlsx")
        self.assertEqual(row["worksheet"], "Sheet")
        self.assertEqual(row["excel_row"], "2")
        self.assertEqual(row["operation"], "Chuyển tab")
        self.assertEqual(row["field"], "Tiếng Anh")
        self.assertEqual(row["error_type"], "FieldOperationError")
        self.assertIn("field is hidden", row["detail"])


if __name__ == "__main__":
    unittest.main()
