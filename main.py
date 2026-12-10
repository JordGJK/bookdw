"""BookDW – програмне забезпечення для аналізу даних книговидання
та розповсюдження друкованих видань.

Використання:
    python main.py generate      – згенерувати джерела контрольного прикладу
    python main.py init          – створити структуру сховища (DDL, процедури)
    python main.py etl           – виконати ETL з усіх джерел
    python main.py report        – вивести результати аналітичних запитів
    python main.py all           – усі кроки поспіль
    streamlit run app.py         – графічний інтерфейс
"""
import sys

import pandas as pd

from analytics import ANALYSES, run_analysis


def cmd_report():
    pd.set_option("display.width", 200, "display.max_columns", 20)
    for key, a in ANALYSES.items():
        print(f"\n=== {a['title']} ===")
        print(run_analysis(key).head(15).to_string(index=False))


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "all"
    if cmd in ("generate", "all"):
        import generate_sources
        generate_sources.main()
    if cmd in ("init", "all"):
        from etl.pipeline import init_database
        init_database()
    if cmd in ("etl", "all"):
        from etl.pipeline import run_etl
        run_etl()
    if cmd in ("report", "all"):
        cmd_report()


if __name__ == "__main__":
    main(sys.argv)
