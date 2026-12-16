
import argparse
import csv
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import load_workbook
from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
)
from pypinyin import lazy_pinyin

from .config import is_within_admin_url, load_site_config


# =========================
# CAU HINH
# =========================

BASE_DIR = Path(__file__).resolve().parent.parent
EXCEL_FILE = BASE_DIR / "products.xlsx"
PROFILE_DIR = BASE_DIR / "browser_profile"
REPORT_FILE = BASE_DIR / "import_report.csv"
ERROR_SCREENSHOT_DIR = BASE_DIR / "logs" / "import_errors"

# None = chay tat ca san pham
# So 1 = chi thu 1 san pham
MAX_PRODUCTS = None

START_EXCEL_ROW = 2
WAIT_AFTER_SAVE_SECONDS = 5

CATEGORY_MAP = {
    "CHAM SOC DA": "1",
    "LAM SANG DA": "2",
    "DA MUN NHON": "3",
    "CHONG LAO HOA": "4",
    "CHAM SOC BODY": "5",
}

DEFAULT_CATEGORY = "0"

LANGUAGE_PANEL_BY_FIELD = {
    "#namevi": "tabs-lang-vi",
    "#nameen": "tabs-lang-en",
    "#namecn": "tabs-lang-cn",
    "#name": "tabs-lang-vi",
}

SLUG_PANEL_BY_FIELD = {
    "#slugvi": "tabs-sluglang-vi",
    "#slugen": "tabs-sluglang-en",
    "#slugcn": "tabs-sluglang-cn",
    "#slug": "tabs-sluglang-vi",
}

MULTI_LANGUAGE = "MULTI_LANGUAGE"
SINGLE_LANGUAGE = "SINGLE_LANGUAGE"
UNKNOWN = "UNKNOWN"

PAGE_LOGIN = "LOGIN"
PAGE_LISTING = "LISTING"
PAGE_CREATE = "CREATE"
PAGE_EDIT = "EDIT"
PAGE_ERROR = "ERROR"
PAGE_UNKNOWN = "UNKNOWN"

LANGUAGE_FIELDS = {
    "vi": {
        "label": "Tiếng Việt",
        "name": "#namevi",
        "slug": "#slugvi",
        "name_panel": "tabs-lang-vi",
        "slug_panel": "tabs-sluglang-vi",
        "name_keys": ("name_vi", "name"),
        "slug_keys": ("slug_vi", "slug"),
    },
    "en": {
        "label": "Tiếng Anh",
        "name": "#nameen",
        "slug": "#slugen",
        "name_panel": "tabs-lang-en",
        "slug_panel": "tabs-sluglang-en",
        "name_keys": ("name_en",),
        "slug_keys": ("slug_en",),
    },
    "cn": {
        "label": "Tiếng Trung",
        "name": "#namecn",
        "slug": "#slugcn",
        "name_panel": "tabs-lang-cn",
        "slug_panel": "tabs-sluglang-cn",
        "name_keys": ("name_cn",),
        "slug_keys": ("slug_cn",),
    },
}

PRIMARY_LANGUAGE_FIELDS = {
    "label": "Tiếng Việt",
    "name": "#name",
    "slug": "#slug",
    "name_panel": "tabs-lang-vi",
    "slug_panel": "tabs-sluglang-vi",
    "name_keys": ("name", "name_vi", "name_en", "name_cn"),
    "slug_keys": ("slug", "slug_vi", "slug_en", "slug_cn"),
}


class FieldOperationError(RuntimeError):
    def __init__(self, operation, field, error):
        self.operation = operation
        self.field = field
        self.original_error = error
        super().__init__(
            "{} [{}] thất bại: {}".format(
                operation,
                field,
                error,
            )
        )


# =========================
# XU LY DU LIEU
# =========================

def normalize_text(value):
    value = str(value or "").strip().upper()
    value = value.replace("Đ", "D")
    value = unicodedata.normalize("NFD", value)
    value = "".join(
        char for char in value
        if unicodedata.category(char) != "Mn"
    )
    value = re.sub(r"[^A-Z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def normalize_header(value):
    value = str(value or "").strip().lower().replace("đ", "d")
    value = unicodedata.normalize("NFD", value)
    value = "".join(
        char for char in value
        if unicodedata.category(char) != "Mn"
    )
    return re.sub(r"[^a-z0-9]+", "", value)


def make_slug(value):
    value = str(value or "").strip().lower()
    value = value.replace("đ", "d")
    value = unicodedata.normalize("NFD", value)
    value = "".join(
        char for char in value
        if unicodedata.category(char) != "Mn"
    )
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def make_language_slugs(name_vi, name_en, name_cn):
    slug_vi = make_slug(name_vi)
    slug_en = "{}-en".format(make_slug(name_en))
    latin_cn = "-".join(lazy_pinyin(name_cn))
    slug_cn = "{}-cn".format(make_slug(latin_cn))

    if not slug_vi:
        raise ValueError("Không tạo được slug tiếng Việt.")
    if not slug_en.endswith("-en") or slug_en == "-en":
        raise ValueError("Không tạo được slug tiếng Anh.")
    if not slug_cn.endswith("-cn") or slug_cn == "-cn":
        raise ValueError("Không tạo được slug tiếng Trung.")

    return slug_vi, slug_en, slug_cn


def text_or_space(value):
    if value is None or not str(value).strip():
        return " "
    return str(value).strip()


def price_to_text(value, default=""):
    if value is None or str(value).strip() == "":
        return default

    if isinstance(value, bool):
        raise ValueError("Gia khong hop le")

    if isinstance(value, int):
        return str(value)

    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)

    value = str(value).strip()
    value = value.replace("₫", "").replace("đ", "")
    value = value.replace(" ", "").replace(",", "").replace(".", "")

    if value == "":
        return ""

    if not value.isdigit():
        raise ValueError(f"Gia khong hop le: {value}")

    return value


