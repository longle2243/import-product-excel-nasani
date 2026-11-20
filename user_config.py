"""Cài đặt website và nội dung SEO dành cho người dùng."""

# URL website chính, không thêm /admin.
WEBSITE_URL = "http://aodaihongphuc.com"

# Để trống để mở trang quản trị và đăng nhập thủ công nếu cần.
LOGIN_URL = ""

# Chỉ khai báo nếu trang quản trị không nằm tại WEBSITE_URL + /admin.
ADMIN_URL = ""

SEO_DATA = {
    "seo_title": "Áo dài Lê Văn Sỹ | Tiệm áo dài đẹp Phú Nhuận | Áo dài Hồng Phúc",
    "seo_keywords": (
        "áo dài lê văn sỹ, tiệm áo dài đẹp phú nhuận, "
        "cơ sở áo dài đẹp phú nhuận, áo dài hồng phúc phú nhuận"
    ),
    "seo_description": (
        "Áo dài Lê Văn Sỹ tại Áo dài Hồng Phúc mang đến những mẫu áo dài "
        "đẹp, đa dạng kiểu dáng, phù hợp nhiều dịp. Khám phá địa chỉ tiệm "
        "áo dài tại Phú Nhuận, TP.HCM."
    ),
    "primary_keyword": "áo dài lê văn sỹ",
}
