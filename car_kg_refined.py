# -*- coding: utf-8 -*-
import json
import math
import re
import hashlib
import uuid
from pathlib import Path
from collections import defaultdict

from tqdm import tqdm
import pandas as pd
import networkx as nx
import matplotlib.pyplot as plt

# 解决 matplotlib 中文显示问题
plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False

OPENEV_JSON = r"D:\Users\11318\Desktop\虚拟电网项目\code\mydownload\open-ev-data-v1.24.0.json"
DOE_XLSX = r"D:\Users\11318\Desktop\虚拟电网项目\code\mydownload\20250814 MY25 ICE,EV,PHEV For DOE R2public.xlsx"
OUTPUT_DIR = Path(r"D:\Users\11318\Desktop\虚拟电网项目\code\mydownload\kg_output")


# ============================================================
# 基础工具函数
# ============================================================
def ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def is_null(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    return False


def clean_text(v):
    if is_null(v):
        return None
    s = str(v).strip()
    s = re.sub(r"\s+", " ", s)
    return s if s else None


def norm_token(s):
    s = clean_text(s)
    if not s:
        return None
    s = s.lower().replace("&", "and")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or None


def normalize_model_text(s):
    s = clean_text(s)
    if not s:
        return ""

    s = s.lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[-_/]", " ", s)
    s = s.replace('"', " ").replace("'", " ")

    noise_words = [
        "wheel",
        "wheels",
        "tire",
        "tires",
        "front",
        "rear",
        "inch",
        "inches",
        "in",
    ]
    for w in noise_words:
        s = re.sub(rf"\b{re.escape(w)}\b", " ", s)

    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def token_overlap_score(a: str, b: str) -> float:
    a_tokens = set(a.split()) if a else set()
    b_tokens = set(b.split()) if b else set()
    if not a_tokens or not b_tokens:
        return 0.0
    inter = len(a_tokens & b_tokens)
    return inter / max(1, len(b_tokens))


def safe_float(v):
    if is_null(v):
        return None
    try:
        return float(v)
    except Exception:
        return None


def safe_int(v):
    if is_null(v):
        return None
    try:
        return int(float(v))
    except Exception:
        return None


def choose_first(*vals):
    for v in vals:
        if not is_null(v):
            return v
    return None


def make_hash_id(prefix: str, *parts) -> str:
    raw = "|".join("" if p is None else str(p) for p in parts)
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}:{digest}"


def stable_owner_uuid(model_id: str) -> str:
    """当前数据没有真实车主信息，因此用车型节点 ID 生成稳定的占位 UUID。"""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"owner:{model_id}"))


def detect_header_row(xlsx_path: str, sheet_name: str, search_rows: int = 12) -> int:
    preview = pd.read_excel(xlsx_path, sheet_name=sheet_name, header=None, nrows=search_rows)
    key_terms = {"model year", "model yr", "model", "mfr name", "carline", "verify mfr cd"}
    best_idx = 0
    best_score = -1
    for i in range(len(preview)):
        row = [clean_text(x) for x in preview.iloc[i].tolist()]
        row_low = {x.lower() for x in row if x}
        hit = len(row_low & key_terms)
        non_empty = sum(1 for x in row if x)
        score = hit * 100 + non_empty
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx


def read_excel_smart(xlsx_path: str, sheet_name: str) -> pd.DataFrame:
    header_row = detect_header_row(xlsx_path, sheet_name)
    df = pd.read_excel(xlsx_path, sheet_name=sheet_name, header=header_row)
    df = df.dropna(axis=1, how="all").dropna(axis=0, how="all")
    cols = []
    for i, c in enumerate(df.columns):
        cc = clean_text(c)
        cols.append(cc if cc else f"unnamed_{i}")
    df.columns = cols
    return df


