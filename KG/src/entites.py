from manager import schema
from src.proto_class import BaseEntity, State
from typing import Union


class Region(BaseEntity):
    # 区域实体
    def __init__(self, e_id, city, country, **kwargs):
        super().__init__(e_id, e_type=schema.EntityType.REGION.name, city=city, country=country, **kwargs)

    def validate(self):
        pass

    @classmethod
    def from_dict(cls, data):
        return cls(e_id=data.get("id"), **data.get("attributes", {}))


class GridNode(BaseEntity):
    # 电网节点实体
    def __init__(self, e_id, max_capacity_MW, voltage_level, carbon_factor, **kwargs):
        super().__init__(
            e_id,
            e_type=schema.GridEntityType.GRID_NODE.name,
            voltage_level=voltage_level,
            max_capacity_MW=max_capacity_MW,
            carbon_factor=carbon_factor,
            **kwargs
        )

    def validate(self):
        assert self.max_capacity_MW > 0, "max_capacity_MW must be positive"
        assert self.carbon_factor >= 0, "carbon_factor must be non-negative"

    @classmethod
    def from_dict(cls, data):
        return cls(e_id=data.get("id"), **data.get("attributes", {}))


class Station(BaseEntity):
    # 充电站实体
    def __init__(
        self, e_id, location: Union[str, schema.ChargerLocationType], num_port, available_ports, max_power_kW, **kwargs
    ):
        if isinstance(location, str):
            location = schema.ChargerLocationType[location]
        super().__init__(
            e_id,
            e_type=schema.GridEntityType.STATION.name,
            location=location.name,
            location_code=location.value,
            num_port=num_port,
            available_ports=available_ports,
            max_power_kW=max_power_kW,
            **kwargs
        )

    def validate(self):
        assert self.num_port > 0, "num_port must be positive"
        assert self.max_power_kW > 0, "max_power_kW must be positive"
        assert self.available_ports >= 0, "available_ports must be non-negative"
        assert self.available_ports <= self.num_port, "available_ports cannot exceed total ports"

    @classmethod
    def from_dict(cls, data):
        return cls(e_id=data.get("id"), **{k: v for k, v in data["attributes"].items() if k not in ["location_code"]})


class Charger(BaseEntity):
    # 充电桩实体
    def __init__(
        self,
        e_id,
        charger_type: Union[str, schema.ChargingType],
        rated_power_kW,
        voltage_class_V,
        is_occupied: bool,
        is_interference: bool,
        tariff_CNY_per_kWh,
        current_A,
        voltage_V,
        **kwargs
    ):
        if isinstance(charger_type, str):
            charger_type = schema.ChargingType[charger_type]
        super().__init__(
            e_id,
            e_type=schema.GridEntityType.CHARGER.name,
            charger_type=charger_type.name,
            charger_type_code=charger_type.value,
            rated_power_kW=rated_power_kW,
            voltage_class_V=voltage_class_V,
            is_occupied=is_occupied,
            is_interference=is_interference,
            tariff_CNY_per_kWh=tariff_CNY_per_kWh,
            current_A=current_A,
            voltage_V=voltage_V,
            **kwargs
        )

    def get_power(self):
        return self.current_A * self.voltage_V / 1000  # 转换为kW

    def validate(self):
        assert self.rated_power_kW >= 0, "rated_power_kW must be positive"
        assert self.voltage_class_V >= 0, "voltage_class_V must be positive"

    @classmethod
    def from_dict(cls, data):
        return cls(
            e_id=data.get("id"), **{k: v for k, v in data["attributes"].items() if k not in ["charger_type_code"]}
        )


# ================================
# 车网相关的实体
# ================================


class VehicleModel(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.VEHICLE_MODEL.name, **kwargs)


class Manufacturer(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.MANUFACTURER.name, **kwargs)


class BatteryPack(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.BATTERY_PACK.name, **kwargs)


class ChargeCapacity(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.CHARGE_CAPACITY.name, **kwargs)


class ConnectorType(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.CONNECTOR_TYPE.name, **kwargs)


class ChargeMode(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.CHARGE_MODE.name, **kwargs)


class EnergyRange(BaseEntity):
    def __init__(self, e_id, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.ENERGY_RANGE.name, **kwargs)


class VehicleModel(BaseEntity):
    def __init__(self, e_id, name, year=None, make=None, model=None, trim=None, **kwargs):
        super().__init__(
            e_id,
            e_type=schema.CarEntityType.VEHICLE_MODEL.name,
            name=name,
            year=year,
            make=make,
            model=model,
            trim=trim,
            **kwargs
        )

    def validate(self):
        pass


class Manufacturer(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.MANUFACTURER.name, name=name, **kwargs)

    def validate(self):
        pass


class BatteryPack(BaseEntity):
    def __init__(self, e_id, name, usable_kwh=None, full_kwh=None, **kwargs):
        super().__init__(
            e_id,
            e_type=schema.CarEntityType.BATTERY_PACK.name,
            name=name,
            usable_kwh=usable_kwh,
            full_kwh=full_kwh,
            **kwargs
        )

    def validate(self):
        pass


class ChargeCapacity(BaseEntity):
    def __init__(self, e_id, name, max_power_kw=None, **kwargs):
        super().__init__(
            e_id, e_type=schema.CarEntityType.CHARGE_CAPACITY.name, name=name, max_power_kw=max_power_kw, **kwargs
        )

    def validate(self):
        pass


class ConnectorType(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.CONNECTOR_TYPE.name, name=name, **kwargs)

    def validate(self):
        pass


class ChargeMode(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.CHARGE_MODE.name, name=name, **kwargs)

    def validate(self):
        pass


class SwapCapacity(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.SWAP_CAPACITY.name, name=name, **kwargs)

    def validate(self):
        pass


class EnergyRange(BaseEntity):
    def __init__(self, e_id, name, range_mi=None, efficiency_wh_mi=None, **kwargs):
        super().__init__(
            e_id,
            e_type=schema.CarEntityType.ENERGY_RANGE.name,
            name=name,
            range_mi=range_mi,
            efficiency_wh_mi=efficiency_wh_mi,
            **kwargs
        )

    def validate(self):
        pass


class Flexibility(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.FLEXIBILITY.name, name=name, **kwargs)

    def validate(self):
        pass


class StateObservation(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.STATE_OBSERVATION.name, name=name, **kwargs)

    def validate(self):
        pass


class StandardPolicy(BaseEntity):
    def __init__(self, e_id, name, **kwargs):
        super().__init__(e_id, e_type=schema.CarEntityType.STANDARD_POLICY.name, name=name, **kwargs)

    def validate(self):
        pass
