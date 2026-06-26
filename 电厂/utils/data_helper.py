import json, torch
import datasets
from manager import schema
from dataclasses import dataclass


@dataclass
class MultiModalDataCollator:

    def __call__(self, features):

        batch = {
            "event": torch.tensor(
                [f["event"] for f in features]
            ),

            "charger": torch.tensor(
                [f["charger"] for f in features]
            ),

            "station": torch.tensor(
                [f["station"] for f in features]
            ),

            "vehicle": torch.tensor(
                [f["vehicle"] for f in features]
            ),

            "carbon": torch.tensor(
                [f["carbon"] for f in features]
            )
        }

        return batch


class DataHelper:

    @staticmethod
    def load_kg_data(file_path):
        with open(file_path, 'r') as f:
            kg_data = json.load(f)
        return kg_data

    @staticmethod
    def prepare_data(kg):
        event_data = []
        charger_data = []
        station_data = []
        vechicle_data = []
        carbon_data = []

        for e_id, event in kg['Events'].items():
            e_id = int(e_id)
            # 提取event数据
            e_item = [
                float(event['attributes']['current_soc']),
                float(event['attributes']['target_soc']),
                float(event['attributes']['overstay_s']),
                int(event['attributes']['weather']),
                int(event['attributes']['workday']),
            ]
            event_data.append(e_item)
            # 提取charger数据
            rel_id = event['attributes']['src_relation_ids'][0]
            charger_id = kg['Relations'][str(rel_id)]['target_id']
            charger = kg['Entities'][str(charger_id)]
            c_item = [
                int(charger['attributes']['charger_type_code']),
                int(charger['attributes']['is_interference']),
                float(charger['attributes']['rated_power_kW']),
                float(charger['attributes']['current_A']),
                float(charger['attributes']['voltage_V']),
                float(charger['attributes']['tariff_CNY_per_kWh']),
            ]
            charger_data.append(c_item)
            # 提取station数据
            rel_id = None
            for idx in charger['attributes']['src_relation_ids']:
                rel = kg['Relations'][str(idx)]
                if rel['type'] == schema.RelationType.LOCATED_IN.name:
                    rel_id = idx
                    break
            station_id = kg['Relations'][str(rel_id)]['target_id']
            station = kg['Entities'][str(station_id)]
            s_item = [
                int(station['attributes']['location_code']),
                float(int(station['attributes']['available_ports'])/int(station['attributes']['num_port'])),
                float(station['attributes']['max_power_kW']),
            ]
            station_data.append(s_item)
            # 提取vehicle数据
            v_item = [float(event['attributes']['battery_capacity_kWh'])]
            vechicle_data.append(v_item)
            # 提取carbon数据
            carbon_item = [float(event['attributes']['carbon_cost']), float(event['attributes']['carbon_emission_kgCO2e'])]
            carbon_data.append(carbon_item)

        return {
            'event': torch.tensor(event_data, dtype=torch.float32),
            'charger': torch.tensor(charger_data, dtype=torch.float32),
            'station': torch.tensor(station_data, dtype=torch.float32),
            'vehicle': torch.tensor(vechicle_data, dtype=torch.float32),
            'carbon': torch.tensor(carbon_data, dtype=torch.float32)
        }

    
    @staticmethod
    def preprocess_data(data):
        # 处理event数据
        event_data = data['event']
        event_data[:, :2] /= 100.0  # soc归一化
        event_data[:, 2] = torch.log1p(event_data[:, 2])  # overstay_s取对数
        event_data[:, 2] /= torch.max(event_data[:, 2])  # overstay_s标准化
        # 处理charger数据
        charger_data = data['charger']
        charger_data[:, 2] /= torch.max(charger_data[:, 2])  # rated_power_kW归一化
        charger_data[:, 3] /= torch.max(charger_data[:, 3])  # current_A归一化
        charger_data[:, 4] /= torch.max(charger_data[:, 4])  # voltage_V归一化
        charger_data[:, 5] /= torch.max(charger_data[:, 5])  # tariff_CNY_per_kWh归一化
        # 处理station数据
        station_data = data['station']
        station_data[:, 2] /= torch.max(station_data[:, 2])  # max_power_kW归一化
        # 处理vehicle数据
        vehicle_data = data['vehicle']
        vehicle_data[:, 0] /= torch.max(vehicle_data[:, 0])  # battery_capacity_kWh归一化
        # 处理carbon数据
        carbon_data = data['carbon']
        carbon_data[:, 0] /= torch.max(carbon_data[:, 0])  # carbon_cost归一化
        carbon_data[:, 1] /= torch.max(carbon_data[:, 1])  # carbon_emission_kgCO2e归一化

        return data

    @staticmethod
    def to_dataset(data: dict):
        all_data =  datasets.Dataset.from_dict({
            'event': data['event'].tolist(),
            'charger': data['charger'].tolist(),
            'station': data['station'].tolist(),
            'vehicle': data['vehicle'].tolist(),
            'carbon': data['carbon'].tolist()
        })

        split = all_data.train_test_split(test_size=0.2, seed=42)
        train_dataset = split['train']
        tmp_dataset = split['test']

        split = tmp_dataset.train_test_split(test_size=0.5, seed=42)
        val_dataset = split['train']
        test_dataset = split['test']

        return {
            "train": train_dataset,
            "val": val_dataset,
            "test": test_dataset
        }