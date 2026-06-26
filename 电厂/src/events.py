from manager import schema
from src.proto_class import Event

class ChargingEvent(Event):
    def __init__(
            self, 
            e_id, 
            weather: schema.WeatherType, 
            workday: schema.DayType, 
            is_holiday: schema.isHoliday, 
            battery_capacity_kWh: float,
            current_soc: float, 
            target_soc: float, 
            planned_stay_h: float, 
            actual_stay_h: float, 
            overstay_s: float, 
            energy_consumed_kwh: float, 
            carbon_emission_kgCO2e: float, 
            carbon_cost: float,  
            **kwargs
        ):

        super().__init__(
            e_id,
            e_type = schema.EventType.CHARGING,
            weather = weather.value,
            workday = workday.value,
            is_holiday = is_holiday.value,
            battery_capacity_kWh = battery_capacity_kWh,
            current_soc = current_soc,
            target_soc = target_soc,
            planned_stay_h = planned_stay_h,
            actual_stay_h = actual_stay_h,
            overstay_s = overstay_s,
            energy_consumed_kwh = energy_consumed_kwh,
            carbon_emission_kgCO2e = carbon_emission_kgCO2e,
            carbon_cost = carbon_cost,
            **kwargs
        )

    def validate(self):
        assert 0 <= self.current_soc <= 100, "current_soc must be between 0 and 100"
        assert 0 <= self.target_soc <= 100, "target_soc must be between 0 and 100"
        assert self.planned_stay_h >= 0, "planned_stay_h must be non-negative"
        assert self.actual_stay_h >= 0, "actual_stay_h must be non-negative"
        assert self.overstay_s >= 0, "overstay_s must be non-negative"
        assert self.energy_consumed_kwh >= 0, "energy_consumed_kwh must be non-negative"
        assert self.carbon_emission_kgCO2e >= 0, "carbon_emission_kgCO2e must be non-negative"
        assert self.carbon_cost >= 0, "carbon_cost must be non-negative"


class ParkingEvent(Event):
    def __init__(self, e_id, parking_grace_h, actual_stay_h, **kwargs):
        super().__init__(
            e_id,
            e_type = schema.EventType.PARKING,
            parking_grace_h = parking_grace_h,
            actual_stay_h = actual_stay_h,
            **kwargs
        )

    def validate(self):
        assert self.parking_grace_h >= 0, "parking_grace_h must be non-negative"
        assert self.actual_stay_h >= 0, "actual_stay_h must be non-negative"