# Decisiones del equipo (Fase 0)

Completar y fechar cada decisión. Lo que está como «propuesta» no está decidido hasta que el equipo lo confirme.

| Decisión | Estado | Valor | Justificación breve |
|---|---|---|---|
| Función de prueba 1 (2D y 3D) | Propuesta | Rosenbrock | Valle curvo, mal condicionada, un solo mínimo global: pone a prueba al gradiente |
| Función de prueba 2 (2D y 3D) | Propuesta | Rastrigin | Muchos mínimos locales: pone a prueba a los métodos poblacionales |
| Vehículo para combustible | Pendiente | — | Necesita consumo homologado de una fuente verificable |
| Roles e integrantes | Pendiente | — | Ver tabla de roles abajo |
| Fecha de entrega | Pendiente | — | |
| Fecha de sustentación | Pendiente | — | |

## Roles

| Integrante | Responsable de | Revisa |
|---|---|---|
| | | |
| | | |
| | | |

Todos deben poder explicar todo el trabajo en la sustentación, no solo su parte.

## Reglas de equipo

- Commits pequeños y frecuentes, de distintos autores.
- Cada resultado se genera con un comando desde el repositorio.
- Ningún dato del TSP entra sin fuente y fecha de consulta en `data/fuentes.md`.
- Todo uso de IA para algo verificable se registra en `docs/alucinaciones.md` antes de verificarlo.

## Decisiones comunes de la Parte 1 (2026-10-12)

- Presupuesto: 20 000 evaluaciones equivalentes de f en 2D y 40 000 en 3D, igual para todos los métodos. Provisional hasta tener los resultados de los métodos poblacionales.
- Éxito: f − f* ≤ 1e-4 (principal) y ≤ 1e-2 (secundario).
- Costo de un gradiente analítico: 1 evaluación equivalente. Gradiente numérico por diferencias centrales: 2n.
- Reporte del descenso por gradiente: contador de f y de ∇f por separado, más dos totales (costo del gradiente 1 y 2n).

## Protocolo común de correcciones de Parte 2 (2026-12-08)

Contrato ejecutable: `configs/tsp_protocol.yaml`. Aprobado iniciar su preparación
en esta sesión. Los parámetros ganadores de ACO y la matriz de peajes validada
siguen pendientes; no se presentan las nuevas corridas como ya realizadas.

- Instancia dirigida de 47 capitales, con 47 arcos por ciclo cerrado. Una rotación
  del ciclo es equivalente; invertir su sentido puede cambiar el costo.
- Costo: `C_r(v) = v*T_r + F_r + P_r`, en euros, con tiempo en horas.
  Distancia, tiempo, combustible y peaje deben referirse a la misma geometría.
- Comparación principal: ACO y GA, v=10,25,50 EUR/h, 30 semillas (0 a 29) y
  20.000 evaluaciones completas de tour por algoritmo, semilla y escenario.
  Población inicial, hijos, hormigas y candidatos de búsqueda local consumen
  evaluaciones cuando se evalúan. No comparar generaciones con iteraciones.
- Referencias: vecino más cercano desde todos los inicios y vecino más cercano
  seguido de 2-opt dirigido. Reportar presupuesto máximo y consumo real; NN
  termina tras sus 47 inicios y no se rellena artificialmente hasta 20.000.
- GA conserva sus operadores y parámetros ya versionados. Ajuste ACO: 8
  combinaciones de n_ants={10,30}, alpha=1, beta={2,5}, rho={0.2,0.5}, Q=tau0=1;
  v=25, semillas 100 a 104, 3.000 evaluaciones por corrida (120.000 en total).
  Elegir menor mediana final, luego menor media, luego orden lexicográfico de
  (n_ants,alpha,beta,rho). Congelar parámetros antes de las semillas finales.
- La configuración todavía usa el paquete económico experimental de octubre
  para comprobar integración. Antes de resultados definitivos, congelar una
  versión común de componentes con hashes, fecha, categoría de turismo y
  condiciones de pago. Si se actualizan peajes/rutas, repetir ambos algoritmos.
  Preservar el snapshot histórico y sus resultados en sus ubicaciones actuales.
- Guardar configuración efectiva, commit y estado de cambios locales, hashes
  de entrada, versiones de Python/dependencias, semilla, evaluaciones, costo,
  desglose, ruta, convergencia y duración. Usar salidas nuevas por ejecución.
- Estadísticas: mediana, media, desviación muestral, mínimo, máximo y tiempo.
  Convergencia por evaluaciones, mediana e intervalo intercuartílico. Prueba
  Mann-Whitney bilateral y ajuste Holm para los tres valores de hora; reportar
  también P(costo_ACO < costo_GA), contando los empates con peso 0.5.
  Las etiquetas de semilla comunes no hacen equivalentes las trayectorias de
  generadores distintos; no afirmar emparejamiento por el mero número de semilla.
- Sensibilidad posterior: elegir algoritmo con menor media de las razones
  mediana_algoritmo(v)/costo_NN2opt(v) en los tres escenarios. Desempate por
  tiempo mediano, luego nombre de algoritmo. Barrer v=0..60 con paso 1 y el
  mismo presupuesto y 30 semillas; refinar a 0.1 alrededor de cambios.
  Revaluar todas las candidatas bajo todos los v y calcular la envolvente
  inferior de sus rectas de costo. Validar empates y cruces; la afirmación es
  «mejor entre rutas encontradas», no un certificado de óptimo global.
  Son 1.830 corridas iniciales del algoritmo elegido, más refinamientos;
  medir duración antes de lanzarlas y permitir reanudar por caso/semilla.

Los ejecutores GA y ACO aceptan `--protocol configs/tsp_protocol.yaml`.
Este modo fija matriz, semillas, escenarios y presupuesto, preserva destinos
existentes y guarda el contrato con los resultados. ACO rechaza las corridas
finales hasta completar `aco_tuning.selected_parameters` con el ajuste.
El orquestador histórico `reproduce_all` sigue reproduciendo la entrega anterior;
su migración completa corresponde al siguiente paso, tras congelar datos y ajuste.

Piloto de datos: ver [preparación y ejecución HERE](tsp_piloto_peajes.md).

### Preferencia de acceso y conservación de geometría (2026-12-08)