def read_products():
    if not EXCEL_FILE.exists():
        raise FileNotFoundError(
            f"Khong tim thay file Excel: {EXCEL_FILE}"
        )

    workbook = load_workbook(
        EXCEL_FILE,
        read_only=True,
        data_only=True
    )
    sheet = workbook.active

    headers = {}
    for col in range(1, sheet.max_column + 1):
        header = sheet.cell(1, col).value
        if header is not None:
            headers[normalize_header(header)] = col

    new_required = [
        normalize_header("Danh mục"),
        normalize_header("Tên món (VN)"),
        normalize_header("Tên món (EN)"),
        normalize_header("Tên món (CN)"),
        normalize_header("Giá (VNĐ)"),
    ]
    old_required = [
        normalize_header(name) for name in [
            "name",
            "slug",
            "category_level_1",
            "description",
            "content",
            "regular_price",
            "sale_price",
        ]
    ]

    if all(name in headers for name in new_required):
        schema = "new"
    elif all(name in headers for name in old_required):
        schema = "old"
    else:
        missing = [
            name for name in new_required
            if name not in headers
        ]
        workbook.close()
        raise ValueError(
            "Excel thieu cot schema moi: " + ", ".join(missing)
        )

    products = []

    for row_num in range(START_EXCEL_ROW, sheet.max_row + 1):
        def get_value(column_name):
            return sheet.cell(
                row_num, headers[column_name]
            ).value

        if schema == "new":
            row_values = [
                get_value(name) for name in new_required
            ]
        else:
            row_values = [
                get_value(name) for name in old_required
            ]

        if all(
            value is None or str(value).strip() == ""
            for value in row_values
        ):
            continue

        if schema == "new":
            category_name = str(
                get_value(normalize_header("Danh mục")) or ""
            ).strip()
            name_vi = str(
                get_value(normalize_header("Tên món (VN)")) or ""
            ).strip()
            name_en = str(
                get_value(normalize_header("Tên món (EN)")) or ""
            ).strip()
            name_cn = str(
                get_value(normalize_header("Tên món (CN)")) or ""
            ).strip()

            required_values = {
                "Danh mục": category_name,
                "Tên món (VN)": name_vi,
                "Tên món (EN)": name_en,
                "Tên món (CN)": name_cn,
            }
            missing_values = [
                label for label, value in required_values.items()
                if not value
            ]
            if missing_values:
                raise ValueError(
                    f"Dong {row_num} thieu truong bat buoc: "
                    + ", ".join(missing_values)
                )

            slug_vi, slug_en, slug_cn = make_language_slugs(
                name_vi,
                name_en,
                name_cn,
            )

            products.append({
                "excel_row": row_num,
                "excel_file": EXCEL_FILE.name,
                "worksheet": sheet.title,
                "schema": schema,
                "name": name_vi,
                "name_vi": name_vi,
                "name_en": name_en,
                "name_cn": name_cn,
                "slug": slug_vi,
                "slug_vi": slug_vi,
                "slug_en": slug_en,
                "slug_cn": slug_cn,
                "category_name": category_name,
                "category_value": None,
                "description": (
                    str(get_value(normalize_header("description")) or "").strip()
                    if normalize_header("description") in headers
                    else ""
                ),
                "content": (
                    str(get_value(normalize_header("content")) or "").strip()
                    if normalize_header("content") in headers
                    else ""
                ),
                "regular_price": price_to_text(
                    get_value(normalize_header("Giá (VNĐ)")),
                    default="000"
                ),
                "sale_price": "000",
            })
        else:
            name = text_or_space(
                get_value(normalize_header("name"))
            )

            if name.strip() == "":
                continue

            raw_slug = get_value(normalize_header("slug"))
            slug = str(raw_slug).strip() if raw_slug else ""
            if not slug:
                slug = make_slug(name)

            category_name = str(
                get_value(normalize_header("category_level_1")) or ""
            ).strip()
            category_value = CATEGORY_MAP.get(
                normalize_text(category_name),
                DEFAULT_CATEGORY
            )

            if category_name and category_value == DEFAULT_CATEGORY:
                print(
                    f"CANH BAO: San pham '{name}' se giu danh muc mac dinh "
                    f"(khong tim thay danh muc khop: '{category_name}')."
                )

            products.append({
                "excel_row": row_num,
                "excel_file": EXCEL_FILE.name,
                "worksheet": sheet.title,
                "schema": schema,
                "name": name,
                "slug": slug,
                "category_name": category_name,
                "category_value": category_value,
                "description": text_or_space(
                    get_value(normalize_header("description"))
                ),
                "content": text_or_space(
                    get_value(normalize_header("content"))
                ),
                "regular_price": price_to_text(
                    get_value(normalize_header("regular_price"))
                ),
                "sale_price": price_to_text(
                    get_value(normalize_header("sale_price"))
                ),
            })

    workbook.close()

    if MAX_PRODUCTS is not None:
        products = products[:MAX_PRODUCTS]

    return products


# =========================
# NHAT KY
# =========================

def write_report(rows):
    with open(
        REPORT_FILE,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "excel_file",
                "worksheet",
                "excel_row",
                "product_identifier",
                "name",
                "slug",
                "operation",
                "field",
                "status",
                "error_type",
                "browser_url",
                "browser_title",
                "screenshot",
                "dom_diagnostics",
                "detail",
            ]
        )
        writer.writeheader()
        writer.writerows(rows)


