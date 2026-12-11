# Publicación del dataset nacional TSP

Consulta y revisión documental: 2026-10-12. Términos HeiGIT de cuenta revisados por el integrante 3 en `https://account.heigit.org/info/tos`, sección **Attribution and License — openrouteservice**. El documento citado no muestra número de versión ni fecha de vigencia; se registra la fecha de consulta.

## Paquete y reconstrucción

El paquete `data/datasets/spain_tsp_2026/` contiene las 47 ciudades, distancia dirigida en km, duración dirigida en horas, combustible de referencia/bajo/alto en euros, metadatos, README, aviso de licencia y SHA-256. No contiene respuesta HTTP cruda, geometrías ORS, archivos temporales ni peajes. El snapshot local de origen tiene SHA-256 `ea9c13d6a0c35bf3db3603be8e53372f94c5154682a9bf1d5a69c9e6a59ebf30`; el hash de la respuesta Matrix es `8660e42cb511a530e5dfeb2dea003af50b2013dc03cebedd74276d2eebab1d9e`.

El exportador offline está en `experiments/export_spain_tsp_dataset.py`. Para reconstruir, se necesita el snapshot local ignorado de ORS:

```powershell
python -m experiments.export_spain_tsp_dataset --snapshot data/raw/routes/openrouteservice_driving-car_matrix_d762a01753af5a8418af_8660e42cb511a530e5dfeb2dea003af50b2013dc03cebedd74276d2eebab1d9e.json
```

Los tres integrantes pueden cargar el dataset publicado sin conexión ni acceso a `data/raw`/`data/processed`:

```powershell
python -c "from src.tsp.etl import load_published_dataset; d=load_published_dataset('data/datasets/spain_tsp_2026'); print(len(d['city_order']), d['distance_km'].shape)"
```

El cargador comprueba hashes, IDs y orden canónico; el exportador valida dimensiones, valores finitos/no negativos, diagonal cero, arcos dirigidos y fórmula de combustible. Los CSV conservan 47×47 valores numéricos (más la columna/fila de IDs). La adquisición del Matrix fue `driving-car`, métricas distancia y duración, unidad original `m` para distancia y `s` para duración. Se normalizó `m / 1000 = km` y `s / 3600 = h`. El endpoint usó la preferencia predeterminada del servicio; no se iguala a `fastest` de Directions. La versión del grafo no está informada.

El combustible se calcula `distancia_km / 100 × consumo_L_100km × precio_EUR_L`, con BMW 120 F70, 5,4 L/100 km de referencia y sensibilidades 5,3/5,5; precio derivado del Weekly Oil Bulletin de la Comisión Europea publicado el 2026-10-08, consultado el 2026-10-12. La fecha efectiva de descarga del XLSX no se registró y se mantiene desconocida.

## Licencias distintas para datos distintos

- **Resultados ORS Matrix y matrices de combustible derivadas:** CC BY-SA 4.0, conforme a los términos de cuenta indicados arriba. Atribución exigida por HeiGIT: **© openrouteservice by HeiGIT | Data from OpenStreetMap**. Conservar el aviso de licencia, identificar transformaciones/cambios y compartir adaptaciones de estos resultados bajo CC BY-SA 4.0.
- **Catálogo de ciudades:** CC BY 4.0 para las coordenadas procedentes de IGN, con procedencia individual en `cities.csv`.
- **OpenStreetMap:** se da crédito a OpenStreetMap y se enlaza la ODbL 1.0. La matriz contiene métricas producidas por el motor de rutas; no se distribuye un extracto de carreteras, geometrías ni atributos viales OSM. Conforme a la guía OSMF de atribución para motores de rutas, se conserva la atribución y el vínculo de licencia. Esto no convierte ODbL y CC BY-SA en licencias equivalentes ni aplica una en sustitución de la otra. Si una ampliación incorporara una base derivada de OSM, habría que cumplir por separado ODbL Share-Alike y acceso a esa base/alteraciones antes de distribuirla.
- **Código:** el aviso de datos no licencia el software. El repositorio no contiene un `LICENSE` general de código; no se afirma una licencia de código que no exista.

