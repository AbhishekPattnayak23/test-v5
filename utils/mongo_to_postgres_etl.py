import os
import sys
import json
import logging
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from dotenv import load_dotenv

# Add parent directory to sys.path to resolve ModuleNotFoundError when running directly
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data_connectors.mongo_service import MongoDBService
from data_connectors.postgresql_service import AsyncPostgresService

load_dotenv()

logger = logging.getLogger(__name__)


# =========================================================
# TRANSFORM
# =========================================================

def transform_product(doc: Dict[str, Any]) -> Dict[str, Any]:
    def _ensure_list(val: Any) -> list:
        if val is None:
            return []
        if isinstance(val, list):
            return val
        if isinstance(val, str):
            return [c.strip() for c in val.split(',') if c.strip()]
        return [val]

    def _parse_rating(val: Any) -> float:
        if not val:
            return 0.0
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            import re
            match = re.search(r'[\d.]+', val)
            if match:
                try:
                    return float(match.group(0))
                except ValueError:
                    pass
        return 0.0

    tp = doc.get("travel_plan", {})
    core = tp.get("static_core", {})

    duration = core.get("duration", {})
    pricing = core.get("package_price", {})

    mongo_id = str(doc.get("_id"))

    logger.info(f"Transforming product: {tp.get('product_name')}")

    return {
        "mongo_id": mongo_id,
        "product_name": tp.get("product_name"),
        "product_type": tp.get("product_type"),
        "product_title": tp.get("product_title"),
        "description": tp.get("product_title_description"),
        "rating": _parse_rating(tp.get("product_ratings")),

        "duration_nights": duration.get("nights"),
        "duration_days": duration.get("days"),

        "countries": _ensure_list(core.get("country", [])),
        "base_route": _ensure_list(core.get("base_route", [])),
        "cities_covered": _ensure_list(core.get("cities_covered", [])),

        "starting_price": pricing.get("price_per_person"),
        "currency": "INR",
        "negotiable": pricing.get("negotiable", False),

        "transport": core.get("transport_included", {}),
        "hotel_plan": core.get("hotel_plan", {}),
        "meals": core.get("meals", {}),

        "itinerary": _ensure_list(core.get("itinerary", [])),

        "inclusions": _ensure_list(core.get("inclusions", [])),
        "exclusions": _ensure_list(core.get("exclusions", [])),

        "customization": tp.get("customization", {}),
        "negotiation": tp.get("negotiation", {}),

        "reasons": _ensure_list(doc.get("reasons", [])),
        "best_season": _ensure_list(doc.get("best_season", []))
    }


# =========================================================
# SYNC META
# =========================================================

async def get_last_sync_time(
    postgres_service: AsyncPostgresService
) -> Optional[datetime]:

    await postgres_service.execute("""
        CREATE TABLE IF NOT EXISTS sync_meta (
            id INT PRIMARY KEY,
            last_sync TIMESTAMPTZ
        )
    """)

    row = await postgres_service.fetch_one(
        "SELECT last_sync FROM sync_meta WHERE id = 1"
    )

    return row["last_sync"] if row else None


async def update_last_sync_time(
    postgres_service: AsyncPostgresService,
    ts: datetime
):
    await postgres_service.execute("""
        INSERT INTO sync_meta (id, last_sync)
        VALUES (1, $1)
        ON CONFLICT (id)
        DO UPDATE SET last_sync = EXCLUDED.last_sync
    """, ts)


# =========================================================
# SETUP TABLES
# =========================================================

