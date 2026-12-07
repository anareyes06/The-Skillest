# Reporte Técnico de Hallazgos y Arquitectura de Datos

> **Historical exploration report.** The table-preparation notebook named below is absent from this checkout. Some tables, proposals, and figures describe earlier work. See the [final project guide](../README.md) for the implemented workflow, verified export counts, and sharing constraints. This report includes operational examples and requires review before external distribution.

**Diagnóstico Exploratorio y Oportunidades de Detección de Anomalías en POS (Applebee's)**

> **Resumen Ejecutivo:** El análisis sobre `restaurant_analytics.db` (115 días operativos: `2026-04-28` al `2026-08-20`) confirma **100% de integridad referencial** entre **2,142,846 tickets** y **28,558,925 líneas de producto**, sin valores nulos ni duplicados en clave compuesta. No obstante, emergen señales tempranas relevantes —**166,881 líneas con cantidad** $\le 0$ ($0.5843\%$), **766 líneas con precio negativo** ($0.0027\%$) y **8 tickets con pago total negativo**— junto con una oportunidad crítica: integrar las tablas semiestructuradas (`fact_discounts`, `fact_voids`, `fact_payments` y las 119 particiones de `raw_json_records`), cuyo esquema JSON resultó 100% válido y contiene trazabilidad directa de aprobaciones gerenciales (`ManagerId`), marcas de tiempo intradía (`OpenTime`, `CloseTime`, `OrderTime`), propinas y catálogos maestros.

------------------------------------------------------------------------

## 1. Estado de las Tablas Limpias y Comportamiento de los Datos

El pipeline actual (`pipeline_preprocesamiento_applebees.ipynb`) normaliza nombres de columnas a *snake_case*, convierte `business_date` a formato `datetime`, estandariza tipos numéricos sin eliminar importes negativos y genera tres datasets reproducibles en SQLite y CSV. El promedio operativo es de **18,633.4 tickets diarios** y **13.33 líneas por ticket**.

| Tabla / Dataset | Granularidad | Volumen | Hallazgos de Calidad y Comportamiento |
|:-----------------|:-----------------|:-----------------|:-----------------|
| **`fact_checks_clean`** | 1 fila por ticket | 2,142,846 filas | 0 nulos; 0 duplicados en clave compuesta `(location_id, business_date, check_id)`. Conserva 8 tickets con `payment_total < 0` ($0.00037\%$). Carece de `employee_id` y marcas de hora intradía en la vista plana. |
| **`fact_check_items_clean`** | 1 fila por línea | 28,558,925 filas | 0 nulos; no deduplicada por falta de ID único de línea. Conserva 166,881 filas con `quantity <= 0` ($0.5843\%$) y 766 con `sold_price < 0` ($0.0027\%$). Alta densidad de líneas en `$0.00` (modificadores `N/C` y agrupadores). |
| **`transaction_lines_clean`** | Línea + atributos de ticket | 28,558,925 filas | Cruce `left` `many_to_one` con 100% de coincidencia (0 huérfanos). Añade `check_revenue_center_id`, `check_tax_total` y `check_payment_total`. |
| **`fact_payments`** *(sin integrar)* | Pago por ticket | Pendiente de carga | Contiene `payment_method`, `amount`, `gratuity`, banderas `is_credit_card`, `is_gift_card`, `is_gift_cert`, `is_cash_debit` y `employee_id`. Indispensable para cuadre financiero y mezcla de efectivo. |
| **`fact_discounts` y `fact_voids`** | Ajuste / anulación | Pendiente de carga | Almacenan `payload` JSON con trazabilidad exacta de `EmployeeId`, `ManagerId`, `Amount` y categorías/nombres de descuento o anulación. |
| **`raw_json_records`** | Catálogos y tickets JSON | 119 `record_type` | Incluye catálogos maestros (`employees`: 156,975; `locations`: 185; `revenue_centers`: 23) y particiones diarias `dt=YYYY-MM-DD` (entre 13,562 y 27,882 tickets/día). |

### Señales Exploratorias Detectadas en la Base Tabular

-   **Alta densidad de modificadores en `$0.00`:** En muestras como `check_id = 1` (`$442.07`), las líneas principales conviven con múltiples aderezos sin cargo (`N/C House-Made Ranch Dressing`) y encabezados (`Dressings & Dips`) con `sold_price = 0.0`. Filtrar estos modificadores es obligatorio para evitar falsos positivos.
-   **Universo de cantidades no positivas y precios negativos:** Las 166,881 líneas con `quantity <= 0` y las 766 con `sold_price < 0` mezclan correcciones previas a cocina, exclusiones de ingredientes, devoluciones y posibles anulaciones encubiertas.
-   **Dispersión de tasa impositiva implícita y saltos de folio:** Dentro de `location_id = 1` en el mismo día, la tasa fiscal efectiva oscila entre $9.14\%$ (tickets 1, 2 y 6), $7.74\%$ (ticket 4) y $0.00\%$ (ticket 3 por `$27.98`), además de observarse la ausencia del folio `check_id = 5` en la secuencia inicial.

------------------------------------------------------------------------

## 2. Hallazgos de la Inspección del Esquema JSON

La auditoría de payloads JSON (muestras de 1,000 a 2,000 registros por alcance, más la totalidad de catálogos pequeños) arrojó **0 errores de parseo y 0 payloads vacíos**. Este hallazgo desbloquea la dimensión temporal, organizacional y de autorización gerencial que faltaba en las tablas planas:

| Origen JSON | Registros / Alcance | Llaves Clave Descubiertas | Valor Analítico para Detección de Fraude |
|:-----------------|:-----------------|:-----------------|:-----------------|
| **`fact_discounts`** (`payload`) | 100% parseado (0 errores) | `DiscountId` (`int`), `Amount` (`float`/`int`), `EmployeeId` (`int`), `ManagerId` (`int`), `DiscountName` (`str`) | Permite detectar autoaprobaciones (`EmployeeId == ManagerId`), concentración de cortesías por gerente y descuentos atípicos. |
| **`fact_voids`** (`payload`) | 100% parseado (0 errores) | `ItemId`, `Quantity`, `Amount`, `EmployeeId`, `ManagerId`, `VoidCategoryId`, `VoidCategoryName`, `ItemName`, `ItemPLU` | Identifica motivos de anulación, platillos más anulados, recurrencia por mesero y colusión con aprobadores. |
| **`raw_json_records[employees]`** | 156,975 registros | `Id`, `Name`, `LocationId`, `HomeLocationId`, `PrimaryJobID`, `JobID` (`list<int>`), `Deleted` (`bool`), `Borrowed` (`bool`), `HireDate`, `DateOfBirth`, `IsMinor` | Mapea roles/puestos de cajeros vs. gerentes, detecta empleados dados de baja (`Deleted=True`) o prestados entre sucursales (`Borrowed=True`). |
| **`raw_json_records[locations]`** | 185 registros | `Id`, `Name`, `OpenDate`, `ClosedDate` (`null`/`str`), `TimeZoneName` | Permite convertir marcas de hora ISO a hora local real por sucursal (ej. `America/Chicago`) y auditar tiendas cerradas. |
| **`raw_json_records[revenue_centers]`** | 23 registros | `Id`, `Name` (ej. `In-Store`) | Segmenta canales de venta para comparar empleados únicamente contra pares del mismo canal operativo. |
| **`raw_json_records[dt=YYYY-MM-DD]`** | 115 particiones diarias (74 rutas JSON) | **Raíz:** `Id`, `LocationId`, `BusinessDate`, `TableName`, `OpenTime`, `CloseTime`, `TrafficCount`, `ServiceCharge`, `LoyaltyId`, `RevenueCenterId`.<br>**Listas:** `ItemsSold[]` (con `OrderTime`, `GrossPrice`, `SoldPrice`, `Seat`, `Sequence`, `ParentSequence`, `Discounts[]`), `Tax[]`, `Payments[]` (con `Gratuity`, `PayCatName`, `IsCreditCard`, `IsGiftCard`). | Reconstruye la cronología exacta del ticket (duración, órdenes tardías), separa precio bruto vs. vendido, captura descuentos a nivel línea y ticket, y concilia propinas por método de pago. |

-   **Precaución técnica de tipado:** Los campos monetarios y de cantidad (`Amount`, `Quantity`, `GrossPrice`, `SoldPrice`, `Gratuity`) alternan `int` y `float` según tengan o no decimales; deben castearse explícitamente a `float64` al aplanar.
-   **Doble nivel de descuentos:** Los descuentos existen tanto a nivel ticket (`Discounts[]`) como anidados por artículo (`ItemsSold[].Discounts[]`), ambos con `EmployeeId` y `ManagerId`.

------------------------------------------------------------------------

## 3. Modalidades Comunes de Fraude POS y Huella en los Datos

De acuerdo con evidencia empírica del sector hospitalario (*ACFE Occupational Fraud 2026*), los esquemas en registradora y punto de venta suelen involucrar colusión ($>50\%$ de los casos) y escalan en severidad cuando participan supervisores. A continuación se alinean los siete vectores principales de riesgo con su firma en `restaurant_analytics.db`:

| Modalidad de Fraude | Mecánica Operativa | Huella en `restaurant_analytics.db` |
|:-----------------------|:-----------------------|:-----------------------|
| **Void After Payment** *(Anulación post-pago)* | Se cobra al cliente en efectivo y posteriormente se anulan ítems o el ticket para sustraer el dinero sin descuadrar caja. | `OrderTime` / anulación posterior al pago; alta tasa en `fact_voids`; `quantity <= 0`; saltos en `check_id`. |
| **Sweethearting / Comp Abuse** | Entrega de alimentos/bebidas sin cobro a conocidos o aplicación abusiva de cortesías en cuentas en efectivo. | Concentración de `Discounts[]` o ítems `$0.00` no modificadores (sin `N/C`); `EmployeeId == ManagerId`. |
| **Transfer Scam** *(Wagon Wheel)* | Transferencia de ítems ya cobrados en efectivo hacia otra cuenta abierta para aplicarles un descuento o anulación. | Múltiples `EmployeeId` distintos interviniendo un mismo `check_id`; transferencias reiteradas antes de un *void*/*comp*. |
| **Cash Skimming / Short-Ringing** | Cobro sin captura en POS, registro de un artículo más barato o simulación de cliente que se fue sin pagar. | Caída anómala de proporción efectivo vs. tarjeta (`is_cash_debit`) frente a pares del mismo turno y canal. |
| **Fraude de Reembolsos y Notas Negativas** | Emisión de devoluciones ficticias fuera de horario o hacia tarjetas propias sin venta original asociada. | Tickets con `payment_total < 0` (8 casos detectados) o líneas con `sold_price < 0` (766 casos). |
| **Inflación de Propinas y Auto-Gratuity** | Alteración manual de propinas en voucher de tarjeta o aplicación indebida de cargos automáticos. | Brecha atípica de `Gratuity / Amount` en tickets con *void* frente a tickets normales; abuso de `ServiceCharge`. |
| **Fraude con Gift Cards** | Venta cobrada en efectivo re-registrada como redención de *gift card* o activación sin cobro. | Proporción anómala de pagos con `IsGiftCard == True` por empleado y desajuste con venta de tarjetas. |

------------------------------------------------------------------------

## 4. Top Métricas e Indicadores para Detección de Anomalías

Para evitar sesgos por horario, sucursal o volumen, cada métrica debe evaluarse dentro de **grupos de pares homogéneos** (mismo `LocationId`, `RevenueCenterId` y día de la semana) exigiendo un piso mínimo de tickets por empleado. Dado el fuerte sesgo derecho de las variables de fraude, se recomienda puntuar con **Modified Z-Score** ($|M_i| > 3.5$ usando mediana y $\text{MAD}$) y conmutar a **cercas extremas de Tukey** ($Q_3 + 3 \times \text{IQR}$) cuando más del $50\%$ de los pares tenga valor cero.

| \# | Métrica Clave | Fórmula Operativa | Objetivo y Umbral de Referencia |
|:---------------:|:-----------------|:-----------------|:-----------------|
| **1** | **Tasa Combinada de Comp y Void** | $\frac{\sum \text{fact\_voids.Amount} + \sum \text{Discounts.Amount}}{\text{Ventas Brutas}}$ | Detecta *Shell Game* y *Sweethearting*. Referencia operativa $< 2\%$ de ventas brutas ($> 5\%$ indica falta de control). |
| **2** | **Tasa de Líneas No Positivas y Negativas** | $\frac{\text{COUNT}(\text{quantity} \le 0)}{\text{Total Líneas}}$ y $\text{COUNT}(\text{sold\_price} < 0)$ | Detecta anulaciones encubiertas y notas negativas. Línea base: $0.5843\%$ ($\text{qty} \le 0$) y $0.0027\%$ ($\text{precio} < 0$). |
| **3** | **Tasa de Voids Post-Pago y Tickets Negativos** | $\frac{\text{COUNT}(\text{void posterior a pago})}{\text{Tickets}}$ y $\text{COUNT}(\text{payment\_total} < 0)$ | Audita reembolsos ficticios y sustracción de efectivo. Línea base: 8 tickets negativos (100% auditables). |
| **4** | **Desviación de Mezcla Efectivo vs. Tarjeta** | $\frac{\sum \text{Payments.Amount}_{\text{IsCashDebit}}}{\sum \text{Payments.Amount}}$ | Identifica *Skimming* y *Short-Ringing* comparando la cuota de efectivo del mesero contra la mediana de su sucursal. |
| **5** | **Brecha de Propina (Void vs. Normal)** | $\overline{\left(\frac{\text{Gratuity}}{\text{Amount}}\right)}_{\text{con void}} - \overline{\left(\frac{\text{Gratuity}}{\text{Amount}}\right)}_{\text{sin void}}$ | Detecta *Tip Boosting* y *Auto-Gratuity Scam*. Propinas elevadas en cuentas anuladas señalan manipulación. |
| **6** | **Índice Multi-Empleado por Ticket** | $\% \text{ tickets con } > 1 \text{ EmployeeId distinto entre ítems y pagos}$ | Detecta *Transfer Scams* (*Wagon Wheel*) y traspasos previos a aplicar cortesías o anulaciones. |
| **7** | **Tasa de Autoaprobación y Sin Gerente** | $\% \text{ descuentos/voids donde } \text{EmployeeId} = \text{ManagerId} \text{ o nulo}$ | Evalúa falla de segregación de funciones y colusión en autorizaciones gerenciales. |
| **8** | **Brecha de Cuadre y Huecos de Folio** | $\left|(\sum \text{SoldPrice} + \text{Tax} - \text{Desc}) - \sum \text{Payments.Amount}\right|$ y $\% \text{ check\_id faltantes}$ | Verifica integridad contable por ticket (esperado $\approx \$0.00$) y detecta cuentas borradas o uso de modo entrenamiento. |

------------------------------------------------------------------------

## 5. Siguientes pasos

1.  **Aplanamiento de dimensiones y hechos JSON:** Extraer `locations`, `revenue_centers` y `employees` desde `raw_json_records`, junto con `fact_discounts`, `fact_voids` y las listas `Payments[]` y `Discounts[]` de las particiones diarias, estandarizando montos a `float64`.
2.  **Normalización horaria y clasificación de líneas `$0.00`:** Cruzar `TimeZoneName` para ajustar `OpenTime`, `CloseTime` y `OrderTime` a hora local, y etiquetar modificadores `N/C` y encabezados para aislarlos de entregas gratuitas atípicas.
3.  **Reconciliación ticket a ticket:** Consolidar ventas netas, impuestos, descuentos y pagos por `(location_id, business_date, check_id)` para auditar los 8 tickets negativos, las variaciones fiscales y los saltos de `check_id`.
4.  **Motor de Peer Benchmarking:** Calcular las 8 métricas clave por empleado-sucursal-canal, aplicar *Modified Z-Score* / cercas de Tukey y priorizar casos donde converjan dos o más alertas.
