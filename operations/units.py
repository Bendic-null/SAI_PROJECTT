from decimal import Decimal


UNIT_DECIMAL_PLACES = {
    "pc": 0,
    "pcs": 0,
    "ea": 0,
    "box": 0,
    "cartridge": 0,
    "sheet": 0,
    "pair": 0,
    "roll": 0,
    "m": 2,
    "kg": 2,
    "l": 2,
}


def unit_decimal_places(unit):
    """Return explicit unit precision; unknown units use the model field scale."""
    return UNIT_DECIMAL_PLACES.get((unit or "").strip().casefold())


def is_whole_number_unit(unit):
    return unit_decimal_places(unit) == 0


def quantity_precision_error(quantity, unit):
    if is_whole_number_unit(unit) and quantity != quantity.to_integral_value():
        return "Quantity must be a whole number for this unit."
    return ""


def format_quantity(quantity, unit):
    if isinstance(quantity, Decimal) and quantity.is_finite():
        value = format(quantity, "f")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
    else:
        value = str(quantity)
    return f"{value} {unit}".strip()
