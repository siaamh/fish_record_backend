"""PDF slip generator using ReportLab."""
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def generate_seller_slip_pdf(data: dict) -> bytes:
    """
    Generate a PDF slip for a seller's sales on a given date/shift.

    `data` matches the seller-printout API response shape:
    {
        "seller":  {"id", "name", "phone"},
        "date":    "YYYY-MM-DD",
        "shift":   "সকাল" | "",
        "sales":   [...],
        "totals":  {"gross_total", "commission_total",
                    "additional_costs_total", "net_total", "total_quantity_kg"},
        "organization": {"name"}   # optional
    }
    """
    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A5,
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )

    styles = getSampleStyleSheet()

    header_style = ParagraphStyle(
        "header",
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        alignment=1,  # center
    )
    sub_style = ParagraphStyle(
        "sub",
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        alignment=1,
    )
    label_style = ParagraphStyle(
        "label",
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
    )
    value_style = ParagraphStyle(
        "value",
        fontName="Helvetica",
        fontSize=9,
        leading=12,
    )

    elements = []

    # ---- Header ----
    org_name = data.get("organization", {}).get("name", "Fish Record")
    elements.append(Paragraph(org_name, header_style))
    elements.append(Paragraph("Seller Slip", sub_style))
    elements.append(Spacer(1, 4 * mm))
    elements.append(HRFlowable(width="100%", thickness=1, color=colors.black))
    elements.append(Spacer(1, 3 * mm))

    # ---- Seller info ----
    seller = data.get("seller", {})
    date = data.get("date", "")
    shift = data.get("shift", "")

    info_data = [
        ["Seller:", seller.get("name", "—")],
        ["Phone:", seller.get("phone", "—")],
        ["Date:", date],
    ]
    if shift and shift != "all":
        info_data.append(["Shift:", shift])

    info_table = Table(info_data, colWidths=[28 * mm, None])
    info_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 3 * mm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elements.append(Spacer(1, 3 * mm))

    # ---- Sales table ----
    sales = data.get("sales", [])

    table_header = ["#", "Buyer", "Product", "Qty(kg)", "Price/kg", "Total", "Net"]
    table_data = [table_header]

    for i, sale in enumerate(sales, start=1):
        table_data.append([
            str(i),
            sale.get("buyer_name", "—"),
            sale.get("product_name", "—"),
            str(sale.get("quantity", "0")),
            str(sale.get("price_per_kg", "0")),
            str(sale.get("total", "0")),
            str(sale.get("net_to_seller", "0")),
        ])

    col_widths = [8 * mm, 28 * mm, 22 * mm, 16 * mm, 17 * mm, 18 * mm, 18 * mm]

    sales_table = Table(table_data, colWidths=col_widths, repeatRows=1)
    sales_table.setStyle(TableStyle([
        # Header row
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d6a4f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (1, 1), (2, -1), "LEFT"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        # Alternating rows
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0f4f0")]),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(sales_table)
    elements.append(Spacer(1, 4 * mm))

    # ---- Additional Costs Breakdown ----
    additional_costs = data.get("additional_costs", [])
    if additional_costs:
        elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
        elements.append(Spacer(1, 2 * mm))
        elements.append(Paragraph("Additional Costs Details", label_style))
        elements.append(Spacer(1, 2 * mm))

        cost_table_data = [["#", "Cost Name", "Type / Detail", "Amount"]]
        for i, cost in enumerate(additional_costs, start=1):
            cost_type = cost.get("cost_type", "")
            if cost_type == "percentage":
                detail = f"{cost.get('rate', '0')}% x {cost.get('sales_count', 1)} sale(s)"
            elif cost_type == "flat":
                detail = f"Flat {cost.get('rate', '0')} x {cost.get('sales_count', 1)} sale(s)"
            else:
                batch_count = cost.get("batch_sales_count") or 1
                detail = (
                    f"Shift {cost.get('total_cost_amount', '0')} / {batch_count}"
                    f" x {cost.get('sales_count', 1)}"
                )
            cost_table_data.append([
                str(i),
                cost.get("name", "-"),
                detail,
                str(cost.get("amount", "0")),
            ])

        cost_table = Table(cost_table_data, colWidths=[8 * mm, 47 * mm, 47 * mm, 25 * mm], repeatRows=1)
        cost_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#495057")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("ALIGN", (1, 1), (2, -1), "LEFT"),
            ("ALIGN", (3, 0), (3, -1), "RIGHT"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f4")]),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        elements.append(cost_table)
        elements.append(Spacer(1, 4 * mm))

    # ---- Totals ----
    totals = data.get("totals", {})
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elements.append(Spacer(1, 3 * mm))

    totals_data = [
        ["Total Quantity (kg):", totals.get("total_quantity_kg", "0")],
        ["Gross Total:",         totals.get("gross_total", "0")],
        ["Commission:",          totals.get("commission_total", "0")],
        ["Additional Costs:",    totals.get("additional_costs_total", "0")],
        ["Net to Seller:",       totals.get("net_total", "0")],
    ]

    totals_table = Table(totals_data, colWidths=[50 * mm, None])
    totals_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        # Highlight net row
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#2d6a4f")),
        ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
    ]))
    elements.append(totals_table)
    elements.append(Spacer(1, 6 * mm))

    # ---- Footer ----
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elements.append(Spacer(1, 2 * mm))
    elements.append(Paragraph("Generated by Fish Record", sub_style))

    doc.build(elements)
    return buffer.getvalue()
