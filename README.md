# Del gradiente a las hormigas: optimización numérica, metaheurística y combinatoria

**Trabajo 1 — Redes Neuronales y Algoritmos Bioinspirados**

Universidad Nacional de Colombia · Facultad de Minas · semestre 2026-02

**Integrantes:** Leonard David Vivas Dallos, José Nicolás Duque Linares y Sebastian Estrada Villa.

[**Consultar el informe final en GitHub Pages**](https://leodavid0109.github.io/RN_T1_Optimizacion_Numerica_Metaheuristica_y_Combinatoria/)

## Propósito y estado final

En la Parte 1 comparamos descenso por gradiente (GD), algoritmo evolutivo (EA), optimización por enjambre de partículas (PSO) y evolución diferencial (DE) en Rosenbrock y Rastrigin. En la Parte 2 resolvemos un TSP dirigido sobre 47 capitales provinciales de España peninsular y comparamos ACO y GA con semillas y presupuesto comunes.

La instancia final utiliza **2.162 rutas PTV**, con geometría, distancia, duración y peajes con IVA de la misma respuesta. El paquete congela el gasto de combustible más peajes en `fixed_cost_eur.csv` y conserva aparte `duration_hours.csv`. Para cada valor de la hora se calcula `C(v) = B + v·T` sin alterar las matrices de origen. El histórico ORS y sus escenarios experimentales se conservan por separado.

La referencia horaria es **17.094 / 2.080 = 8,21826923076923 €/h**, derivada del SMI español de 2026 sobre una base nominal de 40 horas por 52 semanas. Es una referencia salarial bruta del modelo; no mide la disposición a pagar de los conductores ni descuenta vacaciones y festivos. Véanse la [configuración de la hora](configs/tsp_hour_value.yaml) y el [protocolo común](configs/tsp_protocol.yaml).

## Resultados principales

### Parte 1: optimización continua

Se realizaron 30 corridas por caso, con 20.000 evaluaciones equivalentes en 2D y 40.000 en 3D. GD no alcanzó el umbral de éxito de 10⁻⁴ en sus 120 corridas. DE presentó tasas de éxito del 93 % y 73 % en Rosenbrock, y al menos 97 % en Rastrigin.

Datos y pruebas: [comparación principal](results/compare/summary.csv), [Mann–Whitney con Holm](results/compare/pruebas.csv), [intervalos de confianza](results/compare/ic_exito.csv) y [validación del ajuste](results/tuning/validation_summary.csv). El ajuste y la comparación principal de esta parte son experimentos distintos; sus configuraciones y salidas se conservan separadas.

### Parte 2: comparación final ACO–GA

Se completaron **180 corridas finales**, con semillas 0–29, tres valores horarios y **20.000 evaluaciones por corrida**: 3.600.000 evaluaciones de ACO/GA. Se añadieron seis ejecuciones de referencia: vecino más cercano (NN) y NN + 2-opt, una por escenario. NN evaluó sus 47 inicios; NN + 2-opt utilizó un presupuesto compartido de 20.000 evaluaciones.

| Valor de la hora (€/h) | Método | Mediana (€) | Media (€) | Desv. estándar (€) | Mediana CPU (s) |
|---:|:---|---:|---:|---:|---:|
| 4,1091 | ACO | 1.037,52 | 1.035,20 | 5,53 | 87,750 |
| 4,1091 | GA | 1.138,83 | 1.134,79 | 40,54 | 3,844 |
| 8,2183 | ACO | 1.357,93 | 1.361,48 | 10,52 | 86,461 |
| 8,2183 | GA | 1.451,54 | 1.459,85 | 62,09 | 3,773 |
| 16,4365 | ACO | 1.985,20 | 1.986,22 | 18,21 | 85,914 |
| 16,4365 | GA | 2.117,38 | 2.116,49 | 61,88 | 3,891 |

ACO obtuvo menores costos y dispersión que GA en los tres escenarios; las pruebas bilaterales no emparejadas de Mann–Whitney, con Holm entre escenarios, dieron valores p ajustados menores que 1,12 × 10⁻⁹. GA consumió aproximadamente entre 22 y 23 veces menos tiempo de CPU. **NN + 2-opt fue competitivo:** a la referencia horaria obtuvo 1.337,30 € en aproximadamente 1,97 s, por debajo del mejor ACO ejecutado específicamente a esa hora (1.341,75 €).

ACO recibió un ajuste previo de ocho configuraciones con cinco semillas independientes, 100–104, y 3.000 evaluaciones por corrida: 40 corridas completas y 120.000 evaluaciones conservadas. Se eligieron `n_ants=30`, `alpha=1`, `beta=2`, `rho=0.2`, `q=1` y `tau0=1`. GA utilizó población 100, cruce OX de probabilidad 0,9, mutación por inversión de probabilidad 0,2, torneo de tres participantes y dos élites. GA no recibió un ajuste sistemático equivalente; la conclusión corresponde a estas implementaciones y configuraciones.

Fuentes: [resumen de costos y CPU](results/tsp_ptv_correcciones/final_smi2026_r1/comparison/summary.csv), [pruebas estadísticas](results/tsp_ptv_correcciones/final_smi2026_r1/comparison/statistical_tests.csv), [comparación completa](results/tsp_ptv_correcciones/final_smi2026_r1/comparison/comparison.json) y [figura de convergencia](docs/assets/tsp_ptv_20261209/performance.png).

### Valor de la hora y ruta recomendada

El conjunto inicial reunió 149 rutas distintas por rotación. El análisis de sus funciones de costo identificó dos umbrales. Posteriormente se ejecutaron 120 corridas adicionales de ACO cerca de ambos umbrales, con 30 semillas y 20.000 evaluaciones por punto: 2.400.000 evaluaciones adicionales. Se incorporaron 67 rutas nuevas y el conjunto creció a **216 candidatas**, sin cambiar la envolvente, sus empates ni los intervalos.

| Ruta | Intervalo horario (€/h) | Combustible + peaje (€) | Conducción acumulada | Distancia (km) |
|:---|:---|---:|:---|---:|
| R1 | 0 ≤ v < 0,6093141638 | 716,70 | 76 h 00 min 21 s | 6.587,363 |
| R2 | 0,6093141638 < v < 16,9037664477 | 717,77 | 74 h 14 min 15 s | 6.616,481 |
| R3 | v > 16,9037664477 | 737,82 | 73 h 03 min 06 s | 6.458,096 |

Los límites de la tabla se muestran redondeados; en los umbrales exactos empatan las rutas vecinas. **A 8,2183 €/h recomendamos R2**, con salida y regreso en Madrid: combustible 660,6643 €, peajes con IVA 57,1100 €, subtotal fijo 717,7743 €, tiempo valorado 610,1038 € y costo generalizado **1.327,8781 €**, presentado como **1.327,88 €**.

R2 fue encontrada por ACO en el escenario de 0,5 veces la referencia y después reevaluada a otras horas. Su costo a la referencia es el mejor del conjunto de candidatas; no es el mínimo de las 30 corridas ACO ejecutadas exclusivamente a esa hora. Los tres escenarios de la comparación principal pertenecen al intervalo de R2.

Se revisaron 23.220 pares y 93 valores horarios exactos; las 216 rutas se reconciliaron con sus 47 arcos y las 22 pruebas del estudio finalizaron sin fallos. El refinamiento fue exploratorio, posterior al análisis inicial, y reutilizó las semillas; no constituye una validación independiente ni una certificación de óptimo global.

Consulte el [orden de visita de las rutas ganadoras](docs/assets/tsp_ptv_20261209/winning_routes.json), el [mapa de R2](docs/assets/tsp_ptv_20261209/recommended_route.png), el [estudio inicial](results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1/study.html) y la [revisión ampliada con sus pruebas](results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/stability/review.html).

## Visualizaciones finales sobre PTV

### Cambios de ruta al variar el valor de la hora

![Cambios entre R1, R2 y R3, con empates en los umbrales y referencia salarial](docs/assets/tsp_ptv_final/cambio_ruta_valor_hora.gif)

Cada cuadro compara circuitos completos a un valor horario. El gris indica los arcos comunes; el color destaca las conexiones que cambian. Se utilizan las 216 candidatas, incluyendo los empates exactos. [Comparación estática de los tres circuitos](docs/assets/tsp_ptv_final/comparacion_rutas_valor_hora.png).

### Viaje por la ruta recomendada a 8,2183 €/h

![Viajero sobre las 47 geometrías PTV de R2, con salida y regreso en Madrid](docs/assets/tsp_ptv_final/viaje_ruta_recomendada_smi.gif)

El marcador avanza sobre las geometrías guardadas de R2 según longitud geométrica. La animación no representa tiempo real de conducción, visitas o descansos. El costo y la distancia proceden de las matrices PTV; no se calculan a partir de la longitud del dibujo.

### Evolución de ACO, GA, NN y NN + 2-opt a la referencia

![Comparación de las rutas y mejoras de cuatro métodos a 8,2183 euros por hora](docs/assets/tsp_ptv_final/comparacion_metodos_smi.gif)

Es una **ilustración de la semilla 0**, con las rutas rotadas a Madrid y un eje de evaluaciones común. NN conserva su resultado después de 47 evaluaciones. Las rutas intermedias se recuperaron repitiendo las corridas con el código y los parámetros originales y comprobando todas sus mejoras y rutas finales. La semilla 0 da 1.365,91 € para ACO, 1.362,08 € para GA, 1.447,01 € para NN y 1.337,30 € para NN + 2-opt. Ese orden individual puede diferir de las medianas de 30 semillas. No se interpolan recorridos ni se interpreta el eje de evaluaciones como tiempo de CPU.

### Parte 1

![Descenso por gradiente en Rosenbrock](figures/anim/anim_gd_rosenbrock.gif)

![Evolución de PSO en Rastrigin](figures/anim/anim_pso_rastrigin.gif)

Más animaciones de la Parte 1: [GD, EA, PSO y DE](figures/anim/).

## Instalación y reproducción pública

Desde la raíz del repositorio, cree un entorno e instale las versiones fijadas:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
```

En los comandos siguientes `python` se refiere al intérprete de ese entorno. En Windows puede sustituirse por `.venv/Scripts/python.exe`; en macOS/Linux, por `.venv/bin/python`. Las corridas finales registraron Python 3.14.7. Conserve datos, versiones, semillas y parámetros para comparar resultados numéricos; los tiempos dependen del equipo.

El ejemplo TSP público utiliza **ocho ciudades y 56 conexiones sintéticas propias**. No necesita cuenta, claves ni datos PTV:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml
```

Realiza 12 corridas: ACO/GA, tres valores horarios, dos semillas y 500 evaluaciones por corrida. Genera mapas, convergencia y un índice HTML en `results/reproducible/tsp_demo`. Es una demostración del procedimiento, no una reproducción de las cifras nacionales.

Para variar parámetros y valores horarios, use otra carpeta:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml --set "aco.beta=5" --set "ga.mutation_rate=0.3" --set "hour_values=[0,8.21826923076923,17]" --output results/reproducible/otros_parametros
```

Para añadir GIF a las corridas públicas ya guardadas, sin volver a optimizar:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml --set render.gif=true --set render.frames=36 --render-only
```

`--resume` continúa una ejecución conservando las corridas completas. Repita las opciones y la salida originales al reanudar; si cambia semillas, parámetros, presupuesto u horas, utilice otra carpeta.

La Parte 1 se reproduce con:

```powershell
python -m experiments.gd_experiment --config configs/gd.yaml
python -m experiments.compare --config configs/compare.yaml
python -m experiments.stats_compare
python -m experiments.animate --config configs/anim.yaml
python -m experiments.plot_functions
```

## Reproducción nacional con el paquete PTV local

Se requiere disponer legítimamente de `data/datasets/spain_tsp_economic_ptv_20261209_r1`. El programa comprueba su sello; no sustituye sus datos por el ejemplo sintético ni consulta la API.

Para ejecutar ACO/GA con la semilla 0 y 20.000 evaluaciones a la referencia:

```powershell
python -m experiments.tsp_reproduce --config configs/tsp_reproduce_ptv_local.yaml
```

Para repetir el protocolo completo de las 180 corridas más seis referencias, en una salida nueva:

```powershell
python -m experiments.run_tsp_final_comparison --protocol configs/tsp_protocol.yaml --output results/reproducible/ptv_final_repeticion --workers 4
```

Para regenerar el mapa y el GIF de los cambios de hora, desde el estudio guardado de 216 candidatas:

```powershell
python -m experiments.visualize_tsp_hour_routes --output results/reproducible/ptv_horas_mapas
```

Para regenerar el viaje recomendado y la evolución comparativa de métodos:

```powershell
python -m experiments.animate_tsp_ptv_final --output results/reproducible/ptv_animaciones --seed 0 --frames 84 --fps 7
```

Este último comando reproduce cuatro corridas para recuperar sus rutas intermedias y exige que coincidan con las originales. El archivo `verified_traces.json` permite volver a renderizar con `--resume` sin repetir esas búsquedas. Los originales permanecen intactos. El generador utiliza la hora y los parámetros de las corridas guardadas; para experimentar con otras horas o parámetros utilice `tsp_reproduce` y su configuración correspondiente.

## Datos, fuentes y límites

- La colección definitiva tiene 2.162 geometrías y precios con IVA, sin restricciones reportadas por PTV. Se recalcularon 182 conexiones al corregir los accesos de Burgos y Granada; otras 1.980 se reutilizaron sin cambios. Los reintentos quedaron documentados y no hubo consultas exitosas idénticas duplicadas.
- La referencia española de tarifas oficiales de **2025** se dio por validada y cerrada en el proyecto con la comunicación aportada de PTV Opti. La [decisión y procedencia](configs/tsp_ptv_tariff_reference_2025.yaml) se conservan aparte de los metadatos históricos. La fecha configurada en las solicitudes de diciembre de 2026 no se presenta como año tarifario 2026, ni esa confirmación se extiende a Portugal.
- Se aplicó IVA del 21 % en España y del 23 % en Portugal continental a los subtotales netos por país, con redondeo a céntimos antes de sumarlos. Los originales y desgloses se conservan localmente.
- Combustible: consumo supuesto de 5,4 L/100 km y precio histórico de 1,849098398 €/L, con referencia de precios del 5 de octubre de 2026. El tráfico es constante; no se modelan congestión, visitas, descansos, pernoctaciones, mantenimiento, seguros ni depreciación.
- Cada par dirigido conserva un trazado fijo. Cambiar el valor de la hora modifica el orden de visita, pero no genera alternativas viales que eviten peajes.
- **El paquete PTV completo no se redistribuye.** El repositorio publica código, configuraciones, resultados, figuras y un [descriptor de integridad](data/reference/ptv_economic_package_manifest.json). Las matrices, geometrías y respuestas completas permanecen locales; no se presupone autorización para publicarlas. Véase la [guía de reproducción y derechos](docs/tsp_dataset_publicacion.md#reproducción-pública-y-paquete-ptv-local).
- El histórico ORS conserva sus atribuciones: **© openrouteservice by HeiGIT | Data from OpenStreetMap** y **© OpenStreetMap contributors**. Las condiciones de ORS y OSM se distinguen en la [licencia del dataset histórico](data/datasets/spain_tsp_2026/LICENSE-DATA.md).

## Históricos ORS y experimentos preliminares

Se conservan el [dataset vial ORS](data/datasets/spain_tsp_2026/README.md), el [paquete económico experimental de octubre](data/datasets/spain_tsp_economic_20261013/README.md) y sus [corridas preliminares ACO](results/tsp/model_a_experimental_aco_30_runs.json). Los peajes históricos mezclaban proxies, inferencias y ceros asumidos; sus resultados de 100 evaluaciones y v=10,25,50 €/h no se mezclan con la comparación final PTV.

El orquestador `python -m experiments.reproduce_all` conserva ese flujo histórico. No ejecuta el protocolo final PTV ni incluye su comparación ACO–GA. Para la entrega actual se utilizan los comandos de las secciones anteriores. Las [animaciones ORS antiguas](figures/tsp/) y los [resultados GA históricos](results/tsp_ga_corr100_v25/) permanecen identificados por su configuración original.

## Organización y pruebas

| Ruta | Contenido |
|---|---|
| `src/` | Algoritmos, funciones, evaluadores y módulo TSP |
| `experiments/` | Adquisición, experimentos, validadores y reproductores |
| `configs/` | Parámetros y protocolos versionados |
| `data/` | Catálogos, históricos públicos, descriptor PTV y paquete nacional local |
| `results/` | Resultados y evidencia experimental |
| `figures/` | Figuras y animaciones publicadas |
| `tests/` | Pruebas automatizadas |
| `docs/` | Informe web, fuentes, decisiones y cacería de alucinaciones |
| `informe/` | Generadores históricos del informe |

```powershell
python -m pytest
```

Las pruebas cubren funciones y gradientes, presupuestos, algoritmos, reproducibilidad, intervalos y persistencia. Los generadores de animaciones verifican además las rutas, los costos, las geometrías, los historiales y la conservación de sus fuentes. La adquisición de proveedores permanece separada de la reproducción.