def log_result(
    results,
    product,
    status,
    detail,
    error=None,
    context=None,
):
    context = context or {}
    operation = getattr(error, "operation", "import_product")
    field = getattr(error, "field", "")
    error_type = type(error).__name__ if error else ""
    result = {
        "excel_file": product.get("excel_file", EXCEL_FILE.name),
        "worksheet": product.get("worksheet", ""),
        "excel_row": product["excel_row"],
        "product_identifier": product.get("slug", ""),
        "name": product["name"],
        "slug": product["slug"],
        "operation": operation,
        "field": field,
        "status": status,
        "error_type": error_type,
        "browser_url": context.get("browser_url", ""),
        "browser_title": context.get("browser_title", ""),
        "screenshot": context.get("screenshot", ""),
        "dom_diagnostics": context.get("dom_diagnostics", ""),
        "detail": detail,
    }
    results.append(result)

    print(f"KET QUA: {status}")
    print(f"CHI TIET: {detail}")

    # Cap nhat bao cao sau tung san pham
    write_report(results)


# =========================
# KIEM TRA FORM
# =========================

def _visible_enabled(locator):
    return (
        locator.count() > 0
        and locator.first.is_visible()
        and locator.first.is_enabled()
    )


def product_page_kind(page):
    path = urlsplit(page.url).path.rstrip("/").lower()

    password = page.locator('input[type="password"]:visible')
    if "/admin/user/login" in path or password.count() > 0:
        return PAGE_LOGIN

    add_route = re.search(
        r"/admin/products?/(?:add|create|new)(?:/|$)",
        path,
    )
    edit_route = re.search(
        r"/admin/products?/(?:edit|update)(?:/|$)",
        path,
    )

    forms = page.locator("form")
    has_product_form = False
    for index in range(forms.count()):
        form = forms.nth(index)
        if not form.is_visible():
            continue

        has_name = any(
            _visible_enabled(form.locator(selector))
            for selector in (
                "#namevi",
                "#nameen",
                "#namecn",
                "#name",
                'input[name="data[namevi]"]',
                'input[name="data[nameen]"]',
                'input[name="data[namecn]"]',
                'input[name="data[name]"]',
            )
        )
        if not has_name:
            continue

        if not _has_save_control(form):
            continue

        has_product_form = True
        break

    if edit_route:
        return PAGE_EDIT
    if add_route:
        return PAGE_CREATE if has_product_form else PAGE_UNKNOWN

    body = page.locator("body")
    text = body.inner_text(timeout=5000).lower() if body.count() else ""
    if (
        re.search(r"/admin/products?/(?:man|list)(?:/|$)", path)
        and page.locator('a[href*="product/add/"]:visible').count()
        and page.locator("table:visible").count()
    ):
        return PAGE_LISTING

    title = page.title().lower()
    error_content = page.locator(
        "h1, h2, [role='alert'], .error-message, .error-page"
    ).all_inner_texts()
    error_lines = {
        line.strip()
        for line in text.splitlines()
        if line.strip()
    }
    if any(
        marker in title
        for marker in (
            "404",
            "page not found",
            "not found",
            "access denied",
            "trang không tồn tại",
        )
    ) or any(
        marker in value.lower()
        for value in error_content
        for marker in (
            "404",
            "page not found",
            "not found",
            "access denied",
            "trang không tồn tại",
        )
    ) or any(
        line in {
            "404",
            "404 not found",
            "not found",
            "page not found",
            "access denied",
            "trang không tồn tại",
            "không tìm thấy trang",
        }
        for line in error_lines
    ):
        return PAGE_ERROR

    if has_product_form:
        return PAGE_UNKNOWN
    return PAGE_UNKNOWN


def _has_save_control(container):
    buttons = container.locator(
        'button[type="submit"], input[type="submit"], button'
    )
    for index in range(buttons.count()):
        button = buttons.nth(index)
        if not button.is_visible() or not button.is_enabled():
            continue
        if button.evaluate("(el) => el.tagName.toLowerCase() === 'input'"):
            label = button.get_attribute("value") or ""
        else:
            label = button.inner_text(timeout=500)
        if label.strip().casefold() in {"lưu", "luu", "save"}:
            return True
    return False


def _group_fields_visible(page, fields, panel_id=None):
    if panel_id:
        key = "name" if panel_id == fields["name_panel"] else "slug"
        locator = page.locator(
            '#{} {}'.format(panel_id, fields[key])
        ).first
        return _visible_enabled(locator)
    return all(
        _visible_enabled(page.locator(fields[key]).first)
        for key in ("name", "slug")
    )


def _language_group_is_usable(page, language):
    fields = LANGUAGE_FIELDS[language]
    name_tab = language_tab(
        page,
        fields["label"],
        fields["name_panel"],
    )
    slug_tab = language_tab(
        page,
        fields["label"],
        fields["slug_panel"],
    )
    name_tab_count = name_tab.count()
    slug_tab_count = slug_tab.count()

    if name_tab_count or slug_tab_count:
        if not (
            _visible_enabled(name_tab)
            and _visible_enabled(slug_tab)
            and page.locator("#" + fields["name_panel"]).count()
            and page.locator("#" + fields["slug_panel"]).count()
        ):
            return False
        switch_language_tab(page, fields["label"], fields["name"])
        if not _group_fields_visible(
            page,
            fields,
            fields["name_panel"],
        ):
            return False
        switch_language_tab(page, fields["label"], fields["slug"])
        return _group_fields_visible(
            page,
            fields,
            fields["slug_panel"],
        )

    return _group_fields_visible(page, fields)


