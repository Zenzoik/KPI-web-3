from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response, status
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (
    authenticate_user,
    get_api_user,
    get_current_user_from_session,
    hash_password,
    pop_flash,
    require_api_admin,
    set_flash,
)
from app.database import get_db, mongo_db
from app.schemas import (
    FuelItemCreate,
    FuelItemRead,
    FuelItemUpdate,
    FuelTypeRead,
    IssueCreate,
    IssueRecordRead,
)


templates = Jinja2Templates(directory="templates")


def object_id(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404, detail="Документ не знайдено")


def public_fuel_type(fuel_type: dict | None) -> dict:
    if not fuel_type:
        return {"id": "", "name": "Невідомий тип", "description": ""}
    return {
        "id": str(fuel_type["_id"]),
        "name": fuel_type["name"],
        "description": fuel_type.get("description", ""),
    }


def public_fuel(db: Database, fuel: dict | None) -> dict | None:
    if not fuel:
        return None

    fuel_type = db.fuel_types.find_one({"_id": fuel["fuel_type_id"]})
    return {
        "id": str(fuel["_id"]),
        "name": fuel["name"],
        "supplier": fuel["supplier"],
        "quantity_liters": fuel["quantity_liters"],
        "unit_price": fuel["unit_price"],
        "description": fuel.get("description", ""),
        "fuel_type_id": str(fuel["fuel_type_id"]),
        "fuel_type": public_fuel_type(fuel_type),
    }


def public_issue(db: Database, issue: dict) -> dict:
    fuel = db.fuel_items.find_one({"_id": issue["fuel_item_id"]})
    return {
        "id": str(issue["_id"]),
        "user_id": str(issue["user_id"]),
        "amount_liters": issue["amount_liters"],
        "destination": issue["destination"],
        "issued_at": issue["issued_at"],
        "fuel_item": public_fuel(db, fuel),
    }


def seed_database(db: Database) -> None:
    db.users.create_index("username", unique=True)
    db.fuel_types.create_index("name", unique=True)

    if db.users.count_documents({}) == 0:
        db.users.insert_many(
            [
                {
                    "username": "admin",
                    "full_name": "Адміністратор",
                    "hashed_password": hash_password("admin123"),
                    "role": "admin",
                },
                {
                    "username": "operator",
                    "full_name": "Оператор складу",
                    "hashed_password": hash_password("user123"),
                    "role": "user",
                },
            ]
        )

    if db.fuel_types.count_documents({}) == 0:
        result = db.fuel_types.insert_many(
            [
                {"name": "Дизель", "description": "Пальне для вантажного транспорту та тракторів."},
                {"name": "Бензин А-95", "description": "Пальне для легкових автомобілів."},
                {"name": "Моторна олива", "description": "Мастильні матеріали для техніки."},
            ]
        )
        diesel_id, gasoline_id, oil_id = result.inserted_ids
        db.fuel_items.insert_many(
            [
                {
                    "name": "Дизель Euro 5",
                    "supplier": "OKKO",
                    "quantity_liters": 5200,
                    "unit_price": 56,
                    "description": "Основний запас дизельного пального.",
                    "fuel_type_id": diesel_id,
                },
                {
                    "name": "Бензин А-95 резерв",
                    "supplier": "WOG",
                    "quantity_liters": 2800,
                    "unit_price": 59,
                    "description": "Резерв для службових авто.",
                    "fuel_type_id": gasoline_id,
                },
                {
                    "name": "Олива 10W-40",
                    "supplier": "Shell",
                    "quantity_liters": 650,
                    "unit_price": 185,
                    "description": "Олива для планового обслуговування.",
                    "fuel_type_id": oil_id,
                },
            ]
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_database(mongo_db)
    yield


app = FastAPI(
    title="Fuel Accounting System MongoDB",
    description="RESTful application for accounting fuel and lubricants with MongoDB and PyMongo.",
    version="3.0.0",
    docs_url="/docs/fuel",
    redoc_url="/docs/reference",
    openapi_url="/api/openapi.json",
    swagger_ui_parameters={"defaultModelsExpandDepth": -1, "docExpansion": "list"},
    lifespan=lifespan,
)
app.add_middleware(SessionMiddleware, secret_key="change-this-secret-in-production")
app.mount("/static", StaticFiles(directory="static"), name="static")


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title="Fuel Accounting MongoDB API",
        version="3.0.0",
        description=(
            "API for an information system 'Fuel and Lubricants Accounting'. "
            "Data is stored in MongoDB collections and accessed through PyMongo."
        ),
        routes=app.routes,
    )
    schema["info"]["contact"] = {"name": "KPI Lab Demo"}
    schema["servers"] = [{"url": "http://127.0.0.1:8000", "description": "Local server"}]
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi


