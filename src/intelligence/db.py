"""Base de datos de ventas (datos de EJEMPLO ficticios) accedida 100% async con aiosqlite."""
import re
from pathlib import Path

import aiosqlite

from intelligence.schemas import SalesQueryOutput

SEED = """
CREATE TABLE IF NOT EXISTS ventas (region TEXT, producto TEXT, anio INTEGER, unidades INTEGER, ingresos REAL);
"""
ROWS = [
    ("Norte", "Laptop", 2023, 120, 144000), ("Norte", "Laptop", 2024, 150, 187500),
    ("Sur", "Laptop", 2023, 90, 108000), ("Sur", "Laptop", 2024, 85, 102000),
    ("Este", "Laptop", 2023, 200, 240000), ("Este", "Laptop", 2024, 260, 325000),
    ("Oeste", "Laptop", 2023, 70, 84000), ("Oeste", "Laptop", 2024, 95, 118750),
    ("Norte", "Celular", 2023, 300, 150000), ("Norte", "Celular", 2024, 340, 176800),
    ("Este", "Celular", 2023, 410, 205000), ("Este", "Celular", 2024, 520, 275600),
]

_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|pragma|replace|vacuum)\b", re.I)


async def init_sales_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path) as db:
        await db.execute(SEED)
        async with db.execute("SELECT COUNT(*) FROM ventas") as cur:
            (n,) = await cur.fetchone()
        if n == 0:
            await db.executemany("INSERT INTO ventas VALUES (?,?,?,?,?)", ROWS)
        await db.commit()


def validate_select(sql: str) -> str | None:
    """Devuelve un mensaje de error si la sentencia no es un único SELECT de solo lectura."""
    s = sql.strip().rstrip(";")
    if not re.match(r"^select\b", s, re.I):
        return "solo se permite una única sentencia SELECT"
    if ";" in s or _FORBIDDEN.search(s):
        return "sentencia no permitida (solo lectura, una única sentencia)"
    return None


async def run_select(path: Path, sql: str) -> SalesQueryOutput:
    if (err := validate_select(sql)):
        return SalesQueryOutput(error=err)
    try:
        # modo solo-lectura a nivel de conexión (defensa en profundidad)
        async with aiosqlite.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True) as db:
            async with db.execute(sql) as cur:
                cols = [c[0] for c in cur.description]
                rows = [list(r) for r in await cur.fetchmany(200)]
        return SalesQueryOutput(columns=cols, rows=rows)
    except aiosqlite.Error as e:
        return SalesQueryOutput(error=f"SQL: {e}")
