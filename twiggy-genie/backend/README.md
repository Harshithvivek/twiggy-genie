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

## Apply PostgreSQL migrations

```powershell
alembic upgrade head
```

The checked-in migrations create the original schema and add the commerce API's
profile name and nullable restaurant delivery ETA. The API verifies PostgreSQL
connectivity at startup and does not create or recreate tables. Use Alembic for
future schema changes.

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
OpenAPI schema: http://127.0.0.1:8000/openapi.json

The `.env` file must define `JWT_SECRET_KEY` with a private random value of at
least 32 characters. `JWT_ALGORITHM` is restricted to `HS256`;
`ACCESS_TOKEN_EXPIRE_MINUTES` defaults to 60. Never commit `.env`.

To expose the order lifecycle simulator locally, set `APP_ENV=development` and
provide a private `SIMULATOR_TOKEN` in `.env`; send it in the
`X-Simulator-Token` header. The simulator route is not mounted without this
configuration and is never mounted when `APP_ENV` is not `development`.

## Commerce API

All paths below are under `/api`. Except for restaurant discovery/menu and
registration/login, endpoints require `Authorization: Bearer <access_token>`.
Swagger supports signing in through the `Authorize` button.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/auth/register` | Register; passwords are stored as Argon2 hashes |
| POST | `/auth/login` | Authenticate and return a JWT |
| GET | `/auth/me` | Return the authenticated account |
| GET, PUT | `/profile` | Read or replace the authenticated user's contact and food-safety profile |
| GET | `/restaurants` | Search, filter, sort, and paginate imported restaurants |
| GET | `/restaurants/{restaurant_id}` | Get an imported restaurant |
| GET | `/restaurants/{restaurant_id}/menu` | Get imported dishes with availability and dietary metadata |
| GET | `/cart` | Get the authenticated user's open cart and totals |
| POST | `/cart/items` | Add a current, available dish at its database price |
| PUT | `/cart/items/{item_id}` | Update an owned cart item's quantity |
| DELETE | `/cart/items/{item_id}` | Remove an owned cart item |
| DELETE | `/cart` | Clear the authenticated user's open cart |
| POST | `/orders/preview` | Validate the cart and issue a short-lived confirmation; does not place an order |
| POST | `/orders` | Place an order with the preview confirmation and explicit `confirm: true` |
| GET | `/orders` | List the authenticated user's orders |
| GET | `/orders/{order_id}` | Track an owned order |
| POST | `/orders/{order_id}/cancel` | Cancel an owned order while it remains `PLACED` |
| POST | `/dev/orders/{order_id}/advance` | Development-only lifecycle simulator, protected by `X-Simulator-Token` |

Restaurant search parameters include `city`, `cuisine`,
`vegetarian_available`, `min_price`, `max_price`, `min_rating`,
`max_delivery_eta`, `sort_by`, `sort_order`, `page`, and `page_size`.
`delivery_eta_minutes` is nullable because the imported dataset has no verified
delivery ETA values. The maximum-ETA filter therefore only returns restaurants
whose ETA is populated; the API does not fabricate ETA values.

Order previews validate dietary preference, declared allergens, dish
availability, and restaurant open status. Current data has no configured
delivery-fee schedule, so previews report a zero delivery fee. A changed cart
or expired/used confirmation requires a fresh preview.

Commerce and database integration tests use the PostgreSQL URL in `.env`.
Commerce tests wrap each test in an outer transaction and roll it back, so they
do not remove or alter the imported catalog. They are skipped when PostgreSQL
is not configured.

## MCP server, Genie agent, and React frontend

The MCP server is mounted on the FastAPI application at
`http://127.0.0.1:8000/mcp`. It exposes exactly eight tools and validates the
existing JWT bearer token on every request.

Configure the agent with an OpenAI-compatible provider:

```text
OPENAI_API_KEY=your-provider-api-key
OPENAI_BASE_URL=https://your-compatible-provider.example/v1
OPENAI_MODEL=your-model-name
```

`OPENAI_BASE_URL` is optional for OpenAI. Keep provider credentials in `.env`
and never add them to frontend files. The frontend chat endpoint is
`POST /api/genie/chat`; it streams safe status, tool, result, and final events.

Start the backend:

```powershell
uvicorn app.main:app --reload
```

Start the React frontend in a second terminal:

```powershell
Set-Location C:\Users\Harshith Vivek\OneDrive\Desktop\twiggy\twiggy-genie\frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

Run MCP and backend tests:

```powershell
python -m pytest -q
python .\scripts\evaluate_agent.py --json
```

The evaluation script is a deterministic mocked routing report. It does not
claim a real LLM success rate and does not make provider API calls.
