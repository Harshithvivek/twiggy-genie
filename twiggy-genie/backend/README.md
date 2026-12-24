# Twiggy Genie Backend

FastAPI backend with a PostgreSQL database layer built with SQLAlchemy 2.x.
SQLite is not supported.

## Windows setup

Open PowerShell in `twiggy-genie\backend`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `DATABASE_URL` to your PostgreSQL connection. Encode reserved
characters in the password as URL-encoded values (for example, `@` becomes
`%40`). Keep `.env` private and do not commit it.

Example shape:

```text
DATABASE_URL=postgresql+psycopg://postgres:URL_ENCODED_PASSWORD@localhost:5432/twiggy_db
```

The configured database (`twiggy_db`) and PostgreSQL service must already exist
and be running.

## Initialize PostgreSQL tables

```powershell
alembic upgrade head
python -m app.init_db
```

Alembic applies the checked-in migrations. `app.init_db` verifies connectivity,
creates any missing model tables, and prints database table names. Use Alembic
for future schema changes.

Create and apply a future migration with:

```powershell
alembic revision --autogenerate -m "describe schema change"
alembic upgrade head
```

## Inspect and import the dataset

The importer prefers `restaurants.json` and `dishes.json` when present, and
falls back to their CSV mirrors. The observed fields include restaurant
`id/name/city/cuisine/lat/lng/rating/is_open/open_hours/price_band` and dish
`id/restaurant_id/name/veg_type/jain_friendly/spice_level/allergens/price/prep_minutes/rating`.
IDs are linked through dish `restaurant_id` to restaurant `id`.

```powershell
$dataset = "C:\path\to\dataset"
python .\scripts\inspect_dataset.py --dataset-dir $dataset
python .\scripts\seed_database.py --dataset-dir $dataset
```

`seed_database.py` validates fields, imports restaurants before dishes in a
transaction, uses the dataset IDs to avoid duplicates on repeated runs, and
reports failed rows plus final PostgreSQL totals. It expects 120 restaurants
and 3,000 dishes.

```powershell
$env:TWIGGY_DATASET_DIR = $dataset
python -m pytest -q
```

`TWIGGY_DATASET_DIR` enables the dataset import/idempotency integration test.

## Run the API and tests

```powershell
uvicorn app.main:app --reload
python -m pytest -q
```

API docs: http://127.0.0.1:8000/docs

The PostgreSQL integration tests use the same `DATABASE_URL` as the application.
They are skipped when the environment is not configured.
