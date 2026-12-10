# Del gradiente a las hormigas: optimización numérica, metaheurística y combinatoria

**Trabajo 1 — Redes Neuronales y Algoritmos Bioinspirados**
Universidad Nacional de Colombia · Facultad de Minas · semestre 2026-02

## Integrantes

- Leonard David Vivas Dallos
- José Nicolás Duque Linares
- Sebastian Estrada Villa

## Propósito

El trabajo tiene dos partes. En la primera comparamos descenso por gradiente (GD), algoritmo evolutivo (EA), optimización por enjambre de partículas (PSO) y evolución diferencial (DE) en Rosenbrock y Rastrigin. En la segunda formulamos un TSP dirigido sobre 47 capitales provinciales de España peninsular y evaluamos ACO sobre costos por carretera.

El análisis TSP distingue el baseline publicado sin peajes del **Modelo A experimental**, que combina tiempo, combustible y peajes asumidos o estimados. El paquete económico no es un tarifario nacional certificado. Los resultados históricos de GA y ACO tienen presupuestos diferentes; la comparación nueva sobre componentes PTV ya se ejecutó con semillas y presupuesto comunes.

## Contenido del repositorio

| Ruta | Contenido |
|---|---|
| `src/` | Métodos numéricos, metaheurísticas, TSP y ETL |
| `experiments/` | Experimentos, validadores y orquestador de reproducción |
| `configs/` | Configuraciones versionadas de experimentos |
| `data/datasets/spain_tsp_2026/` | Catálogo, matrices base y 2.162 geometrías enriquecidas |
| `data/datasets/spain_tsp_economic_20261013/` | Matrices económicas experimentales y evidencia por arco |
| `data/reference/` | Fuentes de referencia seleccionadas |
| `results/` | Resultados numéricos versionados |
| `figures/` | Figuras y animaciones publicadas |
| `tests/` | Pruebas automatizadas |
| `docs/` | Metodología, datos, peajes y limitaciones |
| `informe/` | Plantilla y generador del informe final |

## Instalación

