from enum import Enum

KG_TEMPLATE = {
    "RelationType": [],
    "Entities": {},
    "Events": {},
    "Relations": {},
}


# 定义通用实体
class EntityType(Enum):
    REGION = 0
    STATE = 1
    WEATHER = 2
    DAYTYPE = 3


class WeatherType(Enum):
    SUNNY = 0
    CLOUDY = 1
    RAINY = 2
    BAD = 3


class DayType(Enum):
    WORKDAY = 0
    WEEKEND = 1


class isHoliday(Enum):
    HOLIDAY = 1
    NON_HOLIDAY = 0


# 定义关系
class RelationType(Enum):
    LOCATED_IN = 0
    HAS_STATE = 1
    BELONGS_TO = 2
    CHARGE_AT = 3
    OCCURS_AT = 4
    UNDER_WEATHER = 5
    HAS_DAYTYPE = 6
    HAS_PARKING = 7
    AFFECTED_BY = 8
    OCCUPIES = 9
    APPLY_TO = 10
    AFFECTED_BY = 11


# 定义事件类型
class EventType(Enum):
    CHARGING = 0
    PARKING = 1
    INTERFERENCE = 2
    OTHER = 3


# 电网相关的实体和类型


class GridEntityType(Enum):
    GRID_NODE = 0
    STATION = 1
    CHARGER = 2


class ChargingType(Enum):
    SUPERFAST = 0
    FAST = 1
    SLOW = 2


class ChargerLocationType(Enum):
    HIGHWAY = 0
    RESIDENTIAL = 1
    COMMERCIAL = 2
    OFFICE = 3


# 车网相关的实体和类型
class CarEntityType(Enum):
    VEHICLE_MODEL = 0
    MANUFACTURER = 1
    BATTERY_PACK = 2
    CHARGE_CAPACITY = 3
    CONNECTOR_TYPE = 4
    CHARGE_MODE = 5
    ENERGY_RANGE = 6


class CarRelationType(Enum):
    HAS_ATTRIBUTE = 100
    COMPATIBLE_WITH = 101


# 碳网相关的实体和类型
