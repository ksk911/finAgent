#!/usr/bin/env python3
"""Generate PDF from job markdown files using reportlab."""

from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch, cm
from reportlab.lib.colors import HexColor
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    ListFlowable, ListItem, KeepTogether
)
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
import re


def format_inline(text: str) -> str:
    """Convert inline markdown to reportlab markup."""
    # Replace rupee symbol with Rs.
    text = text.replace('₹', 'Rs.')
    # Bold
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    # Italic
    text = re.sub(r'\*(.+?)\*', r'<i>\1</i>', text)
    # Links - just show text
    text = re.sub(r'\[(.+?)\]\((.+?)\)', r'<u>\1</u>', text)
    # Inline code
    text = re.sub(r'`(.+?)`', r'<font face="Courier" size="9">\1</font>', text)
    return text


def create_styles():
    """Create paragraph styles."""
    teal = HexColor('#0D7377')
    dark = HexColor('#1f2937')
    gray = HexColor('#374151')
    light_gray = HexColor('#6b7280')

    return {
        'title': ParagraphStyle(
            'title',
            fontName='Helvetica-Bold',
            fontSize=18,
            textColor=teal,
            spaceAfter=6,
            leading=22
        ),
        'meta': ParagraphStyle(
            'meta',
            fontName='Helvetica',
            fontSize=10,
            textColor=light_gray,
            spaceAfter=16,
            leading=14
        ),
        'h2': ParagraphStyle(
            'h2',
            fontName='Helvetica-Bold',
            fontSize=13,
            textColor=teal,
            spaceBefore=18,
            spaceAfter=8,
            leading=16
        ),
        'h3': ParagraphStyle(
            'h3',
            fontName='Helvetica-Bold',
            fontSize=11,
            textColor=dark,
            spaceBefore=14,
            spaceAfter=6,
            leading=14
        ),
        'body': ParagraphStyle(
            'body',
            fontName='Helvetica',
            fontSize=10,
            textColor=gray,
            spaceAfter=8,
            leading=14,
            alignment=TA_LEFT
        ),
        'bullet': ParagraphStyle(
            'bullet',
            fontName='Helvetica',
            fontSize=10,
            textColor=gray,
            leading=14,
            leftIndent=0,
            spaceAfter=4
        ),
        'numbered': ParagraphStyle(
            'numbered',
            fontName='Helvetica-Bold',
            fontSize=10,
            textColor=dark,
            leading=14,
            spaceAfter=4
        ),
        'sub_bullet': ParagraphStyle(
            'sub_bullet',
            fontName='Helvetica',
            fontSize=10,
            textColor=gray,
            leading=14,
            leftIndent=15,
            spaceAfter=3
        ),
        'blockquote': ParagraphStyle(
            'blockquote',
            fontName='Helvetica-Oblique',
            fontSize=10,
            textColor=HexColor('#115e59'),
            leftIndent=15,
            rightIndent=15,
            spaceBefore=10,
            spaceAfter=8,
            leading=14,
            backColor=HexColor('#f0fdfa'),
            borderPadding=8
        ),
        'table_header': ParagraphStyle(
            'table_header',
            fontName='Helvetica-Bold',
            fontSize=9,
            textColor=dark,
            leading=12
        ),
        'table_cell': ParagraphStyle(
            'table_cell',
            fontName='Helvetica',
            fontSize=9,
            textColor=gray,
            leading=12
        ),
    }


