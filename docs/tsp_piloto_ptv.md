# Piloto PTV sobre geometría ORS existente

Preparado el 2026-12-08. Caso predeterminado: A Coruña-Pontevedra, 1.708
posiciones ORS, sin simplificación. No se han realizado consultas autenticadas.

## Cuenta y clave

Activar el producto gratuito de PTV Developer y obtener su API key. El piloto
necesita acceso a **Map Matching API** y **Routing API**. La clave se envía
solo en la cabecera `apiKey`, nunca en la URL ni en archivos del piloto.
La franquicia y las transacciones se comprueban en la cuenta; el límite local
del programa cuenta solicitudes HTTP y no equivale a unidades facturables.

La forma más sencilla de usar la clave es `--prompt-key`: el comando la pide
sin mostrarla y la usa únicamente durante ese proceso. No pegarla en el chat
ni escribirla directamente en un comando que quede en el historial.

También se admite `PTV_API_KEY` en el entorno. Desde PowerShell, en la raíz del
repositorio, cargarla sin mostrarla (compatible con Windows PowerShell 5.1 y 7):

```powershell
$ptvSecret = Read-Host 'PTV_API_KEY' -AsSecureString
$env:PTV_API_KEY = [System.Net.NetworkCredential]::new('', $ptvSecret).Password
Remove-Variable ptvSecret
```

En ese caso ejecutar el piloto **en la misma terminal**, omitiendo `--prompt-key`.
La variable pertenece a esa terminal y a los procesos que inicie; no modifica
automáticamente el entorno de una aplicación que ya estaba abierta.
Para retirarla al terminar: `Remove-Item Env:PTV_API_KEY`.

## Preparar sin API key ni red

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot_ptv
```

Escribe en `data/raw/ptv_toll_pilot/preparation/` y reporta cero solicitudes.
Todos los archivos de esta carpeta están excluidos de Git. La preparación
verifica el hash ORS y guarda exactamente los puntos originales, además del
payload PTV que cambia el orden GeoJSON longitud/latitud a campos nombrados.
Una carpeta existente se conserva; para repetir elegir otro `--output`.

## Probar una sola ruta

El siguiente ejemplo usa una fecha de viaje de prueba: 09-12-2026 a las 10:00,
hora peninsular española (+01:00). Puede cambiarse antes de la primera consulta.
Una consulta actual no acredita por sí misma tarifas históricas de octubre.

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot_ptv --execute --prompt-key --departure-time '2026-12-09T10:00:00+01:00' --max-requests 5 --output data/raw/ptv_toll_pilot/ap9_prueba_1
```

Con `PTV_API_KEY` ya cargada, el mismo comando funciona sin `--prompt-key`.
La ruta se fija en `configs/tsp_toll_pilot_ptv.yaml`; no se adquieren otras rutas.

Una ruta requiere al menos tres solicitudes: crear el ajuste, obtener el
resultado y consultar los peajes por su routeId. Si el ajuste sigue trabajando,
el programa consulta su estado dentro del presupuesto (hasta 10 segundos por
consulta), reservando una solicitud para Routing. Cada invocación consume como
máximo cinco solicitudes; no hay reintentos HTTP ni nuevas creaciones ocultas.

Si aparece `pending_matching_resume_required`, continuar con el mismo destino:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot_ptv --execute --resume --prompt-key --max-requests 5 --output data/raw/ptv_toll_pilot/ap9_prueba_1
```

Se reutilizan track, geometría y fecha guardados: no se repite el POST. El
presupuesto vuelve a limitar esta invocación y el acumulado queda en `run.json`.
Si ya terminó, reanudar no consulta de nuevo. Si una creación perdió conexión
sin devolver identificador, el programa exige revisar el resultado en vez de
crear otro track automáticamente. Los routeId se usan dentro de la ventana
documentada de 12 horas. Un track vencido requiere preparar otro piloto.

## Archivos de la prueba

| Archivo | Contenido |
|---|---|
| `plan.json` | Caso, procedencia, hashes, perfil, número de posiciones |
| `ors_original.geojson` | Geometría ORS original preservada |
| `mapmatch_request.json` | Todos los puntos enviados a PTV, sin clave |
| `response_*.json` | Respuestas de creación, ajuste y Routing, con fecha de recepción |
| `ptv_matched.geojson` | Geometría ajustada por Map Matching |
| `matching_quality.json` | Puntos ajustados/no considerados y advertencias para revisión |
| `matching_comparison.geojson` y `matching_comparison.png` | Comparación disponible antes de consultar peajes |
| `ptv_routed.geojson` | Geometría retornada junto con los peajes |
| `comparison.geojson` y `comparison.png` | Superposición de ORS y PTV para revisión |
| `inspection.json` | Distancia, duración, total del proveedor sin IVA, secciones, sistemas, eventos y avisos |
| `validation.csv` | Campos pendientes para el contraste oficial y geométrico |
| `run.json` | Estado, track/routeId, fecha de viaje, historial y consumo HTTP acumulado |

La prueba exige un único path que abarque el primer y último índice, extremos
ajustados y ausencia de `MATCH_FAILED` o estados desconocidos. Los puntos
intermedios `NOT_CONSIDERED` se registran como advertencias: no equivalen por
sí solos a discontinuidad. Paths múltiples, extremos omitidos, fallos o geometría
ausente detienen la consulta. Pasar el filtro permite valorar la ruta ajustada
del proveedor, pero no demuestra igualdad exacta de carreteras y accesos con ORS.

Si ya existe una respuesta de ajuste satisfactoria, `--resume` la reutiliza.
También puede recuperarse sin red ni clave:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot_ptv --resume --output data/raw/ptv_toll_pilot/ap9_prueba_1
```

