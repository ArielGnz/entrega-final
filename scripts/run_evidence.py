"""Corre 5 escenarios completos contra la API real y guarda resultados en docs/evidence/.
Uso:  python scripts/run_evidence.py [BASE_URL]   (por defecto http://localhost:8000)"""
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
OUT = Path("docs/evidence")
STAMP = time.strftime("%Y%m%d-%H%M%S")

SCENARIOS = [
    ("01-mercado-y-datos", "¿Qué región vendió más en 2024 y qué tendencia de mercado de e-commerce respalda ese resultado?", None),
    ("02-docs-tecnicas", "¿Cómo permito peticiones desde otro origen (CORS) en mi aplicación FastAPI?", None),
    ("03-solo-datos", "¿Cuánto creció en porcentaje la venta de laptops en la región Este entre 2023 y 2024 en ingresos?", None),
    ("04-multi-turno-a", "¿Qué región vendió más celulares en 2024?", f"evidence-memoria-{STAMP}"),
    ("05-multi-turno-b", "¿Y en laptops? Compárala con lo que me dijiste antes.", f"evidence-memoria-{STAMP}"),
    ("06-logistica", "¿Por qué la región Sur vende menos que las demás y qué se recomienda?", None),
]


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    async with httpx.AsyncClient(base_url=BASE, timeout=180) as client:
        print("health:", (await client.get("/health")).json())
        for name, question, thread in SCENARIOS:
            r = await client.post("/v1/ask", json={"question": question, **({"thread_id": thread} if thread else {})})
            r.raise_for_status()
            data = r.json()
            results.append({"scenario": name, "question": question, **data})
            print(f"[{name}] approved={data['approved']} route={'>'.join(data['route'])} "
                  f"tokens={data['usage']['total_tokens']} {data['latency_ms']}ms")
        h = await client.get(f"/v1/threads/evidence-memoria-{STAMP}")
        print("historial persistido:", len(h.json()["messages"]), "mensajes")
        results.append({"scenario": "thread-history", "history": h.json()})
    path = OUT / f"resultados-{STAMP}.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("guardado en", path)


asyncio.run(main())
