"""Cài đặt website và nội dung SEO dành cho người dùng."""

# URL website chính, không thêm /admin.
WEBSITE_URL = "https://sawano.vn"

# Để trống để mở trang quản trị và đăng nhập thủ công nếu cần.
LOGIN_URL = ""

# Chỉ khai báo nếu trang quản trị không nằm tại WEBSITE_URL + /admin.
ADMIN_URL = ""

SEO_DATA = {
    "seo_title": "Nhà hàng Nhật Bản Bến Cát | Ẩm thực Nhật Bản Bến Cát | Sawano",
    "seo_keywords": (
        "nhà hàng nhật bản bến cát, ẩm thực nhật bản bến cát, "
        "nhà hàng nhật ngon, Sawano Bến Cát"
    ),
    "seo_description": (
        "Nhà hàng Nhật Bản Bến Cát Sawano mang đến trải nghiệm ẩm thực "
        "Nhật với thực đơn đa dạng, hương vị đặc trưng và không gian "
        "thưởng thức tinh tế. Điểm đến dành cho thực khách yêu thích "
        "ẩm thực Nhật tại Bến Cát, Bình Dương."
    ),
    "primary_keyword": "nhà hàng nhật bản bến cát",
}