Con estado `ready_for_toll_query`, solo falta una solicitud de Routing:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot_ptv --execute --resume --prompt-key --max-requests 1 --output data/raw/ptv_toll_pilot/ap9_prueba_1
```

En el primer piloto AP-9, PTV devolvió un path continuo, 1.699 de 1.708 puntos
ajustados y nueve `NOT_CONSIDERED`, sin `MATCH_FAILED`. El filtro inicial los
confundía con discontinuidad; se corrigió manteniendo explícita su revisión.
La respuesta y las geometrías originales se conservan en el directorio local.

PTV Routing usa `EUR_CAR`, tráfico `CONSTANT`, fecha explícita y geometría
`GEO_JSON`. Se conservan las opciones de pago de cada sección sin sumarlas.
El total del proveedor usa sus condiciones seleccionadas; la modalidad de
tarjeta ordinaria sigue pendiente de contraste. El total oficial queda vacío,
la equivalencia ORS queda sin verificar y no se actualiza ninguna matriz.
Los importes PTV no incluyen IVA. Ausencia de tarifas no se convierte en cero;
un cero del proveedor sigue siendo una estimación pendiente de evidencia.

Estados de salida: 0 para preparación o respuesta recibida pendiente de validar;
3 para ajuste aún pendiente; 1 para error registrado; 2 para entrada inválida.
Una respuesta recibida no equivale a aprobación económica o tarifaria.
Antes de publicar o ampliar la adquisición, revisar condiciones del producto,
almacenamiento, atribución y redistribución, además del contraste oficial.

## Contraste offline del primer caso AP-9

```powershell
.venv/Scripts/python.exe -m experiments.review_tsp_ptv_ap9
```

Genera `official_review/tariff_comparison.json` y `tariff_comparison.html`
en el directorio local del piloto. Compara las tarifas parciales con la
transcripción del Ministerio en `data/reference/ap9_tariff_check_2026.csv`.
Distingue la referencia derivada del trayecto estándar de una confirmación
directa del operador para la geometría concreta. Coincidir en importes parciales
no valida sumarlos como si fueran viajes independientes. El verificador conserva
pendientes la equivalencia geométrica y la confirmación del precio completo;
no autoriza ampliar el piloto ni reemplaza la matriz económica.

## Comparar enviando solo dos extremos

Se añadió `experiments.tsp_ptv_endpoint_comparison`. Usa el primer y último
punto de la geometría ORS ya guardada y la fecha de viaje del piloto anterior.
Solicita a Routing una ruta nueva con `EUR_CAR`, modo `FAST`, tráfico `CONSTANT`,
geometría GeoJSON y peajes. No envía el resto de los puntos ni un `routeId`.

Preparación sin red:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_endpoint_comparison
```

Prueba de una única solicitud HTTP:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_endpoint_comparison --execute --prompt-key --output data/raw/ptv_toll_pilot/ap9_extremos_1
```

Puede reutilizarse la misma carpeta al repetir el comando: si el intento
anterior falló por conexión y no dejó respuesta, se permite una nueva solicitud
y se actualiza `run.json`, conservando los intentos anteriores en `attempts`
y el contador acumulado. No hay reintentos adicionales dentro de una invocación.
Si ya existe `response.json`, se reutiliza sin pedir la clave ni consultar PTV.
Una preparación sin consultas también puede continuarse en la misma carpeta.
Los errores HTTP y otros fallos no se clasifican como errores de conexión.
Una carpeta con condiciones distintas o sin metadatos reconocidos se conserva.

Se conservan respuesta original, inspección y
`ptv_endpoints.geojson`. Se generan `comparison.json`, `comparison.html`,
`comparison.geojson` y `comparison.png` con tres rutas: ORS original, PTV por
trazado y PTV por extremos. El cuadro distingue el peaje inferido del dataset
ORS de los importes estimados del proveedor y normaliza el IVA para comparar.
Los indicadores geométricos son distancias punto-línea aproximadas en ambos
sentidos, no pruebas de equivalencia de accesos, calzada o peaje.

Para regenerar la comparación de una respuesta ya guardada, sin otra consulta:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_endpoint_comparison --review-only --output data/raw/ptv_toll_pilot/ap9_extremos_1
```