# ============================================================
# 知识图谱构建器：严格使用精炼后的节点
# ============================================================
class KGBuilder:
    def __init__(self):
        self.nodes = {}
        self.edges = {}
        self.node_type_definition = [
            "车型",
            "厂商",
            "电池包",
            "充电能力",
            "连接器类型",
            "充电模式",
            "能耗与续航",
        ]
        self.edge_type_definition = ["具有", "兼容"]
        self.model_index = {}
        self.model_alias_lookup = []

    def add_node(self, node_id, node_type, properties):
        """
        注意：严格删除 name 字段。
        输出节点只包含 id、type、properties。
        """
        if node_type not in self.node_type_definition:
            return

        if node_id in self.nodes:
            old = self.nodes[node_id]["properties"]
            for k, v in properties.items():
                if k not in old or is_null(old[k]):
                    old[k] = v
            return

        self.nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "properties": properties,
        }

    def add_edge(self, edge_type, source, target, properties=None):
        if edge_type not in self.edge_type_definition:
            return
        if source not in self.nodes or target not in self.nodes:
            return

        key = (edge_type, source, target)
        if key not in self.edges:
            self.edges[key] = {
                "id": make_hash_id("e", edge_type, source, target),
                "type": edge_type,
                "source": source,
                "target": target,
                "properties": properties or {},
            }

    def register_model_index(self, year, make_norm, model_norm, node_id):
        if year is None or not make_norm or not model_norm:
            return
        self.model_index[(year, norm_token(make_norm), norm_token(model_norm))] = node_id

    def register_model_aliases(self, node_id, make_name, model_name, trim_name=None, variant_name=None):
        aliases = set()

        def add_alias(x):
            x = clean_text(x)
            if x:
                aliases.add(x)

        add_alias(model_name)
        add_alias(f"{make_name} {model_name}" if make_name and model_name else None)
        add_alias(f"{model_name} {trim_name}" if model_name and trim_name else None)
        add_alias(f"{make_name} {model_name} {trim_name}" if make_name and model_name and trim_name else None)
        add_alias(f"{model_name} {variant_name}" if model_name and variant_name else None)
        add_alias(f"{make_name} {model_name} {variant_name}" if make_name and model_name and variant_name else None)
        add_alias(f"{model_name} {trim_name} {variant_name}" if model_name and trim_name and variant_name else None)
        add_alias(
            f"{make_name} {model_name} {trim_name} {variant_name}"
            if make_name and model_name and trim_name and variant_name
            else None
        )

        normalized_aliases = []
        for alias in aliases:
            alias_norm = normalize_model_text(alias)
            if alias_norm:
                normalized_aliases.append(alias_norm)

        self.model_alias_lookup.append(
            {
                "node_id": node_id,
                "aliases": list(set(normalized_aliases)),
            }
        )

    def find_model_node(self, year, make, model_like):
        import difflib

        make_norm = norm_token(make)
        model_norm = norm_token(model_like)
        if not make_norm or not model_norm:
            return None

        search_year = year if year else 2025

        exact = self.model_index.get((search_year, make_norm, model_norm))
        if exact:
            return exact

        candidates = []
        for (yy, mk, md), node_id in self.model_index.items():
            if mk == make_norm:
                ratio = difflib.SequenceMatcher(None, model_norm, md).ratio()
                if model_norm in md or md in model_norm or ratio > 0.7:
                    year_diff = abs(yy - search_year)
                    score = ratio - (year_diff * 0.1)
                    candidates.append((score, len(md), node_id))

        if candidates:
            candidates.sort(reverse=True)
            return candidates[0][2]
        return None

    def find_model_node_by_fuzzy_model(self, model_text, min_score=0.78):
        import difflib

        query = normalize_model_text(model_text)
        if not query:
            return None

        best_node_id = None
        best_score = 0.0
        best_alias_len = 0

        for item in self.model_alias_lookup:
            node_id = item["node_id"]
            for alias in item["aliases"]:
                if not alias:
                    continue

                contain_score = 0.0
                if alias in query:
                    contain_score = 0.95
                elif query in alias:
                    contain_score = 0.90

                seq_score = difflib.SequenceMatcher(None, query, alias).ratio()
                overlap_score = token_overlap_score(query, alias)
                score = max(contain_score, 0.55 * seq_score + 0.45 * overlap_score)

                alias_len = len(alias)
                if score > best_score or (score == best_score and alias_len > best_alias_len):
                    best_score = score
                    best_alias_len = alias_len
                    best_node_id = node_id

        if best_score >= min_score:
            return best_node_id
        return None

    def to_json(self):
        # 最后再过滤一次，保证不会输出“位置/区域”“标准/政策”等被删除节点。
        allowed_nodes = {
            node_id: node for node_id, node in self.nodes.items() if node["type"] in self.node_type_definition
        }
        allowed_edges = [
            edge
            for edge in self.edges.values()
            if edge["type"] in self.edge_type_definition
            and edge["source"] in allowed_nodes
            and edge["target"] in allowed_nodes
        ]
        return {
            "graph_name": "car_domain_kg_refined_v0",
            "version": "0.2",
            "description": "严格按精炼节点构建的车域知识图谱：删除 name 字段、删除位置/区域与标准/政策节点、仅保留指定 properties。",
            "node_type_definition": self.node_type_definition,
            "edge_type_definition": self.edge_type_definition,
            "nodes": list(allowed_nodes.values()),
            "edges": allowed_edges,
        }