Se requiere Python 3.10 o posterior. Desde la raíz del repositorio:

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
```

Las matrices y los experimentos publicados se cargan localmente. La reproducción no requiere ORS, Overpass, TollGuru, credenciales ni servicios pagos.

## Reproducibilidad de los experimentos

El punto de entrada único coordina los scripts existentes, escribe las nuevas salidas en directorios separados y falla si esos destinos ya existen. Así no reemplaza resultados originales silenciosamente.

```bash
python -m experiments.reproduce_all
```

El modo completo verifica los paquetes, reconstruye las tres matrices del Modelo A a partir de `toll_components.csv`, vuelve a ejecutar los protocolos completos configurados de GD, comparación EA/PSO/DE, ajuste de hiperparámetros, ACO baseline y ACO Modelo A, y genera figuras, GIFs y una copia regenerada del informe. Todas las salidas nuevas quedan bajo `results/reproducible/full/` y `figures/reproducible/reproducible/full/`; el resumen de ejecución registra comandos, tiempos, versión de Python y estado.

Para revisar rápidamente la integración, sin presentar los resultados como finales:

```bash
python -m experiments.reproduce_all --quick
```

Para validar hashes, geometrías, cobertura, matrices y componentes económicos sin ejecutar optimizadores:

```bash
python -m experiments.reproduce_all --verify-only
```

También puede ejecutarse una sola parte con `--part 1` o `--part 2`. Si el directorio predeterminado de salida ya existe, el proceso se detiene; use `--output-dir results/reproducible_run_2` para conservar la ejecución anterior. La duración completa depende del equipo y del entorno; no se fija una estimación no medida.

El orquestador histórico no ejecuta GA. Su experimento independiente está en
`experiments.tsp_ga_experiment`; GA y ACO aceptan ahora el contrato común mediante
`--protocol configs/tsp_protocol.yaml`. Los componentes PTV están congelados
con los supuestos tarifarios aceptados y ACO ya tiene parámetros elegidos
con semillas separadas. La comparación final común ya está guardada;
la revisión oficial de tarifas queda documentada.

## Resultados principales

Preparación de las correcciones de Parte 2: [protocolo común](docs/decisiones.md#protocolo-común-de-correcciones-de-parte-2-2026-12-08)
y [alternativas de peajes sin tarjeta](docs/tsp_alternativas_peajes.md). La preparación offline
del piloto no consulta proveedores ni reemplaza las matrices publicadas.
El [piloto PTV de una ruta ORS](docs/tsp_piloto_ptv.md) está preparado para
probarse con una clave local; guarda ambas geometrías y sus respuestas por separado.

### Parte 1

La comparación principal utiliza 30 semillas y presupuestos comunes por dimensión, conforme a `configs/compare.yaml`. Las tablas, pruebas y datos están en [resultados de comparación](results/compare/summary.csv), [pruebas estadísticas](results/compare/pruebas.csv), [intervalos de confianza](results/compare/ic_exito.csv) y [barrido de hiperparámetros](results/tuning/validation_summary.csv).

### Parte 2

La instancia vial tiene 47 nodos y 2.162 arcos dirigidos. El dataset incluye matrices de distancia y duración, combustible, baselines sin peajes y 11 fragmentos comprimidos de geometrías ORS con `tollways` y `waycategory`. Su orden, hashes, fuentes y licencias se documentan en [README del dataset](data/datasets/spain_tsp_2026/README.md).

El paquete [económico experimental](data/datasets/spain_tsp_economic_20261013/README.md) registra 1.020 arcos con cero supuesto por ausencia de tramos ORS, seis con tarifas oficiales aplicadas por asociación de recorrido inferida y 1.136 con proxy exploratorio. No hay importes de peaje oficialmente verificados a nivel de ruta; el proxy base es 0,14145 EUR/km de tramo marcado como peaje y no se presenta como tarifa media española. El Modelo B disponible es `FASTEST_ONLY`: no constituye una comparación validada con rutas libres de peaje.

Resultados guardados de ACO para el Modelo A experimental (30 corridas por escenario, 100 evaluaciones por corrida):

| Valor del tiempo | Mejor costo | Media | Desviación estándar |
|---:|---:|---:|---:|
| 10 EUR/h | 2.262,47 EUR | 2.537,51 EUR | 124,94 EUR |
| 25 EUR/h | 4.120,15 EUR | 4.485,19 EUR | 171,38 EUR |
| 50 EUR/h | 7.313,51 EUR | 7.897,95 EUR | 264,79 EUR |

Resultados completos: [corridas ACO Modelo A](results/tsp/model_a_experimental_aco_30_runs.json), [corridas baseline sin peajes](results/tsp/baseline_aco_30_runs.json) y [comparación ACO, vecino más cercano y 2-opt](results/tsp/model_a_v25_aco_baselines.json).

![Mejor recorrido ACO del Modelo A, con v=25 EUR/h](figures/tsp/best_tour_model_a_v25.png)

![Convergencia agregada de 30 corridas ACO del Modelo A](figures/tsp/convergence_model_a_aco_30_runs.png)

## Visualizaciones y GIFs

### Trayectoria sobre la red vial

![Evolución comparada de ACO y líneas base sobre geometrías ORS](figures/tsp/aco_nn_2opt_comparison.gif)

![Recorrido TSP de ACO que parte de Madrid y regresa a Madrid](figures/tsp/trip_aco.gif)

### Parte 1

![Descenso por gradiente en Rosenbrock](figures/anim/anim_gd_rosenbrock.gif)

![Evolución de PSO en Rastrigin](figures/anim/anim_pso_rastrigin.gif)

Más animaciones: [GD, EA, PSO y DE](figures/anim/), [ACO durante la búsqueda](figures/tsp/aco_evolution.gif), [vecino más cercano](figures/tsp/trip_nearest_neighbor.gif) y [vecino más cercano con 2-opt](figures/tsp/trip_nearest_neighbor_2opt.gif). Las animaciones TSP siguen geometrías almacenadas; no dibujan carreteras nuevas.

## Datos, fuentes y límites

- Las rutas y resultados de openrouteservice se atribuyen a **© openrouteservice by HeiGIT | Data from OpenStreetMap**; los términos consultados indican CC BY-SA 4.0.
- Los datos de OpenStreetMap se atribuyen a **© OpenStreetMap contributors** bajo ODbL. Las licencias de ORS y OSM se explican por separado en [licencia del dataset vial](data/datasets/spain_tsp_2026/LICENSE-DATA.md).
- Las tarifas oficiales seleccionadas conservan enlaces y contexto en [fuentes](data/fuentes.md) y en el paquete económico.
- ORS clasifica tramos potencialmente tarifados, pero no devuelve el precio. Los ceros del Modelo A son supuestos derivados de `tollways`; otros importes son inferencias o estimaciones identificadas por arco.
- El baseline `v*T + combustible` no significa que el peaje sea oficialmente cero.
- La matriz económica es un escenario experimental para optimización, no una liquidación de concesionarias ni una validación predictiva nacional.

### Informe académico

El informe completo del Trabajo 1 se encuentra disponible en formato web mediante GitHub Pages:

[**Consultar el informe en línea**](https://leodavid0109.github.io/RN_T1_Optimizacion_Numerica_Metaheuristica_y_Combinatoria/)

El documento presenta la metodología, los resultados experimentales, las figuras y las conclusiones de ambas partes del trabajo.

## Pruebas

```bash
python -m pytest
```

Las pruebas verifican algoritmos, contratos, matrices, publicación de los datos y persistencia. La adquisición de datos de proveedor se mantiene separada de la reproducción de experimentos.

## Adquisición PTV por extremos

La [guía de extracción y procedencia de tarifas PTV](docs/tsp_extraccion_ptv.md)
documenta la colección de 2.162 rutas dirigidas, geometrías GeoJSON y peajes con
IVA, en 22 lotes reanudables. `experiments.tsp_ptv_routes` prepara sin red por
defecto e importa consultas compatibles ya recibidas; solo `--execute` consulta
la API. Conserva respuestas e intentos, limita el consumo y no sustituye las
matrices históricas. Configuración: [tsp_ptv_routes.yaml](configs/tsp_ptv_routes.yaml).

La instancia PTV revisada tiene un [paquete económico de componentes congelados](docs/tsp_extraccion_ptv.md):
`fixed_cost_eur.csv` (combustible + peaje con IVA) y `duration_hours.csv`.
Cada experimento calcula `C(v) = costo_fijo + v * duración`, sin regenerar datos.
El [protocolo común](configs/tsp_protocol.yaml) apunta a ese paquete local y
centra la comparación en 0,5x, 1x y 2x de la [referencia SMI 2026](configs/tsp_hour_value.yaml).
Los históricos ORS permanecen intactos; el ajuste ACO y las 180 corridas
finales comunes están completos. El usuario cerró la validación de los importes
españoles con referencia tarifaria **2025**; la
[decisión vigente y su procedencia](configs/tsp_ptv_tariff_reference_2025.yaml)
se conservan separadas de los registros históricos. La fecha de consulta PTV
de diciembre de 2026 no se presenta como vigencia tarifaria 2026.

El ajuste a la referencia salarial eligió `n_ants=30`, `alpha=1`, `beta=2`,
`rho=0.2`, `q=tau0=1`, mediante 40 corridas completas (semillas 100–104,
3.000 evaluaciones cada una). La mediana elegida fue 1.370,54 EUR; se
conservan clasificación, convergencia, código y selección sellada en
`results/tsp_ptv_correcciones/aco_tuning_smi2026_r1/`. El protocolo ya
guarda estos parámetros; [detalles e interpretación](docs/decisiones.md).

La comparación final conserva 30 semillas por algoritmo y escenario, con
20.000 evaluaciones de búsqueda por corrida (3.600.000 en ACO/GA), más
seis referencias NN y NN+2-opt. ACO obtuvo menores medianas de costo
que GA en los tres escenarios; GA consumió mucho menos tiempo CPU.
Los resultados y figuras están en
`results/tsp_ptv_correcciones/final_smi2026_r1/comparison/`.
La misma candidata gana al revaluar los 149 tours encontrados en los
tres valores estudiados: 1.327,88 EUR en la referencia salarial. Eso
no prueba que la ruta permanezca igual fuera de esos tres valores ni
certifica óptimo global. El barrido de sensibilidad no se ha ejecutado.

La revisión algebraica posterior de las 149 candidatas sí quedó completada:
la mejor ruta cambia a 0,60931416 y 16,90376645 EUR/h, con empates en
los límites. La candidata de la referencia salarial se mantiene entre
ambos valores. El informe y las pruebas documentadas están en
`results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1/study.html`;
[metodología y evidencia](docs/decisiones.md). No se ejecutaron nuevas
corridas para ese cálculo: estos intervalos describen el conjunto encontrado, no un
certificado de óptimo global.

El refinamiento posterior con ACO también está completo: 30 semillas
por cada una de cuatro horas cercanas a los umbrales, con 20.000
evaluaciones por corrida (120 corridas y 2.400.000 evaluaciones).
Añadió 67 tours únicos, ampliando el conjunto a 216. Ninguno mejora
la envolvente anterior: se conservan los umbrales de 0,60931416 y
16,90376645 EUR/h y la candidata de la referencia salarial, con
1.327,88 EUR. Se aprobaron 22 pruebas automatizadas y se verificaron
las semillas, presupuestos, recorridos y fuentes congeladas.
El [informe del refinamiento](results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/stability/review.html)
conserva las corridas y la evidencia. Es una búsqueda exploratoria
posterior al estudio inicial; sus resultados permanecen separados
de la comparación final ACO–GA y no certifican óptimo global.

El [informe Word](docs/Informe_Trabajo1.docx) integra la comparación final,
los intervalos, el refinamiento y la ruta recomendada desde Madrid, con
su desglose económico, mapa de 47 arcos PTV y evidencia de las 22 pruebas.
El [blog](docs/index.html) se restauró a la versión anterior a `dbee80a`
para revisar su Parte 2 por secciones conservando el formato APA existente.
Sus cifras preliminares ORS todavía deben actualizarse; los resultados
nuevos permanecen disponibles en el informe y los artefactos. Los
[recorridos ganadores](docs/assets/tsp_ptv_20261209/winning_routes.json) y el
[paquete de evidencia](docs/assets/tsp_ptv_20261209/evidence.zip) están
disponibles dentro de la carpeta del sitio. Durante esta revisión no se
debe regenerar el blog completo con `--blog`; véanse el
[orden de revisión](docs/decisiones.md#revisión-editorial-por-secciones-del-blog-2026-12-09)
y la [guía del informe](informe/README.md).

### Repetir rutas y figuras con otros parámetros

El ejemplo público es sintético y se ejecuta sin cuenta ni datos de PTV:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml
```

Genera corridas ACO/GA, mapas, convergencia y un índice HTML. Para cambiar
parámetros y valores de la hora se usa `--set`, conservando cada experimento
en otra salida:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml --set "aco.beta=5" --set "ga.mutation_rate=0.3" --set "hour_values=[0,8.21826923076923,17]" --output results/reproducible/otros_parametros
```

La [guía de reproducción y derechos PTV](docs/tsp_dataset_publicacion.md#reproducción-pública-y-paquete-ptv-local)
explica el caso real de 47 ciudades, reanudación sin repetir búsquedas,
regeneración de figuras y GIF. Se publica un
[descriptor del paquete económico](data/reference/ptv_economic_package_manifest.json),
sin matrices ni geometrías PTV. La redistribución del paquete completo queda
fuera del alcance acordado mientras no exista autorización escrita.