def detect_language_groups(page):
    groups = [
        language
        for language in ("vi", "en", "cn")
        if _language_group_is_usable(page, language)
    ]

    if not groups and _group_fields_visible(
        page,
        {"name": "#name", "slug": "#slug"},
    ):
        return ["primary"]
    return groups


def detect_form_mode(page):
    if product_page_kind(page) != PAGE_CREATE:
        return UNKNOWN

    return language_mode_from_groups(detect_language_groups(page))


def language_mode_from_groups(groups):
    if groups == ["vi", "en", "cn"]:
        return MULTI_LANGUAGE
    if len(groups) == 1:
        return SINGLE_LANGUAGE
    return UNKNOWN


def form_is_ready(page):
    return detect_form_mode(page) != UNKNOWN


def wait_for_admin_login(page, admin_url):
    if product_page_kind(page) != PAGE_LOGIN:
        return

    print(
        "\nHãy đăng nhập trực tiếp trong cửa sổ trình duyệt. "
        "Không nhập mật khẩu vào terminal hoặc chat."
    )
    page.wait_for_function(
        """() => !/\\/admin\\/user\\/login\\/?$/.test(location.pathname)
            && !document.querySelector('input[type="password"]')""",
        timeout=300000,
    )
    if not is_within_admin_url(page.url, admin_url):
        raise RuntimeError(
            "Sau đăng nhập, trình duyệt không còn ở khu vực admin đã cấu hình."
        )


def navigate_to_product_add_form(page):
    page_kind = product_page_kind(page)
    if page_kind == PAGE_CREATE:
        return detect_form_mode(page) != UNKNOWN
    if page_kind in {PAGE_LOGIN, PAGE_EDIT, PAGE_ERROR}:
        return False

    listing_link = page.locator(
        'a[href*="product/man/"]:visible'
    ).first
    if not listing_link.count():
        menu_toggle = page.locator(
            'a[href^="javascript:void(0)"]:visible'
        ).filter(
            has_text=re.compile(r"^\s*Thực đơn\s*$")
        ).first
        if not menu_toggle.count():
            return False
        menu_toggle.click(timeout=10000)
        listing_link = page.locator(
            'a[href*="product/man/"]:visible'
        ).first
        try:
            listing_link.wait_for(state="visible", timeout=10000)
        except PlaywrightTimeoutError:
            return False

    if not listing_link.count():
        return False
    listing_link.click(timeout=10000)
    page.wait_for_load_state("domcontentloaded", timeout=30000)
    if product_page_kind(page) != PAGE_LISTING:
        return False

    add_link = page.locator(
        'a[href*="product/add/"]:visible'
    ).filter(has_text=re.compile("Thêm mới")).first
    if not add_link.count():
        return False
    add_link.click(timeout=10000)
    page.wait_for_load_state("domcontentloaded", timeout=30000)
    return (
        product_page_kind(page) == PAGE_CREATE
        and detect_form_mode(page) != UNKNOWN
    )


def wait_for_add_form(page, add_form_url):
    page.goto(add_form_url, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)

    if form_is_ready(page):
        return True

    if product_page_kind(page) == PAGE_LOGIN:
        return False

    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(1500)

    return form_is_ready(page)


def fill_text(page, selector, value):
    try:
        locator = page.locator(selector).first
        locator.wait_for(state="visible", timeout=10000)
        if not locator.is_enabled():
            raise RuntimeError("Trường đang bị vô hiệu hóa.")
        locator.fill(value)
        if locator.input_value() != value:
            raise RuntimeError(
                "Giá trị sau khi nhập không khớp."
            )
    except Exception as error:
        raise FieldOperationError(
            "Nhập trường",
            selector,
            error,
        ) from error


def language_tab(page, label, panel_id):
    return page.locator(
        '[data-bs-target="#{0}"], a[href="#{0}"], '
        '[role="tab"][aria-controls="{0}"]'.format(panel_id)
    ).filter(
        has_text=re.compile(
            r"^\s*" + re.escape(label) + r"\s*$"
        )
    ).first


def switch_language_tab(page, label, target_selector):
    try:
        panel_id = (
            LANGUAGE_PANEL_BY_FIELD.get(target_selector)
            or SLUG_PANEL_BY_FIELD.get(target_selector)
        )
        if panel_id is None:
            raise RuntimeError(
                "Không xác định được panel cho {}.".format(target_selector)
            )
        tab = language_tab(page, label, panel_id)
        target = page.locator(
            '#{} {}'.format(panel_id, target_selector)
        ).first

        last_error = None
        for attempt in range(3):
            try:
                tab.wait_for(state="visible", timeout=10000)
                if not tab.is_enabled():
                    raise RuntimeError("Tab ngôn ngữ đang bị vô hiệu hóa.")
                if (
                    tab.get_attribute("aria-selected") != "true"
                    or not target.is_visible()
                ):
                    tab.click(timeout=5000)
                target.wait_for(state="visible", timeout=5000)
            except Exception as error:
                last_error = error
                if attempt < 2:
                    page.wait_for_timeout(250)
                    continue
                raise FieldOperationError(
                    "Chuyển tab",
                    label,
                    error,
                ) from error

            selected = tab.get_attribute("aria-selected")
            active_class = tab.get_attribute("class") or ""
            panel = page.locator("#" + panel_id).first
            if (
                target.is_enabled()
                and panel.is_visible()
                and (
                    selected == "true"
                    or "active" in active_class.split()
                    or selected is None
                )
            ):
                return

            if attempt < 2:
                page.wait_for_timeout(250)

        if last_error is not None:
            raise FieldOperationError(
                "Chuyển tab",
                label,
                last_error,
            ) from last_error
        raise RuntimeError(
            "Tab không kích hoạt field hoặc field không enabled."
        )
    except Exception as error:
        raise FieldOperationError(
            "Chuyển tab",
            label,
            error,
        ) from error


