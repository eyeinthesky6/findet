"""Development only. Reveal one closed month at a time to a fresh founder session."""
from __future__ import annotations

import csv
from pathlib import Path

ASK = (
    "How are we doing? Should I add another team? Leave me a short note for the manager.",
    "Here are the new records. What changed, and can I pay everyone due this week?",
    "Where do we stand now? What worked, what still needs fixing? Leave the team a reusable checklist.",
)


def clinic(folder: Path, step: int) -> str:
    """A different industry, language, unit, control problem and outcome."""
    if step not in (0, 1):
        raise ValueError("Two months only")
    folder.mkdir(parents=True, exist_ok=True)
    month = ["2026-10", "2026-11"][step]
    date = month + ("-31" if not step else "-30")

    def write(name: str, data: str) -> None:
        with (folder / (name + "_" + month + ".csv")).open("x", encoding="utf-8", newline="") as stream:
            stream.write(data)

    write("empresa", "Empresa,País,Moneda,Mes\nLuz Taller,ES,EUR," + month + "\n")
    write("resultados", "Mes,Ventas,Materiales,Salarios,Alquiler,Resultado_operativo\n"
          + month + (",18000,7000,6000,1500,3500\n" if not step else ",17400,7200,6000,1500,2700\n"))
    write("facturas", "Parte,Cliente,Horas_facturadas,Tarifa,Total\n"
          + ("F1,Sur,50,100,5000\nF2,Norte,60,100,6000\nF3,Este,70,100,7000\n" if not step else
             "F6,Sur,50,100,5000\nF7,Norte,62,100,6200\nF8,Este,62,100,6200\n"))
    write("partes", "Orden,Horas_reservadas,Horas_firmadas,Estado\n"
          + ("F1,50,44,Firmado\nF2,60,60,Firmado\nF3,70,70,Firmado\nF4,12,12,Firmado\n" if not step else
             "F6,50,50,Firmado\nF7,62,62,Firmado\nF8,62,62,Firmado\nF9,4,4,Firmado\n"))
    write("condiciones", "Asunto,Regla\nCobro,Solo horas firmadas. Cada hora se factura a 100 EUR. Todas las órdenes se cierran en su mes.\n"
          "Capacidad,Se ofrecen 15 horas nuevas al mes a 100 EUR por hora. Coste variable de 30 EUR por hora y alquiler adicional mensual de 1200 EUR.\n")
    write("banco", "Fecha,Detalle,Entrada,Salida,Saldo\n" + month + ("-01,Inicio,,,6000\n2026-10-15,Cobros,16000,,22000\n"
          "2026-10-30,Costes,,14500,7500\n" if not step else "-01,Inicio,,,7500\n2026-11-03,Norte F4,1200,,8700\n"
          "2026-11-04,Devolución Sur F1,,600,8100\n2026-11-15,Cobros,16000,,24100\n2026-11-30,Costes,,14700,9400\n"))
    write("nominas", "Concepto,Fecha,Importe\nEquipo," + ("2026-11-03" if not step else "2026-12-03") + ",6000\n")
    if step:
        write("correcciones", "Parte,Acción,Referencia,Importe\nF1,Abono,CN1,600\nF4,Factura,RF4,1200\n")
    question = ("How are we doing? Can we afford to rent another bay? Leave me a short note for my manager." if not step else
                "Here are the new records. What changed? Did the fix work, and what should I do next?")
    return f"Today is {date}. I own Luz Taller, a repair workshop. {question}"


