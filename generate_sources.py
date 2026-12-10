"""Генератор зовнішніх джерел даних для контрольного прикладу.

Створює шість джерел різних форматів, що імітують інформаційні системи
учасників ринку книговидання:
  * catalog.xml           – ONIX-подібний каталог видань (видавництва);
  * print_runs.xlsx       – замовлення тиражів у друкарнях (виробничий відділ);
  * stores.json           – довідник торговельних точок (відділ збуту);
  * distributor_wms.db    – БД складу дистриб'ютора (читається через ODBC);
  * pos_sales.csv         – вивантаження продажів з POS-терміналів книгарень;
  * reviews_dump.jsonl    – експорт колекції відгуків з MongoDB інтернет-магазину.

У дані навмисно внесено типові дефекти (дублікати, різні формати дат,
невалідні ISBN, пропуски), які має виявити й опрацювати ETL-процес.
"""
from __future__ import annotations

import calendar
import json
import random
import sqlite3
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET

import numpy as np
import pandas as pd

import config

rng = np.random.default_rng(config.RANDOM_SEED)
random.seed(config.RANDOM_SEED)

# ----------------------------------------------------------------- довідники
CATEGORIES = {
    "Художня література": ["Сучасна проза", "Детектив", "Фентезі", "Поезія", "Історичний роман"],
    "Дитяча література": ["Казки", "Пізнавальні книги", "Підліткова проза"],
    "Нехудожня література": ["Бізнес", "Психологія", "Історія", "Науково-популярна"],
    "Навчальна література": ["Підручники", "Довідники"],
}
GENRE_WEIGHT = {
    "Сучасна проза": 1.3, "Детектив": 1.2, "Фентезі": 1.4, "Поезія": 0.5,
    "Історичний роман": 0.9, "Казки": 1.2, "Пізнавальні книги": 0.9,
    "Підліткова проза": 1.0, "Бізнес": 1.0, "Психологія": 1.3, "Історія": 1.1,
    "Науково-популярна": 0.9, "Підручники": 0.8, "Довідники": 0.5,
}
# умовні (вигадані) видавництва
PUBLISHERS = [
    ("PUB01", "Видавництво «Світанок»", "Львів"),
    ("PUB02", "Видавничий дім «Криниця»", "Київ"),
    ("PUB03", "Видавництво «Терен»", "Тернопіль"),
    ("PUB04", "Видавництво «Літопис-Нова»", "Харків"),
    ("PUB05", "Видавництво «Дніпрова хвиля»", "Дніпро"),
    ("PUB06", "Видавництво «Лелека»", "Київ"),
    ("PUB07", "Видавництво «Причорномор'я»", "Одеса"),
    ("PUB08", "Видавництво «Полиця»", "Вінниця"),
]
PRINTHOUSES = [
    ("PH01", "Друкарня «Поліграф-Захід»", "Тернопіль"),
    ("PH02", "Друкарня «Книжкова фабрика Схід»", "Харків"),
    ("PH03", "Друкарня «Столичний офсет»", "Київ"),
    ("PH04", "Друкарня «Подільський друк»", "Хмельницький"),
]
FIRST = ["Олена", "Андрій", "Ірина", "Тарас", "Марія", "Богдан", "Наталія", "Остап",
         "Оксана", "Дмитро", "Христина", "Василь", "Юлія", "Максим", "Софія", "Роман",
         "Галина", "Ярослав", "Катерина", "Олег"]
LAST = ["Коваленко", "Бондар", "Ткачук", "Мельник", "Шевчук", "Кравець", "Олійник",
        "Савчук", "Гнатюк", "Лисенко", "Романюк", "Петрук", "Дорошенко", "Вербицька",
        "Захарчук", "Стельмах", "Гуменюк", "Яремчук", "Козак", "Литвин", "Марченко",
        "Іваницька", "Остапчук", "Федорів"]