def select_category_by_label(page, label):
    try:
        search = page.locator(
            "#id_list + .select2 .select2-search__field:visible"
        ).first
        if search.count():
            search.wait_for(state="visible", timeout=10000)
            search.click(timeout=5000)
        else:
            container = page.locator("#select2-id_list-container")
            container.wait_for(state="visible", timeout=10000)
            container.click(timeout=5000)
            search = page.locator(
                "input.select2-search__field:visible"
            ).first

        search.wait_for(state="visible", timeout=10000)
        search.fill(label)

        option = page.locator(
            ".select2-results__option:visible"
        ).filter(
            has_text=re.compile(
                r"^\s*" + re.escape(label) + r"\s*$"
            )
        ).first
        option.wait_for(state="visible", timeout=10000)
        option.click(timeout=5000)
        finish = page.locator("button:visible").filter(
            has_text=re.compile(r"Hoàn tất\s*/\s*Đóng")
        ).first
        if finish.count():
            finish.click(timeout=5000)

        selected_labels = page.locator("#id_list").evaluate(
            "el => Array.from(el.selectedOptions).map(option => "
            "option.textContent.trim())"
        )
        if label not in selected_labels:
            raise RuntimeError(
                "Danh mục sau khi chọn không khớp: {}".format(
                    ", ".join(selected_labels)
                )
            )
    except Exception as error:
        raise FieldOperationError(
            "Chọn danh mục",
            label,
            error,
        ) from error


def fill_content_editor(page, selector, value):
    try:
        editor_id = selector.lstrip("#")
        editor_ready = page.evaluate(
            "id => !!(window.CKEDITOR && "
            "window.CKEDITOR.instances && "
            "window.CKEDITOR.instances[id])",
            editor_id,
        )
        if not editor_ready:
            raise RuntimeError("CKEditor instance chưa sẵn sàng.")

        page.evaluate(
            """args => {
                const editor = window.CKEDITOR.instances[args.id];
                editor.setData(args.value);
                editor.updateElement();
            }""",
            {"id": editor_id, "value": value},
        )

        textarea = page.locator(selector).first
        if textarea.input_value() != value:
            raise RuntimeError(
                "Giá trị content sau khi nhập không khớp."
            )
        return
    except Exception as error:
        raise FieldOperationError(
            "Nhập nội dung",
            selector,
            error,
        ) from error


def fill_price(page, selector, value):
    try:
        locator = page.locator(selector).first
        locator.wait_for(state="visible", timeout=10000)
        if not locator.is_enabled():
            raise RuntimeError("Trường giá đang bị vô hiệu hóa.")
        locator.fill(value)
        if locator.input_value() != value:
            raise RuntimeError("Giá sau khi nhập không khớp.")
    except Exception as error:
        raise FieldOperationError(
            "Nhập giá",
            selector,
            error,
        ) from error


