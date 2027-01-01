"""Embedded CSS for the HTML portfolio report."""
# pylint: disable=duplicate-code


def report_css() -> str:
    """Return the embedded CSS stylesheet for the HTML report."""
    rules = [
        ":root{--navy:#0a192f;--navy2:#112240;--bg:#f0f4f8;--white:#fff;",
        "  --text:#1e293b;--muted:#64748b;--border:#e2e8f0;",
        "  --gain:#16a34a;--gain-bg:#f0fdf4;--loss:#dc2626;--loss-bg:#fef2f2;",
        "  --radius:12px;--shadow:0 1px 3px rgba(0,0,0,.08),"
        "0 4px 16px rgba(0,0,0,.05);}",
        "*{box-sizing:border-box;margin:0;padding:0;}",
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',"
        "system-ui,sans-serif;background:var(--bg);color:var(--text);"
        "font-size:14px;line-height:1.6;}",
        ".header{background:linear-gradient(135deg,var(--navy),var(--navy2));"
        "color:#fff;padding:40px 48px 52px;}",
        ".header h1{font-size:30px;font-weight:700;letter-spacing:-.5px;"
        "margin-bottom:6px;}",
        ".header p{color:rgba(255,255,255,.6);font-size:13px;}",
        ".container{max-width:1200px;margin:0 auto;padding:36px 36px 64px;}",
        ".section{margin-bottom:52px;}",
        ".section-heading{font-size:17px;font-weight:700;margin-bottom:20px;"
        "padding-bottom:10px;border-bottom:2px solid var(--border);}",
        ".cards{display:grid;gap:16px;"
        "grid-template-columns:repeat(auto-fit,minmax(260px,1fr));}",
        ".card{background:var(--white);border-radius:var(--radius);"
        "padding:24px 28px;box-shadow:var(--shadow);}",
        ".badge{display:inline-block;padding:3px 10px;border-radius:20px;"
        "font-size:11px;font-weight:700;letter-spacing:.5px;"
        "text-transform:uppercase;margin-bottom:18px;}",
        ".badge-usd{background:#eff6ff;color:#1d4ed8;}",
        ".badge-eur{background:#fdf4ff;color:#7e22ce;}",
        ".badge-gbp{background:#f0fdf4;color:#15803d;}",
        ".metric{margin-bottom:14px;}",
        ".metric:last-child{margin-bottom:0;}",
        ".metric-label{font-size:11px;font-weight:600;text-transform:uppercase;"
        "letter-spacing:.5px;color:var(--muted);margin-bottom:2px;}",
        ".metric-value{font-size:26px;font-weight:700;line-height:1.1;}",
        ".metric-sub{font-size:13px;font-weight:600;}",
        "hr.div{border:none;border-top:1px solid var(--border);margin:16px 0;}",
        ".gain{color:var(--gain);}.loss{color:var(--loss);}",
        ".na{color:var(--muted);font-style:italic;}",
        ".incomplete{font-size:11px;color:var(--muted);margin-top:8px;"
        "font-style:italic;}",
        ".table-wrap{overflow-x:auto;border-radius:var(--radius);"
        "box-shadow:var(--shadow);}",
        "table{width:100%;border-collapse:collapse;background:var(--white);"
        "font-size:13px;}",
        "thead tr.group th{background:var(--navy);color:rgba(255,255,255,.9);"
        "padding:10px 16px;font-size:11px;font-weight:600;"
        "text-transform:uppercase;letter-spacing:.5px;text-align:center;}",
        "thead tr.group th.usd-hd{background:#1b3a6b;}",
        "thead tr.group th.eur-hd{background:#3b1f6e;}",
        "thead tr.cols th{background:#1e293b;color:rgba(255,255,255,.8);"
        "padding:9px 14px;font-size:11px;font-weight:600;"
        "text-transform:uppercase;letter-spacing:.4px;white-space:nowrap;}",
        "tbody td{padding:11px 14px;border-bottom:1px solid var(--border);"
        "vertical-align:middle;white-space:nowrap;}",
        "tbody tr:last-child td{border-bottom:none;}",
        "tbody tr:hover td{background:#f8fafc;}",
        "tbody tr.current td{font-weight:700;background:#fafafa;}",
        "td.r,th.r{text-align:right;}",
        ".tag{display:inline-block;padding:2px 8px;border-radius:12px;"
        "font-size:11px;font-weight:700;}",
        ".tag-s{background:#dcfce7;color:#15803d;}",
        ".tag-e{background:#dbeafe;color:#1d4ed8;}",
        ".tag-c{background:#fef3c7;color:#92400e;}",
        ".badge-property{background:#92400e;color:#fef3c7;}",
        ".prop-owners{font-size:12px;color:var(--muted);margin-bottom:14px;}",
        ".badge-owner{background:var(--navy);color:#fff;}",
        ".inv-ccy{margin-bottom:2px;}",
        ".inv-ccy .badge{margin-bottom:8px;}",
        ".inv-row{display:flex;justify-content:space-between;"
        "align-items:baseline;padding:2px 0;}",
        ".inv-label{font-size:11px;font-weight:600;text-transform:uppercase;"
        "letter-spacing:.4px;color:var(--muted);}",
        ".inv-val{font-size:14px;font-weight:700;}",
        ".sub-label{font-size:11px;font-weight:700;text-transform:uppercase;"
        "letter-spacing:.5px;color:var(--muted);margin-bottom:12px;"
        "margin-top:28px;}",
        ".sub-label:first-of-type{margin-top:0;}",
        ".owner-heading{font-size:14px;font-weight:700;color:var(--muted);"
        "text-transform:uppercase;letter-spacing:.5px;"
        "padding:10px 14px 6px;border-top:2px solid var(--border);}",
        ".owner-heading:first-child{border-top:none;}",
        ".interest{color:var(--gain);}",
        ".metric-prev{font-size:11px;color:var(--muted);margin-top:3px;}",
        ".inv-prev{display:block;font-size:11px;color:var(--muted);"
        "margin-top:1px;font-weight:400;}",
        ".chart-wrap{background:var(--white);border-radius:var(--radius);"
        "box-shadow:var(--shadow);padding:28px 24px 20px;margin-bottom:20px;}",
        ".footer{text-align:center;padding:24px;"
        "color:var(--muted);font-size:12px;"
        "border-top:1px solid var(--border);}",
    ]
    return "\n".join(rules)
