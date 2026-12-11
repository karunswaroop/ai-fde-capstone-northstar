from northstar.toolbox import erp


def run(s, product_id):
    r = erp(s, "lookup_product", product_id=product_id)
    return {
        "product_id": r["product_id"], "name": r["product_name"], "product_class": r["product_class"],
        "band_c": [float(r["min_temp_c"]), float(r["max_temp_c"])],
        "max_cumulative_excursion_hours": float(r["max_cumulative_excursion_hours"]),
        "unit_price_usd": float(r["unit_price_usd"]), "is_controlled": r["is_controlled"] == "True",
        "regulatory_category": r["regulatory_category"], "handling_notes": r["handling_notes"],
    }
