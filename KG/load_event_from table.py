import json, csv, random
import src
from manager import schema, kg_id
from src import events
from src.proto_class import Relation
from src.entites import Charger, Station

with open("./data/EV_Dataset_Residential.csv", "r", encoding="utf-8") as f:
    reader = csv.DictReader(f)

    kg_data = json.load(open("./grid_kg.json", "r", encoding="utf-8"))
    process_list = ['Entities', 'Relations', 'Events']
    for key in process_list:
        kg_data[key] = {int(k): v for k, v in kg_data[key].items()}

    id_gen = kg_id.KGIDManager.load_from_path('kg_id_stats.json')

    # 创新一个station,表示这些充电事件都发生在这个station里
    station_idx_list = []
    for key, value in id_gen.int2str.items():
        if value.startswith('Station'):
            station_idx_list.append(key)
    for s_key in station_idx_list:
        if kg_data["Entities"][s_key]["attributes"]["location"] == 'RESIDENTIAL':
            station = Station.from_dict(kg_data["Entities"][s_key])
            station_id = station.id
            s_id = id_gen.to_int(station_id)

    # 提取所有可用的车辆模型，用于随机关联
    vehicle_model_ids = [k for k, v in id_gen.int2str.items() if v.startswith("VehicleModel")]
    # 如果还没有导入真实车辆，则初始化一个虚拟车辆进行占位
    if not vehicle_model_ids:
        dummy_v_id = id_gen.gen_entity_id(prefix="VehicleModel")
        v_int_id = id_gen.to_int(dummy_v_id)
        from src.entites import VehicleModel

        kg_data["Entities"][v_int_id] = VehicleModel(e_id=dummy_v_id, name="Default Simulation Vehicle").to_dict()
        vehicle_model_ids.append(v_int_id)
    
    episode_id = None
    for row in reader:
        if episode_id != row["Episode_ID"]:
            episode_id = row["Episode_ID"]
            cur_time = row["TimeOfDay_s"]
            charger_id = None
            charging_event = None
            parking_event = None
        elif float(row["TimeOfDay_s"]) < float(cur_time) + 60:
            cur_time = row["TimeOfDay_s"]
        else:            
            continue

        # 创建charger实体
        if charger_id is None:
            charger_id = id_gen.gen_entity_id(prefix='Charger')
            charger = Charger(
                e_id = charger_id,
                charger_type = schema.ChargingType.FAST,
                rated_power_kW = int(row['Rated_Power_kW']),
                is_occupied = False,
                is_interference = False,
                tariff_CNY_per_kWh = float(row['Tariff_CNY_per_kWh']),
                current_A =  float(row['Current_A']),
                voltage_V = float(row['Voltage_V']),                
                voltage_class_V = float(row['Charger_Voltage_Class_V']),                
            )
            c_id = id_gen.to_int(charger_id)
            kg_data['Entities'][c_id] = charger.to_dict()
            # 创建关系
            rel_id = id_gen.gen_relation_id(source=charger_id, target=station_id, rel_type=schema.RelationType.LOCATED_IN.name)
            c_relation = Relation(
                r_id = rel_id,
                r_type = schema.RelationType.LOCATED_IN,
                source_id = c_id,
                target_id = s_id,
            )
            kg_data['Relations'][id_gen.to_int(rel_id)] = c_relation.to_dict()
            kg_data['Entities'][c_id]['attributes']['src_relation_ids'].append(id_gen.to_int(rel_id))
            kg_data['Entities'][s_id]['attributes']['tar_relation_ids'].append(id_gen.to_int(rel_id))

        # 创建充电event
        if charging_event is None:
            ce_id = id_gen.gen_entity_id(prefix='ChargingEvent')
            charging_event = events.ChargingEvent(
                e_id = ce_id,
                weather = schema.WeatherType(int(row['Weather_Code'])-1),
                workday = schema.DayType(int(row["DayType_Code"])-1),
                is_holiday = schema.isHoliday(int(row["Holiday_Flag"])),
                battery_capacity_kWh = float(row['Battery_Capacity_kWh']),
                current_soc = float(row['SOC_percent']),
                target_soc = float(row['Target_SOC_percent']),
                planned_stay_h = float(row['Planned_Stay_h']),
                actual_stay_h = float(row['Actual_Stay_h']),
                overstay_s = float(row['Overstay_s']),   
                energy_consumed_kwh = 0,
                carbon_emission_kgCO2e = 0,
                carbon_cost = 0,             
            )
            kg_data['Events'][id_gen.to_int(ce_id)] = charging_event.to_dict()

            rel_id = id_gen.gen_relation_id(source=ce_id, target=charger_id, rel_type=schema.RelationType.OCCURS_AT.name)
            c_relation = Relation(
                r_id = rel_id,
                r_type = schema.RelationType.OCCURS_AT,
                source_id = id_gen.to_int(ce_id),
                target_id = c_id
            )
            kg_data['Relations'][id_gen.to_int(rel_id)] = c_relation.to_dict()

            kg_data['Events'][id_gen.to_int(ce_id)]['attributes']['src_relation_ids'].append(id_gen.to_int(rel_id))
            kg_data['Entities'][c_id]['attributes']['tar_relation_ids'].append(id_gen.to_int(rel_id))

            # 新增：将当前充电事件关联到某一辆随机选择的车上 (复用 APPLY_TO)
            target_car_int_id = random.choice(vehicle_model_ids)
            target_car_str_id = id_gen.to_str(target_car_int_id)

            rel_id_car = id_gen.gen_relation_id(
                source=ce_id, target=target_car_str_id, rel_type=schema.RelationType.APPLY_TO.name
            )
            car_relation = Relation(
                r_id=rel_id_car,
                r_type=schema.RelationType.APPLY_TO,
                source_id=id_gen.to_int(ce_id),
                target_id=target_car_int_id,
            )
            kg_data["Relations"][id_gen.to_int(rel_id_car)] = car_relation.to_dict()

            kg_data["Entities"][id_gen.to_int(ce_id)]["attributes"].setdefault("src_relation_ids", []).append(
                id_gen.to_int(rel_id_car)
            )
            kg_data["Entities"][target_car_int_id]["attributes"].setdefault("tar_relation_ids", []).append(
                id_gen.to_int(rel_id_car)
            )
        
        else:
            charging_event.current_soc = row['SOC_percent']
            charging_event.target_soc = row['Target_SOC_percent']
            charging_event.actual_stay_h = row['Actual_Stay_h']
            charging_event.overstay_s = row['Overstay_s']
            kg_data['Events'][id_gen.to_int(ce_id)] = charging_event.to_dict()


        # 创建停车event
        if parking_event is None:
            pe_id = id_gen.gen_entity_id(prefix='ParkingEvent')
            parking_event = src.events.ParkingEvent(
                e_id = pe_id,
                parking_grace_h = float(row['Parking_Grace_h']),
                actual_stay_h = float(row['Actual_Stay_h'])
            )
            kg_data['Entities'][id_gen.to_int(pe_id)] = parking_event.to_dict()

            rel_id = id_gen.gen_relation_id(source=pe_id, target=charger_id, rel_type=schema.RelationType.OCCURS_AT)
            p_relation = Relation(
                r_id = f'{episode_id}_{row["TimeOfDay_s"]}',
                r_type = schema.RelationType.OCCURS_AT,
                source_id = id_gen.to_int(pe_id),
                target_id = c_id
            )
            kg_data['Entities'][id_gen.to_int(pe_id)]['attributes']['src_relation_ids'].append(id_gen.to_int(rel_id))
            kg_data['Entities'][c_id]['attributes']['tar_relation_ids'].append(id_gen.to_int(rel_id))

            # 新增：停车事件也关联到之前的随机车上
            rel_id_park_car = id_gen.gen_relation_id(
                source=pe_id, target=target_car_str_id, rel_type=schema.RelationType.APPLY_TO.name
            )
            park_car_relation = Relation(
                r_id=rel_id_park_car,
                r_type=schema.RelationType.APPLY_TO,
                source_id=id_gen.to_int(pe_id),
                target_id=target_car_int_id,
            )
            kg_data["Relations"][id_gen.to_int(rel_id_park_car)] = park_car_relation.to_dict()
            kg_data["Entities"][id_gen.to_int(pe_id)]["attributes"].setdefault("src_relation_ids", []).append(
                id_gen.to_int(rel_id_park_car)
            )
            kg_data["Entities"][target_car_int_id]["attributes"].setdefault("tar_relation_ids", []).append(
                id_gen.to_int(rel_id_park_car)
            )

    # 保存kg_data
    with open("./grid_kg.json", "w", encoding="utf-8") as f:
        json.dump(kg_data, f, ensure_ascii=False, indent=4)
    
    
    id_gen.save_to_path('kg_id_stats.json')