def template_context(request: Request, db: Database, **context):
    payload = {
        "request": request,
        "current_user": get_current_user_from_session(request, db),
        "flash_message": pop_flash(request),
    }
    payload.update(context)
    return payload


def require_html_user(request: Request, db: Database) -> dict | RedirectResponse:
    user = get_current_user_from_session(request, db)
    if user:
        return user
    set_flash(request, "Спочатку увійдіть у систему.")
    return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)


def require_html_admin(request: Request, db: Database) -> dict | RedirectResponse:
    user = get_current_user_from_session(request, db)
    if user and user["role"] == "admin":
        return user
    set_flash(request, "Доступ лише для адміністратора.")
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)


def fuel_form_to_document(
    name: str,
    supplier: str,
    quantity_liters: int,
    unit_price: int,
    description: str,
    fuel_type_id: str,
) -> dict:
    return {
        "name": name,
        "supplier": supplier,
        "quantity_liters": quantity_liters,
        "unit_price": unit_price,
        "description": description,
        "fuel_type_id": object_id(fuel_type_id),
    }


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(request: Request, db: Database = Depends(get_db)):
    fuels = [public_fuel(db, fuel) for fuel in db.fuel_items.find().sort("name", ASCENDING).limit(6)]
    fuel_types = [public_fuel_type(fuel_type) for fuel_type in db.fuel_types.find().sort("name", ASCENDING)]
    return templates.TemplateResponse(
        "index.html",
        template_context(request, db, fuels=fuels, fuel_types=fuel_types),
    )


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request, db: Database = Depends(get_db)):
    return templates.TemplateResponse("login.html", template_context(request, db))


@app.post("/login", include_in_schema=False)
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Database = Depends(get_db),
):
    user = authenticate_user(db, username, password)
    if not user:
        set_flash(request, "Невірний логін або пароль.")
        return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)
    request.session["user_id"] = user["id"]
    set_flash(request, f"Вхід виконано як {user['full_name']}.")
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/logout", include_in_schema=False)
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/fuels", response_class=HTMLResponse, include_in_schema=False)
def fuels_page(request: Request, db: Database = Depends(get_db)):
    fuels = [public_fuel(db, fuel) for fuel in db.fuel_items.find().sort("name", ASCENDING)]
    return templates.TemplateResponse("books/list.html", template_context(request, db, fuels=fuels))


@app.get("/fuels/{fuel_id}", response_class=HTMLResponse, include_in_schema=False)
def fuel_detail(fuel_id: str, request: Request, db: Database = Depends(get_db)):
    fuel = public_fuel(db, db.fuel_items.find_one({"_id": object_id(fuel_id)}))
    if not fuel:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    return templates.TemplateResponse("books/detail.html", template_context(request, db, fuel=fuel))


@app.get("/fuel-types", response_class=HTMLResponse, include_in_schema=False)
def fuel_types_page(request: Request, db: Database = Depends(get_db)):
    fuel_types = []
    for fuel_type in db.fuel_types.find().sort("name", ASCENDING):
        item = public_fuel_type(fuel_type)
        item["fuels"] = list(db.fuel_items.find({"fuel_type_id": fuel_type["_id"]}))
        fuel_types.append(item)
    return templates.TemplateResponse("categories/list.html", template_context(request, db, fuel_types=fuel_types))


@app.get("/issues", response_class=HTMLResponse, include_in_schema=False)
def issues_page(request: Request, db: Database = Depends(get_db)):
    user = require_html_user(request, db)
    if isinstance(user, RedirectResponse):
        return user

    query = {}
    if user["role"] != "admin":
        query["user_id"] = user["_id"]
    issues = [public_issue(db, issue) for issue in db.issue_records.find(query).sort("issued_at", DESCENDING)]
    return templates.TemplateResponse(
        "borrowings/list.html",
        template_context(request, db, issues=issues, current_user=user),
    )