# ============================================================
# 数据读取
# ============================================================
def load_openev(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_doe_workbook(path):
    xls = pd.ExcelFile(path)
    return {sheet: read_excel_smart(path, sheet) for sheet in xls.sheet_names}


# ============================================================
# OpenEV：生成精炼节点
# ============================================================
def build_from_openev(builder, data):
    vehicles = data.get("vehicles", [])
    for v in tqdm(vehicles, desc="处理 OpenEV 数据", dynamic_ncols=True):
        make = v.get("make", {}) or {}
        model = v.get("model", {}) or {}
        trim = v.get("trim", {}) or {}
        variant = v.get("variant", {}) or {}
        battery = v.get("battery", {}) or {}
        charging = v.get("charging", {}) or {}
        ac = charging.get("ac", {}) or {}
        dc = charging.get("dc", {}) or {}
        body = v.get("body", {}) or {}
        weights = v.get("weights", {}) or {}
        perf = v.get("performance", {}) or {}
        powertrain = v.get("powertrain", {}) or {}

        make_slug = clean_text(make.get("slug")) or norm_token(make.get("name")) or "unknown_make"
        make_name = clean_text(make.get("name")) or make_slug
        model_slug = clean_text(model.get("slug")) or norm_token(model.get("name")) or "unknown_model"
        model_name = clean_text(model.get("name")) or model_slug
        year = safe_int(v.get("year"))
        trim_name = clean_text(trim.get("name"))
        variant_name = clean_text(variant.get("name"))

        # 1. 厂商节点：只保留“厂商名称”
        manufacturer_id = f"om:{make_slug}"
        builder.add_node(
            manufacturer_id,
            "厂商",
            {
                "厂商名称": make_name,
            },
        )

        # 2. 车型节点：只保留指定字段，并额外增加车主 uuid
        model_label = f"{make_name} {model_name}".lower()
        model_id = f"md:{norm_token(model_label)}"
        builder.add_node(
            model_id,
            "车型",
            {
                "品牌": make_name,
                "车型名称": model_name,
                "系统功率": safe_float(powertrain.get("system_power_kw")),
                "系统扭矩": safe_float(powertrain.get("system_torque_nm")),
                "整备质量": safe_float(weights.get("curb_weight_kg")),
                "风阻系数": safe_float(body.get("drag_coefficient_cd")),
                "百公里加速": safe_float(perf.get("acceleration_0_100_kmh_s")),
                "车主uuid": stable_owner_uuid(model_id),
            },
        )

        builder.register_model_index(year, make_name, model_name, model_id)
        builder.register_model_aliases(model_id, make_name, model_name, trim_name, variant_name)
        builder.add_edge("具有", model_id, manufacturer_id)

        # 3. 电池包节点：只保留指定字段
        if any(
            not is_null(battery.get(k))
            for k in [
                "chemistry",
                "pack_capacity_kwh_gross",
                "pack_capacity_kwh_net",
                "thermal_management",
                "heat_pump",
            ]
        ):
            chemistry = clean_text(battery.get("chemistry"))
            gross = safe_float(battery.get("pack_capacity_kwh_gross"))
            net = safe_float(battery.get("pack_capacity_kwh_net"))
            thermal = clean_text(battery.get("thermal_management"))
            heat_pump = battery.get("heat_pump")
            battery_id = make_hash_id("bt", chemistry, gross, net, thermal, heat_pump)
            builder.add_node(
                battery_id,
                "电池包",
                {
                    "电池化学类型": chemistry,
                    "电池总容量": gross,
                    "电池可用容量": net,
                    "热管理方式": thermal,
                    "是否有热泵": heat_pump,
                },
            )
            builder.add_edge("具有", model_id, battery_id)

        # 4. 充电能力节点：只保留指定字段
        cc_id = None
        has_ac = any(not is_null(ac.get(k)) for k in ["max_power_kw", "phases"])
        has_dc = any(not is_null(dc.get(k)) for k in ["max_power_kw", "architecture_voltage_class"])
        if has_ac or has_dc:
            ac_kw = safe_float(ac.get("max_power_kw"))
            ac_phases = safe_int(ac.get("phases"))
            dc_kw = safe_float(dc.get("max_power_kw"))
            arch = clean_text(dc.get("architecture_voltage_class"))
            cc_id = make_hash_id("cc", ac_kw, ac_phases, dc_kw, arch)
            builder.add_node(
                cc_id,
                "充电能力",
                {
                    "交流最大充电功率": ac_kw,
                    "交流充电相数": ac_phases,
                    "直流最大充电功率": dc_kw,
                    "电压平台": arch,
                },
            )
            builder.add_edge("具有", model_id, cc_id)

            # 5. 充电模式节点：只保留 AC or DC
            if not is_null(ac_kw):
                builder.add_node("cm:ac", "充电模式", {"充电模式": "AC"})
                builder.add_edge("具有", cc_id, "cm:ac")
            if not is_null(dc_kw):
                builder.add_node("cm:dc", "充电模式", {"充电模式": "DC"})
                builder.add_edge("具有", cc_id, "cm:dc")

        # 6. 连接器类型节点：只保留接口标准、接口类别
        for port in v.get("charge_ports", []) or []:
            connector = clean_text(port.get("connector"))
            kind = clean_text(port.get("kind"))
            if connector or kind:
                ct_id = make_hash_id("ct", connector, kind)
                builder.add_node(
                    ct_id,
                    "连接器类型",
                    {
                        "接口标准": connector,
                        "接口类别": kind,
                    },
                )
                if cc_id:
                    builder.add_edge("兼容", cc_id, ct_id)

        # 7. 能耗与续航节点：只保留测试工况、续航里程
        for rated in (v.get("range", {}) or {}).get("rated", []) or []:
            cycle = clean_text(rated.get("cycle"))
            range_km = safe_float(rated.get("range_km"))
            if cycle and not is_null(range_km):
                er_id = make_hash_id("er", model_id, cycle, range_km)
                builder.add_node(
                    er_id,
                    "能耗与续航",
                    {
                        "测试工况": cycle,
                        "续航里程": range_km,
                    },
                )
                builder.add_edge("具有", model_id, er_id)

        # 注意：严格删除“位置/区域”和“标准/政策”节点，因此不再处理 markets、cert_region、standard_policy 等字段。


# ============================================================
# DOE：只补充“能耗与续航”节点，且只保留测试工况、续航里程
# ============================================================
def infer_year_col(df):
    for c in ["Model Year", "Model Yr", "Model Year ", "Model Yr "]:
        if c in df.columns:
            return c
    return None


def miles_to_km(v):
    fv = safe_float(v)
    if is_null(fv):
        return None
    return round(fv * 1.60934, 3)


def extract_doe_range_km(row):
    # 优先使用综合续航，其次使用电动综合续航，再其次 PHEV 总续航。
    return choose_first(
        miles_to_km(row.get("Comb Range as shown on FE Label (miles)")),
        miles_to_km(row.get("Comb Range on Electricity as shown on FE Label (miles)")),
        miles_to_km(row.get("PHEV Total Driving Range (rounded to nearest 10 miles)DISTANCE")),
        miles_to_km(row.get("City Range (miles)")),
        miles_to_km(row.get("City Range on Electricity (miles)")),
    )


def build_from_doe(builder, doe_tables):
    for sheet_name, df in doe_tables.items():
        year_col = infer_year_col(df)
        for _, row in tqdm(df.iterrows(), total=len(df), desc=f"处理 DOE 数据 [{sheet_name}]", dynamic_ncols=True):
            year = safe_int(row.get(year_col)) if year_col else None
            year = year or 2025
            make = choose_first(row.get("Mfr Name"), row.get("Division"))
            carline = row.get("Carline")
            model_id = builder.find_model_node(year, make, carline)
            if not model_id:
                continue

            range_km = extract_doe_range_km(row)
            if is_null(range_km):
                continue

            # DOE/FuelEconomy 对应 EPA 口径，这里统一记为 epa。
            cycle = "epa"
            er_id = make_hash_id("er", model_id, cycle, range_km, "doe")
            builder.add_node(
                er_id,
                "能耗与续航",
                {
                    "测试工况": cycle,
                    "续航里程": range_km,
                },
            )
            builder.add_edge("具有", model_id, er_id)

        # 注意：严格不再从 DOE 中生成电池包、充电能力等非指定字段结构的节点。


# ============================================================
# 可视化
# ============================================================
NODE_COLORS = {
    "车型": "#80b1d3",
    "厂商": "#bebada",
    "电池包": "#fdb462",
    "充电能力": "#b3de69",
    "连接器类型": "#fccde5",
    "充电模式": "#d9d9d9",
    "能耗与续航": "#bc80bd",
}


def node_display_label(node):
    props = node.get("properties", {}) or {}
    for k in ["车型名称", "厂商名称", "电池化学类型", "接口标准", "充电模式", "测试工况"]:
        v = props.get(k)
        if not is_null(v):
            return str(v)
    return node.get("id", "")


def draw_full_graph(kg_json, out_path):
    G = nx.DiGraph()
    for n in kg_json["nodes"]:
        G.add_node(n["id"], node_type=n["type"], label=node_display_label(n))
    for e in kg_json["edges"]:
        G.add_edge(e["source"], e["target"], edge_type=e["type"])

    fig, ax = plt.subplots(figsize=(32, 21))
    ax.set_facecolor("#f7f8fb")

    type_to_nodes = defaultdict(list)
    for nid, attrs in G.nodes(data=True):
        type_to_nodes[attrs.get("node_type", "其他")].append(nid)

    sorted_types = sorted(type_to_nodes.keys(), key=lambda t: (-len(type_to_nodes[t]), t))
    if not sorted_types:
        ax.set_axis_off()
        fig.savefig(out_path, dpi=240, bbox_inches="tight")
        plt.close(fig)
        return

    outer_radius = 12.5
    centers = {}
    for idx, node_type in enumerate(sorted_types):
        angle = 2 * math.pi * idx / max(1, len(sorted_types))
        centers[node_type] = (outer_radius * math.cos(angle), outer_radius * math.sin(angle))

    pos = {}
    nodes_per_ring = 12
    uniform_node_size = 560
    for node_type in sorted_types:
        nids = type_to_nodes[node_type]
        center_x, center_y = centers[node_type]
        count = len(nids)
        cluster_radius = 1.1 + min(2.2, 0.18 * math.sqrt(count))
        for idx, nid in enumerate(nids):
            ring = idx // nodes_per_ring
            index_in_ring = idx % nodes_per_ring
            ring_capacity = min(nodes_per_ring, count - ring * nodes_per_ring)
            radius = cluster_radius + ring * 0.9
            angle = 2 * math.pi * index_in_ring / max(1, ring_capacity) + ring * 0.18
            pos[nid] = (center_x + radius * math.cos(angle), center_y + radius * math.sin(angle))

    nx.draw_networkx_edges(G, pos, ax=ax, edge_color="#54606a", alpha=0.18, arrows=False, width=2.4)

    for node_type in sorted_types:
        nids = type_to_nodes[node_type]
        nx.draw_networkx_nodes(
            G,
            pos,
            ax=ax,
            nodelist=nids,
            node_size=uniform_node_size,
            node_color=NODE_COLORS.get(node_type, "#999999"),
            alpha=0.98,
            linewidths=1.8,
            edgecolors="#333333",
            label=f"{node_type} ({len(nids)})",
        )

        center_x, center_y = centers[node_type]
        ax.text(
            center_x,
            center_y,
            f"{node_type}\n({len(nids)})",
            ha="center",
            va="center",
            fontsize=11,
            fontweight="bold",
            color="#23313f",
            bbox={
                "boxstyle": "round,pad=0.28",
                "fc": "white",
                "ec": NODE_COLORS.get(node_type, "#999999"),
                "lw": 1.4,
                "alpha": 0.95,
            },
            zorder=5,
        )

    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    x_pad = max(0.9, (max(xs) - min(xs)) * 0.04)
    y_pad = max(0.9, (max(ys) - min(ys)) * 0.04)
    ax.set_xlim(min(xs) - x_pad, max(xs) + x_pad)
    ax.set_ylim(min(ys) - y_pad, max(ys) + y_pad)
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title("汽车知识图谱 - 精炼节点关系图（按类型分组）", fontsize=18, pad=12)
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.01, 0.01),
        frameon=True,
        framealpha=0.92,
        title="节点类型",
        fontsize=9,
        title_fontsize=10,
    )
    fig.subplots_adjust(left=0.02, right=0.98, top=0.92, bottom=0.03)
    fig.savefig(out_path, dpi=240, bbox_inches="tight")
    plt.close(fig)


