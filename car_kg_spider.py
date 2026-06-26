#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Public-data crawler and organizer for a 16-node car-domain knowledge graph.

What this script does on every run
----------------------------------
1) Re-download public source files/pages/APIs into ./data/raw
2) Normalize the downloaded information into node-oriented JSON files under ./data/structured/nodes
3) Emit a knowledge-graph structure JSON under ./data/kg/graph.json
4) Emit a source manifest under ./data/manifest.json

Notes
-----
- This script only uses sources that are public and practically accessible.
- Some dynamic nodes do not have stable no-auth public datasets. For those nodes,
  the script records a transparent placeholder plus provenance.
- Open Charge Map live API requires an API key. If OCM_API_KEY is not set, the
  script still saves the public API documentation page and marks the live call skipped.
- NREL alt-fuel-stations API works with DEMO_KEY for light sampling.
- OpenEV Data quick-start recommends downloading the latest release assets. This
  script calls the GitHub releases API and downloads available assets when possible,
  with a fallback to the repository archive.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import re
import shutil
import sys
import time
import zipfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0 Safari/537.36 car-kg-scraper/2.0"
)
TIMEOUT = 90
SLEEP_SECS = 0.5
MAX_SAMPLE_ROWS = 200

NODE_TYPES = [
    "车辆类型",
    "车型",
    "车辆实例",
    "厂商",
    "电池包",
    "充电能力",
    "连接器类型",
    "充电模式",
    "换电能力",
    "能耗与续航",
    "车端灵活性能力",
    "车载状态观测",
    "充电会话",
    "行程/驻车事件",
    "位置/区域",
    "标准/政策",
]

EDGE_TYPES = ["属于", "具有", "兼容", "产生", "发生于", "受约束于"]

NODE_DIRS = {
    "车辆类型": "vehicletype",
    "车型": "model",
    "车辆实例": "vehicle",
    "厂商": "oem",
    "电池包": "battery",
    "充电能力": "chargecap",
    "连接器类型": "connector",
    "充电模式": "chargemode",
    "换电能力": "swapcap",
    "能耗与续航": "efficiency_range",
    "车端灵活性能力": "flexibility",
    "车载状态观测": "observation",
    "充电会话": "charging_session",
    "行程/驻车事件": "trip_park",
    "位置/区域": "location",
    "标准/政策": "policy",
}