@app.post("/fuels/{fuel_id}/issue", include_in_schema=False)
def issue_fuel(
    fuel_id: str,
    request: Request,
    amount_liters: int = Form(...),
    destination: str = Form(...),
    db: Database = Depends(get_db),
):
    user = require_html_user(request, db)
    if isinstance(user, RedirectResponse):
        return user

    fuel = db.fuel_items.find_one({"_id": object_id(fuel_id)})
    if not fuel:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    if amount_liters < 1:
        set_flash(request, "Обсяг видачі має бути більшим за нуль.")
        return RedirectResponse(f"/fuels/{fuel_id}", status_code=status.HTTP_303_SEE_OTHER)
    if fuel["quantity_liters"] < amount_liters:
        set_flash(request, "Недостатній залишок на складі.")
        return RedirectResponse(f"/fuels/{fuel_id}", status_code=status.HTTP_303_SEE_OTHER)

    db.fuel_items.update_one({"_id": fuel["_id"]}, {"$inc": {"quantity_liters": -amount_liters}})
    db.issue_records.insert_one(
        {
            "user_id": user["_id"],
            "fuel_item_id": fuel["_id"],
            "amount_liters": amount_liters,
            "destination": destination,
            "issued_at": datetime.utcnow(),
        }
    )
    set_flash(request, "Операцію видачі ПММ зафіксовано.")
    return RedirectResponse("/issues", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/mongo", response_class=HTMLResponse, include_in_schema=False)
def mongo_page(request: Request, db: Database = Depends(get_db)):
    stats = {
        "fuel_count": db.fuel_items.count_documents({}),
        "issue_count": db.issue_records.count_documents({}),
        "suppliers": db.fuel_items.distinct("supplier"),
        "low_stock": [public_fuel(db, fuel) for fuel in db.fuel_items.find({"quantity_liters": {"$lt": 1000}})],
        "projection": list(db.fuel_items.find({}, {"name": 1, "quantity_liters": 1}).sort("quantity_liters", ASCENDING)),
    }
    for item in stats["projection"]:
        item["id"] = str(item["_id"])
    return templates.TemplateResponse("mongo.html", template_context(request, db, stats=stats))


@app.get("/admin/fuels/new", response_class=HTMLResponse, include_in_schema=False)
def new_fuel_form(request: Request, db: Database = Depends(get_db)):
    user = require_html_admin(request, db)
    if isinstance(user, RedirectResponse):
        return user
    fuel_types = [public_fuel_type(fuel_type) for fuel_type in db.fuel_types.find().sort("name", ASCENDING)]
    return templates.TemplateResponse(
        "books/form.html",
        template_context(
            request,
            db,
            fuel=None,
            fuel_types=fuel_types,
            form_action="/admin/fuels",
            submit_label="Створити позицію ПММ",
            current_user=user,
        ),
    )


@app.post("/admin/fuels", include_in_schema=False)
def create_fuel_html(
    request: Request,
    name: str = Form(...),
    supplier: str = Form(...),
    quantity_liters: int = Form(...),
    unit_price: int = Form(...),
    description: str = Form(""),
    fuel_type_id: str = Form(...),
    db: Database = Depends(get_db),
):
    user = require_html_admin(request, db)
    if isinstance(user, RedirectResponse):
        return user
    db.fuel_items.insert_one(
        fuel_form_to_document(name, supplier, quantity_liters, unit_price, description, fuel_type_id)
    )
    set_flash(request, "Позицію ПММ створено.")
    return RedirectResponse("/fuels", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/admin/fuels/{fuel_id}/edit", response_class=HTMLResponse, include_in_schema=False)
def edit_fuel_form(fuel_id: str, request: Request, db: Database = Depends(get_db)):
    user = require_html_admin(request, db)
    if isinstance(user, RedirectResponse):
        return user
    fuel = public_fuel(db, db.fuel_items.find_one({"_id": object_id(fuel_id)}))
    if not fuel:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    fuel_types = [public_fuel_type(fuel_type) for fuel_type in db.fuel_types.find().sort("name", ASCENDING)]
    return templates.TemplateResponse(
        "books/form.html",
        template_context(
            request,
            db,
            fuel=fuel,
            fuel_types=fuel_types,
            form_action=f"/admin/fuels/{fuel_id}/edit",
            submit_label="Оновити позицію ПММ",
            current_user=user,
        ),
    )


@app.post("/admin/fuels/{fuel_id}/edit", include_in_schema=False)
def update_fuel_html(
    fuel_id: str,
    request: Request,
    name: str = Form(...),
    supplier: str = Form(...),
    quantity_liters: int = Form(...),
    unit_price: int = Form(...),
    description: str = Form(""),
    fuel_type_id: str = Form(...),
    db: Database = Depends(get_db),
):
    user = require_html_admin(request, db)
    if isinstance(user, RedirectResponse):
        return user
    result = db.fuel_items.update_one(
        {"_id": object_id(fuel_id)},
        {"$set": fuel_form_to_document(name, supplier, quantity_liters, unit_price, description, fuel_type_id)},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    set_flash(request, "Позицію ПММ оновлено.")
    return RedirectResponse(f"/fuels/{fuel_id}", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/admin/fuels/{fuel_id}/delete", include_in_schema=False)
def delete_fuel_html(fuel_id: str, request: Request, db: Database = Depends(get_db)):
    user = require_html_admin(request, db)
    if isinstance(user, RedirectResponse):
        return user
    result = db.fuel_items.delete_one({"_id": object_id(fuel_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    db.issue_records.delete_many({"fuel_item_id": object_id(fuel_id)})
    set_flash(request, "Позицію ПММ видалено.")
    return RedirectResponse("/fuels", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/api/fuel-types", response_model=list[FuelTypeRead], tags=["Fuel Types"])
def api_fuel_types(db: Database = Depends(get_db), _: dict = Depends(get_api_user)):
    return [public_fuel_type(fuel_type) for fuel_type in db.fuel_types.find().sort("name", ASCENDING)]


@app.get("/api/fuels", response_model=list[FuelItemRead], tags=["Fuel Items"])
def api_fuels(db: Database = Depends(get_db), _: dict = Depends(get_api_user)):
    return [public_fuel(db, fuel) for fuel in db.fuel_items.find().sort("name", ASCENDING)]


@app.get("/api/fuels/{fuel_id}", response_model=FuelItemRead, tags=["Fuel Items"])
def api_fuel_detail(fuel_id: str, db: Database = Depends(get_db), _: dict = Depends(get_api_user)):
    fuel = public_fuel(db, db.fuel_items.find_one({"_id": object_id(fuel_id)}))
    if not fuel:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    return fuel


@app.post(
    "/api/fuels",
    response_model=FuelItemRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Fuel Items"],
    summary="Create a fuel item",
)
def api_create_fuel(payload: FuelItemCreate, db: Database = Depends(get_db), _: dict = Depends(require_api_admin)):
    data = payload.model_dump()
    data["fuel_type_id"] = object_id(data["fuel_type_id"])
    result = db.fuel_items.insert_one(data)
    return public_fuel(db, db.fuel_items.find_one({"_id": result.inserted_id}))


@app.put("/api/fuels/{fuel_id}", response_model=FuelItemRead, tags=["Fuel Items"], summary="Update fuel item")
def api_update_fuel(
    fuel_id: str,
    payload: FuelItemUpdate,
    db: Database = Depends(get_db),
    _: dict = Depends(require_api_admin),
):
    data = payload.model_dump()
    data["fuel_type_id"] = object_id(data["fuel_type_id"])
    result = db.fuel_items.update_one({"_id": object_id(fuel_id)}, {"$set": data})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    return public_fuel(db, db.fuel_items.find_one({"_id": object_id(fuel_id)}))


@app.delete(
    "/api/fuels/{fuel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Fuel Items"],
    summary="Delete fuel item",
)
def api_delete_fuel(fuel_id: str, db: Database = Depends(get_db), _: dict = Depends(require_api_admin)):
    fuel_object_id = object_id(fuel_id)
    result = db.fuel_items.delete_one({"_id": fuel_object_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    db.issue_records.delete_many({"fuel_item_id": fuel_object_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/issues", response_model=list[IssueRecordRead], tags=["Issues"])
def api_issues(db: Database = Depends(get_db), user: dict = Depends(get_api_user)):
    query = {}
    if user["role"] != "admin":
        query["user_id"] = user["_id"]
    return [public_issue(db, issue) for issue in db.issue_records.find(query).sort("issued_at", DESCENDING)]


@app.post(
    "/api/issues/{fuel_id}",
    response_model=IssueRecordRead,
    status_code=status.HTTP_201_CREATED,
    tags=["Issues"],
    summary="Issue fuel from stock",
)
def api_issue_fuel(
    fuel_id: str,
    payload: IssueCreate,
    db: Database = Depends(get_db),
    user: dict = Depends(get_api_user),
):
    fuel = db.fuel_items.find_one({"_id": object_id(fuel_id)})
    if not fuel:
        raise HTTPException(status_code=404, detail="Позицію ПММ не знайдено")
    if fuel["quantity_liters"] < payload.amount_liters:
        raise HTTPException(status_code=400, detail="Недостатній залишок на складі")

    db.fuel_items.update_one({"_id": fuel["_id"]}, {"$inc": {"quantity_liters": -payload.amount_liters}})
    result = db.issue_records.insert_one(
        {
            "user_id": user["_id"],
            "fuel_item_id": fuel["_id"],
            "amount_liters": payload.amount_liters,
            "destination": payload.destination,
            "issued_at": datetime.utcnow(),
        }
    )
    return public_issue(db, db.issue_records.find_one({"_id": result.inserted_id}))


@app.get("/api/mongo/stock-report", tags=["MongoDB"])
def api_mongo_stock_report(db: Database = Depends(get_db), _: dict = Depends(get_api_user)):
    return {
        "fuel_count": db.fuel_items.count_documents({}),
        "issue_count": db.issue_records.count_documents({}),
        "suppliers": db.fuel_items.distinct("supplier"),
        "low_stock": [public_fuel(db, fuel) for fuel in db.fuel_items.find({"quantity_liters": {"$lt": 1000}})],
    }