def draw_type_overview(kg_json, out_path):
    type_graph = nx.DiGraph()

    type_to_count = defaultdict(int)
    node_type_map = {}
    for n in kg_json["nodes"]:
        node_type = n["type"]
        type_to_count[node_type] += 1
        node_type_map[n["id"]] = node_type

    for ntype, count in type_to_count.items():
        label = f"{ntype}\n({count})"
        type_graph.add_node(ntype, label=label)

    pair_counts = defaultdict(int)
    for e in kg_json["edges"]:
        if e["source"] not in node_type_map or e["target"] not in node_type_map:
            continue
        src_type = node_type_map[e["source"]]
        tgt_type = node_type_map[e["target"]]
        pair_counts[(src_type, e["type"], tgt_type)] += 1

    for (src_type, edge_type, tgt_type), cnt in pair_counts.items():
        type_graph.add_edge(src_type, tgt_type, label=f"{edge_type} x {cnt}")

    plt.figure(figsize=(14, 10))
    pos = nx.spring_layout(type_graph, seed=42, k=1.2)

    node_colors = []
    labels = {}
    for node, data in type_graph.nodes(data=True):
        node_colors.append(NODE_COLORS.get(node, "#999999"))
        labels[node] = data["label"]

    nx.draw_networkx_nodes(type_graph, pos, node_size=1800, node_color=node_colors, alpha=0.9)
    nx.draw_networkx_labels(type_graph, pos, labels, font_size=11)
    nx.draw_networkx_edges(type_graph, pos, arrows=True, arrowsize=18, width=1.5, alpha=0.7)

    edge_labels = {(u, v): d["label"] for u, v, d in type_graph.edges(data=True)}
    nx.draw_networkx_edge_labels(type_graph, pos, edge_labels=edge_labels, font_size=9)

    plt.title("Car Knowledge Graph - Refined Type Overview", fontsize=16)
    plt.axis("off")
    plt.tight_layout()
    plt.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close()