El usuario prefiere no ingresar tarjeta y conservar la geometría. Se aplaza
HERE directo y se prioriza evaluar PTV Developer: su FAQ documenta activación
gratuita sin datos de pago, y Map Matching + Routing admite trazados existentes.
Se conservan inmutables los originales ORS; cualquier geometría ajustada queda
separada y pendiente de demostrar equivalencia antes de asociarle precios.
Si el piloto no es viable, se continúa con ORS + tarifas oficiales por evidencia.
Véase [evaluación y comprobación local de los cinco casos](tsp_alternativas_peajes.md).

Se implementó el piloto PTV de una sola ruta con las geometrías ORS publicadas:
`experiments.tsp_toll_pilot_ptv`, configuración `configs/tsp_toll_pilot_ptv.yaml`.
La preparación no hace red. La ejecución requiere clave local y fecha de viaje,
limita el consumo a cinco solicitudes por invocación y permite reanudar el
track sin repetir la creación. Se guardan original, ajuste y geometría retornada
por Routing por separado; no se transfieren precios automáticamente a ORS.
La prueba real inicial ya se recibió; la validez oficial de los peajes sigue
pendiente. Procedimiento en
[piloto PTV](tsp_piloto_ptv.md).

Antes de ampliar el piloto, revisar el primer resultado AP-9 con
`experiments.review_tsp_ptv_ap9`. El contraste diferencia tarifas de viajes
parciales y el precio de un viaje continuo, normaliza IVA y conserva la
discrepancia como pendiente de resolución. La referencia del recorrido estándar
se deriva de los bloques de la tabla oficial; no se etiqueta como una fila
directa ni como una respuesta de la calculadora AUDASA. La fuente oficial se
descargó y se inspeccionó visualmente; el acceso a la calculadora del operador
siguió fallando. Esta revisión inicial recomendó no ampliar la adquisición
mientras la diferencia siguiera abierta.

### Colección PTV por extremos solicitada por el usuario (2026-12-08)

El usuario indica continuar con la adquisición general por extremos y conservar
geometría y precio con IVA. Se procede en una colección separada de estimaciones
PTV, manteniendo la discrepancia AP-9 y sin promoverla a matriz validada. El
piloto por extremos devuelve 20,90 EUR con IVA; se reutiliza mediante identidad
exacta de solicitud y no se consulta otra vez.

Se congelan los extremos ORS por arco, EUR_CAR, FAST, CONSTANT y la fecha del
piloto. Se generan 22 lotes para los 2.162 arcos dirigidos. Un diario SQLite
comparte respuestas y límites entre invocaciones: cinco consultas por defecto,
hasta cien por invocación y una por segundo. A petición posterior del usuario
se retiró el tope diario local de 450 intentos; el contador diario se conserva
como información. El usuario revisa el saldo en PTV y puede actualizar la clave
local sin cambiar la carpeta de la colección. Los registros preservan origen, destino, neto, IVA,
geometría, operador, versión tarifaria y advertencias; los impuestos no
identificados no se inventan. Detalles y fuentes en
[extracción PTV](tsp_extraccion_ptv.md).

### Cierre de revisión de importes por supuesto de trabajo (2026-12-08)

Tras revisar AP-9, el usuario indicó asumir que los importes coinciden,
conservar anotados los pendientes y cerrar esta etapa. Se aceptan los
importes PTV con su normalización de IVA para continuar los experimentos;
esta decisión no constituye certificación tarifaria oficial. Los ceros
se aceptan como supuesto del proveedor, sin afirmar cobertura verificada.

Se conserva el registro de 94 casos: 12 coincidencias de importe AP-9,
dos compatibles con redondeo y otros 80 pendientes de contraste documental.
Permanecen anotadas la aplicación del bloque Santiago–Santiago al viaje
completo, el redondeo de Macenda, las tarifas portuguesas y la cobertura
de ceros. Estos pendientes dejan de bloquear la construcción del paquete
económico bajo los supuestos aceptados. Esta decisión posterior sustituye
la exigencia previa de cerrar todos los contrastes antes de avanzar.

El acuerdo queda legible por máquina en `configs/tsp_ptv_acceptance.yaml`,
separado de los sellos de adquisición y los resultados técnicos. No se
reescriben respuestas, geometrías ni precios originales. Los indicadores
históricos de certificación siguen siendo falsos; aceptar un supuesto
no convierte la revisión documental en completada.

Se procede después a construir un paquete económico nuevo con los 2.162
arcos revisados, usando distancia, duración y peaje de la misma ruta PTV.
Se mantienen explícitos los supuestos de combustible para evitar mezclar
un cambio de precios con el cambio de proveedor. El paquete antiguo ORS
y sus resultados permanecen disponibles como antecedentes. El protocolo
común se apuntará al paquete nuevo después de verificarlo y congelarlo;
luego corresponden ajuste ACO, comparación GA/ACO y sensibilidad al valor
de la hora. Este cierre no ejecuta todavía esas etapas.

### Paquete PTV congelado y referencia salarial (2026-12-08)

Se construyó `data/datasets/spain_tsp_economic_ptv_20261209_r1` con los
2.162 arcos de la revisión de accesos y sus geometrías. El paquete histórico
ORS y el paquete económico de octubre conservan sus archivos y hashes.
El protocolo anterior se archivó sin cambiar sus bytes en
`configs/archive/tsp_protocol_20261208_ors.yaml`.

Se congela `fixed_cost_eur.csv = combustible + peaje con IVA` y, por
separado, `duration_hours.csv`. Cada experimento construye en memoria
`C(v) = fixed_cost_eur + v * duration_hours`. No se congelan matrices
para un valor particular de v. Distancia, tiempo y peaje provienen de
la misma respuesta PTV; el combustible se calcula con esa distancia.
Se mantienen 5,4 L/100 km y 1,849098398 EUR/L, con su procedencia y
fecha histórica de octubre. No se presenta ese precio como actualizado
a la adquisición PTV de diciembre.