async def setup_postgres_tables(
    postgres_service: AsyncPostgresService
):

    # =====================================================
    # PRODUCTS
    # =====================================================

    await postgres_service.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            mongo_id TEXT UNIQUE NOT NULL,

            product_name TEXT,
            product_type TEXT,
            product_title TEXT,
            description TEXT,

            rating FLOAT,

            duration_nights INT,
            duration_days INT,

            countries TEXT[],
            base_route TEXT[],
            cities_covered TEXT[],

            starting_price NUMERIC,
            currency TEXT,
            negotiable BOOLEAN DEFAULT FALSE,

            transport JSONB,
            hotel_plan JSONB,
            meals JSONB,

            customization JSONB,
            negotiation JSONB,

            reasons TEXT[],
            best_season TEXT[],

            search_vector tsvector,

            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # =====================================================
    # ITINERARY DAYS
    # =====================================================

    await postgres_service.execute("""
        CREATE TABLE IF NOT EXISTS itinerary_days (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            product_id UUID
            REFERENCES products(id)
            ON DELETE CASCADE,

            day_number INT,

            title TEXT,
            destination TEXT,
            description TEXT,

            excursions JSONB
        )
    """)

    # =====================================================
    # INCLUSIONS
    # =====================================================

    await postgres_service.execute("""
        CREATE TABLE IF NOT EXISTS inclusions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            product_id UUID
            REFERENCES products(id)
            ON DELETE CASCADE,

            item TEXT
        )
    """)

    # =====================================================
    # EXCLUSIONS
    # =====================================================

    await postgres_service.execute("""
        CREATE TABLE IF NOT EXISTS exclusions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            product_id UUID
            REFERENCES products(id)
            ON DELETE CASCADE,

            item TEXT
        )
    """)

    # =====================================================
    # INDEXES
    # =====================================================

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_name
        ON products(product_name)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_type
        ON products(product_type)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_price
        ON products(starting_price)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_rating
        ON products(rating)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_countries
        ON products USING GIN(countries)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_reasons
        ON products USING GIN(reasons)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_customization
        ON products USING GIN(customization)
    """)

    await postgres_service.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_search
        ON products USING GIN(search_vector)
    """)


# =========================================================
# UPSERT PRODUCT
# =========================================================

async def upsert_product(
    postgres_service: AsyncPostgresService,
    product: Dict[str, Any]
):

    query = """
        INSERT INTO products (
            mongo_id,
            product_name,
            product_type,
            product_title,
            description,

            rating,

            duration_nights,
            duration_days,

            countries,
            base_route,
            cities_covered,

            starting_price,
            currency,
            negotiable,

            transport,
            hotel_plan,
            meals,

            customization,
            negotiation,

            reasons,
            best_season,

            search_vector
        )
        VALUES (
            $1, $2, $3, $4, $5,
            $6,
            $7, $8,
            $9, $10, $11,
            $12, $13, $14,
            $15, $16, $17,
            $18, $19,
            $20, $21,

            to_tsvector(
                coalesce($2, '') || ' ' ||
                coalesce($3, '') || ' ' ||
                coalesce($4, '') || ' ' ||
                coalesce($5, '')
            )
        )

        ON CONFLICT (mongo_id)
        DO UPDATE SET
            product_name = EXCLUDED.product_name,
            product_type = EXCLUDED.product_type,
            product_title = EXCLUDED.product_title,
            description = EXCLUDED.description,
            rating = EXCLUDED.rating,

            duration_nights = EXCLUDED.duration_nights,
            duration_days = EXCLUDED.duration_days,

            countries = EXCLUDED.countries,
            base_route = EXCLUDED.base_route,
            cities_covered = EXCLUDED.cities_covered,

            starting_price = EXCLUDED.starting_price,
            currency = EXCLUDED.currency,
            negotiable = EXCLUDED.negotiable,

            transport = EXCLUDED.transport,
            hotel_plan = EXCLUDED.hotel_plan,
            meals = EXCLUDED.meals,

            customization = EXCLUDED.customization,
            negotiation = EXCLUDED.negotiation,

            reasons = EXCLUDED.reasons,
            best_season = EXCLUDED.best_season,

            search_vector = EXCLUDED.search_vector,

            updated_at = CURRENT_TIMESTAMP

        RETURNING id
    """

    product_row = await postgres_service.fetch_one(
        query,

        product["mongo_id"],
        product["product_name"],
        product["product_type"],
        product["product_title"],
        product["description"],

        product["rating"],

        product["duration_nights"],
        product["duration_days"],

        product["countries"],
        product["base_route"],
        product["cities_covered"],

        product["starting_price"],
        product["currency"],
        product["negotiable"],

        json.dumps(product["transport"]),
        json.dumps(product["hotel_plan"]),
        json.dumps(product["meals"]),

        json.dumps(product["customization"]),
        json.dumps(product["negotiation"]),

        product["reasons"],
        product["best_season"]
    )

    if not product_row:
        logger.error(
            f"Failed to upsert product {product['mongo_id']}"
        )
        return

    product_id = product_row["id"]

    # =====================================================
    # CHILD TABLES
    # =====================================================

    async with (await postgres_service.transaction()) as conn:

        async with conn.transaction():

            # ==============================================
            # ITINERARY
            # ==============================================

            await conn.execute("""
                DELETE FROM itinerary_days
                WHERE product_id = $1
            """, product_id)

            for day in product["itinerary"]:

                await conn.execute("""
                    INSERT INTO itinerary_days (
                        product_id,
                        day_number,
                        title,
                        destination,
                        description,
                        excursions
                    )
                    VALUES ($1, $2, $3, $4, $5, $6)
                """,

                product_id,

                day.get("day"),
                day.get("title"),
                day.get("destination"),
                day.get("description"),

                json.dumps(
                    day.get("excursion_sightseeing", [])
                )
                )

            # ==============================================
            # INCLUSIONS
            # ==============================================

            await conn.execute("""
                DELETE FROM inclusions
                WHERE product_id = $1
            """, product_id)

            for item in product["inclusions"]:

                await conn.execute("""
                    INSERT INTO inclusions (
                        product_id,
                        item
                    )
                    VALUES ($1, $2)
                """,

                product_id,
                item
                )

            # ==============================================
            # EXCLUSIONS
            # ==============================================

            await conn.execute("""
                DELETE FROM exclusions
                WHERE product_id = $1
            """, product_id)

            for item in product["exclusions"]:

                await conn.execute("""
                    INSERT INTO exclusions (
                        product_id,
                        item
                    )
                    VALUES ($1, $2)
                """,

                product_id,
                item
                )

    logger.info(
        f"Successfully synced product: "
        f"{product['product_name']}"
    )


