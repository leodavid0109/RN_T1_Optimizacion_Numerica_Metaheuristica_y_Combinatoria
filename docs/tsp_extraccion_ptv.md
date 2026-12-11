# Rutas PTV por extremos: adquisición y procedencia

**Estado vigente de referencia y validación:** el usuario cerró la validación
de los importes españoles con referencia oficial 2025, según la confirmación
aportada de PTV Opti. Se registra por separado en
`configs/tsp_ptv_tariff_reference_2025.yaml`. Las notas de revisión pendiente
mantenidas más abajo corresponden al historial anterior. No se alteran las
respuestas ni los sellos originales. El usuario eligió reproducción pública
sin redistribuir PTV; véase la [guía actual](tsp_dataset_publicacion.md#reproducción-pública-y-paquete-ptv-local).

Consulta documental y preparación: 2026-12-08.

Se prepara una colección nueva para las 47 ciudades del dataset vial: 2.162
arcos dirigidos, sin diagonal. Cada respuesta corresponde a una ruta PTV nueva
y conserva conjuntamente su distancia, duración, geometría y peaje. No se aplica
su precio a la geometría ORS ni se reemplazan los resultados históricos.

## Procedencia de las tarifas

PTV mantiene datos tarifarios que dependen de fuentes externas y de sus ciclos
de integración; pueden existir retrasos respecto a la publicación de cambios.
Así lo explica su [nota sobre disponibilidad de tarifas](https://support.ptvlogistics.com/hc/en-001/articles/20668705141148-PTV-Developer-Delayed-Availability-of-Toll-Tariffs-in-PTV-Developer-APIs).
La documentación revisada no identifica el documento o canal de origen concreto
del importe de AUDASA. El nombre del operador en una respuesta no acredita que
se haya consultado en directo su calculadora oficial.

Según [Toll in Routing](https://developer.myptv.com/en/documentation/routing-api/concepts/toll-routing),
el precio depende del vehículo, fecha y pago; las secciones siguen el modelo
del operador, y los importes excluyen IVA. PTV actualiza los datos frecuentemente.
`tariffVersion` y `tariffVersionValidFrom` permiten identificar la versión de
cada sistema. Los indicadores `approximated` y `containsApproximatedSections`
advierten de ciertas aproximaciones de accesos; su ausencia no certifica la
corrección del precio.

La [documentación de cobertura](https://developer.myptv.com/en/documentation/data-api/concepts/map-information)
advierte que disponer de datos de peajes de un país no garantiza cobertura para
todos los vehículos. Incluso un cero puede deberse a falta de datos. Por eso
se separa un importe cero devuelto explícitamente de un precio ausente, que se
guarda como desconocido.

La respuesta AP-9 por extremos identifica `AUDASA`, operador
`Autopistas del Atlántico, C. E. S. A.`, versión `2026-01 rate`, vigente desde
`2026-01-01T00:00:00.000Z`. Devuelve 17,27 EUR sin IVA y 20,90 EUR al aplicar
el 21 %. Se conserva como `UNVERIFIED_PROVIDER_ESTIMATE`. Continúa abierta la
confirmación de la tarifa continua y del bloque Santiago Norte–Santiago Sur;
véase [validación del piloto](tsp_piloto_ptv.md).

## Contrato de adquisición

La configuración está en `configs/tsp_ptv_routes.yaml` y el ejecutor es
`experiments.tsp_ptv_routes`.

- Se usa el orden de `data/datasets/spain_tsp_2026/cities.csv`. Los extremos son
  el primer y último punto de cada geometría ORS publicada, ya ajustados a red.
  No son necesariamente las coordenadas originales del punto representativo IGN.
  Esto reproduce la elección del piloto. Se valida el hash de cada geometría.
- Se envían únicamente dos puntos a `GET /routing/v1/routes`. Perfil `EUR_CAR`,
  modo `FAST`, tráfico `CONSTANT`, moneda EUR y geometría GeoJSON. Se solicitan
  costos, secciones, sistemas y eventos de peaje junto con las violaciones.
  Las condiciones de pago devueltas se conservan, sin asumir descuentos personales.
- La colección conserva también geometría y precio si PTV marca una restricción
  de circulación. Se exportan `violated`, `violation_events` y
  `route_feasibility=REQUIRES_RESTRICTION_REVIEW`. Capturar esa ruta no certifica
  que sea transitable ni autoriza incorporarla a la matriz. El piloto individual
  conserva su validación estricta. Durante el primer lote, PTV indicó una
  restricción en los últimos 55 m del acceso al punto de Burgos; la respuesta se
  recuperó de la caché, sin repetir la solicitud.
- La fecha común queda congelada en `2026-12-09T10:00:00+01:00`, igual al piloto.
  PTV interpreta la fecha para calcular tarifas; véase su
  [concepto de fecha y hora](https://developer.myptv.com/en/documentation/routing-api/concepts/date-and-time).
  La versión tarifaria y fecha de recepción se conservan por respuesta: congelar
  la solicitud no impide actualizaciones del proveedor durante la adquisición.
- El manifiesto fija ciudades, extremos, fecha, solicitudes, IVA y asignación a
  lotes. Cada solicitud tiene un SHA-256 determinista. Cualquier cambio en esas
  condiciones bloquea la reutilización de esa colección.
- El precio con IVA se calcula con `Decimal`, al céntimo con `ROUND_HALF_UP`.
  Se aplica el 21 % al total neto cuando todas las secciones de peaje están
  identificadas en España. La referencia fiscal es la
  [tabla AUDASA de 2026](https://www.audasa.es/wp-content/uploads/pdf/tarifas/2026/Tarifas-20260101.pdf)
  usada en el piloto. Para Portugal continental se aplica el 23 % conforme al
  [artículo 18 del Código del IVA portugués](https://info.portaldasfinancas.gov.pt/pt/informacao_fiscal/codigos_tributarios/civa_rep/ra/Pages/iva18ra_202503.aspx).
  Si la ruta incluye España y Portugal, se usan los netos de
  `toll.costs.countries`, se exige que sumen el total y que coincidan los países
  de las secciones; los eventos portugueses deben estar localizados en el
  continente. Se redondea al céntimo cada subtotal por país con su IVA y luego
  se suman. El desglose y sus fuentes quedan en `vat_breakdown`.
  Añadir IVA a netos ya redondeados por PTV no reconstruye una tarifa oficial;
  puede haber diferencias de céntimos frente a tarifas de cabina por sus reglas
  de redondeo. Otros países, regiones no identificadas e importes ausentes
  siguen marcados para revisión y no reciben un IVA español por defecto.
  Un cero explícito se exporta como cero estimado, sin declararlo exención oficial.

## Lotes y límites

Se crean 22 lotes: 21 de 100 arcos y uno de 62. La preparación importa por
coincidencia exacta de solicitud el piloto `ap9_extremos_2`, incluidos sus tres
intentos registrados. Quedan 2.161 respuestas pendientes, salvo que se hayan
realizado nuevas consultas desde la preparación.

El [FAQ de PTV](https://developer.myptv.com/en/help/faq-help) expresa el consumo
en paquetes de 1.000 transacciones: para `calculateRoute`, 1.000 rutas equivalen
a 1.000 transacciones. Publica un límite de diez solicitudes por segundo para
esta operación. La [guía del plan gratuito](https://support.ptvlogistics.com/hc/en-001/articles/28245624022940-PTV-Developer-How-to-use-the-Free-subscription-in-PTV-Developer-and-understand-its-limits)
confirma que el uso es para pruebas y está sujeto a cuota; el plan activado por
el usuario muestra 500 transacciones diarias. El monitor de la cuenta es la
referencia del consumo disponible, especialmente si se usan otros servicios.

El recolector mantiene los siguientes controles por lote:

- Cinco solicitudes por ejecución por defecto; hasta cien con `--max-requests`.
  Nunca cruza al lote siguiente dentro de la misma invocación.
- Una solicitud a la vez, con al menos un segundo entre intentos de la invocación.
- No hay tope diario local. Se informa el número de intentos por día UTC,
  incluidos errores e importaciones; es un contador, no el saldo de la cuenta.
  El usuario comprueba el crédito disponible directamente en PTV.
- Un fallo DNS (`gaierror`, como Windows 11001) admite hasta dos reintentos
  adicionales por ruta, con una pausa de dos segundos. Todos cuentan dentro de
  `--max-requests`; nunca se repiten rutas con respuesta guardada. Si se agotan
  los reintentos o el presupuesto, el avance queda guardado para reanudar.
  Otros fallos de conexión detienen la invocación. HTTP 401, 403 o 429 no provocan rotación de
  claves ni reintentos automáticos. El mensaje conserva el código HTTP.

Se eliminó el tope diario local de 450 intentos a petición del usuario. Para
cambiar la clave utilizada basta con editar `.env.ptv` antes de la siguiente
ejecución. La caché y el historial pertenecen a la colección, independientemente
de la clave: se sigue en la misma carpeta y no se repiten respuestas recibidas.
El programa no cambia cuentas automáticamente; los límites del servicio siguen
siendo los que aplica PTV.

## Uso

Preparar, importar respuestas compatibles y revisar progreso, sin red ni clave:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_routes
```

Primeras cinco rutas pendientes:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_routes --execute
```

Continuar el lote pendiente, hasta cien intentos por invocación:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_routes --execute --max-requests 100
```

Se repite ese mismo comando para terminar el lote y pasar al siguiente. No se
crea otra carpeta. `--batch 11` permite elegir explícitamente el lote que ya
contiene A Coruña–Pontevedra; las
respuestas recibidas se omiten igualmente. `--output` cambia el destino de la
colección, pero no debe usarse para evitar sus contadores o repartir una misma
adquisición entre carpetas independientes.

Para completar y verificar automáticamente los lotes 2, 3 y 4:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_batches --execute --batches 2 3 4
```

El ejecutor reutiliza respuestas y termina los pendientes de cada lote antes
de verificarlo. Si se agotan cien intentos y faltan respuestas, permite hasta
tres invocaciones por lote, cada una con máximo cien intentos. Los errores de
conexión persistentes, HTTP, autenticación o validación detienen la secuencia.
Sin `--execute` solo prepara. No hay bucles indefinidos.

Un fallo DNS transitorio puede recuperarse dentro de la misma ejecución. Si
persiste o se produce otro fallo de conexión, queda como `retry_connection`:
el siguiente comando vuelve a intentar únicamente ese arco pendiente.
Con fallos DNS, cien intentos pueden producir menos de cien respuestas; se
repite el comando para completar los arcos restantes antes de verificar el lote.
Un error HTTP queda
como `blocked_http`: después de corregir autenticación o de verificar que se
renovó la cuota, se puede habilitar un nuevo intento explícito:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_routes --execute --prompt-key --max-requests 5 --retry-http
```

Una interrupción con resultado desconocido queda como `inflight` y bloquea su
lote: hay que revisar el diario antes de reenviar. No se interpreta como fallo
de conexión. Si la respuesta se recibió y falló solo la exportación, el siguiente
comando sin `--execute` reconstruye los archivos desde SQLite, sin repetir HTTP.

Para no pegar la clave en cada ejecución, completar el archivo local `.env.ptv`
de la raíz del repositorio, excluido de Git:

```dotenv
PTV_API_KEY=su_clave
```

Todos los clientes PTV lo leen automáticamente cuando necesitan autenticar una
consulta. La prioridad es clave explícita (`--prompt-key`), variable de entorno
`PTV_API_KEY` y finalmente `.env.ptv`. Si se cambia de clave en el archivo,
se usará en la próxima ejecución; una variable de entorno ya definida tiene
prioridad sobre el archivo. No se ejecuta ni expande su contenido.
La clave no se copia a resultados, manifiesto ni diario. La preparación sin red
y la reutilización de respuestas no necesitan leerla.

## Archivos y recuperación

Destino predeterminado: `data/raw/ptv_routes/spain_20261209/`.

| Archivo | Contenido |
| --- | --- |
| `manifest.json` | Condiciones congeladas, solicitudes y lotes |
| `collection.sqlite3` | Respuestas originales, estados, intentos e invocaciones |
| `progress.json` | Cobertura total y de cada lote, precios con IVA y bloqueos |
| `routes.csv` | Índice de todos los arcos y sus precios; desconocidos vacíos |
| `routes/<origen>__<destino>/response.json` | Respuesta original y hash |
| `routes/<origen>__<destino>/route.json` | Distancia, duración, neto, IVA, versión tarifaria y advertencias |
| `routes/<origen>__<destino>/route.geojson` | Geometría con los mismos atributos y precio |

SQLite confirma la reserva antes de HTTP y guarda la respuesta antes de
validar/exportar. Los archivos JSON y CSV se reemplazan de forma atómica. Un
bloqueo del sistema operativo evita dos procesos simultáneos sobre la colección
y se libera cuando termina el proceso. Las respuestas recibidas nunca se
sobrescriben para volver a consultar. Si se recibe una respuesta que requiere
revisión, se conserva y no se repite la llamada.

Se debe respaldar la carpeta completa con el ejecutor detenido, especialmente
`manifest.json` y `collection.sqlite3`. Conservar solo el CSV no permite
reanudar con garantías. Las respuestas PTV permanecen locales e ignoradas por
Git; no se presupone permiso de redistribución.

## Auditoría de un lote recibido

El verificador no consulta PTV y lee SQLite en modo de solo lectura:

```powershell
.venv/Scripts/python.exe -m experiments.verify_tsp_ptv_batch --batch 1 --before data/raw/ptv_routes/spain_20261209/batch_001_verification_before.json
```

`--before` es opcional y señala una instantánea de respuestas e intentos previa
a la extracción. Para el primer lote se guardó esa instantánea antes de consultar.
El verificador contrasta identidad de solicitud, hashes de las respuestas,
coincidencia de atributos y geometrías entre SQLite, JSON y GeoJSON, distancia,
duración, neto e IVA. Comprueba también si hubo más de una respuesta HTTP exitosa
por solicitud y si se conservaron las respuestas de la instantánea.

Se generan `batch_001_verification.json` y `batch_001_routes.geojson`. Este último
agrupa las geometrías con los precios del lote para su lectura en un mapa.
La auditoría distingue almacenamiento correcto, precios desconocidos y rutas
con restricciones; no certifica la tarifa oficial ni la factibilidad de cada acceso.
Si cambia la normalización de una respuesta, el comando de preparación sin
`--execute` regenera sus derivados desde la caché sin repetir consultas.

### Primer lote recibido y auditado (2026-12-08)

El lote 1 terminó con 100/100 respuestas, geometrías y precios con IVA guardados.
La auditoría comprobó hashes, identidad de solicitudes, coherencia de los
archivos y cálculo de IVA: todas las comprobaciones de almacenamiento pasaron.
Hubo 100 respuestas nuevas y un intento adicional con fallo DNS durante la
recogida; no hubo consultas HTTP exitosas repetidas. La respuesta anterior de
A Coruña–Pontevedra mantuvo su hash. La colección suma 101 respuestas.

Se aplicó IVA español a 51 rutas; las otras 49 reportan cero explícito de PTV,
etiquetado como cobertura no verificada, no como exención oficial certificada.
No quedaron precios con IVA desconocidos ni secciones de peaje aproximadas en
este lote. PTV marcó restricciones en cinco rutas: Álava–Burgos, Álava–Granada,
Albacete–Burgos, Albacete–Granada y Alicante–Burgos. Sus geometrías y precios
se conservan con los eventos de restricción y requieren revisar los accesos.

Evidencia local en `data/raw/ptv_routes/spain_20261209/`:
`batch_001_verification_before.json`, `batch_001_verification.json` y
`batch_001_routes.geojson`. El lote 2 queda preparado y pendiente de ejecutar.

### Revisión de los lotes 2 y 3 (2026-12-08)

El lote 2 recibió cien respuestas y pasó la auditoría. El lote 3 recibió 99 de
cien: un fallo DNS consumió un intento, por lo que quedó pendiente
Badajoz–Logroño. El ejecutor por lotes resuelve esta situación completando los
pendientes antes de verificar, sin repetir las 99 respuestas.

La ruta Badajoz–A Coruña cruza Portugal. PTV desglosa 24,37 EUR netos en España
y 15,53 EUR netos en Portugal. La normalización por país produce 29,49 EUR y
19,10 EUR respectivamente, con total estimado 48,59 EUR. La corrección se hizo
desde la caché, sin alterar geometrías ni respuestas originales y sin nuevas
llamadas. La instantánea `country_vat_backfill_before.json` acredita que las
300 respuestas y los 307 intentos registrados permanecieron intactos.
Tras esta reconstrucción, las 99 respuestas del lote 3 tienen geometría y precio
con IVA. Su auditoría sigue incompleta únicamente por Badajoz–Logroño pendiente.

### Lotes 2, 3 y 4 completos y auditados (2026-12-08)

La revisión posterior confirma cien respuestas, geometrías y precios con IVA
en cada uno de los lotes 2, 3 y 4. Los hashes y cálculos de IVA pasaron las
comprobaciones y no hay consultas HTTP exitosas duplicadas en toda la colección.
Las respuestas anteriores permanecen intactas. Cada uno de los lotes 2 y 3
registra un intento DNS adicional sin respuesta HTTP; el lote 4 registra cien
respuestas HTTP 200 sin esos fallos. La colección suma 401 respuestas y 408
intentos acumulados, incluidos fallos e importaciones del piloto.

Hay cuatro rutas con restricciones en el lote 2, cinco en el 3 y 34 en el 4.
Sus eventos siguen conservados para revisión de accesos; la auditoría de
almacenamiento no los declara transitables ni certifica las tarifas.
No hay precios con IVA desconocidos ni secciones de peaje aproximadas en estos
tres lotes. El resumen reproducible está en
`data/raw/ptv_routes/spain_20261209/batches_002_004_review.json`.
Los siguientes lotes preparados son 5, 6 y 7:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_batches --execute --batches 5 6 7
```

### Lotes 5, 6 y 7 completos y auditados (2026-12-08)

Se verificaron cien geometrías y precios con IVA por lote, sin importes
desconocidos, errores de almacenamiento, secciones aproximadas ni consultas
HTTP exitosas duplicadas. Las respuestas de la instantánea anterior conservaron
sus hashes. El lote 5 tiene 18 rutas con restricciones, el 6 tiene cuatro y el
7 tiene cinco; sus eventos permanecen señalados para revisión.

Estos tres lotes suman 300 respuestas HTTP 200 y 302 intentos, incluidos dos
fallos DNS del lote 7. La colección suma 701 respuestas y 710 intentos. El
resumen está en `data/raw/ptv_routes/spain_20261209/batches_005_007_review.json`.
El historial no guarda claves ni identifica a qué cuenta pertenece cada
intento. El lote 8 tiene cien arcos pendientes: completarlo lleva los lotes
5–8 a 400 respuestas recibidas, sin afirmar que el contador local de intentos
coincida con la facturación del proveedor.

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_batches --execute --batches 8
```

### Adquisición completa y validación pendiente (2026-12-08)

La auditoría de los 22 lotes confirmó los 2.162 arcos dirigidos esperados entre
47 ciudades, sin diagonal ni pares faltantes. Todas las rutas tienen respuesta
original, geometría válida y precio con IVA, con hashes y atributos coherentes.
Hay una respuesta HTTP exitosa por solicitud, sin duplicados. El historial suma
2.181 intentos: 2.162 respuestas HTTP 200 y 19 fallos de conexión sin respuesta
HTTP, incluidos los del piloto importado. SQLite pasó su comprobación de integridad.
Se conservaron los hashes de las respuestas de la instantánea anterior.

Inventario completo:

| Hallazgo | Rutas |
| --- | ---: |
| Precio positivo estimado | 1.152 |
| Cero explícito PTV, cobertura sin certificar | 1.010 |
| IVA español aplicado | 1.134 |
| IVA por país en rutas con peajes portugueses | 18 |
| Restricciones de acceso conservadas | 182 |
| Precio con IVA desconocido | 0 |
| Secciones de peaje aproximadas declaradas por PTV | 0 |

Las 182 rutas restringidas se concentran en los accesos de Burgos y Granada.
Cada ciudad participa en 92 arcos dirigidos; se comparten los dos arcos entre
ellas. Todos los eventos se ubican cerca de esos extremos (umbral diagnóstico:
250 m). Es una prioridad para revisar los puntos de visita, no prueba suficiente
para borrar restricciones. Cada ciudad utiliza una única coordenada solicitada
consistente entre todos sus arcos. La máxima separación de un extremo devuelto
respecto al solicitado es aproximadamente 14,04 m y no se detectaron saltos o
separaciones superiores al umbral diagnóstico de 50 m.

Las 18 rutas con peajes portugueses comprenden 16 con peajes de España y
Portugal y dos con peajes solo portugueses. Se identificaron 14 sistemas
tarifarios y 94 combinaciones distintas de tramo, tarifa, versión y condiciones
de pago. Entre los 1.010 ceros, veinte pares presentan marcadores de peaje en
el trazado ORS anterior. Esto solo prioriza la revisión: son geometrías de
proveedores diferentes y los marcadores ORS no demuestran que PTV deba cobrar.

Evidencia local: `collection_verification.json`, `quality_review.json` y
`validation_queue.json` en `data/raw/ptv_routes/spain_20261209/`. La cola separa
accesos restringidos, ceros priorizados, peajes portugueses, precios más altos
y casos tarifarios distintos con campos de fuente y estado por revisar.

Reproducción sin consultas al proveedor:

```powershell
.venv/Scripts/python.exe -m experiments.verify_tsp_ptv_collection --before data/raw/ptv_routes/spain_20261209/country_vat_backfill_before.json
.venv/Scripts/python.exe -m experiments.review_tsp_ptv_quality
```

#### Orden propuesto de validación para continuar

1. Conservar la instantánea adquirida y sus hashes. Los resultados de esta
   auditoría acreditan integridad y coherencia del IVA, no tarifas oficiales ni
   transitabilidad. Registrar las correcciones en una revisión nueva.
2. Revisar cartografía y restricciones de Burgos y Granada; seleccionar un punto
   vial accesible y común para cada ciudad, documentando fuente y criterio.
   Si se confirman esos cambios, renovar solamente sus 182 arcos afectados en
   otra revisión y reutilizar las respuestas de los otros 1.980 arcos. No se
   ha hecho ninguna consulta nueva durante la auditoría.
3. Contrastar las 94 combinaciones tarifarias contra fuentes de concesionarias
   y administraciones: fecha, clase de vehículo y pago. Además, comprobar viajes
   completos; sumar tarifas parciales puede dar un precio distinto. Priorizar
   AP-9 y sus diferencias ya documentadas, las 18 rutas con Portugal y los
   precios extremos. Registrar fuente, vigencia, importe comparable y diferencia
   por caso, conservando sin alterar la respuesta PTV.
4. Revisar primero los veinte ceros priorizados y luego una muestra estratificada
   de los demás por corredor, origen/destino y distancia. Comprobar la geometría
   PTV y la cobertura para turismo. Ampliar el contraste si aparecen errores;
   no declarar los 1.010 ceros como exenciones oficiales por haber muestreado.
5. Con los accesos y criterios tarifarios resueltos, congelar la versión de datos
   aceptada. Construir distancia, duración, combustible y peajes de cada misma
   ruta PTV, manteniendo sentidos separados y distinguiendo tarifas verificadas,
   estimaciones y pendientes. Actualizar el dataset del protocolo común antes
   de ajustar ACO, repetir GA/ACO y ejecutar la sensibilidad al valor de la hora.

### Preparación de la revisión de accesos de Burgos y Granada (2026-12-08)

Se documentan dos candidatos en `configs/tsp_access_points.yaml`, pendientes de
comprobación PTV de entrada y salida:

| Ciudad | Punto vial candidato | Coordenadas GeoJSON (lon, lat) | Desplazamiento desde el anterior |
| --- | --- | --- | ---: |
| Burgos | Calle Madrid, tramo al sur de Plaza Vega | -3.70154675, 42.3377218 | 432,4 m |
| Granada | Calle Torre de Comares, acceso vial del entorno Nuevo Los Cármenes | -3.5936881, 37.1523907 | 2.757,0 m |

El tramo de Burgos está cartografiado por OpenStreetMap como vía primaria,
asfaltada y de doble sentido ([way 790568908](https://www.openstreetmap.org/way/790568908)).
Se contrastó con la delimitación de la ZBE de la ordenanza publicada en el
BOP 149 de 05-08-2024, anexo I y figura 33, página PDF 65:
[página municipal de la ordenanza](https://movilidad.aytoburgos.es/es/web/ayuntamiento-de-burgos/-/ordenanza-reguladora-de-la-zona-de-bajas-emisiones),
[copia del boletín](https://zbe15.es/assets/archivos/Ordenanzas/0905921.pdf).
El candidato queda al sur del ámbito representado, fuera del punto peatonal
anterior. La moratoria sancionadora de la ZBE no se usa para justificar circular
por una vía peatonal.

En Granada, el anexo V.1, zona sur, de la
[ordenanza municipal](https://www.granada.org/inet/wordenanz.nsf/e10bc5a24ff02353c1256e2800626524/936afdd744339e27c1258c850028d122/%24FILE/aprobaci%C3%B3n-definitiva-ordenanza-movilidad-sostenible.pdf)
excluye la calle Torre Comares de la ZBE para facilitar acceso al aparcamiento
de borde. El punto se toma de una calzada secundaria asfaltada de sentido único
([way 462070775](https://www.openstreetmap.org/way/462070775)); se respeta ese
sentido. Se consultó el texto oficial indexado; la descarga directa del PDF
de Granada respondió con error HTTP. No se presume autorización de parada en
la calzada, acceso a zonas peatonales ni cumplimiento de todas las restricciones
de un recorrido por tener un destino fuera de ZBE. Estos son puntos viales
representativos para el modelo, no plazas de aparcamiento garantizadas.

La evidencia cartográfica, el boletín de Burgos, su plano renderizado y la
comparación de puntos quedan en `data/raw/ptv_routes/access_evidence/`, incluidos
`osm_candidate_roads.json`, `candidate_review.json` y `access_candidates.png`.
Se atribuyen los datos cartográficos a OpenStreetMap contributors, ODbL.

La revisión `data/raw/ptv_routes/spain_access_revision_20261209_r1/` contiene un
manifiesto y diario independientes. Se reutilizaron 1.980 respuestas por hash
de solicitud idéntica; se conservan sus netos, geometrías y fechas originales.
Se recalculan los atributos de lote sin volver a pedirlas. Hay 182 solicitudes
cambiadas, distribuidas primero en los lotes 1 y 2. El lote 2 contiene además
18 rutas ya reutilizadas; los lotes siguientes están completos desde la fuente.
`preparation_verification.json` confirma que la base original conserva su hash,
las 2.162 respuestas originales siguen presentes y no hubo nuevas llamadas PTV.

El contrato conserva perfil, modo, fecha e IVA del conjunto original. Cada arco
tiene `source_request_id` y `access_changed`; el manifiesto identifica el hash
de la fuente y de los candidatos. Cambiar un punto exige otra revisión, no
sobrescribir esta preparación.

#### Piloto de accesos: cuatro rutas, sin ampliar automáticamente

Primero se consultan Madrid–Burgos, Burgos–Madrid, Madrid–Granada y Granada–Madrid.
El piloto requiere geometría, precio con IVA, `violated=false` y separación
máxima de 50 m entre extremos solicitados y devueltos. Este umbral es un control
de ajuste cartográfico, no una certificación de legalidad vial.

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_routes --config configs/tsp_ptv_access_revision.yaml --output data/raw/ptv_routes/spain_access_revision_20261209_r1 --execute --access-pilot-only --max-requests 6
```

El máximo de seis intentos deja margen para DNS, pero el piloto contiene solo
cuatro solicitudes distintas. Si se interrumpe, el mismo comando reutiliza lo
recibido. Si ya pasó, repetirlo no hace ninguna consulta. Si falla un criterio,
la ampliación queda bloqueada para revisar la respuesta y proponer otro punto
en otra revisión, conservando ambos intentos documentados.

Solo después de obtener `access_pilot_passed`, se podrá completar la revisión:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_ptv_batches --config configs/tsp_ptv_access_revision.yaml --output data/raw/ptv_routes/spain_access_revision_20261209_r1 --execute --batches 1 2
```

Tras las cuatro rutas piloto quedarían 178 respuestas nuevas, sujetas a errores
y reintentos. Después se deben auditar los 2.162 arcos de la revisión y comparar
distancia, tiempo y precio de los 182 modificados antes de aceptarla para matrices.
El piloto no asegura que los otros 178 recorridos carezcan de restricciones.

### Revisión de accesos completa y comparada (2026-12-08)

La colección `spain_access_revision_20261209_r1` pasó la auditoría completa:
2.162 geometrías y precios con IVA, cobertura dirigida exacta, cero restricciones
reportadas por PTV, cero precios desconocidos, cero secciones aproximadas y
ninguna consulta HTTP exitosa duplicada. La máxima separación de los extremos
solicitados y devueltos es 14,04 m; no se marcaron discontinuidades o separaciones
por encima del umbral diagnóstico de 50 m. Estos controles no certifican
restricciones temporales o legalidad de todos los recorridos.

La comparación por origen y destino confirma que la fuente original conserva
su hash y que las 1.980 respuestas reutilizadas son idénticas, incluidos sus
trazados, distancias, tiempos y peajes. Los otros 182 arcos tienen solicitudes
y geometrías nuevas; PTV respondió HTTP 200 una vez por cada una. El contador
del diario de la revisión incluye intentos históricos importados y no debe
interpretarse como nuevas llamadas realizadas con la clave actual.

| Comparación de los 182 arcos modificados | Resultado |
| --- | ---: |
| Restricciones originales → revisadas | 182 → 0 |
| Peajes con IVA que cambian | 0 |
| Versiones de sistemas tarifarios que cambian | 0 |
| Cambio medio de distancia por arco | +2,508 km |
| Rango de cambio de distancia | -2,412 a +16,716 km |
| Cambio medio de duración por arco | -4,627 min |
| Rango de cambio de duración | -11,100 a +0,983 min |

La distancia aumenta en 104 arcos y disminuye en 78; el tiempo disminuye en 138
y aumenta en 44. Estos promedios describen arcos individuales, no el costo o
duración de un circuito TSP. Los mayores aumentos de distancia corresponden a
entradas a Granada, como Alicante–Granada (+16,716 km y +0,817 min); se incluyen
entre los casos de revisión visual antes de congelar matrices.

La revisión conserva 1.152 precios positivos, 1.010 ceros explícitos sin
certificación de cobertura y 18 rutas con peajes portugueses. Permanecen los
94 casos tarifarios distintos y veinte ceros priorizados por comparación con
marcadores de otra geometría ORS. Se resolvió la revisión de accesos a nivel
del modelo PTV; la validación tarifaria oficial sigue pendiente.

Evidencia en la carpeta de la revisión: `collection_verification.json`,
`access_revision_comparison.json`, `access_revision_comparison.csv`,
`quality_review.json` y `validation_queue.json`. La comparación se reproduce sin red:

```powershell
.venv/Scripts/python.exe -m experiments.compare_tsp_ptv_access_revision
```

El siguiente paso es contrastar los 94 casos tarifarios y viajes completos con
fuentes oficiales, empezando por AP-9 y las 18 rutas con Portugal. Después se
revisan los veinte ceros prioritarios y una muestra estratificada del resto.
Se deben documentar categoría de turismo, fecha, sentido, medio de pago,
redondeo y fuente antes de etiquetar una tarifa como verificada. Las matrices
definitivas y el protocolo experimental se actualizarán después de esta etapa.

La adquisición no completa por sí sola la validación oficial. Los datos nuevos
siguen separados de las matrices de optimización hasta revisar cobertura,
categoría del vehículo, impuestos, geometrías y discrepancias tarifarias.

### Primer contraste oficial: AP-9 y registro de 94 casos (2026-12-08)

Se incorporó un contraste offline independiente de las colecciones:

```powershell
.venv/Scripts/python.exe -m experiments.validate_tsp_ptv_tariffs
```

Genera `data/raw/tolls/validation_2026/tariff_review.html`, un registro JSON
de los 94 casos y `ap9_route_review.json` con los 182 recorridos que contienen
secciones AUDASA. El registro enlaza todas las ocurrencias con su solicitud,
índice de sección y hash de respuesta; conserva los identificadores del
inventario. Los otros 80 casos, repartidos entre los otros 13 sistemas,
permanecen pendientes de contraste documental. Las salidas siguen siendo
locales, conforme al tratamiento de los datos de proveedores del repositorio.

La referencia revisable es `data/reference/ap9_validation_2026.json`: siete
pares de tramos, ambos sentidos, turismo ligero, tarjeta ordinaria, sin
descuentos personales o de recurrencia, fecha de viaje 09-12-2026. Se cotejaron
las páginas 1–2 del tarifario ministerial con la página 2 del folleto AUDASA
2026. El PDF ministerial incluye expresamente ambos sentidos. Se conserva
su copia y SHA-256; las páginas de bonificaciones especiales no se aplican
al escenario ordinario. Los alias PTV Norte/Sur se documentan como
emparejamientos analíticos, no como texto literal o confirmación de accesos.

Resultados de **importe de fila**, no de aplicación al viaje completo:

| Estado | Casos dirigidos AP-9 |
| --- | ---: |
| Bruto reconstruido coincide con la fila oficial | 12 |
| Neto compatible con redondeo previo a céntimos | 2 |
| Precio de viaje completo certificado | 0 |

Los dos casos de redondeo son A Coruña/A Barcala–Macenda e inverso:
PTV neto 2,02 EUR; reconstrucción al 21 % = 2,44 EUR; fila oficial 2,45 EUR.
Se cumple `round(2,45 / 1,21, 2) = 2,02`. Es compatibilidad aritmética,
no prueba del procedimiento interno de PTV. No se usa una tolerancia
genérica, no se reemplaza el bruto original y no se corrige una ruta
sumando céntimos por sección: la colección redondea el neto agregado por país.

**Santiago y el viaje completo:** el apartado Quinto del
[RD 483/2021](https://www.boe.es/diario_boe/txt.php?id=BOE-A-2021-12422)
distingue los movimientos totalmente internos de Santiago, gratuitos, de
los que usan además tramos contiguos y continúan sujetos al cálculo de peaje.
Por ello no procede eliminar automáticamente el bloque Santiago–Santiago.
Esta norma tampoco confirma por sí sola la suma aplicada por PTV a cada
acceso concreto. Se priorizan los 28 recorridos que contienen ese bloque.

En A Coruña–Pontevedra, PTV conserva 17,27 EUR netos y 20,90 EUR con IVA
estimado. Sus filas son 8,80 + 4,55 + 7,55 = 20,90 EUR. La referencia previa
de 16,35 EUR era una suma derivada que omitía Santiago–Santiago; no una fila
oficial directa del recorrido completo. Ambas interpretaciones requieren
confirmar la aplicación con la calculadora o el operador. La calculadora
AUDASA no pudo obtenerse en esta revisión: timeout de conexión y
`ERR_NETWORK_CHANGED` en navegador. No se ha contactado al operador.

Para cerrar ese caso hace falta una respuesta oficial de calculadora o del
operador para entrada A Coruña/A Barcala, salida Pontevedra Norte, turismo
sin remolque, tarjeta ordinaria, ida sin recurrencia, manteniéndose en AP-9,
el 09-12-2026 a las 10:00 (+01:00). Hay que conservar selección de accesos,
desglose y evidencia fechada. Después se extiende la revisión a las otras
27 rutas con Santiago y a una muestra de los otros bloques AP-9; el
emparejamiento de sus accesos sigue pendiente.

El validador verifica los sellos de adquisición de ambas colecciones antes
y después de leerlas y abre SQLite en modo de solo lectura. Conserva
respuestas, geometrías, netos y brutos: cero llamadas PTV y cero cambios de
matriz. El reporte histórico del primer piloto permanece intacto; este
registro nuevo separa importe, redondeo y aplicación para continuar la
validación. El siguiente frente documental son las tarifas de Portugal,
los demás sistemas y la cobertura de ceros, sin repetir la adquisición.

### Cierre de esta etapa por acuerdo del usuario (2026-12-08)

El usuario decidió aceptar los importes como supuesto de trabajo y continuar,
manteniendo los pendientes anteriores. La revisión documental queda cerrada
para efectos del avance experimental, con certificación oficial pendiente.
No se exige completar los otros 80 contrastes para construir la matriz.

`configs/tsp_ptv_acceptance.yaml` registra este acuerdo sin alterar el
registro de evidencia ni los sellos de adquisición. Se conservan los
importes originales, incluido el total PTV de 20,90 EUR de A Coruña–Pontevedra,
y los ceros como supuestos del proveedor. AP-9, redondeos, Portugal y
cobertura de ceros permanecen como limitaciones documentadas.

El siguiente paso es un paquete económico separado basado íntegramente
en las rutas PTV revisadas: distancia y tiempo de su geometría, combustible
calculado con los parámetros declarados y peaje con IVA guardado. Tras
verificar componentes y congelar hashes, se actualiza el protocolo común
para ajustar ACO y ejecutar la comparación con GA. No se deben asociar
los peajes PTV a distancias o tiempos de la geometría ORS histórica.

### Paquete de componentes congelados ya preparado

La instancia nueva es `data/datasets/spain_tsp_economic_ptv_20261209_r1/`:

| Archivo | Unidad y función |
| --- | --- |
| `fixed_cost_eur.csv` | EUR por arco: combustible + peaje con IVA |
| `duration_hours.csv` | Horas de conducción por arco |
| `distance_km.csv` | Distancia PTV en km |
| `fuel_cost_eur.csv` | Combustible calculado con distancia PTV |
| `toll_cost_eur.csv` | Bruto guardado en la colección, sin nueva normalización |
| `toll_components.csv` | 2.162 componentes con solicitud, respuesta, geometría, neto y desglose IVA |
| `route_geometries.geojsonl.gz` | 2.162 trazados para mapas, enlazados por solicitud y hashes |
| `cities.csv` | Orden común y accesos solicitados; columnas `catalog_*` conservan el catálogo IGN |
| `freeze.json` | Sello SHA-256 de los archivos del paquete |

`C(v) = fixed_cost_eur + v * duration_hours`. Cambiar v no cambia los
archivos congelados. Se calcula el combustible sin redondear cada arco
a céntimos y se conserva el peaje con IVA tal como fue normalizado.
El consumo y precio históricos permanecen en `fuel_assumptions.yaml`;
la aceptación provisional de tarifas está en `tariff_acceptance.yaml`.

La construcción rechaza un destino existente. Se puede verificar el paquete
actual sin consultas a API ni ejecución de algoritmos:

```powershell
.venv/Scripts/python.exe -m experiments.build_tsp_ptv_economic_bundle --verify-only
```

El comando comprueba los sellos, vuelve a interpretar las respuestas PTV,
reconcilia los componentes y sus unidades con las cinco matrices, comprueba
las 2.162 geometrías y compara los hashes de los históricos ORS.
El reporte queda en
`data/processed/tolls/spain_tsp_economic_ptv_20261209_r1_verification.json`.

Ambos ejecutores usan `configs/tsp_protocol.yaml` y el mismo cargador de
componentes; sus escenarios ya no requieren CSV precalculados para cada v.
La referencia se declara en `configs/tsp_hour_value.yaml`: SMI anual bruto
de 2026 dividido por 2.080 horas nominales, 8,21826923076923 EUR/h. El
protocolo verifica el hash tanto del paquete como de esta configuración.
El histórico conserva su cargador y su protocolo archivado.
Véase la [decisión metodológica](decisiones.md) para conversión salarial,
escenarios y sensibilidad. El ajuste ACO y los experimentos siguen pendientes.

### Ajuste ACO completado (2026-12-09)

Se completaron 40 corridas de ajuste a 8,21826923076923 EUR/h con las
semillas 100–104 y 3.000 evaluaciones por corrida. La regla de menor
mediana eligió 30 hormigas, alpha=1, beta=2, rho=0.2, Q=tau0=1.
Los parámetros y la selección sellada están guardados en el protocolo.

El informe se encuentra en
`results/tsp_ptv_correcciones/aco_tuning_smi2026_r1/review.html` y la
clasificación completa en `ranking.csv`. Véase [decisiones](decisiones.md)
para resultados, incidente de reanudación e interpretación de la ventaja
estrecha sobre la segunda configuración.

El ajuste se puede revalidar sin optimizar ni repetir las corridas:

```powershell
.venv/Scripts/python.exe -m experiments.tune_tsp_aco_protocol --verify-only
```

Las corridas finales permanecen pendientes. Su ejecutor comprobará la
selección congelada y la evidencia antes de comenzar; no cambia de
parámetros usando las semillas finales.

### Corridas finales y comparación disponibles (2026-12-09)

La ejecución común ya terminó: 90 corridas ACO y 90 GA, distribuidas
entre las tres horas del protocolo y las semillas 0–29, con 20.000
evaluaciones cada una. Se añadieron seis referencias NN/NN+2-opt.
Datos, código y parámetros elegidos conservan sus hashes.

La colección reanudable está en
`results/tsp_ptv_correcciones/final_smi2026_r1/`; sus 186 resultados
individuales y la auditoría se conservan junto con el contrato y las
copias de código/protocolo. Las exportaciones configuradas son
`results/tsp_ptv_correcciones/aco.json`,
`results/tsp_ptv_correcciones/ga/` y
`figures/tsp_ptv_correcciones/ga/`.

El reporte comparativo está en
`results/tsp_ptv_correcciones/final_smi2026_r1/comparison/comparison.html`.
Incluye estadísticas, Holm, tamaño del efecto, convergencia, referencias,
tiempos CPU y revaluación de las 149 candidatas. Véase la
[interpretación de resultados](decisiones.md) para distinguir menores
costos de ACO, mayor rapidez de GA y el buen desempeño de NN+2-opt.

La comparación se puede comprobar sin repetir las optimizaciones:

```powershell
.venv/Scripts/python.exe -m experiments.compare_tsp_final_results --verify-only
```

El estudio algebraico y el refinamiento ACO de los umbrales se
documentan a continuación. El barrido completo con nuevas búsquedas
en cada punto de la malla de sensibilidad no se ha ejecutado.

### Sensibilidad algebraica de las candidatas ya revisada

Se identificaron dos cambios efectivos entre las 149 rutas encontradas:
0,60931416 y 16,90376645 EUR/h. La candidata `89435afa06dd...` conserva
el menor costo entre ambos límites, incluyendo la referencia salarial
de 8,21826923 EUR/h. En los límites hay empate; el informe conserva las
fracciones exactas y las rutas cerradas de cada tramo.

El estudio no ejecuta optimizadores ni consume API. Reconstruye los
coeficientes desde los componentes congelados, contrasta dos métodos
independientes y clasifica los 11.026 cruces por parejas. Su evidencia
está en `results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1/`:
`study.html`, `envelope.json`, `pair_crossings.csv`, `validation.json`,
`unit_tests.xml`, las copias de código/pruebas y `study_freeze.json`.

Pruebas automatizadas y comprobación reproducible, sin repetir búsquedas:

```powershell
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_tsp_hour_value_envelope.py
.venv/Scripts/python.exe -m experiments.analyze_tsp_hour_value_candidates --verify-only
```

Las diez pruebas sintéticas pasaron; también se comprobaron las 149
candidatas reales, los empates y ambos lados de los umbrales, además
de 81 valores del protocolo. Véase [decisiones](decisiones.md) para
detalle, interpretación y límites de la conclusión condicional.

### Refinamiento ACO cerca de los dos umbrales

Se ejecutaron cuatro escenarios a una distancia de
`0,01 * v_ref = 0,0821826923076923 EUR/h` a cada lado de los umbrales:
0,5271314714585976; 0,6914968560739823; 16,8215837553968 y
16,98594914001219 EUR/h. Cada escenario conserva las semillas 0–29,
20.000 evaluaciones por corrida y los parámetros ACO ya seleccionados.
Son 120 corridas y 2.400.000 evaluaciones nuevas; no hubo consultas API.

El conjunto pasó de 149 a 216 tours únicos. Ninguna de las 67
candidatas adicionales mejora el mínimo anterior en ningún intervalo
de `v >= 0`: se conservan las tres rutas ganadoras, ambos umbrales y
los empates. A la referencia salarial sigue ganando `89435afa06dd...`,
con costo 1.327,8780805640924 EUR. Es estabilidad dentro del conjunto
ampliado, sin certificación de óptimo global. El refinamiento reutiliza
las semillas después de observar los umbrales y no constituye una
muestra estadística independiente.

Los archivos se conservan en
`results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/`:
`probe_plan.json`, `contract.json`, `runs/`, `audit.json` y copias del
código. El subdirectorio `stability/` contiene `review.html`, las
figuras, `stability.json`, las 216 candidatas, sus coeficientes exactos,
23.220 cruces por parejas, JUnit y `review_freeze.json`.
Los resultados ACO–GA y el estudio inicial permanecen intactos.

La auditoría confirmó las 120 identidades de escenario/semilla, los
presupuestos exactos y todos los tours y costos. Pasaron 22 pruebas
automatizadas; el análisis contrastó dos métodos independientes de
envolvente, los empates y 93 valores exactos, incluidos los 81 puntos
del protocolo y los cuatro valores nuevos. La evidencia congelada se
comprueba sin repetir ninguna búsqueda:

```powershell
.venv/Scripts/python.exe -m experiments.review_tsp_threshold_refinement --verify-only
```

Para ejecutar las pruebas del análisis:

```powershell
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_tsp_threshold_refinement.py tests/test_tsp_hour_value_envelope.py
```

Una colección interrumpida puede continuar con
`experiments.run_tsp_threshold_refinement --resume --workers 8`;
el ejecutor conserva cada identidad ya validada y exige el mismo
contrato. La colección actual está completa: no necesita reanudarse.
