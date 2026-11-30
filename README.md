# The-Skillest — Detección de Anomalías y Auditoría en Punto de Venta (POS)

Sistema analítico y pipeline de datos para la **detección de anomalías operativas y riesgos de fraude en Punto de Venta (POS)** sobre registros transaccionales de restaurantes **RMH Applebee's** (`115` días operativos, del `2026-04-28` al `2026-08-20`).

---

## Descripción del proyecto

**The-Skillest** transforma archivos JSON semiestructurados exportados por sistemas POS en una base relacional SQLite (`restaurant_analytics.db`) y ejecuta un flujo analítico desacoplado por capas que consolida **2,142,846 tickets** y **28,558,925 líneas de producto**, junto con catálogos maestros de empleados, sucursales, artículos y centros de ingresos.

Al no contar con etiquetas históricas de fraude confirmado, el proyecto modela el problema como **detección de novedades y valores atípicos (*outlier/novelty detection*)** combinando:

- **Tamizaje univariado** de calidad de captura y excepciones por empleado (descuentos, anulaciones, cantidades no positivas, precios negativos e ítems en `$0.00` no modificadores).
- **Variables conjuntas descuento–propina (*Malicious Sweethearting*)**, midiendo el alza de propina (*Tip Lift*) frente a la línea base histórica del propio colaborador y el índice *Quid-Pro-Quo* (`QPQ`).
- **Análisis de grafo relacional bipartito** entre colaboradores y aprobadores/gerentes (`employee_id — manager_id`), detectando concentración mutua, autoaprobaciones (`employee_id == manager_id`) y picos intradía de reuso de códigos de descuento.
- **Verificación de confiabilidad y calibración estadística**, mediante pruebas de integridad aritmética, estabilidad temporal (*Split-Half / Out-of-Time*), inyección sintética consistente y **calibración conformal recortada con control de tasa de falsos descubrimientos (FDR de Benjamini–Hochberg a `q = 0.10`)**.

> **Principio de auditoría:** Las alertas generadas representan señales estadísticas para priorizar revisiones operativas y nunca constituyen por sí solas prueba definitiva de fraude.

---

## Funcionalidades

### 1. Ingesta relacional de datos POS (`dataload.ipynb`)
- Carga los catálogos maestros desde `data/dimensions/` (`employees`, `items`, `locations`, `revenue_centers`).
- Lee de forma iterativa las 115 particiones diarias en `data/facts/dt=YYYY-MM-DD/`.
- Construye la base relacional `restaurant_analytics.db` con las tablas `raw_json_records`, `fact_checks`, `fact_check_items`, `fact_payments`, `fact_discounts` y `fact_voids`.

### 2. Extracción JSON y tamizaje univariado (`extraer_json_y_anomalias_applebees.py`)
- Aplana dimensiones desde `raw_json_records` (`dim_locations`, `dim_revenue_centers`, `dim_employees` y tabla puente `dim_employee_jobs`).
- Expande payloads JSON de descuentos (a nivel ticket y anidados en `ItemsSold[].Discounts[]`) y anulaciones (`fact_discounts_flat`, `fact_voids_flat`).
- Calcula métricas de riesgo por colaborador–sucursal y aplica puntuación robusta intra-sucursal (**Modified Z-Score** y **cercas extremas de Tukey**), generando `anomaly_employee_summary`.

### 3. Variables conjuntas descuento–propina y grafo relacional (`variables_conjuntas_y_grafo_pos.py`)
- Consolida consumo, impuestos, pagos, propinas (aislando ajustes de propina negativa), descuentos, anulaciones y marcas horarias locales por llave compuesta `(location_id, business_date, check_id)`.
- Calcula por ticket y por empleado elegible (`>= 30` tickets y `>= $500` en ventas brutas) el **Tip Lift**, el índice **Quid-Pro-Quo**, tasas combinadas de *comp/void*, tickets multi-empleado y el puntaje compuesto `joint_risk_score`.
- Construye las tablas de grafo relacional y alertas en `processed/` (en formatos `.csv` y `.parquet`):
  - `check_joint_discount_tip_features`
  - `employee_joint_behavior_summary`
  - `graph_collusion_dyads`
  - `graph_voucher_reuse_alerts`

