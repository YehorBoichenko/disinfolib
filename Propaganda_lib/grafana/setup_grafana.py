#!/usr/bin/env python3
"""Налаштування встановленої Grafana (Windows) під базу застосунку.

Запускається з grafana_setup.bat від імені адміністратора. Робить:
  1. генерує провіжнінг (джерело даних SQLite + дашборд) у grafana/provisioning
     з абсолютними шляхами до цієї копії проєкту;
  2. пише conf/custom.ini Grafana: провіжнінг і плагіни з теки проєкту
     (grafana/plugins), доступ лише з цього комп'ютера (127.0.0.1),
     анонімний перегляд (роль Viewer).
Плагін і перезапуск служби робить батник.
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
GRAFANA_HOME = Path(r"C:\Program Files\GrafanaLabs\grafana")
PROV = APP / "grafana" / "provisioning"


def fwd(p: Path) -> str:
    return str(p).replace("\\", "/")


def main() -> int:
    if not GRAFANA_HOME.exists():
        print(f"[ПОМИЛКА] Grafana не знайдено в {GRAFANA_HOME}")
        return 1

    db = APP / "data" / "propaganda.db"
    (PROV / "datasources").mkdir(parents=True, exist_ok=True)
    (PROV / "dashboards").mkdir(parents=True, exist_ok=True)
    for sub in ("plugins", "alerting"):
        (PROV / sub).mkdir(parents=True, exist_ok=True)

    (PROV / "datasources" / "propaganda.yaml").write_text(
        "apiVersion: 1\n"
        "# стара назва джерела — видаляється, щоб звільнити uid для нової\n"
        "deleteDatasources:\n"
        "  - name: Propaganda SQLite\n"
        "    orgId: 1\n"
        "datasources:\n"
        "  - name: Disinformation SQLite\n"
        "    type: frser-sqlite-datasource\n"
        "    uid: propaganda-sqlite\n"
        "    access: proxy\n"
        "    isDefault: true\n"
        "    editable: false\n"
        "    jsonData:\n"
        f"      path: \"{fwd(db)}\"\n"
        "      pathPrefix: \"file:\"\n"
        "      pathOptions: \"mode=ro\"   # лише читання: Grafana не може змінити базу\n",
        encoding="utf-8",
    )
    (PROV / "dashboards" / "propaganda.yaml").write_text(
        "apiVersion: 1\n"
        "providers:\n"
        "  - name: propaganda\n"
        "    folder: Disinformation Detection\n"
        "    type: file\n"
        "    allowUiUpdates: true\n"
        "    options:\n"
        f"      path: \"{fwd(APP / 'grafana' / 'dashboards')}\"\n",
        encoding="utf-8",
    )

    custom = GRAFANA_HOME / "conf" / "custom.ini"
    if custom.exists():
        backup = custom.with_name(f"custom.ini.bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(custom, backup)
        print(f"Попередній custom.ini збережено: {backup}")
    custom.write_text(
        "; Згенеровано Propaganda_lib/grafana/setup_grafana.py\n"
        "[server]\n"
        "http_addr = 127.0.0.1\n"
        "http_port = 3000\n\n"
        "[paths]\n"
        f"provisioning = {fwd(PROV)}\n"
        f"plugins = {fwd(APP / 'grafana' / 'plugins')}\n\n"
        "[auth.anonymous]\n"
        "enabled = true\n"
        "org_role = Viewer\n",
        encoding="utf-8",
    )
    print(f"[OK] Провіжнінг: {PROV}")
    print(f"[OK] База (лише читання): {db}")
    print(f"[OK] {custom}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
