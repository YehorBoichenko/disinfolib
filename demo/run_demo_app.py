# -*- coding: utf-8 -*-
"""
Запуск застосунку в ДЕМО-середовищі без змін у коді застосунку.

Застосунок читає config/config.yaml, .env і data/propaganda.db відносно поточної теки
(див. demo/FACTS.md, пункт h). Скрипт:
  1. завантажує API-ключі з Propaganda_lib/.env у змінні середовища процесу
     (ключі не копіюються у demo/ і не друкуються);
  2. переходить у demo/app_env (демо-конфіг + окрема порожня база);
  3. запускає Propaganda_lib/run.py.

Запуск (з D:\\DIPLOM):
    Propaganda_lib\\venv\\Scripts\\python.exe demo\\run_demo_app.py
"""
import os
import runpy
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "Propaganda_lib"
DEMO_ENV = Path(__file__).resolve().parent / "app_env"

load_dotenv(APP / ".env")
os.chdir(DEMO_ENV)
print(f"ДЕМО-середовище: конфіг {DEMO_ENV / 'config' / 'config.yaml'}, база {DEMO_ENV / 'data' / 'propaganda.db'}")
runpy.run_path(str(APP / "run.py"), run_name="__main__")