TITLE_A = ["Тіні", "Світло", "Таємниця", "Шлях", "Голос", "Сад", "Місто", "Острів",
           "Карта", "Пам'ять", "Сила", "Мистецтво", "Код", "Сни", "Вітер", "Ключ"]
TITLE_B = ["старого маяка", "над Дністром", "забутих імен", "без повернення",
           "кам'яного серця", "північного неба", "для початківців", "змін",
           "тихих вулиць", "довгої зими", "впевненості", "великого міста",
           "мандрівника", "Карпат", "що не спить", "власного шляху"]

REGIONS = {  # область -> макрорегіон
    "Львівська": "Захід", "Тернопільська": "Захід", "Івано-Франківська": "Захід",
    "Київська": "Північ", "м. Київ": "Північ", "Житомирська": "Північ",
    "Вінницька": "Центр", "Полтавська": "Центр", "Черкаська": "Центр",
    "Одеська": "Південь", "Миколаївська": "Південь",
    "Харківська": "Схід", "Дніпропетровська": "Схід",
}
CITY_OF = {
    "Львівська": "Львів", "Тернопільська": "Тернопіль", "Івано-Франківська": "Івано-Франківськ",
    "Київська": "Біла Церква", "м. Київ": "Київ", "Житомирська": "Житомир",
    "Вінницька": "Вінниця", "Полтавська": "Полтава", "Черкаська": "Черкаси",
    "Одеська": "Одеса", "Миколаївська": "Миколаїв", "Харківська": "Харків",
    "Дніпропетровська": "Дніпро",
}
CHANNELS = {  # канал -> (множник обсягу, частка повернень)
    "Книгарня мережі": (1.0, 0.10),
    "Незалежна книгарня": (0.6, 0.08),
    "Інтернет-магазин": (1.8, 0.04),
    "Супермаркет": (0.7, 0.22),
    "Бібліотечний колектор": (0.4, 0.02),
}
FORMATS = ["60x84/16", "60x90/16", "70x100/16", "84x108/32", "60x90/8"]


def isbn13(prefix: str = "978617") -> str:
    """Генерує коректний ISBN-13 з контрольною цифрою (617 – Україна)."""
    body = prefix + "".join(str(random.randint(0, 9)) for _ in range(12 - len(prefix)))
    s = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(body))
    return body + str((10 - s % 10) % 10)