def capture_failure_context(page, product, error):
    context = {
        "browser_url": "",
        "browser_title": "",
        "screenshot": "",
    }
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

    try:
        context["browser_url"] = page.url
    except Exception as capture_error:
        context["browser_url"] = "Không đọc được URL: {}".format(
            capture_error
        )

    try:
        context["browser_title"] = page.title()
    except Exception as capture_error:
        context["browser_title"] = "Không đọc được title: {}".format(
            capture_error
        )

    try:
        ERROR_SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        screenshot = ERROR_SCREENSHOT_DIR / (
            "row-{}-{}-{}.png".format(
                product["excel_row"],
                getattr(error, "field", "product"),
                timestamp,
            )
        )
        page.screenshot(path=str(screenshot), full_page=True)
        context["screenshot"] = str(screenshot)
    except Exception as capture_error:
        context["screenshot"] = "Không chụp được: {}".format(
            capture_error
        )

    try:
        diagnostics = page.evaluate(
            """() => {
                const visible = el =>
                    !!(el.offsetWidth || el.offsetHeight ||
                       el.getClientRects().length);
                const controls = form => Array.from(
                    form.querySelectorAll(
                        'input, textarea, select, button, [role="tab"]'
                    )
                ).map(el => ({
                    tag: el.tagName,
                    id: el.id || '',
                    name: el.getAttribute('name') || '',
                    type: el.getAttribute('type') || '',
                    placeholder: el.getAttribute('placeholder') || '',
                    panel: el.closest('.tab-pane')?.id || '',
                    visible: visible(el),
                    enabled: !el.disabled
                }));
                return {
                    url: location.href,
                    title: document.title,
                    headings: Array.from(
                        document.querySelectorAll('h1,h2,h3,h4')
                    ).map(el => el.innerText.trim()),
                    links: Array.from(document.querySelectorAll('a')).map(
                        link => ({
                            text: link.innerText.trim(),
                            path: (() => {
                                try {
                                    return new URL(
                                        link.getAttribute('href') || '',
                                        location.href
                                    ).pathname;
                                } catch {
                                    return '';
                                }
                            })(),
                            visible: visible(link)
                        })
                    ),
                    forms: Array.from(document.forms).map(form => ({
                        action: form.getAttribute('action') || '',
                        method: form.method || '',
                        visible: visible(form),
                        controls: controls(form)
                    }))
                };
            }"""
        )
        diagnostics_path = ERROR_SCREENSHOT_DIR / (
            "row-{}-{}-{}.json".format(
                product["excel_row"],
                getattr(error, "field", "product"),
                timestamp,
            )
        )
        diagnostics_path.write_text(
            json.dumps(diagnostics, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        context["dom_diagnostics"] = str(diagnostics_path)
    except Exception as capture_error:
        context["dom_diagnostics"] = (
            "Không lưu được DOM diagnostics: {}".format(capture_error)
        )

    return context


def _activate_language_field(page, fields, field_type):
    panel_id = fields["name_panel"] if field_type == "name" else fields[
        "slug_panel"
    ]
    selector = fields[field_type]
    tab = language_tab(page, fields["label"], panel_id)
    if tab.count():
        switch_language_tab(page, fields["label"], selector)
        return
    if not _visible_enabled(page.locator(selector).first):
        raise FieldOperationError(
            "Xác nhận trường ngôn ngữ",
            selector,
            RuntimeError("Trường không hiển thị hoặc bị vô hiệu hóa."),
        )


def _product_value(product, keys):
    for key in keys:
        value = product.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return ""


def _fill_language_product_fields(page, product, fields, language):
    name = _product_value(product, fields["name_keys"])
    slug = _product_value(product, fields["slug_keys"])
    if not name or not slug:
        raise ValueError(
            "Thiếu tên hoặc slug cho nhóm ngôn ngữ {}.".format(language)
        )

    _activate_language_field(page, fields, "name")
    fill_text(page, fields["name"], name)
    _activate_language_field(page, fields, "slug")
    fill_text(page, fields["slug"], slug)

    suffix = language if language in {"vi", "en", "cn"} else ""
    description_selectors = (
        ("#desc{}".format(suffix), "#desc")
        if suffix
        else ("#desc", "#descvi")
    )
    content_selectors = (
        ("#content{}".format(suffix), "#content")
        if suffix
        else ("#content", "#contentvi")
    )
    _activate_language_field(page, fields, "name")

    for selectors, value in (
        (description_selectors, product.get("description", "")),
        (content_selectors, product.get("content", "")),
    ):
        if not str(value or "").strip():
            continue
        selector = next(
            (
                candidate
                for candidate in selectors
                if page.locator(candidate).count()
            ),
            None,
        )
        if selector is None:
            continue
        fill_content_editor(page, selector, str(value))


def fill_product_form(page, product, form_mode=None):
    mode = form_mode or detect_form_mode(page)
    if mode == UNKNOWN:
        raise RuntimeError(
            "Không thể phân loại biểu mẫu sản phẩm; dừng trước khi nhập."
        )

    if product["category_value"] is None:
        select_category_by_label(page, product["category_name"])
    else:
        option = page.locator(
            '#id_list option[value="{}"]'.format(
                product["category_value"]
            )
        ).first
        if option.count():
            select_category_by_label(
                page,
                option.inner_text().strip(),
            )
        else:
            selector = page.locator("#id_list").first
            if not selector.is_visible():
                raise FieldOperationError(
                    "Chọn danh mục",
                    product["category_value"],
                    RuntimeError("Không tìm thấy danh mục phù hợp."),
                )
            selector.select_option(value=product["category_value"])
            if selector.input_value() != product["category_value"]:
                raise RuntimeError("Không chọn được danh mục cấp 1.")

    if mode == MULTI_LANGUAGE:
        languages = ("vi", "en", "cn")
    else:
        available = detect_language_groups(page)
        if len(available) != 1:
            raise RuntimeError(
                "Biểu mẫu SINGLE_LANGUAGE không có đúng một nhóm ngôn ngữ."
            )
        languages = tuple(available)

    for language in languages:
        fields = (
            PRIMARY_LANGUAGE_FIELDS
            if language == "primary"
            else LANGUAGE_FIELDS[language]
        )
        _fill_language_product_fields(page, product, fields, language)

    if mode == MULTI_LANGUAGE:
        for language in languages:
            fields = LANGUAGE_FIELDS[language]
            for field_type, keys in (
                ("name", fields["name_keys"]),
                ("slug", fields["slug_keys"]),
            ):
                _activate_language_field(page, fields, field_type)
                expected = _product_value(product, keys)
                actual = page.locator(fields[field_type]).input_value()
                if actual != expected:
                    raise FieldOperationError(
                        "Xác minh trường ngôn ngữ",
                        fields[field_type],
                        RuntimeError(
                            "Giá trị sau khi chuyển tab không còn độc lập."
                        ),
                    )

    fill_price(
        page,
        'input[name="data[regular_price]"]',
        product["regular_price"]
    )
    fill_price(
        page,
        'input[name="data[sale_price]"]',
        product["sale_price"]
    )


# =========================
# LUU VA PHAN LOAI KET QUA
# =========================

def get_page_text(page):
    return page.locator("body").inner_text(timeout=5000).lower()


def product_listing_url(add_form_url):
    parsed = urlsplit(add_form_url)
    path, replacements = re.subn(
        r"(/admin/products?)/(?:add|create|new)(?=/|$)",
        r"\1/man",
        parsed.path,
        count=1,
        flags=re.IGNORECASE,
    )
    if not replacements:
        return ""
    return parsed._replace(path=path, query="", fragment="").geturl()


def product_row_exists(page, product):
    rows = page.locator("table tbody tr:visible")
    row_texts = [
        rows.nth(index).inner_text(timeout=3000).strip()
        for index in range(rows.count())
    ]
    needle = str(product["name"]).strip().casefold()
    if any(needle and needle in text.casefold() for text in row_texts):
        return True
    if not row_texts or all("không có dữ liệu" in text.casefold() for text in row_texts):
        return False
    return False


def check_product_exists(page, listing_url, product):
    if not listing_url:
        return None

    page.goto(listing_url, wait_until="domcontentloaded")
    page.wait_for_timeout(1000)
    if product_page_kind(page) != PAGE_LISTING:
        return None

    search = page.locator('input[type="search"]:visible').first
    if not search.count() or not search.is_enabled():
        return None
    search.fill(str(product["name"]))
    search.press("Enter")
    page.wait_for_timeout(1000)

    rows = page.locator("table tbody tr:visible")
    if rows.count() == 0:
        body_text = get_page_text(page)
        if "không có dữ liệu" in body_text or "no data" in body_text:
            return False
        return None
    return product_row_exists(page, product)


def classify_result(page, old_url, product):
    """
    Chi xac nhan thanh cong neu URL/trang cho dau hieu da xu ly.
    Neu URL van la trang them san pham, kiem tra loi trung slug.
    """

    page.wait_for_timeout(WAIT_AFTER_SAVE_SECONDS)

    current_url = page.url
    body_text = get_page_text(page)

    duplicate_terms = [
        "slug đã tồn tại",
        "slug da ton tai",
        "đã tồn tại",
        "da ton tai",
        "bị trùng",
        "bi trung",
        "trùng slug",
        "trung slug",
        "duplicate",
        "already exists",
    ]

    error_terms = [
        "không được để trống",
        "khong duoc de trong",
        "vui lòng nhập",
        "vui long nhap",
        "lỗi",
        "loi",
        "error",
    ]

    # Dấu hiệu lỗi trùng slug
    if any(term in body_text for term in duplicate_terms):
        return (
            "BO QUA - TRUNG SLUG",
            "Website hien thi thong bao trung slug."
        )

    if (
        product_page_kind(page) == PAGE_LISTING
        and product_row_exists(page, product)
    ):
        return (
            "THANH CONG",
            "Đã xác minh sản phẩm xuất hiện trong danh sách trên website."
        )

    if product_page_kind(page) == PAGE_LOGIN:
        return (
            "CAN XAC MINH",
            "Website chuyển đến trang đăng nhập sau khi gửi form."
        )

    if current_url != old_url and product_page_kind(page) == PAGE_CREATE:
        if any(term in body_text for term in error_terms):
            return (
                "CAN XAC MINH",
                "URL da thay doi nhung van thay tu khoa loi."
            )
        return (
            "CAN XAC MINH",
            f"URL da thay doi sau khi luu: {current_url}"
        )

    if product_page_kind(page) == PAGE_CREATE:
        if any(term in body_text for term in error_terms):
            return (
                "LOI LUU",
                "Form van mo va co dau hieu loi. Kiem tra thong bao tren web."
            )

        return (
            "CHUA XAC MINH",
            "Van o trang them san pham; khong the khang dinh da luu."
        )

    listing_url = product_listing_url(old_url)
    if listing_url:
        exists = check_product_exists(page, listing_url, product)
        if exists:
            return (
                "THANH CONG",
                "Đã xác minh sản phẩm xuất hiện trong danh sách trên website."
            )
        if exists is False:
            return (
                "CHUA XAC MINH",
                "Không tìm thấy sản phẩm trong danh sách sau khi gửi form."
            )

    return (
        "CHUA XAC MINH",
        f"Khong nhan dien duoc trang sau khi luu: {current_url}"
    )


def click_save(page):
    buttons = page.locator(
        "button, input[type='submit'], input[type='button']"
    )

    for index in range(buttons.count()):
        button = buttons.nth(index)
        if not button.is_visible() or not button.is_enabled():
            continue

        if button.evaluate(
            "(el) => el.tagName.toLowerCase() === 'input'"
        ):
            label = button.get_attribute("value") or ""
        else:
            label = button.inner_text(timeout=500)
        if label.strip().casefold() in {"lưu", "luu", "save"}:
            button.click(timeout=5000, no_wait_after=True)
            return True

    return False


# =========================
# CHAY CHUONG TRINH
# =========================

def main(limit=None):
    products = read_products()

    if limit is not None:
        products = products[:limit]

    if not products:
        print("Khong co san pham nao trong Excel.")
        return

    print(f"Tong san pham se xu ly: {len(products)}")
    print(f"File Excel: {EXCEL_FILE}")
    print(f"Bao cao: {REPORT_FILE}")

    results = []
    site = load_site_config()

    with sync_playwright() as playwright:
        browser_context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            viewport={"width": 1440, "height": 950}
        )

        page = (
            browser_context.pages[0]
            if browser_context.pages
            else browser_context.new_page()
        )
        page.goto(
            site["login_url"] or site["admin_url"],
            wait_until="domcontentloaded",
        )

        try:
            wait_for_admin_login(page, site["admin_url"])
            if (
                not is_within_admin_url(page.url, site["admin_url"])
                or not navigate_to_product_add_form(page)
            ):
                raise RuntimeError(
                    "Không thể điều hướng an toàn đến form tạo sản phẩm."
                )
        except Exception as error:
            failure_context = capture_failure_context(
                page,
                products[0],
                error,
            )
            log_result(
                results,
                products[0],
                "DUNG - KHONG MO DUOC FORM",
                str(error),
                error=error,
                context=failure_context,
            )
            browser_context.close()
            return

        page_kind = product_page_kind(page)
        form_mode = detect_form_mode(page)
        if page_kind != PAGE_CREATE or form_mode == UNKNOWN:
            message = (
                "Không thể xác nhận trang tạo sản phẩm. "
                "Loại trang: {}; chế độ form: {}.".format(
                    page_kind,
                    form_mode,
                )
            )
            error = FieldOperationError(
                "Nhận diện biểu mẫu",
                page_kind,
                RuntimeError(message),
            )
            failure_context = capture_failure_context(
                page,
                products[0],
                error,
            )
            log_result(
                results,
                products[0],
                "DUNG - FORM KHONG NHAN DIEN",
                message,
                error=error,
                context=failure_context,
            )
            print("\n" + message)
            print(
                "Đã lưu ảnh chụp và DOM diagnostics; không nhập hoặc gửi dữ liệu."
            )
            browser_context.close()
            return

        add_form_url = page.url
        print(f"\nDa xac nhan form them san pham: {add_form_url}")
        print("Che do ngon ngu: {}".format(form_mode))

        if limit is None and len(products) > 1:
            confirmation = input(
                "\nĐể xử lý toàn bộ {} sản phẩm, nhập chính xác "
                "IMPORT ALL: ".format(len(products))
            ).strip()
            if confirmation != "IMPORT ALL":
                print("Đã hủy. Không gửi sản phẩm nào.")
                browser_context.close()
                return

        for index, product in enumerate(products, start=1):
            print("\n" + "=" * 60)
            print(f"SAN PHAM {index}/{len(products)}")
            print(f"DONG EXCEL: {product['excel_row']}")
            print(f"TEN: {product['name']}")
            if product["schema"] == "new":
                print(f"TEN EN: {product['name_en']}")
                print(f"TEN CN: {product['name_cn']}")
            print(f"SLUG: {product['slug']}")
            print("=" * 60)

            try:
                listing_url = product_listing_url(add_form_url)
                existing = check_product_exists(
                    page,
                    listing_url,
                    product,
                )
                if existing is None:
                    detail = (
                        "Không xác minh được sản phẩm có tồn tại trước khi "
                        "gửi; dừng để tránh tạo trùng."
                    )
                    page_context = {
                        "browser_url": page.url,
                        "browser_title": page.title(),
                    }
                    log_result(
                        results,
                        product,
                        "DUNG - KHONG XAC MINH TRUNG LAP",
                        detail,
                        context=page_context,
                    )
                    break
                if existing:
                    page_context = {
                        "browser_url": page.url,
                        "browser_title": page.title(),
                    }
                    log_result(
                        results,
                        product,
                        "BO QUA - DA TON TAI",
                        "Đã tìm thấy sản phẩm cùng tên trên website trước khi gửi.",
                        context=page_context,
                    )
                    continue

                if not wait_for_add_form(page, add_form_url):
                    page_kind = product_page_kind(page)
                    error = FieldOperationError(
                        "Nhận diện biểu mẫu",
                        page_kind,
                        RuntimeError(
                            "Không tìm thấy form tạo sản phẩm sau khi mở lại."
                        ),
                    )
                    failure_context = capture_failure_context(
                        page,
                        product,
                        error,
                    )
                    log_result(
                        results,
                        product,
                        "DUNG - MAT FORM / CHUA DANG NHAP",
                        str(error),
                        error=error,
                        context=failure_context,
                    )
                    print("Chuong trinh dung an toan.")
                    break

                if product_page_kind(page) != PAGE_CREATE:
                    raise RuntimeError(
                        "Trang không còn là form tạo sản phẩm; dừng an toàn."
                    )
                if detect_form_mode(page) != form_mode:
                    raise RuntimeError(
                        "Cấu hình ngôn ngữ của form đã thay đổi; dừng an toàn."
                    )
                fill_product_form(page, product, form_mode=form_mode)

                old_url = page.url
                if not click_save(page):
                    log_result(
                        results,
                        product,
                        "LOI LUU",
                        "Khong tim thay nut Luu hien thi."
                    )
                    continue

                print("Da nhan nut Luu, dang doi ket qua...")
                status, detail = classify_result(page, old_url, product)

                verification_context = {
                    "browser_url": page.url,
                    "browser_title": page.title(),
                }
                log_result(
                    results,
                    product,
                    status,
                    detail,
                    context=verification_context,
                )

                if status not in {
                    "THANH CONG",
                    "BO QUA - TRUNG SLUG",
                }:
                    print(
                        "Không xác nhận được lưu thành công. "
                        "Dừng để tránh tạo trùng hoặc bỏ sót."
                    )
                    break

                # Chuyen sang san pham tiep theo neu co the mo lai form
                if index < len(products):
                    page.wait_for_timeout(1000)

            except Exception as error:
                failure_context = capture_failure_context(
                    page,
                    product,
                    error,
                )
                log_result(
                    results,
                    product,
                    "LOI",
                    str(error),
                    error=error,
                    context=failure_context,
                )

                print("Da ghi nhan loi. Dung de tranh tao du lieu trung.")
                break

        print("\n" + "=" * 60)
        print("DA KET THUC LUOT CHAY")
        print(f"Bao cao: {REPORT_FILE}")

        for status in sorted(set(row["status"] for row in results)):
            count = sum(1 for row in results if row["status"] == status)
            print(f"{status}: {count}")

        print("\nKiem tra file import_report.csv truoc khi chay lai.")
        browser_context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Nhập sản phẩm NASANI từ Excel."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Chỉ xử lý N sản phẩm đầu tiên (dùng cho chạy thử có giới hạn).",
    )
    arguments = parser.parse_args()
    if arguments.limit is not None and arguments.limit < 1:
        parser.error("--limit phải lớn hơn 0.")
    try:
        main(limit=arguments.limit)
    except KeyboardInterrupt:
        print("\nDa dung theo yeu cau.")
    except Exception as error:
        print(f"\nLOI CHUONG TRINH: {error}")