La referencia principal solicitada es el SMI español de 2026, no el de
2027: 1.221 EUR por 14 pagas y 17.094 EUR brutos anuales, según artículos
1 y 3.1 del [RD 126/2026](https://www.boe.es/buscar/act.php?id=BOE-A-2026-3815).
Para el modelo se divide el anual por `40 * 52 = 2.080` horas nominales:
`v_ref = 8,21826923076923 EUR/h`. Las 40 horas se apoyan en el artículo
34.1 del [Estatuto de los Trabajadores](https://www.boe.es/buscar/act.php?id=BOE-A-2015-11430#a34);
las 52 semanas son una convención explícita, no horas efectivas después
de vacaciones y festivos. No se afirma que esta conversión sea un mínimo
legal horario general ni un valor del tiempo medido en conductores
particulares. Tampoco se aplica el importe horario del servicio de hogar.

El protocolo común pasa a esquema 2 y fija tres escenarios relativos:
0,5x, 1x y 2x de `v_ref` (4,1091; 8,2183; 16,4365 EUR/h). El ajuste ACO
se hace a 1x con semillas separadas. Se conservan presupuesto de 20.000
evaluaciones, 30 semillas y parámetros GA; los antiguos 10, 25 y 50 EUR/h
quedan como escenarios secundarios, sin nuevas corridas realizadas.
Se sellan los componentes y la configuración de referencia mediante
SHA-256 para que GA y ACO reciban exactamente la misma instancia.

La sensibilidad posterior usa 0..8x de la referencia, con paso 0,1x y
refinamiento 0,01x alrededor de cambios. Incluye exactamente 1x y también
valores inferiores. Se deben revaluar todas las rutas candidatas bajo
todos los valores y construir su envolvente de costos: cada ruta tiene
una recta `F_r + v*T_r`, con `F_r = combustible_r + peaje_r`. Los cruces
se calculan analíticamente cuando las duraciones difieren. Se informan
intervalos en EUR/h y múltiplos de SMI, empates y la ruta recomendada a 1x.
Si no cambia dentro del rango, se informa ese resultado; no se fuerza un
umbral ni se afirma óptimo global. Hay 81 valores gruesos y 30 semillas
(2.430 corridas del algoritmo elegido), más refinamientos; medir tiempo
antes de lanzarlas.

El conjunto tiene una ruta PTV disponible por par de ciudades. La variación
de v puede cambiar el orden del tour; no compara rutas alternativas libres
de peaje entre los mismos extremos. Permanecen fuera tiempos de servicio,
descansos y otros costos del vehículo. La recomendación será condicional
a estos supuestos y a los importes PTV aceptados.

La construcción y la auditoría fueron offline. Aún no se ha ejecutado
el ajuste ACO ni las corridas finales del protocolo actualizado.

### Ajuste ACO completado y selección congelada (2026-12-09)

Se ejecutó la malla predefinida con la referencia exacta
`v = 8,21826923076923 EUR/h`: ocho configuraciones por cinco semillas
100–104, con 3.000 evaluaciones completas de tour en cada corrida. Se
conservan 40 corridas completas y 120.000 evaluaciones guardadas. No se
utilizaron las semillas finales 0–29 ni se lanzaron las corridas finales.

La ejecución se interrumpió después de veinte resultados persistidos.
Se recuperaron los veinte sin cambiar sus hashes y se completaron los
restantes. Puede haber trabajo parcial descartado de la corrida que
estaba activa en la interrupción: su contador no se conservó y no se
incluye en las 120.000 evaluaciones de resultados completos. El incidente
queda registrado en `execution_incidents.json`; no se usó API alguna.

La regla fijada antes de ejecutar eligió `n_ants=30`, `alpha=1`, `beta=2`,
`rho=0.2`, `q=1`, `tau0=1` por menor mediana final. Sus cinco costos son:
1.358,0867; 1.370,5429; 1.365,8441; 1.395,2179 y 1.400,4519 EUR.

| Configuración | Mediana EUR | Media EUR | Desviación muestral EUR |
| --- | ---: | ---: | ---: |
| Elegida: 30 hormigas, α=1, β=2, ρ=0,2 | 1.370,5429 | 1.378,0287 | 18,7113 |
| Segunda por la regla: 10 hormigas, α=1, β=2, ρ=0,2 | 1.374,9719 | 1.375,4336 | 28,6878 |

La diferencia de medianas es 4,4290 EUR, aproximadamente 0,32 %. La
segunda configuración tiene menor media y obtuvo la mejor corrida
individual de la malla (1.346,3306 EUR). Eso no cambia la selección:
el criterio principal predefinido era la mediana, no la media o el mínimo.
Cinco semillas de ajuste no certifican superioridad estadística ni
óptimo global; la evaluación final se mantiene independiente.

Todos los tours guardados pasaron la validación de permutación y cierre
de 47 arcos, recomputación del desglose, suma independiente de la matriz,
presupuesto exacto y convergencia no creciente. La matriz conserva el
sello congelado. La ejecución guarda versiones, commit, estado local y
una copia del código; el repositorio tenía cambios sin commit.

Evidencia en `results/tsp_ptv_correcciones/aco_tuning_smi2026_r1/`:
`runs/`, `contract.json`, `summary.json`, `ranking.csv`, `review.json`,
`review.html`, `tuning_review.png`, `provenance.json` y `code_snapshot/`.
`selection.json` congela la selección y los hashes de 90 archivos de
evidencia. Se conserva el protocolo previo en `protocol_before.yaml`.

`configs/tsp_protocol.yaml` queda en estado
`aco_tuned_ready_for_final_runs`, con parámetros y hash del artefacto de
selección. El ejecutor ACO comprueba ese artefacto, la evidencia y el
código usado antes de permitir corridas finales. No se modificaron los
datos económicos, el combustible ni los históricos ORS/PTV.

### Corridas finales comunes y comparación completadas (2026-12-09)

Se ejecutaron ACO y GA con el contrato común sin modificarlo: tres
escenarios `v = 0,5x, 1x, 2x` del SMI horario, semillas 0–29 y 20.000
evaluaciones completas de tour por corrida. ACO usa los parámetros
seleccionados antes de las finales; GA conserva sus operadores y
parámetros versionados. Se guardaron 180 corridas finales y 3.600.000
evaluaciones de búsqueda de ACO/GA. Las revaluaciones de auditoría y
del conjunto de candidatas son posprocesamiento, no corridas adicionales.

Además se guardaron seis referencias: NN con 47 evaluaciones por
escenario (todos los inicios, sin rellenar el presupuesto) y NN+2-opt
con 20.000 por escenario. Las referencias no se duplicaron como si
fueran treinta réplicas y no entran en las pruebas ACO–GA.

| Valor de la hora EUR/h | Mediana ACO EUR | Mediana GA EUR | Reducción de mediana ACO frente a GA | NN+2-opt EUR, una ejecución |
| --- | ---: | ---: | ---: | ---: |
| 4,1091346 | 1.037,5203 | 1.138,8293 | 8,90 % | 1.029,0150 |
| 8,2182692 | 1.357,9349 | 1.451,5413 | 6,45 % | 1.337,2973 |
| 16,4365385 | 1.985,2041 | 2.117,3751 | 6,24 % | 1.949,9223 |

ACO obtuvo menor mediana y menor desviación muestral en los tres
escenarios bajo estas configuraciones y presupuesto. Mann–Whitney
bilateral no pareado, con aproximación asintótica, correcciones de
empates/continuidad y ajuste Holm sobre los tres escenarios, produjo
p ajustados de aproximadamente 7,18e-11, 1,11e-9 y 1,11e-9. Los tamaños
del efecto `P(costo_ACO < costo_GA) + 0,5*P(empate)` fueron 1,0000,
0,9622 y 0,9667, calculados sobre los 900 pares descriptivos de costos
en cada escenario. La prueba usa n=30 por algoritmo, no n=900 ni
observaciones emparejadas por el número de semilla.

Para rangos y empates se normalizaron los costos a ocho decimales EUR:
las rotaciones del mismo ciclo pueden diferir ~1e-13 por el orden de
suma. No se alteraron los costos originales, las matrices o los
resúmenes descriptivos. Todos los resultados y extremos se mantienen;
no se excluyen semillas para mejorar los contrastes.

GA fue más rápido en CPU: en la referencia salarial, mediana 3,7734 s
por corrida frente a 86,4609 s de ACO, aproximadamente 23 veces menos.
La ejecución usó ocho procesos y un hilo numérico por proceso. Se
preservaron también los tiempos transcurridos; ocho corridas muestran
tiempos transcurridos mayores que diez veces el CPU, compatibles con
una pausa prolongada de causa no confirmada. Por eso no se presenta
la duración de pared como un benchmark aislado de latencia. Los tiempos
CPU son observaciones del equipo y condiciones de esta ejecución.

En la referencia salarial, NN+2-opt alcanzó 1.337,2973 EUR, frente a
los mínimos nativos 1.341,7517 EUR de ACO y 1.362,0787 EUR de GA.
Una victoria de ACO frente a GA no implica dominar esa referencia.
Al revaluar todos los tours encontrados, la mejor candidata cambia
respecto al mejor resultado nativo: el ciclo `89435afa06dd...`, hallado
por ACO a 0,5x (semillas 10, 18 y 20), cuesta 1.327,8781 EUR a 1x.
Son 6.616,481 km, 74,2375 h, combustible 660,6643 EUR y peajes 57,11 EUR.

El conjunto contiene 149 tours distintos tras identificar rotaciones,
manteniendo distintos los sentidos inversos. La misma candidata gana
al revaluar ese conjunto en los tres valores estudiados: 1.022,8262;
1.327,8781 y 1.937,9818 EUR. Las diferencias entre mejores rutas nativas
no bastan para atribuir cambios al valor de la hora: también hay ruido
de búsqueda. Todavía no se ha establecido un umbral de cambio fuera
de esos valores ni un óptimo global.

La regla predefinida para escoger entre ACO y GA en la fase de
sensibilidad elige ACO: media de razones mediana/NN+2-opt = 1,01393,
frente a 1,09267 de GA. Se conservan las candidatas de ambos y de las
referencias para esa fase; no se ha ejecutado el barrido de 81 valores.

La colección de resultados está en
`results/tsp_ptv_correcciones/final_smi2026_r1/`, con contrato, protocolo
efectivo, procedencia, copia del código, 186 archivos de corrida y
`audit.json`. La auditoría verificó cobertura exacta de semillas,
permutaciones, cierres de 47 arcos, desgloses, suma independiente de
costos, convergencia y presupuestos. No hubo resultados duplicados ni
cambios de código, datos o selección ACO durante las corridas.

El reporte `comparison/comparison.html` incluye figuras de convergencia
mediana/IQR, distribuciones de costo, tiempos CPU, pruebas y rutas.
Su línea discontinua es el costo final de NN+2-opt, no una afirmación
de que ese costo se alcance para todos los presupuestos intermedios.
`comparison_freeze.json` sella el reporte y enlaza los hashes de las
corridas; `exports.json` registra las exportaciones ACO y GA en las
rutas configuradas. La verificación posterior reprodujo las estadísticas
y comprobó las exportaciones sin ejecutar optimizadores.

El protocolo de entrada y la evidencia del ajuste permanecen sin
alterar: sus estados históricos describen el momento previo a estas
corridas. El estado de ejecución actual está en `audit.json` y el de
comparación en `comparison/comparison.json`. Se conservaron los
históricos ORS/PTV y no se consultaron APIs.

### Intervalos del valor de la hora entre 149 candidatas (2026-12-09)

Se cerró la revisión algebraica solicitada antes de hacer búsquedas nuevas.
Cada candidata se representa por `C_r(v) = F_r + v*T_r`: costo fijo de
combustible y peajes con IVA, y duración de conducción en horas. Se mantiene
la referencia salarial exacta `17094/2080 = 8547/1040 EUR/h`; 8,2183 EUR/h
es su presentación redondeada. No se modificaron matrices ni resultados.

La envolvente inferior tiene tres tramos en todo el dominio `v >= 0`:

| Ruta | Identificador inicial | Intervalo de victoria estricta EUR/h | Costo fijo EUR | Duración h | Procedencia |
| --- | --- | --- | ---: | ---: | --- |
| R1 | `c4731c8ae7fe` | 0 ≤ v < 0,6093141638 | 716,696848 | 76,00583333 | NN+2-opt a 0,5x |
| R2 | `89435afa06dd` | 0,6093141638 < v < 16,9037664477 | 717,774319 | 74,23750000 | ACO a 0,5x, semillas 10, 18 y 20 |
| R3 | `8f9d89c47a2a` | v > 16,9037664477 | 737,819368 | 73,05166667 | ACO a 2x, semilla 19 |

Los límites de la tabla están redondeados para lectura. En el primer
límite empatan R1 y R2, y en el segundo R2 y R3; las fracciones exactas
se guardan en el resultado JSON. Las otras 146 candidatas no llegan a
ser mínimas en este dominio bajo estos mismos coeficientes.

R2 es la candidata recomendada **entre las encontradas** para la referencia
de 8,21826923076923 EUR/h, con costo 1.327,87808056 EUR. Su intervalo
equivale a aproximadamente 0,07414142..2,05685236 veces la referencia.
Por eso los tres valores de la comparación final (0,5x, 1x y 2x) daban
la misma ganadora: el siguiente cambio está apenas por encima de 2x,
a 16,90376645 EUR/h. No es necesario cambiar de ruta mientras v siga
en el interior de ese intervalo, si se conserva este conjunto y modelo.

La interpretación de los cruces es concreta:

- R1 → R2: pagar 1,07747055 EUR adicionales de costo fijo permite ahorrar
  6.366 s (1 h 46 min 6 s). El umbral es 0,60931416 EUR/h.
- R2 → R3: pagar 20,04504971 EUR adicionales permite ahorrar 4.269 s
  (1 h 11 min 9 s). El umbral es 16,90376645 EUR/h. R3 recorre
  158,385 km menos y consume menos combustible, pero sus peajes suben
  de 57,11 a 92,97 EUR; el balance de combustible y peaje aumenta.

Se revisaron los 11.026 pares: 9.173 cruces quedan en valores negativos
excluidos, 1.850 están por encima de la envolvente, una pareja comparte
la misma recta sin llegar a ser ganadora y solo dos cruces producen
cambios efectivos. Por ejemplo, R1 y R3 se cruzan a 7,15007738 EUR/h,
pero R2 es más barata allí: ese cruce no es un umbral de cambio.

#### Pruebas y evidencia del estudio

Los coeficientes se reconstruyeron a partir de los 47 arcos de cada
tour usando metros y segundos guardados, peajes brutos y los parámetros
de combustible preservados. Se usaron fracciones racionales, evitando
falsas pendientes o cruces debidos al orden de suma de float. El error
máximo frente a los coeficientes guardados fue 3,42e-13 EUR en el costo
fijo y 2,85e-14 h en tiempo; el costo a la referencia difiere como máximo
4,55e-13 EUR. La tolerancia de reconciliación fue 1e-8, sin alterar datos.
La exactitud algebraica es respecto del modelo y su precisión de entrada,
no una afirmación de exactitud de tiempos o tarifas del mundo real.

Se comprobaron dos métodos independientes: casco de rectas con sus
puntos de activación e intersección de las 148 desigualdades de cada
candidata frente a las demás. Coinciden en todos los intervalos óptimos.
También se verificaron empates exactos, puntos a ambos lados de los
umbrales y puntos interiores contra la enumeración de las 149 rutas.
Fueron 89 puntos de prueba, que incluyen los 81 valores de la rejilla
del protocolo sin volver a ejecutar ACO/GA.

Se ejecutaron diez pruebas automatizadas en
`tests/test_tsp_hour_value_envelope.py`, todas aprobadas:

1. Tres regímenes conocidos y un cruce que no cambia la ganadora.
2. Empate exacto y ganadores inmediatamente a cada lado.
3. Pendientes iguales, rectas coincidentes y empates persistentes.
4. Candidata ganadora solo en un empate triple, sin intervalo positivo.
5. Empate en cero y cruces negativos que no crean tramos positivos.
6. Intervalo de ancho 1e-12 que una rejilla ordinaria podría omitir.
7. Cruce a la misma abscisa que un umbral, pero por encima del óptimo.
8. Inmutabilidad y acuerdo entre métodos con 25 rectas sintéticas y mil puntos.
9. Sumas de segundos exactos que evitan un cambio espurio de pendiente.
10. Rechazo deliberado de una frontera incorrecta por el verificador independiente.

El registro JUnit, la copia de las pruebas, el código de análisis, los
11.026 pares CSV, los intervalos/empates exactos, la figura y la auditoría
están en `results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1/`.
`study_freeze.json` sella los artefactos y las fuentes conservaron sus
hashes antes y después. La verificación posterior volvió a reproducir
los intervalos desde los componentes originales.

No hubo nuevas optimizaciones ni consultas API. Este resultado cubre el
conjunto de 149 candidatas, no prueba un óptimo global del TSP ni descarta
rutas nuevas que puedan mejorar o desplazar los umbrales. La comparación
algebraica cubre también fuera del rango de 0..8x del protocolo; allí
no se adquirieron datos ni se hicieron búsquedas nuevas. El barrido de
corridas por semillas y su refinamiento sigue siendo una etapa distinta.

### Plan fijado para búsquedas cerca de los umbrales (2026-12-09)

Se autorizó ampliar las candidatas con ACO cerca de los dos umbrales
anteriores, conservando las semillas y presupuesto del protocolo. Se
fijó antes de ejecutar una sonda a cada lado de cada umbral, separada
por el paso de refinamiento `0,01 * v_ref = 0,0821826923076923 EUR/h`.
Los cuatro valores resultantes son 0,5271314714585976;
0,6914968560739823; 16,8215837553968 y 16,98594914001219 EUR/h.
Sus fracciones exactas, relación con cada umbral y justificación se
conservan en `probe_plan.json`. Los empates centrales se comprueban
analíticamente; no se exige que un optimizador aleatorio los reproduzca.

El plan comprende 120 corridas ACO: 30 semillas (0–29) por sonda y
20.000 evaluaciones completas por corrida, total 2.400.000 evaluaciones
de búsqueda nuevas. Se conservan `n_ants=30`, `alpha=1`, `beta=2`,
`rho=0.2`, `q=tau0=1`, sin ajustar parámetros con estos resultados.
La ejecución usa ocho procesos, registra CPU y tiempo transcurrido y
guarda cada corrida validada antes de continuar. Puede reanudarse por
identidad de caso, conservando los resultados ya recibidos.

La revisión amplía el conjunto sin borrar las 149 candidatas iniciales.
Solo se identifican como equivalentes las rotaciones de un ciclo;
invertir el sentido conserva una candidata distinta. Se reconstruyen
todos los coeficientes desde la misma instancia PTV, se recalcula la
envolvente y se contrasta otra vez con desigualdades independientes.
Se comprueba que ampliar el conjunto no empeore su mínimo, que se
conserven los coeficientes anteriores y que los empates aislados no
se pierdan aunque no formen un intervalo de longitud positiva.

Encontrar un tour distinto no implica encontrar una mejora. Se informa
por separado la novedad, el mejor costo de las nuevas corridas en cada
sonda, el mínimo de todo el conjunto ampliado y cualquier cambio de
ganador o de frontera. El cruce entre dos rutas antiguas no puede
desplazarse con sus coeficientes congelados: puede dejar de pertenecer
a la envolvente porque otra candidata sea más barata.

Es un refinamiento exploratorio posterior a observar las fronteras,
reutilizando las semillas del protocolo. No se presenta como validación
estadística independiente ni se incorpora a las treinta réplicas de la
comparación final ACO–GA. Esta última y sus pruebas quedan intactas.
La adquisición de geometrías y tarifas no se repite; no se usan APIs.

El ejecutor es `experiments.run_tsp_threshold_refinement`; la revisión
es `experiments.review_tsp_threshold_refinement`. El destino separado es
`results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/`.
Se documentan pruebas del plan y presupuesto, deduplicación/procedencia,
inmutabilidad, cambios de envolvente, empates persistentes y aislados y
exportación/verificación del reporte, junto con las diez pruebas de
álgebra del estudio anterior. El registro JUnit se archiva con la revisión.

### Resultado del refinamiento ACO y pruebas de estabilidad (2026-12-09)

Se completaron y auditaron las 120 corridas del plan: cuatro escenarios
con las semillas 0–29 y exactamente 20.000 evaluaciones por corrida,
total 2.400.000. No cambió ningún parámetro, matriz, semilla ni fuente
del contrato. Los tours cerrados y sus costos se reconstruyeron y
validaron antes de guardar cada resultado. No hubo consultas API ni
se incorporaron estas corridas a la comparación final ACO–GA.

La unión conserva las 149 candidatas previas y añade 67 tours únicos:
216 candidatas. Las 120 corridas no son 120 rutas nuevas; las rotaciones
de un mismo ciclo se agrupan y conservan toda su procedencia. Ninguna
candidata añadida alcanza la envolvente para `v >= 0`, ni siquiera como
empate aislado. Por tanto, se mantienen tanto la función de costo mínimo
como los conjuntos de ganadores, incluidas las fronteras exactas.

| Valor de búsqueda (EUR/h) | Semillas | Mejor corrida nueva (EUR) | Mínimo anterior y ampliado (EUR) | Corridas que mejoran el mínimo anterior |
| --- | ---: | ---: | ---: | ---: |
| 0,5271314714585976 | 30 | 761,073316 | 756,761915 | 0 |
| 0,6914968560739823 | 30 | 773,592866 | 769,109316 | 0 |
| 16,8215837553968 | 30 | 1.968,180531 | 1.966,566643 | 0 |
| 16,98594914001219 | 30 | 2.000,457551 | 1.978,671263 | 0 |

Los costos se comparan dentro de la misma fila: cambiar `v` cambia el
objetivo. La mediana de las nuevas corridas fue 768,402698;
780,066686; 2.021,944176 y 2.027,215888 EUR, respectivamente.
No se aplica una prueba estadística contra el mínimo del conjunto:
ese mínimo no es una muestra independiente de treinta corridas.

Los intervalos condicionales se conservan:

| Valor de la hora `v` (EUR/h) | Candidata ganadora |
| --- | --- |
| `0 <= v < 0,6093141637662899` | `c4731c8ae7fe...` |
| `0,6093141637662899 < v < 16,903766447704495` | `89435afa06dd...` |
| `v > 16,903766447704495` | `8f9d89c47a2a...` |

En cada frontera empatan las dos candidatas vecinas. Las fracciones
exactas son `404051454847521/663125000000000` y
`3006757456885437/177875000000000`. A `v_ref = 8547/1040 EUR/h`
se mantiene `89435afa06dd...`, con 717,7743185448617 EUR fijos y
74,2375 horas: costo total 1.327,8780805640924 EUR.

La evidencia incluye 22 pruebas automatizadas aprobadas, sin fallos
ni omisiones: doce del plan, unión y revisión, y diez del álgebra
previa. También se validaron las 216 candidatas reales (47 arcos
cerrados cada una), los 23.220 pares y 93 valores racionales de
contraste. El casco de rectas y las desigualdades de optimalidad
independientes coinciden. Se comprueban los ganadores en ambos lados
de cada frontera y los empates aislados, la conservación de los
coeficientes anteriores y que ampliar el conjunto no empeore su mínimo.
Las diferencias frente a las sumas flotantes guardadas solo corresponden
a redondeo numérico. No hubo alertas de tiempo transcurrido mayor a
diez veces el tiempo CPU en estas 120 corridas.

Los archivos de ejecución quedan en
`results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/`, con
plan y contrato, protocolo efectivo, procedencia, 120 resultados,
copias de código y auditoría. El informe legible es
`stability/review.html`; se acompañan las candidatas ampliadas,
coeficientes racionales, resúmenes por escenario, cruces, figuras,
JUnit y copias de las dos suites de pruebas. `review_freeze.json`
protege los artefactos y las fuentes. La revisión completa se reproduce
sin optimizadores mediante:

```powershell
.venv/Scripts/python.exe -m experiments.review_tsp_threshold_refinement --verify-only
```

La conclusión es estabilidad empírica de las mejores rutas encontradas
ante esta búsqueda adicional. No demuestra optimalidad global ni
reemplaza un barrido estocástico completo. El estudio inicial, los
datos ORS/PTV congelados y los resultados originales permanecen intactos.

### Integración en el reporte y el blog (2026-12-09)

Se reemplazó la Parte 2 preliminar por la comparación PTV ACO–GA y el
estudio del valor de la hora en `docs/Informe_Trabajo1.docx` y
`docs/index.html`. Ambos comparten 52 bloques de contenido generados
desde `informe/tsp_publication.py`. Se incluyen ecuaciones y parámetros,
presupuesto y semillas, medianas y dispersión, Mann–Whitney con Holm,
tiempos CPU, NN+2-opt, los intervalos exactos y el refinamiento de 120
corridas. Se distingue la comparación nativa de la revaluación del
conjunto de candidatas.

La recomendación es R2 para la referencia salarial: ciclo desde Madrid
de 47 capitales, 6.616,481 km, 74,2375 horas y 1.327,87808056 EUR. El
mapa dibuja exclusivamente sus 47 geometrías PTV almacenadas; la
secuencia completa y el desglose económico se incluyen en ambos
formatos. Los tres ciclos ganadores se exportan, cerrados desde Madrid,
en `docs/assets/tsp_ptv_20261209/winning_routes.json`.

El sitio publica una copia de las cifras, las pruebas JUnit y un ZIP
con 186 corridas finales y referencias y 120 del refinamiento, contratos,
código y pruebas. Los enlaces quedan dentro de `docs/`, compatibles
con el sitio de GitHub Pages. El archivo no contiene claves ni respuestas
crudas de la API. Un manifiesto enlaza los hashes de los estudios fuente
y los recursos publicados. Las fuentes originales no se alteran.

Se corrigió el campo de índice de Word y se actualizó con sus páginas;
el blog sustituye los números de página antiguos por navegación hacia
sus encabezados actuales. Se verificaron las tablas 13–20, figuras 8–10,
recorridos y enlaces. `informe.verify_publication` contrasta las copias
con las fuentes y comprueba que el contenido de Parte 1 se conserva.
La revisión visual abarcó las 48 páginas del documento y el blog local.
El contraste tarifario oficial permanece pendiente y no se presenta
el mejor tour encontrado como óptimo global certificado.

### Revisión editorial por secciones del blog (2026-12-09)

Por solicitud del usuario se restaura únicamente `docs/index.html` al
contenido exacto de `f4dad5c`, anterior a la publicación `dbee80a`.
Se conserva su HTML completo, estilos, párrafos, tablas, figuras y
referencias como base de edición APA. El cambio se registra con un
commit nuevo: el informe Word, los resultados, los recursos publicados
y la versión sustituida permanecen conservados. No se modifica aún
ninguna sección del contenido recuperado.

La base recuperada contiene cifras ORS preliminares y un experimento
ACO de 100 evaluaciones; no representa los resultados PTV actuales.
Durante esta revisión el blog y el informe Word actualizado tienen
contenidos distintos de forma deliberada. No ejecutar el generador
`informe.build_informe_trabajo1 --blog`, que reemplaza todo el bloque.
La revisión anterior de igualdad entre ambos formatos se conserva como
evidencia histórica y no debe presentarse como una auditoría de esta base.

Se contrastaron la retroalimentación del docente y el «Instructivo de
corrección · Parte 2 (TSP, peajes y valor de la hora) — Leonard», de seis
páginas. El instructivo es una referencia de compromisos; las decisiones
posteriores del usuario fijan el protocolo vigente: PTV, componentes
económicos separados, referencia SMI y aceptación experimental de tarifas
con revisión oficial pendiente. Sus sugerencias de proveedor y malla no
autorizan nuevas adquisiciones ni corridas en esta revisión editorial.

#### Orden de revisión y pendientes de incorporación

| Paso y sección original | Evidencia disponible | Qué debemos revisar o incorporar |
| --- | --- | --- |
| 1. Sección 9: introducción y pregunta guía | Instancia dirigida y comparación ACO–GA terminadas; estudio del valor de la hora disponible | Actualizar la pregunta para comparar ACO y GA y responder qué ruta recomendar y cuándo cambia. Distinguir origen ORS de la instancia PTV actual. Conservar los párrafos, estilos y citas de la base. |
| 2. Sección 10 y Tabla 13: instancia y fuentes | 2.162 rutas PTV revisadas, geometrías y accesos de Burgos/Granada; histórico ORS conservado | Explicar adquisición por extremos, correspondencia de geometría/distancia/tiempo/precio, controles e integridad. Separar el dataset ORS publicado del paquete PTV que permanece local mientras se revisa su redistribución. |
| 3. Sección 11 y Tabla 14: costo y peajes | Matrices de combustible + peaje con IVA y duración congeladas; procedencia y aceptación documentadas | Sustituir la descripción principal del proxy ORS por el procedimiento PTV, con netos, IVA por país y cobertura. Mantener combustible histórico. La nueva tabla debe distinguir importe del proveedor de tarifa oficialmente contrastada; los ceros no certifican gratuidad. |
| 4. Sección 11.3: escenarios y referencia horaria | Referencia exacta 8547/1040 = 8,21826923076923 EUR/h; escenarios 0,5×, 1× y 2× | Explicar el cálculo SMI/2.080 horas nominales y sus supuestos. Presentar C(v) = B + vT sin confundir salario normalizado con una medición del valor del tiempo de un conductor particular. Añadir citas y referencias correspondientes. |
| 5. Sección 12: métodos | ACO ajustado y GA implementado, con parámetros congelados | Actualizar ACO a 30 hormigas y rho=0,2; documentar ajuste previo. Integrar GA con torneo, OX, inversión y elitismo. Presentar las ecuaciones de los operadores realmente usados y definir cada símbolo; el título actual solo menciona ACO. |
| 6. Sección 13 y Tabla 15: protocolo | 180 corridas finales, semillas 0–29 y 20.000 evaluaciones por corrida, más NN/NN+2-opt | Reemplazar las 90 corridas de 100 evaluaciones. Separar ajuste, corridas finales y refinamiento posterior. Precisar métricas, tiempo CPU y Mann–Whitney no pareado con Holm. |
| 7. Sección 14 y Tabla 16: resultados | Comparación congelada, descriptivos, pruebas estadísticas y convergencia | Integrar ACO–GA a igual presupuesto con mediana, media, desviación, mínimo y máximo; contrastes y tiempo CPU. NN+2-opt debe permanecer como referencia. Corregir el título repetido «14. Protocolo experimental». No comparar costos entre valores de v como si fueran el mismo objetivo. |
| 8. Secciones 14.1–14.2 y ampliación del estudio | Tres intervalos exactos entre 216 candidatas; 120 búsquedas ACO adicionales; mapa y ciclo R2 | Revisar el recorrido y la convergencia existentes; acordar la ubicación del estudio horario. Incluir los umbrales, empates, procedencia de las candidatas y pruebas de estabilidad. Entregar R2 desde Madrid a la referencia salarial con sus 47 ciudades, desglose y rango de validez. |
| 9. Sección 15: discusión y conclusiones | ACO mejora costos frente a GA; GA consume menos CPU; NN+2-opt competitivo | Reescribir conclusiones con el protocolo actual y una respuesta concreta al vendedor. Conservar los límites: mejor entre candidatas, sin certificación global, tarifas pendientes y conducción sin visitas ni descansos. |
| 10. Revisión transversal APA y publicación | Formato recuperado y evidencia numérica guardada | Aplicar cambios dentro de los elementos y estilos existentes. Revisar citas APA 7 y su correspondencia con referencias, títulos y notas de tablas/figuras, numeración única y menciones en el texto. Embeber las animaciones pertinentes con su figura, fuente y explicación. Actualizar resumen, índice y referencias al terminar, para que describan la versión definitiva. |

La primera sección a trabajar es la 9. Antes de alterar sus cifras o
redacción se delimita ese bloque; se conserva el resto del HTML. Cada
sección se revisará como un cambio pequeño y trazable, sin reconstruir
retrospectivamente el historial ni atribuir aportes a otros integrantes.

#### Compromisos que no deben darse por cerrados

- **Contraste tarifario oficial:** el instructivo pide una muestra de
  20–30 arcos con error medio y máximo. Hay adquisición PTV y un registro
  de 94 casos, pero no una validación completa que permita publicar esas
  métricas. El usuario aceptó continuar con los importes como supuesto;
  ese acuerdo no demuestra coincidencia oficial ni convierte un cero en
  gratuidad confirmada. Se conserva como pendiente explícito.
- **Barrido estocástico completo:** la envolvente de candidatas y las
  búsquedas cerca de dos umbrales están terminadas. No se han ejecutado
  30 corridas en cada punto de toda la malla. El instructivo
  propuso 0–60 EUR/h con pasos 1 y 0,1; el protocolo acordado utiliza
  múltiplos de la referencia salarial. Debe indicarse qué alternativa
  se realizó y su alcance, sin afirmar que ambas pruebas son iguales.
- **Animaciones en el blog:** la versión restaurada tiene imágenes
  estáticas; no contiene GIF ni videos de los algoritmos embebidos.
  Los videos individuales enlazados en el anexo no sustituyen esta
  evidencia. Hay que elegir o generar animaciones acordes al experimento
  que se presente y acompañarlas de explicación y atribución.
- **Cacería:** la bitácora conserva cuatro hallazgos confirmados,
  concentrados en Parte 1 y en un integrante. Continúan pendientes al
  menos el quinto y aportes documentados de Parte 2/otros integrantes;
  no se cuentan verificaciones correctas como errores de una IA.
- **Videos y sustentación:** falta comprobar la versión de José Nicolás
  con el estudiante visible y practicar la explicación integral del
  trabajo, incluido costo del TSP y gradiente frente a heurísticos.
  No se considera resuelto por actualizar el blog ni se han revisado
  nuevamente los videos en esta auditoría.

#### Evidencia que ya está lista para reutilizar

Se mantienen 180 corridas finales ACO–GA a presupuesto común, el ajuste
previo ACO, las seis referencias NN/NN+2-opt, las 120 corridas del
refinamiento y las 22 pruebas del análisis. La revisión de publicación
anterior también aprobó 555 pruebas del repositorio. No es necesario
repetir estas búsquedas para editar el blog.

Los umbrales entre las candidatas encontradas permanecen en
0,6093141637662899 y 16,903766447704495 EUR/h. La recomendación a
8,21826923076923 EUR/h es R2: 6.616,481 km, 74,2375 horas,
660,66431854 EUR de combustible, 57,11 EUR de peajes con IVA y
1.327,87808056 EUR de costo total. Estos resultados son material
disponible para las secciones correspondientes; no se han insertado
todavía en el HTML restaurado.

La comprobación del HTML recuperado confirma sus 14 imágenes locales.
También identifica un enlace heredado del índice a «Secciones comunes»
(`#h.qe2ver1wh9j1`) sin destino. Se mantiene intacto en esta restauración
exacta y se incorpora al control transversal de índice y numeración.

### Referencia PTV 2025 cerrada y reproducción configurable (2026-12-09)

El usuario da por cerrada y validada la referencia española de tarifas
oficiales **2025**, según la confirmación de PTV Opti que aporta. La decisión
vigente queda en `configs/tsp_ptv_tariff_reference_2025.yaml` y sustituye
para el trabajo futuro la condición de revisión pendiente de los acuerdos
anteriores. Se conserva la procedencia de esa confirmación y no se atribuye
a esta actualización una auditoría independiente de cada tarifa. No se
reescriben los sellos ni los datos usados por las corridas finalizadas.
Las fechas de consulta de 2026 no se confunden con el año tarifario 2025.

Tras revisar condiciones de MyPTV y geodatos, el usuario confirmó que no tiene
autorización escrita para redistribuir matrices/geometrías y eligió continuar
sin publicar datos PTV. Se hace público un descriptor de archivos y hashes
y un fixture íntegramente sintético. El paquete real sigue local e ignorado.
La documentación y las referencias se mantienen en `data/fuentes.md` y
`docs/tsp_dataset_publicacion.md`.

Se añadió `experiments.tsp_reproduce`, sin modificar los algoritmos y fuentes
sellados ni las demos locales del usuario. Permite configurar ACO, GA, horas,
semillas y presupuesto; guarda cada resultado validado y sus figuras.
`--resume` reutiliza búsquedas, mientras `--render-only` permite nuevas vistas
sin optimizar de nuevo. Las geometrías PTV se leen de la misma instancia
local y no se sustituyen con segmentos rectos. Los GIF muestran el recorrido
final, no la evolución de la búsqueda ni una simulación temporal de conducción.

La copia sin paquete privado completó 12 corridas sintéticas. La prueba local
PTV completó cuatro corridas pequeñas y su reanudación no repitió búsquedas.
Las 14 pruebas añadidas verifican determinismo numérico, reanudación, cambios
de contrato, integridad y controles de geometría. Las corridas finales,
el estudio horario y el HTML APA restaurado permanecen conservados.
