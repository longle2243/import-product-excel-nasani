import tempfile
import unittest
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
        self.assertEqual(product["regular_price"], "000")
        self.assertEqual(product["sale_price"], "000")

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
                "select_category_by_label",
            ) as select_category,
        ):
            import_excel.fill_product_form(page, product)

        page.locator.assert_any_call("#id_list")
        select_category.assert_called_once_with(page, "Khai vị")
        fill_text.assert_any_call(page, "#namevi", "Nghêu cay tê")
        fill_text.assert_any_call(page, "#nameen", "Spicy chili clams")
        fill_text.assert_any_call(page, "#namecn", "麻辣鲜蛤")
        self.assertEqual(
            switch_tab.call_args_list,
            [
                unittest.mock.call(page, "Tiếng Anh", "#nameen"),
                unittest.mock.call(page, "Tiếng Trung", "#namecn"),
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
            ],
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


if __name__ == "__main__":
    unittest.main()
