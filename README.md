# Fuel Accounting System MongoDB

RESTful вебзастосунок для лабораторної роботи 3 з предметної галузі ІС «Облік пально-мастильних матеріалів». Інтерфейс генерується на сервері через Jinja2, дані зберігаються у MongoDB, доступ до БД реалізовано через PyMongo.

## Функціональність

- 4 колекції: `users`, `fuel_types`, `fuel_items`, `issue_records`
- 2 ролі: `admin`, `user`
- повний CRUD для сутності `FuelItem`
- HTML-інтерфейс і JSON API
- окрема сторінка `/mongo` з прикладами `count_documents`, `distinct`, фільтрації та проекції
- змінена OpenAPI документація

## Запуск

Перед запуском має працювати MongoDB на `mongodb://localhost:27017`.

```bash
cd lab3
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

За потреби можна змінити підключення через змінні середовища:

```bash
MONGO_URL=mongodb://localhost:27017
MONGO_DB_NAME=fuel_accounting_lab3
```

Після запуску:

- головна сторінка: `http://127.0.0.1:8000/`
- приклади MongoDB-запитів: `http://127.0.0.1:8000/mongo`
- Swagger UI: `http://127.0.0.1:8000/docs/fuel`
- ReDoc: `http://127.0.0.1:8000/docs/reference`

## Демо-акаунти

- адміністратор: `admin / admin123`
- користувач: `operator / user123`