SOURCE_LINKS = {
    "车辆类型": [
        "https://afdc.energy.gov/vehicles/electric",
        "https://afdc.energy.gov/laws/12660",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
    ],
    "车型": [
        "https://open-ev-data.github.io/0.1.x/",
        "https://open-ev-data.github.io/0.1.x/getting-started/quick-start/",
        "https://github.com/open-ev-data/open-ev-data-dataset/",
        "https://api.open-ev-data.org/v1/vehicles?make=tesla",
        "https://api.open-ev-data.org/v1/makes",
        "https://www.fueleconomy.gov/feg/download.shtml",
        "https://www.fueleconomy.gov/feg/epadata/vehicles.csv.zip",
        "https://www.fueleconomy.gov/feg/ws/index.shtml",
        "https://www.fueleconomy.gov/ws/rest/vehicle/menu/year",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
        "https://vpic.nhtsa.dot.gov/api/",
        "https://vpic.nhtsa.dot.gov/api/vehicles/getallmakes?format=json",
        "https://vpic.nhtsa.dot.gov/api/vehicles/GetModelsForMake/tesla?format=json",
    ],
    "车辆实例": [
        "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/5UXWX7C5*BA?format=json&modelyear=2011",
        "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/",
        "https://labs.shevdc.com/home",
        "https://labs.shevdc.com/workBench",
    ],
    "厂商": [
        "https://vpic.nhtsa.dot.gov/api/vehicles/getallmakes?format=json",
        "https://vpic.nhtsa.dot.gov/api/vehicles/GetModelsForMake/tesla?format=json",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
    ],
    "电池包": [
        "https://open-ev-data.github.io/0.1.x/documentation/dataset/schema/",
        "https://github.com/open-ev-data/open-ev-data-dataset/",
        "https://www.fueleconomy.gov/feg/epadata/vehicles.csv.zip",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
    ],
    "充电能力": [
        "https://open-ev-data.github.io/0.1.x/documentation/dataset/schema/",
        "https://api.open-ev-data.org/v1/vehicles?min_range_km=500",
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A456919C33E2C9041B843AB3D36AB67",
        "https://www.miit.gov.cn/xwdt/gxdt/sjdt/art/2023/art_7b696012ab0a4d2bb506a0bc6358385b.html",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
    ],
    "连接器类型": [
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A456919C33E2C9041B843AB3D36AB67",
        "https://www.miit.gov.cn/xwdt/gxdt/sjdt/art/2023/art_7b696012ab0a4d2bb506a0bc6358385b.html",
        "https://api.open-ev-data.org/v1/vehicles/tesla/model_3/2024",
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.json?api_key=DEMO_KEY&fuel_type=ELEC&limit=2",
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.csv?api_key=DEMO_KEY&fuel_type=ELEC&limit=2",
        "https://www.openchargemap.org/develop/api",
    ],
    "充电模式": [
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A456919C33E2C9041B843AB3D36AB67",
        "https://afdc.energy.gov/vehicles/electric",
        "https://www.utwente.nl/en/eemcs/fois2024/resources/papers/ruiz-et-al-a-battery-electric-vehicle-charging-infrastructure-ontology-for-interdisciplinary-research.pdf",
        "https://api.open-ev-data.org/v1/vehicles/byd/seal/2024",
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.json?api_key=DEMO_KEY&fuel_type=ELEC&limit=2",
        "https://www.openchargemap.org/develop/api",
    ],
    "换电能力": [
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7F8FEA35CAE388B191FB39D5A4951B00",
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=2DF9DC31CDD2108CE3E1794825FF05AF",
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
        "https://wap.miit.gov.cn/zwgk/zcwj/wjfb/gg/art/2024/art_68ef9b0e6cba498e8145386dfd646dcd.html",
    ],
    "能耗与续航": [
        "https://www.fueleconomy.gov/feg/download.shtml",
        "https://www.fueleconomy.gov/feg/epadata/vehicles.csv.zip",
        "https://www.fueleconomy.gov/feg/epadata/Readme.txt",
        "https://www.fueleconomy.gov/feg/ws/index.shtml",
        "https://www.fueleconomy.gov/feg/powerSearch.jsp",
        "https://open-ev-data.github.io/0.1.x/getting-started/quick-start/",
        "https://api.open-ev-data.org/v1/vehicles?min_range_km=500",
        "https://github.com/open-ev-data/open-ev-data-dataset/",
    ],
    "车端灵活性能力": [
        "https://open-ev-data.github.io/0.1.x/",
        "https://open-ev-data.github.io/0.1.x/getting-started/quick-start/",
        "https://api.open-ev-data.org/v1/vehicles/tesla/model_3/2024",
        "https://github.com/open-ev-data/open-ev-data-dataset/",
        "https://www.utwente.nl/en/eemcs/fois2024/resources/papers/ruiz-et-al-a-battery-electric-vehicle-charging-infrastructure-ontology-for-interdisciplinary-research.pdf",
    ],
    "车载状态观测": [
        "https://labs.shevdc.com/workBench",
        "https://labs.shevdc.com/home",
        "https://labs.shevdc.com/datasets/view?dataSetCode=1956247506283134976",
    ],
    "充电会话": [
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.json?api_key=DEMO_KEY&fuel_type=ELEC",
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.csv?api_key=DEMO_KEY&fuel_type=ELEC",
        "https://afdc.energy.gov/data_download",
        "https://www.openchargemap.org/develop/api",
        "https://labs.shevdc.com/workBench",
        "https://labs.shevdc.com/home",
    ],
    "行程/驻车事件": [
        "https://labs.shevdc.com/workBench",
        "https://labs.shevdc.com/home",
        "https://labs.shevdc.com/datasets/view?dataSetCode=1956247506283134976",
        "https://developer.nrel.gov/docs/transportation/evi-pro-lite-v1/spec.yml",
    ],
    "位置/区域": [
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.json?api_key=DEMO_KEY&fuel_type=ELEC",
        "https://developer.nrel.gov/api/alt-fuel-stations/v1.csv?api_key=DEMO_KEY&fuel_type=ELEC",
        "https://afdc.energy.gov/stations/",
        "https://afdc.energy.gov/data_download",
        "https://www.openchargemap.org/develop/api",
    ],
    "标准/政策": [
        "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html",
        "https://wap.miit.gov.cn/zwgk/zcwj/wjfb/gg/art/2024/art_68ef9b0e6cba498e8145386dfd646dcd.html",
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A456919C33E2C9041B843AB3D36AB67",
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7F8FEA35CAE388B191FB39D5A4951B00",
        "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=2DF9DC31CDD2108CE3E1794825FF05AF",
        "https://afdc.energy.gov/laws/12660",
        "https://afdc.energy.gov/vehicles/electric",
    ],
}


@dataclass
class DownloadRecord:
    source_group: str
    url: str
    status: str
    saved_to: Optional[str]
    detail: str


class Fetcher:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        resp = self.session.get(url, timeout=TIMEOUT, **kwargs)
        resp.raise_for_status()
        return resp

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.get(url, **kwargs).json()


# ---------- helpers ----------
def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, data: Any) -> None:
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def write_text(path: Path, text: str) -> None:
    ensure_dir(path.parent)
    path.write_text(text, encoding="utf-8")


def save_html_bundle(out_dir: Path, url: str, html: str, title_hint: str) -> None:
    ensure_dir(out_dir)
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else title_hint
    meta = {"url": url, "title": title, "saved_at_unix": int(time.time())}
    write_text(out_dir / f"{title_hint}.html", html)
    write_json(out_dir / f"{title_hint}.meta.json", meta)
    write_json(out_dir / f"{title_hint}.links.json", extract_links(html, url))
    tables = html_table_extract(html)
    if tables:
        write_json(out_dir / f"{title_hint}.tables.json", tables)


def extract_links(html: str, base_url: str) -> List[Dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"])
        text = a.get_text(" ", strip=True)
        items.append({"text": text, "href": href})
    return items


def html_table_extract(html: str) -> List[List[str]]:
    soup = BeautifulSoup(html, "html.parser")
    tables: List[List[str]] = []
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            tables.append(rows)
    return tables


def download_binary(fetcher: Fetcher, url: str, out_path: Path, headers: Optional[Dict[str, str]] = None) -> None:
    ensure_dir(out_path.parent)
    with fetcher.get(url, stream=True, headers=headers or {}) as resp:
        with out_path.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)