### Resultado observado por extremos (2026-12-08)

La ejecución `data/raw/ptv_toll_pilot/ap9_extremos_2` recibió HTTP 200 tras
dos intentos con fallo DNS. El historial conserva tres intentos en total;
solo el último recibió respuesta. No equivale a tres transacciones facturadas.

| Variante | Distancia (km) | Tiempo (min) | Peaje con IVA (EUR) |
| --- | ---: | ---: | ---: |
| ORS publicado | 134,948 | 93,05 | 16,35 (referencia inferida) |
| PTV por trazado ORS | 135,935 | 88,27 | 22,30 |
| PTV solo extremos | 139,154 | 84,98 | 20,90 |

El resultado por extremos incluye geometría GeoJSON de 1.383 puntos en
`ptv_endpoints.geojson`. Las tres geometrías se conservan separadas.
La nueva ruta mide 4,206 km más que ORS y 3,219 km más que PTV por trazado.
La distancia aproximada máxima desde los vértices de la nueva geometría a ORS
alcanza 2.167 m; no son trazados equivalentes certificados.

El cambio de precio se explica aritméticamente por el primer bloque:
PTV por trazado cobra A Coruña/A Barcala–Sigüeiro (7,95 EUR) más
Sigüeiro–Santiago Norte (2,25 EUR), mientras PTV por extremos cobra
A Coruña/A Barcala–Santiago Norte (8,80 EUR). La diferencia es 1,40 EUR.
Se mantienen Santiago Norte–Santiago Sur (4,55 EUR) y
Santiago Sur–Pontevedra Norte (7,55 EUR). Todos estos valores incluyen
el 21 % de IVA aplicado al importe neto devuelto por PTV.

Persiste una diferencia de 4,55 EUR frente a la referencia inferida de 16,35 EUR,
coincidente con el bloque Santiago Norte–Santiago Sur. Esta coincidencia no
demuestra un cobro indebido. El [convenio publicado en el BOE, apartado quinto](https://www.boe.es/diario_boe/txt.php?id=BOE-A-2021-12422)
limita la gratuidad a recorridos totalmente internos de la circunvalación y
mantiene el régimen de peaje cuando se utilizan además tramos contiguos.
La [tabla ministerial de 2026](https://cdn.transportes.gob.es/portal-web-transportes/carreteras/nuestrared/autopistaspeaje/peajes-actuales/autopista-ap-9%2C-ferrol---frontera-portuguesa-2026.pdf)
incluye una fila Santiago–Santiago de 4,55 EUR; la
[referencia periodística del recorrido completo](https://www.elidealgallego.com/a-coruna/2026-01-02/cuanto-cuesta-la-autopista-entre-a-coruna-y-vigo-827871.html)
indica 16,35 EUR. Falta confirmar con AUDASA la tarifa continua de los accesos
concretos A Coruña/A Barcala–Pontevedra Norte y la aplicación de ese bloque.
No se resta automáticamente ni se considera validado ninguno de los dos totales.
El estado sigue pendiente y no se amplía el piloto.

Los archivos `comparison.html`, `comparison.png`, `comparison.geojson` y
`comparison.json` contienen la comparación reproducible de esta consulta.

La consulta no actualiza ninguna matriz ni reemplaza la prueba por trazado.
Si cambian carretera o accesos, un cambio de precio no demuestra por sí solo
que el cálculo anterior fuera incorrecto.

## Referencias técnicas consultadas

- [Flujo de trazado existente y peajes](https://developer.myptv.com/en/documentation/map-matching-api/concepts/recalculate-toll-and-emissions).
- [OpenAPI Map Matching v1.11](https://api.myptv.com/meta/services/mapmatch/v1/openapi.json).
- [OpenAPI Routing v1.44](https://api.myptv.com/meta/services/routing/v1/openapi.json).
- [Semántica de peajes e importes sin IVA](https://developer.myptv.com/en/documentation/routing-api/concepts/toll-routing).