### 4. Auditoría del Top de resultados y validación de confiabilidad (`revision_y_confiabilidad_conjunta_pos.ipynb`)
- Inspecciona los casos prioritarios en las 4 salidas del motor conjunto y de grafo con trazabilidad ticket a ticket.
- Ejecuta cuatro pruebas de confiabilidad sin etiquetas históricas:
  1. Integridad aritmética y cobertura de líneas base/horarios.
  2. Estabilidad temporal (*Split-Half / Out-of-Time*) con correlación de rangos de Spearman y Kendall (`scipy.stats`).
  3. Inyección sintética aritméticamente consistente (*AUC-ROC*, *AUC-PR* y *Recall@K*).
  4. Calibración conformal recortada y selección bajo FDR Benjamini–Hochberg (`q = 0.10`), exportando `processed/employee_joint_conformal_ranked.csv` y gráficos en `processed/figures/`.

### 5. Análisis exploratorio, auditoría por tienda y diagnóstico visual (`EDA/`)
- `EDA/exploracion_inicial.ipynb`: inventario inicial, estructura, cobertura y granularidad del dataset.
- `EDA/Applebees_EDA.ipynb`: estudio del comportamiento operativo normal en ventas, descuentos, anulaciones y propinas.
- `EDA/auditoria_tiendas_pos_applebees.ipynb`: auditoría operativa por sucursal (`location_id`), universo de empleados, rotación/bajas y exportación de `processed/store_audit_summary.csv`.
- `EDA/diagnostico_visual_anomalias_applebees.ipynb`: tableros visuales de volúmenes, calidad de datos y ranking de anomalías por empleado (`processed/figures/01_diagnostico_general_pos.png` y `02_ranking_anomalias_empleados.png`).

---

## Estructura del repositorio

```text
The-Skillest/
├── dataload.ipynb                              # Ingesta JSON -> SQLite (restaurant_analytics.db)
├── extraer_json_y_anomalias_applebees.py       # Extracción de dimensiones/hechos JSON y tamizaje univariado
├── variables_conjuntas_y_grafo_pos.py          # Motor de variables conjuntas (descuento–propina) y grafo relacional
├── revision_y_confiabilidad_conjunta_pos.ipynb # Auditoría del Top, 4 pruebas de confiabilidad y calibración FDR
├── main.py                                     # Punto de entrada base del paquete Python
├── EDA/
│   ├── exploracion_inicial.ipynb               # Inventario y exploración inicial de datos crudos
│   ├── Applebees_EDA.ipynb                     # EDA de patrones normales y riesgos en POS
│   ├── auditoria_tiendas_pos_applebees.ipynb   # Auditoría operativa y de personal por sucursal
│   └── diagnostico_visual_anomalias_applebees.ipynb # Gráficos de diagnóstico general y ranking de anomalías
├── doc/
│   ├── reporte_de_hallazgos_y_arquitectura_pos.md                  # Reporte técnico de hallazgos y 8 métricas clave
│   └── Metodología de Detección de Anomalías y Arquitectura POS.pdf # Formulación matemática y resultados de validación
├── data/
│   ├── dimensions/                             # Catálogos JSON (employees, items, locations, revenue_centers)
│   └── facts/                                  # Particiones diarias dt=YYYY-MM-DD/ (ignoradas en Git)
├── processed/                                  # Salidas analíticas .csv/.parquet y figures/ (ignoradas en Git)
├── pyproject.toml / uv.lock / .python-version  # Configuración del entorno Python 3.12 con uv
├── .gitignore / GITIGNORE.md                   # Reglas y documentación de archivos excluidos de Git
└── README.md
```

---

## Cómo usarlo