def save_csv_preview(csv_bytes: bytes, out_dir: Path, basename: str, max_rows: int = MAX_SAMPLE_ROWS) -> None:
    ensure_dir(out_dir)
    text = csv_bytes.decode("utf-8", errors="replace")
    lines = text.splitlines()
    write_text(out_dir / f"{basename}.preview.csv", "\n".join(lines[: max_rows + 1]))
    reader = csv.DictReader(io.StringIO(text))
    sample = []
    for idx, row in enumerate(reader):
        sample.append(row)
        if idx + 1 >= max_rows:
            break
    write_json(out_dir / f"{basename}.sample.json", sample)


def save_json_response(path: Path, data: Any) -> None:
    write_json(path, data)


# ---------- fetchers ----------
def fetch_miit(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    url = "https://wap.miit.gov.cn/jgsj/zbys/wjfb/art/2025/art_9ea07506960d48fb92f171b14c88ba5b.html"
    html = fetcher.get(url).text
    save_html_bundle(out_dir, url, html, "miit_announcement")
    records.append(DownloadRecord("miit", url, "ok", str(out_dir / "miit_announcement.html"), "Saved MIIT page"))

    extra_page = "https://wap.miit.gov.cn/zwgk/zcwj/wjfb/gg/art/2024/art_68ef9b0e6cba498e8145386dfd646dcd.html"
    try:
        html2 = fetcher.get(extra_page).text
        save_html_bundle(out_dir, extra_page, html2, "miit_policy_2024")
        records.append(
            DownloadRecord("miit", extra_page, "ok", str(out_dir / "miit_policy_2024.html"), "Saved MIIT policy page")
        )
    except Exception as exc:
        records.append(DownloadRecord("miit", extra_page, "error", None, f"Failed MIIT policy page: {exc}"))

    attachment_urls = [
        "https://wap.miit.gov.cn/cms_files/filemanager/1226211233/attach/20252/54f2f555c5a648e6b5ebb73c11d43c4e.doc",
        "https://wap.miit.gov.cn/cms_files/filemanager/1226211233/attach/20253/0dfd9ad348a541d88d040f9ac3c42b6f.doc",
        "https://wap.miit.gov.cn/cms_files/filemanager/1226211233/attach/20252/e4db44b95f924c4d94b9d5ccd4e5f4e8.doc",
    ]
    for i, att in enumerate(attachment_urls, 1):
        p = out_dir / f"attachment_{i}.doc"
        try:
            download_binary(fetcher, att, p)
            records.append(DownloadRecord("miit", att, "ok", str(p), "Downloaded MIIT attachment"))
        except Exception as exc:
            records.append(DownloadRecord("miit", att, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


def fetch_fueleconomy(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    page = "https://www.fueleconomy.gov/feg/download.shtml"
    html = fetcher.get(page).text
    save_html_bundle(out_dir, page, html, "download_page")
    records.append(
        DownloadRecord("fueleconomy", page, "ok", str(out_dir / "download_page.html"), "Saved FuelEconomy page")
    )

    readme_url = "https://www.fueleconomy.gov/feg/epadata/Readme.txt"
    try:
        txt = fetcher.get(readme_url).text
        write_text(out_dir / "Readme.txt", txt)
        records.append(
            DownloadRecord("fueleconomy", readme_url, "ok", str(out_dir / "Readme.txt"), "Downloaded Readme.txt")
        )
    except Exception as exc:
        records.append(DownloadRecord("fueleconomy", readme_url, "error", None, str(exc)))

    zip_url = "https://www.fueleconomy.gov/feg/epadata/vehicles.csv.zip"
    zip_path = out_dir / "vehicles.csv.zip"
    try:
        download_binary(fetcher, zip_url, zip_path)
        records.append(DownloadRecord("fueleconomy", zip_url, "ok", str(zip_path), "Downloaded vehicles.zip"))
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(out_dir / "unzipped")
            write_json(out_dir / "zip_contents.json", zf.namelist())
            if "vehicles.csv" in zf.namelist():
                save_csv_preview(zf.read("vehicles.csv"), out_dir, "vehicles")
    except Exception as exc:
        records.append(DownloadRecord("fueleconomy", zip_url, "error", None, str(exc)))

    ws_index = "https://www.fueleconomy.gov/feg/ws/index.shtml"
    try:
        ws_html = fetcher.get(ws_index).text
        save_html_bundle(out_dir, ws_index, ws_html, "ws_index")
        records.append(
            DownloadRecord("fueleconomy", ws_index, "ok", str(out_dir / "ws_index.html"), "Saved web services page")
        )
    except Exception as exc:
        records.append(DownloadRecord("fueleconomy", ws_index, "error", None, str(exc)))

    menu_year = "https://www.fueleconomy.gov/ws/rest/vehicle/menu/year"
    try:
        xml = fetcher.get(menu_year).text
        write_text(out_dir / "menu_year.xml", xml)
        records.append(
            DownloadRecord("fueleconomy", menu_year, "ok", str(out_dir / "menu_year.xml"), "Downloaded menu/year XML")
        )
    except Exception as exc:
        records.append(DownloadRecord("fueleconomy", menu_year, "error", None, str(exc)))
    return records


def fetch_vpic(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    doc_url = "https://vpic.nhtsa.dot.gov/api/"
    html = fetcher.get(doc_url).text
    save_html_bundle(out_dir, doc_url, html, "api_doc")
    records.append(DownloadRecord("vpic", doc_url, "ok", str(out_dir / "api_doc.html"), "Saved API docs"))

    endpoints = {
        "get_all_makes": "https://vpic.nhtsa.dot.gov/api/vehicles/getallmakes?format=json",
        "get_models_tesla": "https://vpic.nhtsa.dot.gov/api/vehicles/GetModelsForMake/tesla?format=json",
        "get_vehicle_types_tesla": "https://vpic.nhtsa.dot.gov/api/vehicles/GetVehicleTypesForMake/tesla?format=json",
        "decode_partial_vin": "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/5UXWX7C5*BA?format=json&modelyear=2011",
    }
    for name, url in endpoints.items():
        try:
            data = fetcher.get_json(url)
            save_json_response(out_dir / f"{name}.json", data)
            records.append(DownloadRecord("vpic", url, "ok", str(out_dir / f"{name}.json"), f"Fetched {name}"))
        except Exception as exc:
            records.append(DownloadRecord("vpic", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


def fetch_open_ev_data(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    docs_url = "https://open-ev-data.github.io/0.1.x/"
    quick_url = "https://open-ev-data.github.io/0.1.x/getting-started/quick-start/"
    schema_url = "https://open-ev-data.github.io/0.1.x/documentation/dataset/schema/"
    for hint, url in [("docs", docs_url), ("quick_start", quick_url), ("schema", schema_url)]:
        try:
            html = fetcher.get(url).text
            save_html_bundle(out_dir, url, html, hint)
            records.append(
                DownloadRecord("open_ev_data", url, "ok", str(out_dir / f"{hint}.html"), f"Saved {hint} page")
            )
        except Exception as exc:
            records.append(DownloadRecord("open_ev_data", url, "error", None, str(exc)))

    api_endpoints = {
        "makes": "https://api.open-ev-data.org/v1/makes",
        "vehicles_make_tesla": "https://api.open-ev-data.org/v1/vehicles?make=tesla",
        "vehicles_range_500": "https://api.open-ev-data.org/v1/vehicles?min_range_km=500",
        "vehicle_tesla_model_3_2024": "https://api.open-ev-data.org/v1/vehicles/tesla/model_3/2024",
        "vehicle_byd_seal_2024": "https://api.open-ev-data.org/v1/vehicles/byd/seal/2024",
    }
    for name, url in api_endpoints.items():
        try:
            data = fetcher.get_json(url)
            write_json(out_dir / f"{name}.json", data)
            records.append(DownloadRecord("open_ev_data", url, "ok", str(out_dir / f"{name}.json"), f"Fetched {name}"))
        except Exception as exc:
            records.append(DownloadRecord("open_ev_data", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)

    # latest release assets if present
    gh_release_api = "https://api.github.com/repos/open-ev-data/open-ev-data-dataset/releases/latest"
    try:
        rel = fetcher.get_json(gh_release_api)
        write_json(out_dir / "latest_release.json", rel)
        records.append(
            DownloadRecord(
                "open_ev_data",
                gh_release_api,
                "ok",
                str(out_dir / "latest_release.json"),
                "Saved latest release metadata",
            )
        )
        assets = rel.get("assets", []) or []
        selected = {}
        for asset in assets:
            name = asset.get("name", "")
            if name in {"vehicles.json", "vehicles.csv", "vehicles.db", "vehicles.xml"}:
                selected[name] = asset.get("browser_download_url")
        write_json(out_dir / "selected_assets.json", selected)
        for name, url in selected.items():
            if not url:
                continue
            ext = name
            outp = out_dir / ext
            try:
                download_binary(fetcher, url, outp)
                records.append(DownloadRecord("open_ev_data", url, "ok", str(outp), f"Downloaded release asset {name}"))
                if name.endswith(".csv"):
                    save_csv_preview(outp.read_bytes(), out_dir, "vehicles_from_release")
            except Exception as exc:
                records.append(DownloadRecord("open_ev_data", url, "error", None, str(exc)))
    except Exception as exc:
        records.append(DownloadRecord("open_ev_data", gh_release_api, "error", None, f"Release API failed: {exc}"))

    repo_archive = "https://github.com/open-ev-data/open-ev-data-dataset/archive/refs/heads/main.zip"
    try:
        download_binary(fetcher, repo_archive, out_dir / "open_ev_data_dataset_main.zip")
        records.append(
            DownloadRecord(
                "open_ev_data",
                repo_archive,
                "ok",
                str(out_dir / "open_ev_data_dataset_main.zip"),
                "Downloaded repo archive fallback",
            )
        )
    except Exception as exc:
        records.append(DownloadRecord("open_ev_data", repo_archive, "error", None, str(exc)))
    return records


def fetch_nrel(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    api_key = os.getenv("NREL_API_KEY", "DEMO_KEY").strip() or "DEMO_KEY"
    endpoints = {
        "stations_json": f"https://developer.nrel.gov/api/alt-fuel-stations/v1.json?api_key={api_key}&fuel_type=ELEC&limit=50",
        "stations_csv": f"https://developer.nrel.gov/api/alt-fuel-stations/v1.csv?api_key={api_key}&fuel_type=ELEC&limit=50",
        "ev_units_csv": f"https://developer.nrel.gov/api/alt-fuel-stations/v1/ev-charging-units.csv?api_key={api_key}&state=CA&limit=50",
        "last_updated": f"https://developer.nrel.gov/api/alt-fuel-stations/v1/last-updated?api_key={api_key}",
        "api_doc": "https://developer.nrel.gov/docs/transportation/alt-fuel-stations-v1/",
        "evi_pro_spec": "https://developer.nrel.gov/docs/transportation/evi-pro-lite-v1/spec.yml",
    }
    for name, url in endpoints.items():
        try:
            if url.endswith(".json") or "last-updated" in url:
                data = fetcher.get_json(url)
                write_json(out_dir / f"{name}.json", data)
            else:
                text = fetcher.get(url).text
                if name.endswith("_csv"):
                    write_text(out_dir / f"{name}.csv", text)
                elif name == "evi_pro_spec":
                    write_text(out_dir / f"{name}.yml", text)
                else:
                    save_html_bundle(out_dir, url, text, name)
            records.append(DownloadRecord("nrel", url, "ok", str(out_dir / f"{name}"), f"Fetched {name}"))
        except Exception as exc:
            records.append(DownloadRecord("nrel", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


def fetch_afdc(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    urls = {
        "ev_definition": "https://afdc.energy.gov/laws/12660",
        "electric_vehicles": "https://afdc.energy.gov/vehicles/electric",
        "stations_page": "https://afdc.energy.gov/stations/",
        "data_download": "https://afdc.energy.gov/data_download",
    }
    for hint, url in urls.items():
        try:
            html = fetcher.get(url).text
            save_html_bundle(out_dir, url, html, hint)
            records.append(DownloadRecord("afdc", url, "ok", str(out_dir / f"{hint}.html"), f"Saved {hint} page"))
        except Exception as exc:
            records.append(DownloadRecord("afdc", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


def fetch_standards(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    urls = {
        "gbt_20234_1": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A456919C33E2C9041B843AB3D36AB67",
        "gbt_40032": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=7F8FEA35CAE388B191FB39D5A4951B00",
        "gbt_40032_alt": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=2DF9DC31CDD2108CE3E1794825FF05AF",
        "miit_charging_standard_news": "https://www.miit.gov.cn/xwdt/gxdt/sjdt/art/2023/art_7b696012ab0a4d2bb506a0bc6358385b.html",
    }
    for hint, url in urls.items():
        try:
            html = fetcher.get(url).text
            save_html_bundle(out_dir, url, html, hint)
            records.append(DownloadRecord("standards", url, "ok", str(out_dir / f"{hint}.html"), f"Saved {hint} page"))
        except Exception as exc:
            records.append(DownloadRecord("standards", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


def fetch_twente_paper(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    url = "https://www.utwente.nl/en/eemcs/fois2024/resources/papers/ruiz-et-al-a-battery-electric-vehicle-charging-infrastructure-ontology-for-interdisciplinary-research.pdf"
    path = out_dir / "charging_infrastructure_ontology.pdf"
    try:
        download_binary(fetcher, url, path)
        return [DownloadRecord("paper", url, "ok", str(path), "Downloaded ontology PDF")]
    except Exception as exc:
        return [DownloadRecord("paper", url, "error", None, str(exc))]


def fetch_open_charge_map(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    doc_url = "https://www.openchargemap.org/develop/api"
    try:
        html = fetcher.get(doc_url).text
        save_html_bundle(out_dir, doc_url, html, "api_doc")
        records.append(DownloadRecord("ocm", doc_url, "ok", str(out_dir / "api_doc.html"), "Saved OCM API doc"))
    except Exception as exc:
        records.append(DownloadRecord("ocm", doc_url, "error", None, str(exc)))

    api_key = os.getenv("OCM_API_KEY", "").strip()
    if api_key:
        api_url = (
            "https://api.openchargemap.io/v3/poi/?output=json&countrycode=CN&maxresults=50&compact=true&verbose=false"
        )
        try:
            data = fetcher.get_json(api_url, headers={"X-API-Key": api_key})
            write_json(out_dir / "poi_cn_sample.json", data)
            records.append(
                DownloadRecord("ocm", api_url, "ok", str(out_dir / "poi_cn_sample.json"), "Fetched OCM sample")
            )
        except Exception as exc:
            records.append(DownloadRecord("ocm", api_url, "error", None, str(exc)))
    else:
        note = {
            "status": "skipped",
            "reason": "Open Charge Map live API requires OCM_API_KEY.",
            "doc_url": doc_url,
        }
        write_json(out_dir / "api_skipped.json", note)
        records.append(DownloadRecord("ocm", doc_url, "skipped", str(out_dir / "api_skipped.json"), note["reason"]))
    return records


def fetch_shanghai_portal(fetcher: Fetcher, out_dir: Path) -> List[DownloadRecord]:
    records = []
    urls = {
        "home": "https://labs.shevdc.com/home",
        "workbench": "https://labs.shevdc.com/workBench",
        "dataset_view": "https://labs.shevdc.com/datasets/view?dataSetCode=1956247506283134976",
    }
    for hint, url in urls.items():
        try:
            html = fetcher.get(url).text
            save_html_bundle(out_dir, url, html, hint)
            records.append(
                DownloadRecord("shanghai_portal", url, "ok", str(out_dir / f"{hint}.html"), f"Saved {hint} page")
            )
        except Exception as exc:
            records.append(DownloadRecord("shanghai_portal", url, "error", None, str(exc)))
        time.sleep(SLEEP_SECS)
    return records


# ---------- normalization ----------
def load_json_if_exists(path: Path) -> Any:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def load_csv_sample(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def normalize_vehicletype(raw: Path) -> Dict[str, Any]:
    items = [
        {"name": "纯电动汽车", "aliases": ["BEV", "Battery Electric Vehicle"], "source": "AFDC"},
        {"name": "插电式混合动力汽车", "aliases": ["PHEV", "Plug-in Hybrid Electric Vehicle"], "source": "AFDC"},
        {"name": "混合动力汽车", "aliases": ["HEV", "Hybrid Electric Vehicle"], "source": "AFDC"},
        {"name": "燃料电池汽车", "aliases": ["FCEV", "Fuel Cell Electric Vehicle"], "source": "AFDC"},
    ]
    return {"node": "车辆类型", "status": "ok", "items": items}


def normalize_oem(raw: Path) -> Dict[str, Any]:
    makes = load_json_if_exists(raw / "vpic" / "get_all_makes.json") or {}
    results = makes.get("Results", [])[:200] if isinstance(makes, dict) else []
    items = [{"make_id": x.get("Make_ID"), "make_name": x.get("Make_Name")} for x in results]
    return {"node": "厂商", "status": "ok", "items": items}


def normalize_model(raw: Path) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    open_ev = load_json_if_exists(raw / "open_ev_data" / "vehicles_make_tesla.json")
    if isinstance(open_ev, dict):
        vehicles = open_ev.get("vehicles", []) or open_ev.get("data", []) or []
        for v in vehicles[:50]:
            items.append(
                {
                    "make": v.get("make") or v.get("make_name") or v.get("make_slug"),
                    "model": v.get("model") or v.get("model_name") or v.get("model_slug"),
                    "year": v.get("year"),
                    "source": "OpenEV Data",
                }
            )
    fe = load_csv_sample(raw / "fueleconomy" / "vehicles.sample.json")
    for row in fe[:100]:
        items.append(
            {
                "make": row.get("make"),
                "model": row.get("model"),
                "year": row.get("year"),
                "vehicle_class": row.get("VClass"),
                "source": "FuelEconomy",
            }
        )
    return {"node": "车型", "status": "ok", "items": items}


def normalize_battery(raw: Path) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    for filename in ["vehicle_tesla_model_3_2024.json", "vehicle_byd_seal_2024.json"]:
        data = load_json_if_exists(raw / "open_ev_data" / filename)
        if isinstance(data, dict):
            veh = data.get("vehicle") or data
            items.append(
                {
                    "vehicle": (
                        veh.get("make") or veh.get("make_slug"),
                        veh.get("model") or veh.get("model_slug"),
                        veh.get("year"),
                    ),
                    "battery_pack_capacity_kwh_net": veh.get("battery_pack_capacity_kwh_net")
                    or veh.get("battery_pack_capacity_kwh"),
                    "battery_chemistry": veh.get("battery_chemistry"),
                    "source": "OpenEV Data",
                }
            )
    fe = load_csv_sample(raw / "fueleconomy" / "vehicles.sample.json")
    for row in fe[:50]:
        if row.get("fuelType1") and "Electric" in str(row.get("fuelType1")):
            items.append(
                {
                    "make": row.get("make"),
                    "model": row.get("model"),
                    "year": row.get("year"),
                    "fuel_type": row.get("fuelType1"),
                    "source": "FuelEconomy",
                }
            )
    return {"node": "电池包", "status": "ok", "items": items}


def normalize_chargecap(raw: Path) -> Dict[str, Any]:
    items = []
    for filename in ["vehicle_tesla_model_3_2024.json", "vehicle_byd_seal_2024.json"]:
        data = load_json_if_exists(raw / "open_ev_data" / filename)
        if isinstance(data, dict):
            veh = data.get("vehicle") or data
            items.append(
                {
                    "make": veh.get("make") or veh.get("make_slug"),
                    "model": veh.get("model") or veh.get("model_slug"),
                    "year": veh.get("year"),
                    "ac_max_power_kw": veh.get("ac_charger_max_power_kw") or veh.get("ac_max_power_kw"),
                    "dc_max_power_kw": veh.get("dc_charger_max_power_kw") or veh.get("dc_max_power_kw"),
                    "v2g_supported": veh.get("v2g_supported"),
                    "source": "OpenEV Data",
                }
            )
    return {"node": "充电能力", "status": "ok", "items": items}


def normalize_connector(raw: Path) -> Dict[str, Any]:
    items = [
        {"name": "GB/T DC", "source": "GB/T 20234"},
        {"name": "GB/T AC", "source": "GB/T 20234"},
        {"name": "CCS", "source": "OpenEV Data / NREL"},
        {"name": "CHAdeMO", "source": "NREL"},
        {"name": "Tesla", "source": "NREL / OpenEV Data"},
        {"name": "NACS", "source": "OpenEV Data"},
    ]
    nrel = load_json_if_exists(raw / "nrel" / "stations_json.json") or {}
    for station in (nrel.get("fuel_stations") or [])[:20]:
        for conn in station.get("ev_connector_types", []) or []:
            items.append({"name": conn, "station_name": station.get("station_name"), "source": "NREL"})
    return {"node": "连接器类型", "status": "ok", "items": items}


def normalize_chargemode(raw: Path) -> Dict[str, Any]:
    items = [
        {"name": "交流慢充", "alias": "AC Charging", "source": "AFDC/GB/T"},
        {"name": "直流快充", "alias": "DC Fast Charging", "source": "AFDC/GB/T"},
        {"name": "有序充电", "alias": "Smart/Controlled Charging", "source": "Twente/OpenEV"},
        {"name": "V2G", "alias": "Vehicle-to-Grid", "source": "Twente/OpenEV"},
    ]
    return {"node": "充电模式", "status": "ok", "items": items}


def normalize_swapcap(raw: Path) -> Dict[str, Any]:
    items = [
        {"name": "支持换电", "source": "GB/T 40032"},
        {"name": "不支持换电", "source": "GB/T 40032 / MIIT"},
    ]
    return {"node": "换电能力", "status": "ok", "items": items}


def normalize_efficiency(raw: Path) -> Dict[str, Any]:
    items = []
    fe = load_csv_sample(raw / "fueleconomy" / "vehicles.sample.json")
    for row in fe[:100]:
        items.append(
            {
                "make": row.get("make"),
                "model": row.get("model"),
                "year": row.get("year"),
                "city08": row.get("city08"),
                "highway08": row.get("highway08"),
                "comb08": row.get("comb08"),
                "co2TailpipeGpm": row.get("co2TailpipeGpm"),
                "source": "FuelEconomy",
            }
        )
    for filename in ["vehicle_tesla_model_3_2024.json", "vehicle_byd_seal_2024.json"]:
        data = load_json_if_exists(raw / "open_ev_data" / filename)
        if isinstance(data, dict):
            veh = data.get("vehicle") or data
            items.append(
                {
                    "make": veh.get("make") or veh.get("make_slug"),
                    "model": veh.get("model") or veh.get("model_slug"),
                    "year": veh.get("year"),
                    "range_wltp_km": veh.get("range_wltp_km"),
                    "efficiency_wh_per_km": veh.get("efficiency_wh_per_km"),
                    "source": "OpenEV Data",
                }
            )
    return {"node": "能耗与续航", "status": "ok", "items": items}


def normalize_flexibility(raw: Path) -> Dict[str, Any]:
    items = []
    for filename in ["vehicle_tesla_model_3_2024.json", "vehicle_byd_seal_2024.json"]:
        data = load_json_if_exists(raw / "open_ev_data" / filename)
        if isinstance(data, dict):
            veh = data.get("vehicle") or data
            items.append(
                {
                    "make": veh.get("make") or veh.get("make_slug"),
                    "model": veh.get("model") or veh.get("model_slug"),
                    "year": veh.get("year"),
                    "v2l_supported": veh.get("v2l_supported"),
                    "v2h_supported": veh.get("v2h_supported"),
                    "v2g_supported": veh.get("v2g_supported"),
                    "source": "OpenEV Data",
                }
            )
    items.append({"name": "V1G/有序充电", "source": "Twente paper"})
    items.append({"name": "V2G", "source": "Twente paper"})
    return {"node": "车端灵活性能力", "status": "ok", "items": items}


def normalize_location(raw: Path) -> Dict[str, Any]:
    items = []
    nrel = load_json_if_exists(raw / "nrel" / "stations_json.json") or {}
    for station in (nrel.get("fuel_stations") or [])[:100]:
        items.append(
            {
                "station_name": station.get("station_name"),
                "state": station.get("state"),
                "city": station.get("city"),
                "latitude": station.get("latitude"),
                "longitude": station.get("longitude"),
                "ev_dc_fast_num": station.get("ev_dc_fast_num"),
                "ev_level2_evse_num": station.get("ev_level2_evse_num"),
                "source": "NREL",
            }
        )
    ocm = load_json_if_exists(raw / "open_charge_map" / "poi_cn_sample.json") or []
    if isinstance(ocm, list):
        for poi in ocm[:50]:
            addr = poi.get("AddressInfo", {}) or {}
            items.append(
                {
                    "station_name": addr.get("Title"),
                    "latitude": addr.get("Latitude"),
                    "longitude": addr.get("Longitude"),
                    "country_id": addr.get("CountryID"),
                    "source": "Open Charge Map",
                }
            )
    return {"node": "位置/区域", "status": "ok", "items": items}


def normalize_policy(raw: Path) -> Dict[str, Any]:
    items = []
    for source_dir, prefix in [
        (raw / "standards", "标准/标准新闻"),
        (raw / "miit", "MIIT 公告/政策"),
        (raw / "afdc", "AFDC"),
    ]:
        for meta in sorted(source_dir.glob("*.meta.json")):
            data = load_json_if_exists(meta) or {}
            items.append(
                {
                    "title": data.get("title"),
                    "url": data.get("url"),
                    "group": prefix,
                }
            )
    return {"node": "标准/政策", "status": "ok", "items": items}


def placeholder_node(node_name: str, reason: str, urls: List[str]) -> Dict[str, Any]:
    return {
        "node": node_name,
        "status": "placeholder",
        "reason": reason,
        "public_source_urls": urls,
        "items": [],
    }


def build_kg(root: Path) -> None:
    raw = root / "raw"
    structured = root / "structured"
    nodes_dir = structured / "nodes"
    ensure_dir(nodes_dir)

    normalized = {
        "车辆类型": normalize_vehicletype(raw),
        "车型": normalize_model(raw),
        "车辆实例": placeholder_node(
            "车辆实例",
            "公开可抓来源主要提供 VIN 解码与门户页面，不提供稳定的真实车辆实例运行库。",
            SOURCE_LINKS["车辆实例"],
        ),
        "厂商": normalize_oem(raw),
        "电池包": normalize_battery(raw),
        "充电能力": normalize_chargecap(raw),
        "连接器类型": normalize_connector(raw),
        "充电模式": normalize_chargemode(raw),
        "换电能力": normalize_swapcap(raw),
        "能耗与续航": normalize_efficiency(raw),
        "车端灵活性能力": normalize_flexibility(raw),
        "车载状态观测": placeholder_node(
            "车载状态观测",
            "缺少稳定免认证公开遥测数据源，应由 T-BOX/BMS/运营平台提供。",
            SOURCE_LINKS["车载状态观测"],
        ),
        "充电会话": placeholder_node(
            "充电会话",
            "公开站点 API 能提供站点与桩级环境信息，但无法稳定提供真实车-桩会话日志。",
            SOURCE_LINKS["充电会话"],
        ),
        "行程/驻车事件": placeholder_node(
            "行程/驻车事件",
            "通常由轨迹与遥测派生，公开门户未提供稳定免认证事件库。",
            SOURCE_LINKS["行程/驻车事件"],
        ),
        "位置/区域": normalize_location(raw),
        "标准/政策": normalize_policy(raw),
    }

    for node_name, payload in normalized.items():
        node_slug = NODE_DIRS[node_name]
        write_json(nodes_dir / f"{node_slug}.json", payload)

    graph = {
        "graph_name": "car_domain_knowledge_graph",
        "version": "2.0",
        "generated_at_unix": int(time.time()),
        "node_type_definition": NODE_TYPES,
        "edge_type_definition": EDGE_TYPES,
        "node_sources": SOURCE_LINKS,
        "node_files": {node: f"structured/nodes/{NODE_DIRS[node]}.json" for node in NODE_TYPES},
        "edge_templates": [
            {"type": "属于", "examples": [["车型", "车辆类型"], ["车辆实例", "车型"]]},
            {
                "type": "具有",
                "examples": [
                    ["车型", "电池包"],
                    ["车型", "充电能力"],
                    ["车型", "能耗与续航"],
                    ["充电会话", "连接器类型"],
                    ["充电会话", "充电模式"],
                ],
            },
            {"type": "兼容", "examples": [["充电能力", "连接器类型"]]},
            {
                "type": "产生",
                "examples": [["车辆实例", "车载状态观测"], ["车辆实例", "充电会话"], ["车辆实例", "行程/驻车事件"]],
            },
            {
                "type": "发生于",
                "examples": [["车载状态观测", "位置/区域"], ["充电会话", "位置/区域"], ["行程/驻车事件", "位置/区域"]],
            },
            {
                "type": "受约束于",
                "examples": [
                    ["车型", "标准/政策"],
                    ["连接器类型", "标准/政策"],
                    ["换电能力", "标准/政策"],
                    ["充电会话", "标准/政策"],
                ],
            },
        ],
    }
    ensure_dir(root / "kg")
    write_json(root / "kg" / "graph.json", graph)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and organize public data for the 16-node car KG.")
    parser.add_argument("--out", default="./data", help="Output directory (default: ./data)")
    args = parser.parse_args()

    root = Path(args.out).resolve()
    reset_dir(root)
    ensure_dir(root / "raw")
    ensure_dir(root / "structured" / "nodes")
    ensure_dir(root / "kg")

    fetcher = Fetcher()
    manifest: Dict[str, Any] = {
        "graph": "car_domain_knowledge_graph",
        "version": "2.0",
        "generated_at_unix": int(time.time()),
        "output_root": str(root),
        "records": [],
        "node_links": SOURCE_LINKS,
    }

    tasks = [
        ("miit", fetch_miit),
        ("fueleconomy", fetch_fueleconomy),
        ("vpic", fetch_vpic),
        ("open_ev_data", fetch_open_ev_data),
        ("nrel", fetch_nrel),
        ("afdc", fetch_afdc),
        ("standards", fetch_standards),
        ("twente_paper", fetch_twente_paper),
        ("open_charge_map", fetch_open_charge_map),
        ("shanghai_portal", fetch_shanghai_portal),
    ]

    for name, func in tasks:
        out_dir = root / "raw" / name
        ensure_dir(out_dir)
        logging.info("Starting %s...", name)
        try:
            records = func(fetcher, out_dir)
            manifest["records"].extend([asdict(r) for r in records])
        except Exception as exc:
            logging.error("Task %s failed: %s", name, exc)
            manifest["records"].append(asdict(DownloadRecord(name, "", "error", None, f"Task failed: {exc}")))

    build_kg(root)
    write_json(root / "manifest.json", manifest)

    stats = {"ok": 0, "error": 0, "skipped": 0, "total": len(manifest["records"])}
    for r in manifest["records"]:
        st = r.get("status")
        stats[st] = stats.get(st, 0) + 1

    print("\n--- Scraping Statistics ---")
    print(f"Total entries: {stats.get('total', 0)}")
    print(f"Success (ok): {stats.get('ok', 0)}")
    print(f"Errors (error): {stats.get('error', 0)}")
    print(f"Skipped (skipped): {stats.get('skipped', 0)}")
    print("---------------------------\n")
    print(f"Saved data to: {root}")
    print(f"KG structure file: {root / 'kg' / 'graph.json'}")
    print(f"Per-node structured files: {root / 'structured' / 'nodes'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
