from northstar.toolbox import erp


def run(s, sensor_log_id):
    r = erp(s, "lookup_sensor_log", sensor_log_id=sensor_log_id)
    return {
        "sensor_log_id": r["sensor_log_id"], "shipment_id": r["shipment_id"], "required_band_c": r["required_band_c"],
        "prior_lot_excursion_hours": r["prior_lot_excursion_hours"],
        "current_leg_excursion_hours": r["current_leg_excursion_hours"],
        "min_recorded_c": r["min_recorded_c"], "max_recorded_c": r["max_recorded_c"],
        "sensor_status": r["sensor_status"], "sample_readings_c": r["sample_readings_c"],
    }
