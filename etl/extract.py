"""Етап Extract: вилучення даних із шести зовнішніх джерел.

Кожна функція повертає «сирі» дані у вигляді pandas.DataFrame
(або словника DataFrame) без бізнес-перетворень.
"""
from __future__ import annotations

import json
from xml.etree import ElementTree as ET

import pandas as pd

import config


# 1. XML: ONIX-подібний каталог видань ---------------------------------------
def extract_xml_catalog(path=config.XML_CATALOG) -> dict[str, pd.DataFrame]:
    root = ET.parse(path).getroot()
    publishers = [{"publisher_code": p.get("code"), "name": p.text, "city": p.get("city")}
                  for p in root.iterfind("Publishers/Publisher")]
    authors = [{"author_code": a.get("code"), "full_name": a.text, "country": a.get("country")}
               for a in root.iterfind("Contributors/Contributor")]
    books, prices, links = [], [], []
    for p in root.iterfind("Product"):
        isbn = p.findtext("ISBN13")
        subj = p.find("Subject")
        books.append({
            "isbn": isbn, "title": p.findtext("Title"),
            "category": subj.get("category"), "genre": subj.text,
            "publisher_code": p.findtext("PublisherRef"),
            "pub_date": p.findtext("PublishingDate"), "pages": p.findtext("PageCount"),
            "format": p.findtext("Format"), "cover_type": p.findtext("Binding"),
        })
        for pr in p.iterfind("Prices/Price"):
            prices.append({"isbn": isbn, "price": pr.text, "valid_from": pr.get("valid_from")})
        for c in p.iterfind("ContributorRef"):
            links.append({"isbn": isbn, "author_code": c.text, "author_order": c.get("sequence")})
    return {"publisher": pd.DataFrame(publishers), "author": pd.DataFrame(authors),
            "book": pd.DataFrame(books), "price": pd.DataFrame(prices),
            "book_author": pd.DataFrame(links)}


# 2. XLSX: тиражі та друкарні ------------------------------------------------
def extract_xlsx_print(path=config.XLSX_PRINT) -> dict[str, pd.DataFrame]:
    sheets = pd.read_excel(path, sheet_name=None, dtype=str)
    runs = sheets["Тиражі"].rename(columns={
        "№ замовлення": "run_code", "ISBN": "isbn", "Код друкарні": "printhouse_code",
        "Дата замовлення": "order_date", "Дата надходження": "delivery_date",
        "Тираж, прим.": "copies", "Собівартість 1 прим., грн": "cost_per_copy"})
    ph = sheets["Друкарні"].rename(columns={"Код друкарні": "printhouse_code",
                                            "Назва": "name", "Місто": "city"})
    return {"print_run": runs, "printhouse": ph}


# 3. JSON: торговельні точки -------------------------------------------------
def extract_json_stores(path=config.JSON_STORES) -> pd.DataFrame:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return pd.json_normalize(doc["stores"]).rename(columns={
        "address.city": "city", "address.oblast": "oblast"})


# 4. ODBC: облікова БД складу дистриб'ютора ----------------------------------
def extract_odbc_wms(conn_str: str = config.ODBC_CONN_STR) -> dict[str, pd.DataFrame]:
    import pyodbc  # підключення через диспетчер драйверів unixODBC / Windows ODBC

    con = pyodbc.connect(conn_str)
    try:
        out = {}
        for name, sql in {
            "shipment": "SELECT ship_id, ship_date, store_code, isbn, qty, wholesale_price "
                        "FROM shipment",
            "goods_return": "SELECT return_id, ship_id, return_date, qty, reason "
                            "FROM goods_return",
        }.items():
            cur = con.cursor()
            cur.execute(sql)
            cols = [c[0] for c in cur.description]
            out[name] = pd.DataFrame.from_records(cur.fetchall(), columns=cols)
        return out
    finally:
        con.close()


# 5. CSV: продажі POS-терміналів ---------------------------------------------
def extract_csv_sales(path=config.CSV_SALES) -> pd.DataFrame:
    return pd.read_csv(path, sep=";", dtype=str, keep_default_na=False, encoding="utf-8")


# 6. NoSQL: відгуки з MongoDB ------------------------------------------------
def get_mongo_collection():
    """Повертає колекцію MongoDB. Якщо сервер не налаштовано (BOOKDW_MONGO_URI),
    використовується in-memory емулятор mongomock із тим самим API pymongo,
    у який імпортується дамп колекції (аналог утиліти mongoimport)."""
    if config.MONGO_URI:
        import pymongo
        return pymongo.MongoClient(config.MONGO_URI)[config.MONGO_DB][config.MONGO_COLLECTION]
    import mongomock
    from datetime import datetime

    coll = mongomock.MongoClient()[config.MONGO_DB][config.MONGO_COLLECTION]
    docs = []
    with open(config.NOSQL_DUMP, encoding="utf-8") as fh:
        for line in fh:
            d = json.loads(line)
            d["created_at"] = datetime.fromisoformat(d["created_at"]["$date"].replace("Z", "+00:00"))
            docs.append(d)
    coll.insert_many(docs)
    return coll


def extract_nosql_reviews(since=None) -> pd.DataFrame:
    coll = get_mongo_collection()
    match = {"rating": {"$exists": True}}
    if since is not None:
        match["created_at"] = {"$gt": since}           # інкрементне вилучення
    pipeline = [
        {"$match": match},
        {"$project": {"_id": 1, "isbn": "$product.isbn", "rating": 1, "created_at": 1,
                      "store_code": "$source_store", "user_city": "$user.city",
                      "helpful_votes": 1, "text": 1}},
    ]
    rows = list(coll.aggregate(pipeline))
    df = pd.DataFrame(rows)
    df["text_len"] = df["text"].str.len()
    return df.drop(columns=["text"]).rename(columns={"_id": "review_id"})
