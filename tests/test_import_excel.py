import tempfile
import unittest
import csv
from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import Workbook
from playwright.sync_api import sync_playwright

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

    def test_form_mode_requires_one_or_all_three_verified_language_groups(self):
        self.assertEqual(
            import_excel.language_mode_from_groups(["vi", "en", "cn"]),
            import_excel.MULTI_LANGUAGE,
        )
        self.assertEqual(
            import_excel.language_mode_from_groups(["vi"]),
            import_excel.SINGLE_LANGUAGE,
        )
        self.assertEqual(
            import_excel.language_mode_from_groups(["vi", "en"]),
            import_excel.UNKNOWN,
        )
        self.assertEqual(
            import_excel.language_mode_from_groups([]),
            import_excel.UNKNOWN,
        )

    def test_dom_fixtures_detect_multi_and_single_language_forms(self):
        def fixture(languages, hidden_translations=False):
            tab_groups = []
            panels = []
            for kind, prefix in (
                ("slug", "tabs-sluglang-"),
                ("name", "tabs-lang-"),
            ):
                tabs = []
                for language in languages:
                    suffix, label = {
                        "vi": ("vi", "Tiếng Việt"),
                        "en": ("en", "Tiếng Anh"),
                        "cn": ("cn", "Tiếng Trung"),
                    }[language]
                    panel_id = prefix + suffix
                    field_id = "{}{}".format(kind, suffix)
                    selected = "true" if language == "vi" else "false"
                    tabs.append(
                        '<a data-bs-target="#{panel}" '
                        'aria-controls="{panel}" aria-selected="{selected}">'
                        "{label}</a>".format(
                            panel=panel_id,
                            selected=selected,
                            label=label,
                        )
                    )
                    panels.append(
                        '<div class="tab-pane{active}" id="{panel}">'
                        '<input id="{field}" type="text"></div>'.format(
                            active=" active" if language == "vi" else "",
                            panel=panel_id,
                            field=field_id,
                        )
                    )
                tab_groups.append('<nav>{}</nav>'.format("".join(tabs)))

            hidden = (
                '<div style="display:none">'
                '<input id="nameen"><input id="slugen">'
                '<input id="namecn"><input id="slugcn"></div>'
                if hidden_translations
                else ""
            )
            return """
                <style>.tab-pane {{ display:none; }}
                .tab-pane.active {{ display:block; }}</style>
                <form>{tabs}{panels}{hidden}
                <button type="submit">Lưu</button></form>
                <script>
                    document.querySelectorAll('[data-bs-target]').forEach(tab => {{
                        tab.addEventListener('click', () => {{
                            const target = document.querySelector(
                                tab.dataset.bsTarget
                            );
                            const prefix = tab.dataset.bsTarget.startsWith(
                                '#tabs-lang-'
                            ) ? 'tabs-lang-' : 'tabs-sluglang-';
                            document.querySelectorAll(
                                '.tab-pane[id^="' + prefix + '"]'
                            ).forEach(panel => panel.classList.remove('active'));
                            target.classList.add('active');
                            tab.closest('nav').querySelectorAll(
                                '[data-bs-target]'
                            ).forEach(item => item.setAttribute(
                                'aria-selected',
                                String(item === tab)
                            ));
                        }});
                    }});
                </script>
            """.format(
                tabs="".join(tab_groups),
                panels="".join(panels),
                hidden=hidden,
            )

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()

            def serve_fixture(route):
                path = route.request.url.split("fixture.test", 1)[-1]
                if path == "/admin/user/login":
                    body = (
                        '<form><input type="password">'
                        '<button type="submit">Đăng nhập</button></form>'
                    )
                elif path == "/admin/product/man/thuc-don":
                    body = (
                        '<a href="/admin/product/add/thuc-don">'
                        "Thêm mới</a><table><tbody><tr>"
                        "<td>Không có dữ liệu</td></tr></tbody></table>"
                    )
                elif path == "/admin":
                    body = (
                        '<a id="menu" href="javascript:void(0);">Thực đơn</a>'
                        '<a id="listing" style="display:none" '
                        'href="/admin/product/man/thuc-don">Thực đơn</a>'
                        "<script>document.querySelector('#menu').onclick="
                        "() => document.querySelector('#listing').style."
                        "display='block'</script>"
                    )
                elif path.startswith("/admin/product/edit/"):
                    body = fixture(["vi"], hidden_translations=True)
                elif path == "/admin/product/add/thuc-don":
                    body = fixture(["vi"], hidden_translations=True)
                elif path == "/admin/error":
                    body = "<title>404 Not Found</title><p>Not found</p>"
                else:
                    body = fixture(["vi", "en", "cn"])
                route.fulfill(
                    body='<!doctype html><meta charset="utf-8">{}</body>'.format(
                        body
                    ),
                    content_type="text/html; charset=utf-8",
                )

            page.route("https://fixture.test/**", serve_fixture)
            page.goto("https://fixture.test/admin/product/add/thuc-don")
            self.assertEqual(
                import_excel.product_page_kind(page),
                import_excel.PAGE_CREATE,
            )
            self.assertEqual(
                import_excel.detect_form_mode(page),
                import_excel.SINGLE_LANGUAGE,
            )
            page.goto("https://fixture.test/admin/product/edit/12")
            self.assertEqual(
                import_excel.product_page_kind(page),
                import_excel.PAGE_EDIT,
            )
            page.goto("https://fixture.test/admin/user/login")
            self.assertEqual(
                import_excel.product_page_kind(page),
                import_excel.PAGE_LOGIN,
            )
            page.goto("https://fixture.test/admin/product/man/thuc-don")
            self.assertEqual(
                import_excel.product_page_kind(page),
                import_excel.PAGE_LISTING,
            )
            page.goto("https://fixture.test/admin")
            self.assertTrue(import_excel.navigate_to_product_add_form(page))
            self.assertTrue(
                page.url.endswith("/admin/product/add/thuc-don")
            )
            page.goto("https://fixture.test/admin/error")
            self.assertEqual(
                import_excel.product_page_kind(page),
                import_excel.PAGE_ERROR,
            )
            page.goto("https://fixture.test/admin/product/add/multi")
            self.assertEqual(
                import_excel.detect_form_mode(page),
                import_excel.MULTI_LANGUAGE,
            )
            browser.close()

    def test_single_language_form_does_not_attempt_optional_translations(self):
        page = MagicMock()
        product = {
            "schema": "new",
            "name": "Canh cua rau đay",
            "name_vi": "Canh cua rau đay",
            "name_en": "Crab Soup with Jute Leaves",
            "name_cn": "蟹酱麻叶汤",
            "slug": "canh-cua-rau-day",
            "slug_vi": "canh-cua-rau-day",
            "slug_en": "crab-soup-with-jute-leaves-en",
            "slug_cn": "xie-jiang-ma-ye-tang-cn",
            "description": "",
            "content": "",
            "category_name": "Món canh",
            "category_value": None,
            "regular_price": "79000",
            "sale_price": "000",
        }

        with (
            patch.object(import_excel, "detect_language_groups", return_value=["vi"]),
            patch.object(import_excel, "_activate_language_field"),
            patch.object(import_excel, "fill_text") as fill_text,
            patch.object(import_excel, "fill_price"),
            patch.object(import_excel, "select_category_by_label"),
            patch.object(import_excel, "switch_language_tab") as switch_tab,
        ):
            import_excel.fill_product_form(
                page,
                product,
                form_mode=import_excel.SINGLE_LANGUAGE,
            )

        fill_text.assert_any_call(page, "#namevi", "Canh cua rau đay")
        fill_text.assert_any_call(page, "#slugvi", "canh-cua-rau-day")
        self.assertEqual(fill_text.call_count, 2)
        switch_tab.assert_not_called()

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
        actual_values = {
            "#namevi": "Nghêu cay tê",
            "#slugvi": "ngheu-cay-te",
            "#nameen": "Spicy chili clams",
            "#slugen": "spicy-chili-clams-en",
            "#namecn": "麻辣鲜蛤",
            "#slugcn": "ma-la-xian-ha-cn",
        }

        def locator(selector):
            field = MagicMock()
            field.input_value.return_value = actual_values.get(selector, "")
            field.first = field
            return field

        page.locator.side_effect = locator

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
            import_excel.fill_product_form(
                page,
                product,
                form_mode=import_excel.MULTI_LANGUAGE,
            )

        select_category.assert_called_once_with(page, "Khai vị")
        fill_text.assert_any_call(page, "#namevi", "Nghêu cay tê")
        fill_text.assert_any_call(page, "#nameen", "Spicy chili clams")
        fill_text.assert_any_call(page, "#namecn", "麻辣鲜蛤")
        fill_text.assert_any_call(page, "#slugvi", "ngheu-cay-te")
        fill_text.assert_any_call(page, "#slugen", "spicy-chili-clams-en")
        fill_text.assert_any_call(page, "#slugcn", "ma-la-xian-ha-cn")
        fill_content.assert_any_call(page, "#descvi", "Shared description")
        fill_content.assert_any_call(page, "#descen", "Shared description")
        fill_content.assert_any_call(page, "#desccn", "Shared description")
        self.assertEqual(
            switch_tab.call_args_list,
            [
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
                unittest.mock.call(page, "Tiếng Việt", "#slugvi"),
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
                unittest.mock.call(page, "Tiếng Anh", "#nameen"),
                unittest.mock.call(page, "Tiếng Anh", "#slugen"),
                unittest.mock.call(page, "Tiếng Anh", "#nameen"),
                unittest.mock.call(page, "Tiếng Trung", "#namecn"),
                unittest.mock.call(page, "Tiếng Trung", "#slugcn"),
                unittest.mock.call(page, "Tiếng Trung", "#namecn"),
                unittest.mock.call(page, "Tiếng Việt", "#namevi"),
                unittest.mock.call(page, "Tiếng Việt", "#slugvi"),
                unittest.mock.call(page, "Tiếng Anh", "#nameen"),
                unittest.mock.call(page, "Tiếng Anh", "#slugen"),
                unittest.mock.call(page, "Tiếng Trung", "#namecn"),
                unittest.mock.call(page, "Tiếng Trung", "#slugcn"),
            ],
        )
        fill_content.assert_any_call(page, "#contentvi", "Shared content")
        fill_content.assert_any_call(page, "#contenten", "Shared content")
        fill_content.assert_any_call(page, "#contentcn", "Shared content")
        fill_price.assert_any_call(page, 'input[name="data[regular_price]"]', "123")
        fill_price.assert_any_call(page, 'input[name="data[sale_price]"]', "000")

    def test_select_category_uses_visible_select2_ui(self):
        page = MagicMock()
        search = MagicMock()
        option = MagicMock()
        finish = MagicMock()
        search_locator = MagicMock()
        search_locator.first = search
        option_locator = MagicMock()
        option_locator.filter.return_value.first = option
        finish_locator = MagicMock()
        finish_locator.count.return_value = 1
        finish_locator.first = finish
        selected_category = MagicMock()
        selected_category.evaluate.return_value = ["Khai vị"]

        def locator(selector):
            if selector == "#id_list + .select2 .select2-search__field:visible":
                return search_locator
            if selector == ".select2-results__option:visible":
                return option_locator
            if selector == "button:visible":
                return finish_locator
            if selector == "#id_list":
                return selected_category
            raise AssertionError(selector)

        page.locator.side_effect = locator
        finish_locator.filter.return_value = finish_locator

        import_excel.select_category_by_label(page, "Khai vị")

        search.click.assert_called_once_with(timeout=5000)
        search.fill.assert_called_once_with("Khai vị")
        option.wait_for.assert_called_once_with(
            state="visible",
            timeout=10000,
        )
        option.click.assert_called_once_with(timeout=5000)
        finish.click.assert_called_once_with(timeout=5000)

    def test_switch_language_tab_waits_for_target_field(self):
        page = MagicMock()
        tab = MagicMock()
        selected_values = iter(["false", "true"])

        def get_attribute(name):
            if name == "aria-selected":
                return next(selected_values)
            if name == "class":
                return "active"
            return None

        tab.get_attribute.side_effect = get_attribute
        target = MagicMock()
        panel = MagicMock()
        target_locator = MagicMock()
        target_locator.first = target
        panel_locator = MagicMock()
        panel_locator.first = panel

        def locator(selector):
            if selector == "#tabs-lang-en #nameen":
                return target_locator
            if selector == "#tabs-lang-en":
                return panel_locator
            return target_locator

        page.locator.side_effect = locator
        target.is_visible.return_value = False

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
        page.locator.assert_any_call("#tabs-lang-en #nameen")
        page.locator.assert_any_call("#tabs-lang-en")
        target.wait_for.assert_called_once_with(
            state="visible",
            timeout=5000,
        )
        tab.get_attribute.assert_any_call("aria-selected")
        tab.get_attribute.assert_any_call("class")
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
        page.evaluate.return_value = {"url": page.url, "forms": []}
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
                self.assertTrue(
                    Path(context["dom_diagnostics"]).is_file()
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

    def test_click_save_does_not_wait_for_submit_navigation(self):
        button = MagicMock()
        button.is_visible.return_value = True
        button.is_enabled.return_value = True
        button.evaluate.return_value = False
        button.inner_text.return_value = "Lưu"
        buttons = MagicMock()
        buttons.count.return_value = 1
        buttons.nth.return_value = button
        page = MagicMock()
        page.locator.return_value = buttons

        self.assertTrue(import_excel.click_save(page))
        button.click.assert_called_once_with(
            timeout=5000,
            no_wait_after=True,
        )


if __name__ == "__main__":
    unittest.main()