def parse_markdown(md_content: str, styles: dict) -> list:
    """Parse markdown and return list of flowables."""
    elements = []
    lines = md_content.split('\n')
    i = 0

    while i < len(lines):
        line = lines[i].rstrip()

        # Skip empty lines
        if not line:
            i += 1
            continue

        # Horizontal rule - just add space
        if line.startswith('---'):
            elements.append(Spacer(1, 12))
            i += 1
            continue

        # H1 - Title
        if line.startswith('# '):
            text = format_inline(line[2:])
            elements.append(Paragraph(text, styles['title']))
            i += 1
            continue

        # H2
        if line.startswith('## '):
            text = format_inline(line[3:])
            elements.append(Paragraph(text, styles['h2']))
            i += 1
            continue

        # H3
        if line.startswith('### '):
            text = format_inline(line[4:])
            elements.append(Paragraph(text, styles['h3']))
            i += 1
            continue

        # Table
        if line.startswith('|'):
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                row_line = lines[i].strip()
                # Skip separator row
                if not re.match(r'^\|[\s\-:|]+\|$', row_line):
                    cells = [c.strip() for c in row_line.split('|')[1:-1]]
                    table_lines.append(cells)
                i += 1

            if table_lines:
                elements.append(create_table(table_lines, styles))
                elements.append(Spacer(1, 8))
            continue

        # Blockquote
        if line.startswith('>'):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                quote_text = lines[i].strip()[1:].strip()
                if quote_text.startswith('>'):
                    quote_text = quote_text[1:].strip()
                quote_lines.append(format_inline(quote_text))
                i += 1

            quote_content = '<br/>'.join(quote_lines)
            elements.append(Paragraph(quote_content, styles['blockquote']))
            elements.append(Spacer(1, 6))
            continue

        # Numbered list with sub-bullets
        if re.match(r'^\d+\.\s', line):
            match = re.match(r'^(\d+)\.\s\*\*(.+?)\*\*$', line)
            if match:
                num, title = match.groups()
                elements.append(Paragraph(f"<b>{num}. {title}</b>", styles['numbered']))
                i += 1

                # Collect sub-bullets
                while i < len(lines) and lines[i].strip().startswith('- '):
                    sub_text = format_inline(lines[i].strip()[2:])
                    elements.append(Paragraph(f"• {sub_text}", styles['sub_bullet']))
                    i += 1
                elements.append(Spacer(1, 4))
                continue
            else:
                # Simple numbered item
                match = re.match(r'^(\d+)\.\s(.+)$', line)
                if match:
                    num, text = match.groups()
                    elements.append(Paragraph(f"<b>{num}.</b> {format_inline(text)}", styles['body']))
                i += 1
                continue

        # Bullet list
        if line.startswith('- ') or line.startswith('* '):
            bullet_items = []
            while i < len(lines) and (lines[i].strip().startswith('- ') or lines[i].strip().startswith('* ')):
                item_text = format_inline(lines[i].strip()[2:])
                bullet_items.append(item_text)
                i += 1

            for item in bullet_items:
                elements.append(Paragraph(f"• {item}", styles['bullet']))
            elements.append(Spacer(1, 6))
            continue

        # Meta line (Location, Type, etc.)
        if line.startswith('**') and ':**' in line:
            elements.append(Paragraph(format_inline(line), styles['meta']))
            i += 1
            continue

        # Regular paragraph
        para_lines = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(('#', '-', '*', '>', '|', '---')):
            if re.match(r'^\d+\.\s', lines[i]):
                break
            para_lines.append(lines[i].strip())
            i += 1

        para_text = ' '.join(para_lines)
        elements.append(Paragraph(format_inline(para_text), styles['body']))

    return elements


def create_table(rows: list, styles: dict) -> Table:
    """Create a styled table."""
    if not rows:
        return Spacer(1, 0)

    # First row is header
    table_data = []
    for idx, row in enumerate(rows):
        style = styles['table_header'] if idx == 0 else styles['table_cell']
        table_data.append([Paragraph(format_inline(cell), style) for cell in row])

    # Calculate column widths
    num_cols = len(rows[0]) if rows else 1
    col_width = (A4[0] - 1.5*inch) / num_cols

    table = Table(table_data, colWidths=[col_width] * num_cols)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), HexColor('#f9fafb')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, HexColor('#e5e7eb')),
        ('PADDING', (0, 0), (-1, -1), 8),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
    ]))
    return table


def generate_pdf(output_path: str):
    """Generate the combined job description PDF."""
    docs_dir = Path(__file__).parent.parent / "docs"

    # Read both markdown files
    listing = (docs_dir / "JOB_RESEARCH_INTERN.md").read_text()
    assignment = (docs_dir / "JOB_RESEARCH_INTERN_ASSIGNMENT.md").read_text()

    # Combine with separator
    combined = listing + "\n\n---\n\n" + assignment

    # Create PDF
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=0.75*inch,
        leftMargin=0.75*inch,
        topMargin=0.6*inch,
        bottomMargin=0.6*inch
    )

    styles = create_styles()
    elements = parse_markdown(combined, styles)

    doc.build(elements)
    print(f"PDF generated: {output_path}")


if __name__ == "__main__":
    output = Path(__file__).parent.parent / "src" / "ui" / "static" / "Research_Intern_Job_Description.pdf"
    output.parent.mkdir(parents=True, exist_ok=True)
    generate_pdf(str(output))