Creative Commons BY-SA 4.0 cubre los derechos licenciados por el proveedor, incluidos los derechos sui generis de base de datos cuando correspondan; sus condiciones de atribución/share-alike no sustituyen las obligaciones independientes de ODbL si se distribuyera una base derivada OSM. No se identificó una incompatibilidad concreta para este paquete de métricas de rutas sin contenido de red OSM; se conservan atribución y enlace ODbL, y se deja documentado el límite de alcance.

Fuentes oficiales revisadas el 2026-10-12:

- Términos de la cuenta HeiGIT, sección **Attribution and License — openrouteservice**: https://account.heigit.org/info/tos
- Texto legal CC BY-SA 4.0: https://creativecommons.org/licenses/by-sa/4.0/legalcode
- ODbL 1.0: https://opendatacommons.org/licenses/odbl/1-0/
- Guía de atribución OSMF: https://osmfoundation.org/wiki/Attribution_Guidelines
- Copyright y licencia de OpenStreetMap: https://www.openstreetmap.org/copyright

## Alcance económico

No se incluyen importes de peajes; peaje desconocido no significa cero. Las matrices de distancia, duración y combustible no forman una matriz económica completa `v*T + P + F`. ACO y GA pueden usar estos componentes offline al construir una instancia cuya función objetivo esté definida con sus componentes verificables; no debe etiquetarse como resultado económico final mientras falten tarifas.

La advertencia anterior corresponde al paquete vial ORS de esta guía. El
paquete económico PTV posterior sí tiene componentes completos; su acceso
y las condiciones de reproducción se explican a continuación.

## Reproducción pública y paquete PTV local

### Alcance acordado

Se publica código ejecutable, un fixture sintético propio y el descriptor
`data/reference/ptv_economic_package_manifest.json`: nombres, unidades,
dimensiones y hashes del paquete local. El descriptor no incluye valores
por arco, geometrías ni respuestas PTV y no permite reconstruir esas matrices.
El usuario indicó que no dispone de autorización escrita y eligió preparar
reproducción sin redistribuir PTV. El paquete original continúa excluido de Git.

Se consultaron las fuentes primarias el 9 de diciembre de 2026:

- Los [términos MyPTV, §§5.2 y 6](https://legaldocs.myptv.com/en/Terms_of_Use_MyPTV_EN.pdf?inline=)
  reservan los derechos sobre datos y software y remiten a licencias de terceros.
- La [licencia de geodatos, §5.2](https://www.ptvlogistics.com/en/PTV_Logistics_Licensing_Terms_Geodata_EN.pdf?inline=)
  exige acuerdo escrito para otras transferencias a terceros fuera del supuesto
  limitado del §5.1. No se encontró una autorización aplicable al repositorio abierto.
- El [FAQ del plan gratuito](https://developer.myptv.com/en/help/faq-help#licensing-terms)
  describe su uso de prueba e integración; no concede una licencia abierta para
  publicar un dataset. La confirmación de Opti no sustituye ese permiso.

Esto documenta la decisión de distribución del proyecto; un acuerdo específico
de la cuenta tendría que revisarse antes de ampliar la publicación. Que una
tarifa esté validada no implica que su base de datos pueda redistribuirse.

### Referencia tarifaria vigente: España 2025

El usuario da por cerrada y validada la referencia de tarifas oficiales
españolas de 2025 según la conversación aportada con PTV Opti, que indica
vigencia desde el 31 de diciembre de 2024. Se registra en
`configs/tsp_ptv_tariff_reference_2025.yaml`, como confirmación aportada por
el usuario, sin atribuir a esta actualización una comprobación independiente
contra cada concesionaria. La comunicación aportada carece de fecha completa;
se registra su recepción el 9 de diciembre de 2026, sin inventar la fecha del mensaje.

Las consultas originales conservan `departure_time=2026-12-09T10:00:00+01:00`:
fecha de consulta/solicitud y año de referencia tarifaria se documentan por
separado. No se recalculan ni se cambian importes, IVA o resultados. La
confirmación aportada se refiere a España; no asigna año 2025 a Portugal.
Los metadatos sellados anteriores conservan la interpretación histórica.
Las nuevas corridas archivan la referencia actual con su hash.

### Ejemplo público sin cuenta ni claves

Desde la raíz, con `requirements.txt` instalado:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml
```

El archivo `data/examples/tsp_synthetic_v1.json` contiene ocho nodos y 56
arcos artificiales, generados por fórmulas del proyecto. Sus distancias,
duraciones, peajes y trazos son sintéticos: no representan España ni PTV.
El ejemplo ejecuta ACO y GA con tres valores horarios, dos semillas y
500 evaluaciones: 12 corridas. Permite comprobar el flujo completo en una
clonación sin paquete PTV, sin `.env.ptv` y sin consultas de red.

Un [mapa ACO sintético](assets/tsp_repro_demo/aco_route.png), su
[animación](assets/tsp_repro_demo/aco_route.gif) y el
[mapa GA sintético](assets/tsp_repro_demo/ga_route.png) ilustran la salida.
Estos ejemplos publicados usan 120 evaluaciones, una semilla y la referencia
8,21826923076923 EUR/h; su
[configuración exacta](assets/tsp_repro_demo/example_config.json) se acompaña
de las corridas y el contrato. No son resultados del estudio nacional.

### Repetir el caso real de 47 ciudades

Con el paquete local obtenido legítimamente y conservado por el equipo:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_ptv_local.yaml
```

La configuración fija el hash esperado, 20.000 evaluaciones, una semilla,
la referencia salarial y los parámetros elegidos de ACO/GA. El comando
comprueba las matrices y las geometrías congeladas, sin acceder a PTV.
Si falta el paquete, informa la ausencia: no lo descarga ni lo sustituye
silenciosamente por ORS o por el ejemplo sintético.

Para cambiar el experimento:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_ptv_local.yaml --set "aco.beta=5" --set "aco.rho=0.3" --set "ga.mutation_rate=0.3" --set "hour_values=[8.21826923076923,17]" --set "seeds=[0,1]" --output results/reproducible/ptv_otros_parametros
```

Se pueden modificar las claves `aco`, `ga`, `hour_values`, `seeds`, `budget`
y `render`. Los parámetros pertenecen a ACO/GA, no a una red neuronal.
Las corridas exploratorias se guardan aparte de las finales congeladas.

### Reanudar y regenerar figuras

Para continuar el ejemplo público con el mismo contrato:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml --resume
```

Para producir GIF sin repetir la optimización:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml --set render.gif=true --set render.frames=36 --render-only
```

Se deben repetir los mismos cambios de parámetros de la ejecución original
al reanudarla. Cambiar horas, semillas, presupuesto o parámetros exige otra
salida; el contrato impide mezclar resultados. Cambiar solo la configuración
visual crea otra carpeta de vistas y conserva las figuras previas.

Cada salida contiene `contract.json`, configuración efectiva, una corrida
por identidad, `summary.json`, `index.html` y vistas con `route.png`,
`convergence.png` y, opcionalmente, `route.gif`. Se registran semillas,
parámetros, evaluaciones, tour cerrado, desglose, convergencia, hashes del
código/datos y versión de Python/NumPy. Los tiempos pueden variar; a igualdad
de datos, código, entorno, semilla y parámetros se reproducen ruta y costos.
El GIF sigue las geometrías por longitud de coordenadas: no simula la
duración real ni muestra el proceso de aprendizaje de las feromonas.

Las salidas bajo `results/reproducible/` están ignoradas por Git. En
particular, no se publican automáticamente las figuras y resultados nuevos
calculados con PTV. La publicación de derivados debe revisarse según su
contenido y los derechos aplicables, sin asumir una excepción general académica.

### Comprobaciones realizadas

- 14 pruebas del flujo: repetibilidad ACO/GA, presupuesto, reanudación,
  integridad, cambios de hora/parámetros y vistas separadas.
- 12 corridas sintéticas en una copia que no contiene datos ni claves PTV.
- Cuatro corridas de prueba con las 47 ciudades locales, dos valores horarios,
  dos algoritmos y 120 evaluaciones cada una; mapas y GIF generados.
- Reanudación de esas cuatro corridas con cero búsquedas y cero consultas API.
- Regeneración de vistas con nuevos fotogramas, reutilizando los resultados.

Estas pruebas del flujo no reemplazan la comparación final a 20.000 evaluaciones.