### Requisitos previos
- **Python 3.12** (definido en [`.python-version`](.python-version)).
- [**uv**](https://docs.astral.sh/uv/) para la gestión reproducible del entorno y dependencias (`pandas`, `numpy`, `scipy`, `scikit-learn`, `matplotlib`, `pyarrow`, `ipykernel`, `ipython`).
- Espacio en disco suficiente si se reconstruye la base completa desde datos crudos (~20 GB para `restaurant_analytics.db` y ~4–9 GB para `processed/`).

### 1. Clonar el repositorio e instalar dependencias

```bash
git clone https://github.com/anareyes06/The-Skillest.git
cd The-Skillest
uv sync
```

### 2. Preparar los datos de entrada
1. Verifica que los catálogos maestros existan en `data/dimensions/` (`employees`, `items`, `locations`, `revenue_centers`).
2. Coloca las particiones diarias de transacciones (`dt=YYYY-MM-DD/`) dentro de `data/facts/`. Consulta [`GITIGNORE.md`](GITIGNORE.md) para más detalles sobre los archivos pesados excluidos del repositorio.

### 3. Ejecutar el pipeline paso a paso

1. **Construir la base de datos SQLite:**
   Abre y ejecuta todas las celdas de [`dataload.ipynb`](dataload.ipynb) seleccionando el kernel del entorno `.venv` para generar `restaurant_analytics.db`.

2. **Extraer dimensiones/hechos JSON y ejecutar el tamizaje univariado:**
   ```bash
   uv run extraer_json_y_anomalias_applebees.py
   ```
   Genera en `processed/`: `dim_locations`, `dim_revenue_centers`, `dim_employees`, `dim_employee_jobs`, `fact_discounts_flat`, `fact_voids_flat` y `anomaly_employee_summary`.

3. **Calcular variables conjuntas descuento–propina y grafo relacional:**
   ```bash
   uv run variables_conjuntas_y_grafo_pos.py
   ```
   Genera en `processed/`: `check_joint_discount_tip_features`, `employee_joint_behavior_summary`, `graph_collusion_dyads` y `graph_voucher_reuse_alerts` (`.csv` y `.parquet`).

4. **Ejecutar auditoría, pruebas de confiabilidad y calibración conformal (FDR):**
   Abre y ejecuta [`revision_y_confiabilidad_conjunta_pos.ipynb`](revision_y_confiabilidad_conjunta_pos.ipynb) con el kernel `.venv`. Exportará `processed/employee_joint_conformal_ranked.csv` y `processed/figures/03_confiabilidad_conjunta_fdr.png`.

5. **Explorar notebooks de EDA y auditoría por sucursal (opcional):**
   Ejecuta los notebooks dentro de [`EDA/`](EDA/) con el kernel `.venv`.
   > **Nota:** `EDA/auditoria_tiendas_pos_applebees.ipynb` y `EDA/diagnostico_visual_anomalias_applebees.ipynb` referencian `restaurant_analytics.db` y `processed/` de forma relativa a la raíz del proyecto; asegúrate de ejecutarlos con la raíz del repositorio como directorio de trabajo (o actualiza `DB_PATH` y `PROCESSED_DIR` a `Path("../...")`).

---

## Dónde encontrar ayuda

Si necesitas entender la arquitectura, la formulación matemática o resolver problemas de reproducción de datos, consulta los siguientes recursos incluidos en el repositorio:

- **Reporte técnico de hallazgos y arquitectura:** [`doc/reporte_de_hallazgos_y_arquitectura_pos.md`](doc/reporte_de_hallazgos_y_arquitectura_pos.md) — detalla el estado de las tablas, el esquema JSON, las 7 modalidades de fraude POS y las 8 métricas clave.
- **Documentación metodológica completa (PDF):** [`doc/Metodología de Detección de Anomalías y Arquitectura POS.pdf`](doc/Metodología%20de%20Detección%20de%20Anomalías%20y%20Arquitectura%20POS.pdf) — incluye los 7 supuestos operativos/contables, fórmulas matemáticas, calibración conformal recortada y resumen empírico de las 4 pruebas de validación.
- **Guía de datos pesados y archivos ignorados:** [`GITIGNORE.md`](GITIGNORE.md) — explica cómo obtener o regenerar `restaurant_analytics.db`, `data/facts/` y `processed/`.
- **Soporte y reporte de incidencias:** Para dudas, sugerencias o reporte de errores, abre un *issue* en el repositorio de GitHub: [github.com/anareyes06/The-Skillest/issues](https://github.com/anareyes06/The-Skillest/issues).

---

## Autores del proyecto

Desarrollado por el equipo **The-Skillest**:

- **Ana Lidia Hernandez Diaz**
- **Ana Laura Reyes Alvarez** ([@anareyes06](https://github.com/anareyes06))
- **Sara Sofia Hernandez Diaz**
