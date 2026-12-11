"""
The daily generation report, written the same way the plant team sends it to management on WhatsApp:

    ABT meter
    11655 - 11645 = 10 x 400
    = 4000 kWh
    Inverter Generation
    3994 kWh
    Plant availability :- 100%
    ...

Lines between *stars* show in bold in WhatsApp.
"""
from decimal import Decimal


def num(value):
    """11655.00 -> '11655', 4000.50 -> '4000.5', None -> '-'."""
    if value is None:
        return "-"
    d = Decimal(value).quantize(Decimal("0.01")).normalize()
    return f"{d:f}"


def meter_block(r):
    """Report lines for one reading. `r` must have gone through views.add_units (prev / diff / units)."""
    lines = [f"*{r.meter.name}*"]
    if r.prev is None:
        lines.append(f"Reading {num(r.reading)} (first reading, no previous to compare)")
    else:
        calc = f"{num(r.reading)} - {num(r.prev.reading)} = {num(r.diff)}"
        if r.multiplying_factor != 1:
            calc += f" x {num(r.multiplying_factor)}"
        lines += [calc, f"= *{num(r.units)} kWh*"]
        if r.days and r.days > 1:
            lines.append(f"(over {r.days} days, previous reading {r.prev.date:%d-%m-%Y})")
    lines += [
        "*Inverter Generation*",
        f"{num(r.inverter_generation)} kWh" if r.inverter_generation is not None else "Not entered",
        f"*Plant availability* :- {num(r.plant_availability)}%",
        f"*Grid availability* :- {num(r.grid_availability)}%",
        f"*Breakdown* :- {'Yes - ' + r.breakdown_details if r.breakdown else 'No'}",
        f"*Remarks* :- {r.remarks.strip() or '-'}",
    ]
    if not r.is_approved:
        lines.append(f"_({r.get_status_display()})_")
    return lines


def site_report(site, day, readings):
    """The full message for one site on one day."""
    lines = [f"*Solar Generation Report*", f"*{site.name}* - {day:%d-%m-%Y}", ""]
    for i, r in enumerate(readings):
        if i:
            lines.append("")
        lines += meter_block(r)
    if len(readings) > 1:
        abt = sum((r.units for r in readings if r.units is not None), Decimal(0))
        inv = sum((r.inverter_generation for r in readings if r.inverter_generation is not None), Decimal(0))
        lines += ["", f"*Total* :- {num(abt)} kWh (meter), {num(inv)} kWh (inverter)"]
    return "\n".join(lines)


def inverter_gap(r):
    """Inverter generation vs. meter kWh in % (e.g. 3994 vs 4000 -> -0.15), or None."""
    if r.inverter_generation is None or not r.units:
        return None
    return (r.inverter_generation - r.units) / r.units * 100
