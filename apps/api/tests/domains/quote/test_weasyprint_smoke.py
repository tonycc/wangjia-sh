"""Smoke test for WeasyPrint PDF generation with Chinese text."""

import pytest

weasyprint = pytest.importorskip("weasyprint", reason="WeasyPrint not installed")


def test_weasyprint_smoke():
    """Generate a 1-page PDF with Chinese text. Must pass in CI."""
    html = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
    body { font-family: 'Noto Sans CJK SC', 'WenQuanYi Micro Hei', sans-serif; }
    .stamp {
        position: absolute;
        right: 18mm;
        bottom: 18mm;
        width: 48mm;
        height: 28mm;
        border: 1px dashed #999;
        text-align: center;
        padding: 4mm;
    }
</style></head><body>
    <h1>报价单</h1>
    <p>项目: 客厅</p>
    <p>合计: ¥10,000.00</p>
    <div class="stamp">盖章位 / Seal Placeholder</div>
</body></html>"""

    pdf = weasyprint.HTML(string=html).write_pdf()
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000

    # Verify stamp text in the HTML
    assert "盖章位" in html
    assert "Seal Placeholder" in html