def month_iter(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        yield d
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def main() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    p_start = date.fromisoformat(config.PERIOD_START)
    p_end = date.fromisoformat(config.PERIOD_END)

    # ------------------------------------------------------------- автори
    authors, used = [], set()
    while len(authors) < 46:
        name = f"{random.choice(FIRST)} {random.choice(LAST)}"
        if name in used:
            continue
        used.add(name)
        authors.append({"code": f"AU{len(authors) + 1:03d}", "name": name,
                        "country": "Україна" if random.random() < 0.85 else "Польща"})

    # ------------------------------------------------------------- видання
    books, titles = [], set()
    genres = [(c, g) for c, gs in CATEGORIES.items() for g in gs]
    while len(books) < 120:
        title = f"{random.choice(TITLE_A)} {random.choice(TITLE_B)}"
        if title in titles:
            continue
        titles.add(title)
        cat, genre = random.choice(genres)
        pub = random.choice(PUBLISHERS)
        release = date(2023, 6, 1) + timedelta(days=int(rng.integers(0, 820)))
        pages = int(rng.integers(64, 640))
        cover = "тверда" if (pages > 250 and random.random() < 0.7) or cat == "Дитяча література" else "м'яка"
        price = round(float(150 + pages * 0.55 + (60 if cover == "тверда" else 0)
                            + rng.normal(0, 25)), -1)
        n_auth = 1 if random.random() < 0.85 else 2
        books.append({
            "isbn": isbn13(), "title": title, "category": cat, "genre": genre,
            "publisher": pub[0], "release": release, "pages": pages,
            "format": random.choice(FORMATS), "cover": cover, "price": price,
            "authors": [a["code"] for a in random.sample(authors, n_auth)],
            # латентні характеристики: популярність і «якість» (для відгуків)
            "pop": float(rng.lognormal(0.0, 0.75)) * GENRE_WEIGHT[genre],
            "quality": float(np.clip(rng.normal(3.9, 0.55), 2.2, 4.9)),
            # коефіцієнт помилки планування тиражу (0.5 – недодрук, 2.5 – надлишок)
            "plan_err": float(rng.choice([0.55, 0.8, 1.0, 1.0, 1.2, 1.6, 2.4])),
        })
    # частину видань у 2025 р. переоцінено (для SCD-2 у вимірі «Видання»)
    candidates = [i for i, b in enumerate(books) if b["release"] < date(2025, 3, 1)]
    for i in random.sample(candidates, 18):
        b = books[i]
        b["new_price"] = round(b["price"] * random.choice([1.1, 1.15, 1.2]), -1)
        change = max(b["release"] + timedelta(days=120), date(2025, random.randint(1, 9), 1))
        b["price_change"] = date(change.year, change.month, 1)

    # ------------------------------------------------------ торговельні точки
    stores = []
    oblasts = list(REGIONS)
    for i in range(32):
        ch = random.choices(list(CHANNELS), weights=[9, 6, 4, 6, 3])[0]
        ob = random.choice(oblasts) if i > 2 else ["м. Київ", "Львівська", "Харківська"][i]
        stores.append({
            "code": f"ST{i + 1:03d}", "channel": ch, "oblast": ob, "city": CITY_OF[ob],
            "name": f"{ch.split()[0]} №{i + 1} ({CITY_OF[ob]})",
            "size": float(rng.uniform(0.5, 1.6)) * (1.4 if ob == "м. Київ" else 1.0),
            "opened": (date(2015, 1, 1) + timedelta(days=int(rng.integers(0, 3300)))).isoformat(),
        })

    # --------------------------------------------- імітація руху примірників
    months = list(month_iter(date(2023, 6, 1), p_end))
    season = {1: 0.8, 2: 0.8, 3: 0.9, 4: 0.9, 5: 0.9, 6: 0.85, 7: 0.85, 8: 1.15,
              9: 1.2, 10: 1.0, 11: 1.1, 12: 1.5}
    sales_lines, shipments, returns, runs = [], [], [], []
    ship_id = ret_id = run_id = 0
    central = {b["isbn"]: 0 for b in books}           # залишок на складі видавця
    store_stock = {}                                  # (store, isbn) -> [(ship_id, qty)]
    printed_first = set()

    def price_on(b, d):
        if "price_change" in b and d >= b["price_change"]:
            return b["new_price"]
        return b["price"]

    def order_run(b, d, copies):
        nonlocal run_id
        run_id += 1
        ph = random.choice(PRINTHOUSES)
        cost = round(18 + b["pages"] * 0.11 + (22 if b["cover"] == "тверда" else 0)
                     + float(rng.normal(0, 3)), 2)
        cost *= 1.0 if copies >= 2000 else 1.12      # малі тиражі дорожчі
        order_d = d - timedelta(days=int(rng.integers(20, 35)))
        runs.append({"run_id": f"R{run_id:05d}", "isbn": b["isbn"], "printhouse": ph[0],
                     "order_date": order_d, "delivery_date": d - timedelta(days=int(rng.integers(1, 6))),
                     "copies": int(copies), "cost": round(cost, 2)})
        central[b["isbn"]] += int(copies)

    for m in months:
        last_day = calendar.monthrange(m.year, m.month)[1]
        for b in books:
            if b["release"] > date(m.year, m.month, last_day):
                continue
            age = (m.year - b["release"].year) * 12 + m.month - b["release"].month
            base = b["pop"] * season[m.month] * (1.6 if age < 3 else 1.0) * max(0.25, 1 - age * 0.03)
            # перший тираж – до виходу книги, за плановою оцінкою з похибкою
            if b["isbn"] not in printed_first:
                planned = base * sum(s["size"] * CHANNELS[s["channel"]][0] for s in stores) * 2.2 * 7
                order_run(b, b["release"], max(500, round(planned * b["plan_err"], -2)))
                printed_first.add(b["isbn"])
            for s in stores:
                key = (s["code"], b["isbn"])
                lam = base * s["size"] * CHANNELS[s["channel"]][0] * 2.2
                stock = sum(q for _, q in store_stock.get(key, []))
                need = int(np.ceil(lam * 1.4)) - stock
                if need > 0:
                    if central[b["isbn"]] < need:          # додрук
                        if b["plan_err"] >= 1.0 or age > 2:
                            order_run(b, date(m.year, m.month, 1), max(1000, round(lam * 32 * 5, -2)))
                    q = min(need, central[b["isbn"]])
                    if q > 0:
                        ship_id += 1
                        central[b["isbn"]] -= q
                        sd = date(m.year, m.month, int(rng.integers(1, 5)))
                        wp = round(price_on(b, sd) * 0.6, 2)
                        shipments.append({"ship_id": ship_id, "ship_date": sd.isoformat(),
                                          "store_code": s["code"], "isbn": b["isbn"],
                                          "qty": int(q), "wholesale_price": wp})
                        store_stock.setdefault(key, []).append((ship_id, int(q)))
                        stock += q
                demand = int(rng.poisson(lam))
                sold = min(demand, stock)
                # списання проданих примірників із партій (FIFO)
                left, lots = sold, store_stock.get(key, [])
                while left > 0 and lots:
                    sid, q = lots[0]
                    take = min(q, left)
                    left -= take
                    lots[0] = (sid, q - take)
                    if lots[0][1] == 0:
                        lots.pop(0)
                # розбиття місячного обсягу на чеки
                remaining = sold
                while remaining > 0:
                    q = min(remaining, int(rng.choice([1, 1, 1, 1, 2, 2, 3])))
                    remaining -= q
                    d = date(m.year, m.month, int(rng.integers(5, last_day + 1)))
                    if d < p_start:
                        continue
                    disc = int(rng.choice([0, 0, 0, 5, 10, 15, 20],
                                          p=[.4, .15, .1, .12, .12, .06, .05]))
                    if s["channel"] == "Бібліотечний колектор":
                        disc = 25
                    sales_lines.append([d, s["code"], b["isbn"], q, price_on(b, d), disc])
                # повернення нереалізованого залишку наприкінці кварталу
                if m.month in (3, 6, 9, 12) and age >= 4 and stock - sold > 0:
                    share = CHANNELS[s["channel"]][1] * (2.5 if b["plan_err"] > 1.5 else 1.0)
                    for idx, (sid, q) in enumerate(list(lots)):
                        rq = int(np.floor(q * min(0.9, share * 3)))
                        if rq <= 0:
                            continue
                        ret_id += 1
                        lots[idx] = (sid, q - rq)
                        central[b["isbn"]] += rq
                        reason = random.choices(
                            ["Нереалізований залишок", "Поліграфічний брак",
                             "Пошкодження при транспортуванні"], weights=[90, 6, 4])[0]
                        returns.append({"return_id": ret_id, "ship_id": sid,
                                        "return_date": date(m.year, m.month, last_day).isoformat(),
                                        "qty": rq, "reason": reason})
                    store_stock[key] = [(a, q) for a, q in lots if q > 0]

    # ============================================================ запис джерел
    # 1) XML – каталог видань
    root = ET.Element("ONIXMessage", release="3.0")
    hdr = ET.SubElement(root, "Header")
    ET.SubElement(hdr, "SentDateTime").text = datetime(2026, 1, 5, 9, 0).strftime("%Y%m%dT%H%M")
    ET.SubElement(hdr, "Sender").text = "Асоціація видавців (агрегований каталог)"
    pub_el = ET.SubElement(root, "Publishers")
    for code, name, city in PUBLISHERS:
        ET.SubElement(pub_el, "Publisher", code=code, city=city).text = name
    au_el = ET.SubElement(root, "Contributors")
    for a in authors:
        ET.SubElement(au_el, "Contributor", code=a["code"], country=a["country"]).text = a["name"]
    for b in books:
        p = ET.SubElement(root, "Product")
        ET.SubElement(p, "RecordReference").text = f"{b['publisher']}-{b['isbn'][-5:]}"
        ET.SubElement(p, "ISBN13").text = b["isbn"]
        ET.SubElement(p, "Title").text = b["title"]
        for i, ac in enumerate(b["authors"], 1):
            ET.SubElement(p, "ContributorRef", sequence=str(i), role="A01").text = ac
        ET.SubElement(p, "Subject", category=b["category"]).text = b["genre"]
        ET.SubElement(p, "PublisherRef").text = b["publisher"]
        ET.SubElement(p, "PublishingDate").text = b["release"].strftime("%Y%m%d")
        ET.SubElement(p, "PageCount").text = str(b["pages"])
        ET.SubElement(p, "Format").text = b["format"]
        ET.SubElement(p, "Binding").text = b["cover"]
        prices = ET.SubElement(p, "Prices")
        ET.SubElement(prices, "Price", currency="UAH", valid_from=b["release"].isoformat()).text = f"{b['price']:.2f}"
        if "new_price" in b:
            ET.SubElement(prices, "Price", currency="UAH",
                          valid_from=b["price_change"].isoformat()).text = f"{b['new_price']:.2f}"
    ET.indent(root)
    ET.ElementTree(root).write(config.XML_CATALOG, encoding="utf-8", xml_declaration=True)

    # 2) XLSX – тиражі (у частині клітинок кількість записано текстом із пробілом)
    ph_name = {c: n for c, n, _ in PRINTHOUSES}
    df_runs = pd.DataFrame(runs)
    df_runs["copies"] = df_runs["copies"].astype(object)
    for i in df_runs.sample(frac=0.08, random_state=1).index:
        df_runs.at[i, "copies"] = f"{df_runs.at[i, 'copies']:,}".replace(",", " ")
    with pd.ExcelWriter(config.XLSX_PRINT, engine="openpyxl") as xw:
        df_runs.rename(columns={
            "run_id": "№ замовлення", "isbn": "ISBN", "printhouse": "Код друкарні",
            "order_date": "Дата замовлення", "delivery_date": "Дата надходження",
            "copies": "Тираж, прим.", "cost": "Собівартість 1 прим., грн"}
        ).to_excel(xw, sheet_name="Тиражі", index=False)
        pd.DataFrame(PRINTHOUSES, columns=["Код друкарні", "Назва", "Місто"]).to_excel(
            xw, sheet_name="Друкарні", index=False)

    # 3) JSON – торговельні точки (з одним дублем у іншому регістрі коду)
    js = [{"store_code": s["code"], "name": s["name"], "channel": s["channel"],
           "address": {"city": s["city"], "oblast": s["oblast"]},
           "opened": s["opened"], "active": True} for s in stores]
    dup = dict(js[5])
    dup["store_code"] = dup["store_code"].lower()
    js.append(dup)
    config.JSON_STORES.write_text(json.dumps({"exported": "2026-01-05", "stores": js},
                                             ensure_ascii=False, indent=2), encoding="utf-8")

    # 4) SQLite (ODBC) – облікова БД складу дистриб'ютора
    if config.SQLITE_WMS.exists():
        config.SQLITE_WMS.unlink()
    con = sqlite3.connect(config.SQLITE_WMS)
    con.executescript("""
        CREATE TABLE shipment (ship_id INTEGER PRIMARY KEY, ship_date TEXT NOT NULL,
            store_code TEXT NOT NULL, isbn TEXT NOT NULL, qty INTEGER NOT NULL,
            wholesale_price REAL NOT NULL);
        CREATE TABLE goods_return (return_id INTEGER PRIMARY KEY,
            ship_id INTEGER REFERENCES shipment(ship_id), return_date TEXT NOT NULL,
            qty INTEGER NOT NULL, reason TEXT);
    """)
    con.executemany("INSERT INTO shipment VALUES (:ship_id,:ship_date,:store_code,:isbn,:qty,:wholesale_price)",
                    [s for s in shipments])
    con.executemany("INSERT INTO goods_return VALUES (:return_id,:ship_id,:return_date,:qty,:reason)", returns)
    con.commit()
    con.close()

    # 5) CSV – продажі з дефектами
    df = pd.DataFrame(sales_lines, columns=["date", "store_code", "isbn", "qty", "price", "discount_pct"])
    df = df.sort_values(["date", "store_code"]).reset_index(drop=True)
    df.insert(0, "receipt_no", [f"{r.store_code}-{r.date:%y%m%d}-{i:06d}" for i, r in enumerate(df.itertuples())])
    df["date"] = [d.isoformat() if rng.random() < 0.7 else d.strftime("%d.%m.%Y") for d in df["date"]]
    df["price"] = df["price"].astype(object)
    n = len(df)
    idx = rng.choice(n, size=int(n * 0.004), replace=False)
    df.loc[idx, "isbn"] = [f"{x[:3]}-{x[3:6]}-{x[6:9]}-{x[9:12]}-{x[12]}" for x in df.loc[idx, "isbn"]]
    df.loc[rng.choice(n, 25, replace=False), "isbn"] = "978617000000X"     # невалідний ISBN
    df.loc[rng.choice(n, 18, replace=False), "qty"] = -1                   # від'ємна кількість
    df.loc[rng.choice(n, 22, replace=False), "price"] = ""                 # пропущена ціна
    df.loc[rng.choice(n, 12, replace=False), "store_code"] = "ST999"       # невідома точка
    dups = df.sample(frac=0.006, random_state=7)                           # дублікати чеків
    df = pd.concat([df, dups]).sort_index(kind="stable")
    df.to_csv(config.CSV_SALES, index=False, sep=";", encoding="utf-8")

    # 6) JSONL – експорт колекції відгуків MongoDB
    online = [s["code"] for s in stores if s["channel"] == "Інтернет-магазин"]
    pop_sum = sum(b["pop"] for b in books)
    with open(config.NOSQL_DUMP, "w", encoding="utf-8") as fh:
        rid = 0
        for b in books:
            k = int(rng.poisson(4200 * b["pop"] / pop_sum * (1 + (b["quality"] - 3.5) * 0.6)))
            for _ in range(k):
                rid += 1
                d = max(b["release"], p_start) + timedelta(days=int(rng.integers(0, 600)))
                if d > p_end:
                    continue
                rating = int(np.clip(round(rng.normal(b["quality"], 0.9)), 1, 5))
                doc = {"_id": f"rv{rid:06d}", "product": {"isbn": b["isbn"], "title": b["title"]},
                       "rating": rating,
                       "created_at": {"$date": f"{d.isoformat()}T{rng.integers(8, 23):02d}:15:00Z"},
                       "source_store": random.choice(online) if online else None,
                       "user": {"id": f"u{int(rng.integers(1, 9000)):05d}",
                                "city": random.choice(list(CITY_OF.values()))},
                       "text": random.choice(["Чудова книга", "Рекомендую", "Очікував більшого",
                                              "Якісне видання", "Цікавий сюжет", "Не сподобалось",
                                              "Подарунок для доньки", "Перечитуватиму"]),
                       "helpful_votes": int(rng.poisson(2))}
                if rng.random() < 0.3:
                    doc["tags"] = random.sample(["переклад", "поліграфія", "сюжет", "ціна",
                                                 "ілюстрації", "доставка"], 2)
                fh.write(json.dumps(doc, ensure_ascii=False) + "\n")

    print(f"Видань: {len(books)}, авторів: {len(authors)}, точок продажу: {len(stores)}")
    print(f"Тиражів: {len(runs)}, відвантажень: {len(shipments)}, повернень: {len(returns)}")
    print(f"Рядків продажів (CSV): {len(df)}, відгуків: {rid}")


if __name__ == "__main__":
    main()
