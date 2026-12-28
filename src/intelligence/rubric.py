"""Rúbrica de calidad: única fuente de verdad para el Supervisor y Validation."""
RUBRIC = """\
1. FUENTES (solo si la pregunta necesita contexto documental: mercado, tendencias, documentación técnica):
   las notas contienen hechos relevantes con [Fuente: ...]. Basta con 1 hecho bien respaldado si responde
   la pregunta; NO exijas cantidad por cantidad. Si la pregunta es puramente numérica (cifras de ventas)
   las notas pueden estar vacías y este punto NO aplica.
2. DATOS: si la pregunta pide cifras, el análisis las incluye y provienen de las herramientas: contrástalas con la EVIDENCIA DE HERRAMIENTAS (no inventadas).
3. CONCLUSIÓN: el análisis termina con una conclusión explícita que responde la pregunta.
4. COHERENCIA: la conclusión es consistente con las notas y con las cifras; no afirma nada sin respaldo.
Sé razonable: rechaza solo por incumplimientos reales y accionables, no por estilo.
"""
