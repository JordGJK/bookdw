# BookDW: аналітика книговидання та розповсюдження друкованих видань

Курсова робота з дисципліни «Сховища великих даних». Програма складається з чотирьох частин:

* сховище даних на PostgreSQL за схемою «сніжинка» (сузір'я з 5 таблиць фактів);
* ETL-модуль на Python, що інтегрує 6 джерел: CSV, XLSX, JSON, XML, ODBC і NoSQL (MongoDB);
* збережені процедури та аналітичні функції PL/pgSQL;
* вебінтерфейс на Streamlit.

## Структура

```
bookdw/
├── config.py               параметри підключення та шляхи до джерел
├── generate_sources.py     генератор джерел контрольного прикладу
├── main.py                 консольний запуск (generate | init | etl | report | all)
├── analytics.py            каталог аналітичних задач
├── app.py                  графічний інтерфейс (Streamlit)
├── etl/
│   ├── extract.py          вилучення з 6 джерел
│   ├── transform.py        очищення, нормалізація, контроль якості
│   ├── pipeline.py         оркестрація ETL, журнал, карантин
│   └── db.py               підключення до PostgreSQL, COPY
├── sql/
│   ├── 01_schema.sql           staging, виміри, факти
│   ├── 02_metadata.sql         репозиторій метаданих і журнал ETL
│   ├── 03_etl_procedures.sql   процедури завантаження (SCD-2, факти, вітрини)
│   ├── 04_analytics.sql        аналітичні функції та процедура плану додруку
│   └── 05_metadata_content.sql бізнес-метадані
├── tests/test_control_example.py  автоматична перевірка контрольного прикладу
└── data_sources/           згенеровані джерела
```

## Встановлення

1. PostgreSQL 14 або новіший. Створіть роль і базу даних:
   ```sql
   CREATE ROLE bookdw LOGIN PASSWORD 'bookdw';
   CREATE DATABASE bookdw OWNER bookdw;
   ```
2. ODBC: диспетчер драйверів (на Windows вбудований, на Linux `unixodbc`) і драйвер SQLite3 ODBC
   (http://www.ch-werner.de/sqliteodbc/, у Linux пакет `libsqliteodbc`).
   Рядок підключення задається змінною `BOOKDW_ODBC_DSN`.
3. Python 3.10+:
   ```
   pip install -r requirements.txt
   ```
4. MongoDB (необов'язково). Якщо задано `BOOKDW_MONGO_URI`, відгуки читаються з реального сервера.
   Інакше дамп `reviews_dump.jsonl` завантажується в емулятор `mongomock`, який має той самий API pymongo.
   Для реального сервера:
   `mongoimport --db bookshop_online --collection reviews --file data_sources/reviews_dump.jsonl`

## Запуск

```
python main.py all            # генерація джерел, створення сховища, ETL, звіт
python -m pytest -v tests     # контрольний приклад (15 перевірок)
streamlit run app.py          # інтерфейс: http://localhost:8501
```

Рядок підключення до сховища можна змінити змінною `BOOKDW_DSN`.