# ============================================================
# 主程序
# ============================================================
def main(max_items=300):
    tqdm.write(f"--- 开始构建精炼知识图谱 (最大条目数={max_items}) ---")
    ensure_dir(OUTPUT_DIR)
    builder = KGBuilder()

    tqdm.write("加载 OpenEV 数据...")
    openev = load_openev(OPENEV_JSON)
    if openev and "vehicles" in openev:
        openev["vehicles"] = openev["vehicles"][0:max_items]

    tqdm.write("加载 DOE 表格数据...")
    doe_tables = load_doe_workbook(DOE_XLSX)
    if doe_tables:
        for k in doe_tables:
            doe_tables[k] = doe_tables[k].head(max_items)

    tqdm.write("解析并提取精炼节点与边...")
    build_from_openev(builder, openev)
    build_from_doe(builder, doe_tables)

    tqdm.write("生成图谱 JSON 数据...")
    kg_json = builder.to_json()

    json_path = OUTPUT_DIR / "car_kg_refined.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(kg_json, f, ensure_ascii=False, indent=2)

    tqdm.write("生成统计数据摘要...")
    summary = {
        "node_count": len(kg_json["nodes"]),
        "edge_count": len(kg_json["edges"]),
        "node_count_by_type": {
            k: int(v) for k, v in pd.Series([n["type"] for n in kg_json["nodes"]]).value_counts().items()
        },
        "edge_count_by_type": {
            k: int(v) for k, v in pd.Series([e["type"] for e in kg_json["edges"]]).value_counts().items()
        },
        "output_json": str(json_path),
    }
    with open(OUTPUT_DIR / "car_kg_refined_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    tqdm.write("绘制全节点关系图...")
    draw_full_graph(kg_json, OUTPUT_DIR / "car_kg_refined_full.png")

    tqdm.write("绘制节点类型概览图...")
    draw_type_overview(kg_json, OUTPUT_DIR / "car_kg_refined_type_overview.png")

    tqdm.write("=" * 40)
    tqdm.write(f"完成! 总节点数: {summary['node_count']} | 总关联边数: {summary['edge_count']}")
    tqdm.write(f"输出目录：{OUTPUT_DIR}")


if __name__ == "__main__":
    main()
