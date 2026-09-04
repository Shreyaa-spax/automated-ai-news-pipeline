import os
import sys
import markdown
from playwright.sync_api import sync_playwright

def convert_md_to_pdf(md_path: str, pdf_path: str):
    print(f"Reading Markdown document: {md_path}")
    if not os.path.exists(md_path):
        print(f"Error: {md_path} does not exist!")
        sys.exit(1)

    with open(md_path, 'r', encoding='utf-8') as f:
        md_content = f.read()

    # Convert Markdown to HTML with extensions
    html_body = markdown.markdown(
        md_content,
        extensions=['tables', 'fenced_code', 'toc', 'sane_lists']
    )

    # CSS Template tailored for A4 PDF Document Export
    full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>AI News Pipeline — System Architecture & Code Documentation</title>
    <style>
        @page {{
            size: A4;
            margin: 18mm 15mm 18mm 15mm;
        }}
        
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            font-size: 11pt;
            line-height: 1.5;
            color: #24292e;
            background-color: #ffffff;
            margin: 0;
            padding: 0;
        }}

        h1 {{
            font-size: 20pt;
            color: #0366d6;
            border-bottom: 2px solid #eaecef;
            padding-bottom: 8px;
            margin-top: 24px;
            margin-bottom: 16px;
            page-break-after: avoid;
        }}

        h2 {{
            font-size: 15pt;
            color: #1b1f23;
            border-bottom: 1px solid #eaecef;
            padding-bottom: 6px;
            margin-top: 20px;
            margin-bottom: 12px;
            page-break-after: avoid;
        }}

        h3 {{
            font-size: 12pt;
            color: #24292e;
            margin-top: 16px;
            margin-bottom: 8px;
            page-break-after: avoid;
        }}

        h4 {{
            font-size: 11pt;
            color: #444d56;
            margin-top: 14px;
            margin-bottom: 6px;
            page-break-after: avoid;
        }}

        p {{
            margin-top: 0;
            margin-bottom: 10px;
            text-align: justify;
        }}

        a {{
            color: #0366d6;
            text-decoration: none;
        }}

        ul, ol {{
            padding-left: 24px;
            margin-top: 0;
            margin-bottom: 10px;
        }}

        li {{
            margin-bottom: 4px;
        }}

        code {{
            font-family: "Consolas", "Monaco", "Courier New", monospace;
            font-size: 9.5pt;
            background-color: #f3f4f6;
            color: #032f62;
            padding: 2px 5px;
            border-radius: 4px;
            border: 1px solid #e1e4e8;
        }}

        pre {{
            font-family: "Consolas", "Monaco", "Courier New", monospace;
            font-size: 9pt;
            line-height: 1.4;
            background-color: #f6f8fa;
            border: 1px solid #d1d5da;
            border-radius: 6px;
            padding: 12px;
            overflow-x: auto;
            white-space: pre;
            word-wrap: normal;
            margin-top: 10px;
            margin-bottom: 14px;
            page-break-inside: avoid;
        }}

        pre code {{
            background-color: transparent;
            color: #24292e;
            padding: 0;
            border: none;
            font-size: inherit;
        }}

        blockquote {{
            margin: 10px 0;
            padding: 8px 16px;
            color: #586069;
            background-color: #f6f8fa;
            border-left: 4px solid #0366d6;
            page-break-inside: avoid;
        }}

        table {{
            border-collapse: collapse;
            width: 100%;
            margin-top: 12px;
            margin-bottom: 16px;
            font-size: 10pt;
            page-break-inside: avoid;
        }}

        table th, table td {{
            border: 1px solid #d1d5da;
            padding: 7px 10px;
            text-align: left;
        }}

        table th {{
            background-color: #f1f3f5;
            font-weight: 600;
            color: #1b1f23;
        }}

        table tr:nth-child(even) {{
            background-color: #f8f9fa;
        }}

        hr {{
            height: 1px;
            background-color: #e1e4e8;
            border: none;
            margin: 20px 0;
        }}

        .toc {{
            background-color: #f8f9fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 14px 20px;
            margin-bottom: 20px;
        }}

        .toc ul {{
            padding-left: 20px;
            margin-bottom: 0;
        }}
    </style>
</head>
<body>
{html_body}
</body>
</html>
"""

    # Generate PDF using Playwright Chromium
    print(f"Rendering PDF with Playwright to: {pdf_path}")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(full_html, wait_until="load")

        # Inject footer page numbers
        page.pdf(
            path=pdf_path,
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template='<div style="font-size: 8px; color: #888; width: 100%; text-align: center; font-family: Segoe UI, sans-serif;">AI News Pipeline — System Architecture & Code Documentation</div>',
            footer_template='<div style="font-size: 8px; color: #888; width: 100%; text-align: right; padding-right: 15mm; font-family: Segoe UI, sans-serif;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
            margin={
                "top": "18mm",
                "bottom": "18mm",
                "left": "15mm",
                "right": "15mm"
            }
        )
        browser.close()

    if os.path.exists(pdf_path):
        size_kb = os.path.getsize(pdf_path) / 1024
        print(f"SUCCESS: Generated PDF '{pdf_path}' ({size_kb:.1f} KB)")
    else:
        print(f"Error: Failed to create PDF file at {pdf_path}")

if __name__ == "__main__":
    md_file = "docs/PROJECT_ARCHITECTURE_AND_CODE_DOCUMENTATION.md"
    pdf_file = "docs/PROJECT_ARCHITECTURE_AND_CODE_DOCUMENTATION.pdf"
    convert_md_to_pdf(md_file, pdf_file)