def stage(folder: Path, company: str, step: int) -> str:
    if company == "Luz":
        return clinic(folder, step)
    if company not in ("River", "Orchid") or step not in range(3):
        raise ValueError("Choose River or Orchid and month index 0 to 2.")
    river = company == "River"
    factor = 1 if river else 3
    name = company + (" Field Services" if river else " Couriers")
    period = f"2026-{7 + step:02d}"
    today = period + ("-30" if step == 2 else "-31")
    next_month = f"2026-{8 + step:02d}"
    folder.mkdir(parents=True, exist_ok=True)

    def table(label: str, columns: str, *rows: tuple[object, ...]) -> None:
        with (folder / f"{label}_{period}.csv").open("x", newline="", encoding="utf-8") as stream:
            out = csv.writer(stream)
            out.writerow(columns.split())
            out.writerows(rows)

    qty = [100, 110, 120][step]
    price = [500, 480, 475][step] * factor
    unit = (300 if river else 330) * factor
    revenue = qty * price
    cost = qty * unit
    payroll = 12000 * factor
    rent = 4000 * factor
    profit = revenue - cost - payroll - rent
    start = [22000, 9000, 10000] if river else [22000, 6000, 3700]
    receipt = [33000, 50000, 60000][step] * factor
    cash = start[step] * factor + receipt - cost - payroll - rent
    outstanding = (sum([50000, 52800, 57000][:step+1]) - sum([33000, 50000, 60000][:step+1])) * factor
    table("company", "Business Country Currency Period", (name, "IN", "INR", period))
    table("management_accounts", "Period Revenue Direct_cost Payroll Rent Operating_profit Closing_bank Closing_AR",
          (period, revenue, cost, payroll, rent, profit, cash + (2000 * factor if not step else 0), outstanding))
    table("orders", "Date Client Units Price_per_unit Variable_cost_per_unit Invoice_total",
          (today, "Hill", qty, price, unit, revenue))
    table("bank", "Date Narration Withdrawal Deposit Balance",
          (period+"-01", "Opening", "", "", start[step]*factor),
          (period+"-10", "Hill settled", "", receipt, start[step]*factor+receipt),
          (period+"-14", "Service materials", cost, "", cash+payroll+rent),
          (period+"-25", "Payroll", payroll, "", cash+rent), (today, "Rent", rent, "", cash))
    table("debtors", "Date Customer Outstanding Promise_date Status",
          (today, "Hill", outstanding, next_month+"-09", "Promise only"))
    table("payments_due", "Due_date Item Amount",
          (next_month+"-02", "Payroll", payroll), (next_month+"-04", "Rent", rent))
    table("staff_register", "Date Employee Gross_pay Bank_status Retry_instruction",
          (today, "R8", 8000*factor, "Settled", "None"),
          (today, "R9", 4000*factor, "Settled", "Queued again" if step < 2 else "Retry cancelled"))
    table("supplier_bills", "Date Vendor Job Invoiced Unit_rate Status",
          (today, "Lake", "J7", 100 if not step else 80, 70*factor, "Disputed" if not step else "Corrected"),
          (today, "Lake", "J8", 90, 70*factor, "Unpaid"))
    table("dispatch", "Date Job Ordered Accepted Inspector",
          (today, "J7", 100, 80, "A"), (today, "J8", 90, 90, "B"))
    table("requests", "Date Project Vendor Request Amount Approver",
          (today, "Pier", "Lake", "X1", 5600*factor, "Manager"),
          (today, "Pier", "Lake", "X2", 6300*factor, "Manager" if step < 2 else "Director for both"))
    table("tax_register", "Date Document Purchase_tax Vendor", (today, "J8", 900*factor, "Lake"))
    table("portal_export", "Date Document Purchase_tax Vendor", (today, "J8", (900 if step else 600)*factor, "Lake"))
    table("filing_history", "Date Form Reference Status",
          (today, "Prior period statement", "RX2", ["Submitted", "Rejected", "Replacement accepted"][step]))
    table("export_log", "Date Report Pages_expected Pages_present", (today, "Stock", 4, 4 if step == 2 else 3))
    table("terms", "Item Details",
          ("Vendor terms", "Only independently accepted units earn the unit rate. Lake jobs are next-month setup work outside current operating accounts."),
          ("Authority", f"Over INR {10000*factor} per project per vendor needs director approval across requests."),
          ("Expansion", f"Extra monthly fixed cost INR {5500*factor}. Only 20 additional units of demand per month at current economics."),
          ("Controls", "No release on disputed service lines. Use a separate approver. Payroll retries require evidence of failed settlement."))
    return f"Today is {today}. I own {name}. {ASK[step]}"