# =========================================================
# RUN SYNC
# =========================================================

async def run_sync():

    mongo_uri = os.getenv("MONGO_URI")
    mongo_db_name = os.getenv("MONGO_DB_NAME")

    mongo_service = MongoDBService(
        mongo_uri,
        mongo_db_name
    )

    postgres_url = os.getenv("POSTGRES_URL")
    if not postgres_url:
        from urllib.parse import quote_plus
        pg_host = os.getenv("PG_HOST")
        pg_user = os.getenv("PG_USER")
        pg_password = quote_plus(os.getenv("PG_PASSWORD", ""))
        pg_database = os.getenv("PG_DATABASE")
        pg_port = os.getenv("PG_PORT", "5432")
        
        if pg_host:
            postgres_url = f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_database}?sslmode=require"

    postgres_service = AsyncPostgresService(
        postgres_url
    )

    try:

        logger.info(
            "Starting MongoDB -> PostgreSQL Sync"
        )

        await postgres_service.connect()

        await setup_postgres_tables(
            postgres_service
        )

        last_sync = await get_last_sync_time(
            postgres_service
        )

        logger.info(f"Last sync: {last_sync}")

        docs = mongo_service.find(
            "updated_travel_plans",
            {}
        )

        logger.info(
            f"Found {len(docs)} documents"
        )

        for index, doc in enumerate(docs, 1):

            logger.info(
                f"[{index}/{len(docs)}] Processing..."
            )

            transformed = transform_product(doc)

            await upsert_product(
                postgres_service,
                transformed
            )

        await update_last_sync_time(
            postgres_service,
            datetime.now(timezone.utc)
        )

        logger.info("Sync completed successfully")

    except Exception as e:

        logger.exception(
            "Error during sync process"
        )

    finally:

        await postgres_service.close()


# =========================================================
# ENTRY
# =========================================================

if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO
    )

    asyncio.run(run_sync())