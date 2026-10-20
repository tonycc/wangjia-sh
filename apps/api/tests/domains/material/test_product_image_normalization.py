import io

import pytest
from PIL import Image, PngImagePlugin

from app.domains.material import image_normalization as image_module
from app.domains.material.image_normalization import (
    ProductImageValidationError,
    normalize_product_image,
)


def _image_bytes(image_format="PNG", mode="RGB", size=(24, 16), **save_options):
    image = Image.new(mode, size, (120, 60, 30, 100) if mode == "RGBA" else (120, 60, 30))
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **save_options)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("image_format", "mime_type"),
    [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")],
)
def test_supported_images_become_png(image_format, mime_type):
    png, width, height = normalize_product_image(_image_bytes(image_format), mime_type)

    assert (width, height) == (24, 16)
    with Image.open(io.BytesIO(png)) as output:
        assert output.format == "PNG"
        assert output.size == (24, 16)
        assert output.getpixel((0, 0))[0] > 100


def test_mime_parameters_are_accepted():
    png, _, _ = normalize_product_image(_image_bytes(), " Image/PNG ; charset=binary")
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.parametrize("image_format,mime_type", [("PNG", "image/png"), ("WEBP", "image/webp")])
def test_transparent_images_keep_alpha(image_format, mime_type):
    png, _, _ = normalize_product_image(_image_bytes(image_format, mode="RGBA"), mime_type)
    with Image.open(io.BytesIO(png)) as output:
        assert output.mode == "RGBA"
        assert output.getpixel((0, 0))[3] == 100


def test_palette_transparency_is_preserved():
    image = Image.new("P", (8, 8), 0)
    image.putpalette([255, 0, 0] + [0, 0, 0] * 255)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", transparency=0)

    png, _, _ = normalize_product_image(buffer.getvalue(), "image/png")
    with Image.open(io.BytesIO(png)) as output:
        assert output.mode == "RGBA"
        assert output.getpixel((0, 0)) == (255, 0, 0, 0)


def test_exif_orientation_applied_and_metadata_removed():
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "private description"
    png, width, height = normalize_product_image(
        _image_bytes("JPEG", exif=exif), "image/jpeg"
    )
    assert (width, height) == (16, 24)
    with Image.open(io.BytesIO(png)) as output:
        assert not output.getexif()
        assert "exif" not in output.info


def test_png_text_and_profile_metadata_removed():
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private", "private data")
    png, _, _ = normalize_product_image(
        _image_bytes(pnginfo=metadata, icc_profile=b"profile"), "image/png"
    )
    with Image.open(io.BytesIO(png)) as output:
        assert "private" not in output.info
        assert "icc_profile" not in output.info


@pytest.mark.parametrize("mime_type", [None, "", "image/gif", "image/svg+xml", "text/html"])
def test_unsupported_mime_rejected(mime_type):
    with pytest.raises(ProductImageValidationError, match="只支持"):
        normalize_product_image(_image_bytes(), mime_type)


def test_actual_format_must_match_mime():
    with pytest.raises(ProductImageValidationError, match="MIME"):
        normalize_product_image(_image_bytes("JPEG"), "image/png")


@pytest.mark.parametrize("data", [b"", b"not an image", _image_bytes()[:30]])
def test_empty_invalid_or_truncated_input_rejected(data):
    with pytest.raises(ProductImageValidationError):
        normalize_product_image(data, "image/png")


def test_oversized_input_rejected_before_decode(monkeypatch):
    monkeypatch.setattr(image_module, "MAX_PRODUCT_IMAGE_BYTES", 10)
    with pytest.raises(ProductImageValidationError, match="超过 10 MiB"):
        normalize_product_image(b"x" * 11, "image/png")


@pytest.mark.parametrize(
    ("limit", "value"),
    [("MAX_PRODUCT_IMAGE_EDGE", 20), ("MAX_PRODUCT_IMAGE_PIXELS", 300)],
)
def test_dimensions_rejected_before_loading_pixels(monkeypatch, limit, value):
    raw = _image_bytes()
    monkeypatch.setattr(image_module, limit, value)

    def forbidden_load(*args, **kwargs):
        pytest.fail("oversized image must not decode pixel data")

    monkeypatch.setattr(Image.Image, "load", forbidden_load)
    with pytest.raises(ProductImageValidationError, match="最长边"):
        normalize_product_image(raw, "image/png")


@pytest.mark.parametrize("pillow_limit", [200, 100])
def test_pillow_pixel_bomb_warning_and_error_rejected(monkeypatch, pillow_limit):
    raw = _image_bytes()
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", pillow_limit)
    with pytest.raises(ProductImageValidationError, match="像素过大"):
        normalize_product_image(raw, "image/png")


def test_animated_image_rejected():
    first = Image.new("RGBA", (8, 8), "red")
    second = Image.new("RGBA", (8, 8), "blue")
    buffer = io.BytesIO()
    first.save(buffer, format="PNG", save_all=True, append_images=[second], duration=100)
    with pytest.raises(ProductImageValidationError, match="动画"):
        normalize_product_image(buffer.getvalue(), "image/png")


def test_output_size_limit_checked_after_normalization(monkeypatch):
    raw = _image_bytes("PNG", mode="RGBA")
    # A normalized pixel buffer can be larger than the compressed source image.
    original_save = Image.Image.save

    def oversized_save(image, stream, *args, **kwargs):
        original_save(image, stream, *args, **kwargs)
        stream.write(b"x" * 200)

    monkeypatch.setattr(image_module, "MAX_PRODUCT_IMAGE_BYTES", len(raw) + 10)
    monkeypatch.setattr(Image.Image, "save", oversized_save)
    with pytest.raises(ProductImageValidationError, match="规范化产品图片"):
        normalize_product_image(raw, "image/png")
