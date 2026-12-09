"""Publicación común de la Parte 2 desde los resultados congelados, sin optimizar."""
from __future__ import annotations

import csv
import gzip
import hashlib
from html import escape
import json
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / 'results/tsp_ptv_correcciones/final_smi2026_r1'
INITIAL = ROOT / 'results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1'
REFINEMENT = ROOT / 'results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1'
DATA = ROOT / 'data/datasets/spain_tsp_economic_ptv_20261209_r1'
ASSET_REL = Path('assets/tsp_ptv_20261209')
ASSETS = ROOT / 'docs' / ASSET_REL
REFERENCE_ID = '89435afa06dd5eb673364bd96475d990ffef8c96a28b03e9c450886cf1517c76'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(value, digits=2):
    return f'{value:,.{digits}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def load_publication(*, verify=True):
    if verify:
        subprocess.run([str(ROOT/'.venv/Scripts/python.exe'), '-m',
                        'experiments.review_tsp_threshold_refinement', '--verify-only'],
                       cwd=ROOT, check=True, capture_output=True, text=True)
    comparison = read(FINAL/'comparison/comparison.json')
    study = read(REFINEMENT/'stability/stability.json')
    candidates = read(REFINEMENT/'stability/expanded_candidates.json')['candidates']
    winner = next(c for c in candidates if c['candidate_id'] == REFERENCE_ID)
    with (DATA/'cities.csv').open(encoding='utf-8-sig', newline='') as stream:
        cities = {c['city_id']:c for c in csv.DictReader(stream)}
    route = list(winner['tour_city_ids'])
    pivot = route.index('madrid')
    route = route[pivot:] + route[:pivot]
    if len(route) != 47 or len(set(route)) != 47 or set(route) != set(cities):
        raise ValueError('La recomendación debe visitar las 47 capitales una sola vez')
    if comparison['final_run_count'] != 180 or study['search_runs'] != 120:
        raise ValueError('La publicación requiere las colecciones completas')
    if not study['stability']['optimal_route_sets_unchanged']:
        raise ValueError('Revisar la redacción: los intervalos han cambiado')
    return {'comparison':comparison, 'study':study, 'winner':winner, 'cities':cities,
            'route':route, 'route_names':[cities[c]['name'] for c in route]}


def recommendation_map(model, output):
    """Traza únicamente los 47 arcos PTV guardados; no solicita ni inventa rutas."""
    from PIL import Image, ImageDraw, ImageFont
    route = model['route']
    pairs = set(zip(route, route[1:]+route[:1]))
    geometries = {}
    with gzip.open(DATA/'route_geometries.geojsonl.gz', 'rt', encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            key = (row['properties']['origin_id'], row['properties']['destination_id'])
            if key in pairs:
                if key in geometries:
                    raise ValueError('Geometría duplicada en el tour')
                geometry = row['geometry']
                if geometry['type'] != 'LineString' or len(geometry['coordinates']) < 2:
                    raise ValueError('Geometría PTV no válida')
                geometries[key] = geometry['coordinates']
    if set(geometries) != pairs:
        raise ValueError('Faltan geometrías para la recomendación')
    coords = [xy for points in geometries.values() for xy in points]
    xmin, xmax = min(p[0] for p in coords), max(p[0] for p in coords)
    ymin, ymax = min(p[1] for p in coords), max(p[1] for p in coords)
    from math import cos, radians
    longitude_factor = cos(radians((ymin+ymax)/2))
    w,h = 1600,1450
    image = Image.new('RGB',(w,h),'white')
    draw = ImageDraw.Draw(image)
    def font(size,bold=False):
        path = Path('C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf')
        return ImageFont.truetype(str(path),size) if path.exists() else ImageFont.load_default()
    scale = min((w-260)/((xmax-xmin)*longitude_factor),(h-300)/(ymax-ymin))
    map_width,map_height = (xmax-xmin)*longitude_factor*scale,(ymax-ymin)*scale
    left,top = (w-map_width)/2,170+(h-300-map_height)/2
    def point(xy):
        return left+(xy[0]-xmin)*longitude_factor*scale,top+(ymax-xy[1])*scale
    draw.text((70,30),'Ruta recomendada: 47 capitales y regreso a Madrid',font=font(36,True),fill='#17365d')
    draw.text((70,85),'Geometrías PTV guardadas | v = 8,21826923 EUR/h | 6.616,481 km',font=font(25),fill='#334155')
    for key in zip(route,route[1:]+route[:1]):
        points = [point(xy) for xy in geometries[key]]
        draw.line(points,fill='#2674a1',width=3)
        if len(points)>10:
            a,b=points[len(points)//2-5],points[len(points)//2+5]
            dx,dy=b[0]-a[0],b[1]-a[1]
            norm=(dx*dx+dy*dy)**.5
            if norm>2:
                ux,uy=dx/norm,dy/norm
                draw.polygon([b,(b[0]-10*ux+4*uy,b[1]-10*uy-4*ux),
                               (b[0]-10*ux-4*uy,b[1]-10*uy+4*ux)],fill='#17365d')
    for i,cid in enumerate(route):
        city=model['cities'][cid]
        xy=point((float(city['longitude']),float(city['latitude'])))
        radius=15 if cid=='madrid' else 11
        draw.ellipse((xy[0]-radius,xy[1]-radius,xy[0]+radius,xy[1]+radius),fill='#9a3412' if cid=='madrid' else '#17365d',outline='white',width=2)
        label=str(i+1)
        box=draw.textbbox((0,0),label,font=font(15,True))
        draw.text((xy[0]-(box[2]-box[0])/2,xy[1]-9),label,font=font(15,True),fill='white')
    draw.text((70,h-78),'1 = Madrid. Numeración según la secuencia de visita del informe.',font=font(24),fill='#334155')
    draw.text((70,h-43),'Fuente: colección PTV revisada, congelada el 09/12/2026. Sin mapa base ni nuevas consultas.',font=font(20),fill='#334155')
    image.save(output)
    return [{'origin_id':a,'destination_id':b,'coordinate_count':len(geometries[(a,b)])} for a,b in zip(route,route[1:]+route[:1])]


REFERENCES = [
    ('BOE (2026). Real Decreto 126/2026, salario mínimo interprofesional.', 'https://www.boe.es/buscar/act.php?id=BOE-A-2026-3815'),
    ('BOE (2015). Estatuto de los Trabajadores, artículo 34.1.', 'https://www.boe.es/buscar/act.php?id=BOE-A-2015-11430#a34'),
    ('PTV Logistics. Toll in Routing: impuestos, proveedores y vigencia de tarifas.', 'https://developer.myptv.com/en/documentation/routing-api/concepts/toll-routing'),
    ('PTV Logistics. Delayed Availability of Toll Tariffs in PTV Developer APIs.', 'https://support.ptvlogistics.com/hc/en-001/articles/20668705141148-PTV-Developer-Delayed-Availability-of-Toll-Tariffs-in-PTV-Developer-APIs'),
    ('Dorigo, M., Maniezzo, V., y Colorni, A. (1996). Ant System: Optimization by a colony of cooperating agents. IEEE TSMC-B, 26(1), 29–41.', 'https://doi.org/10.1109/3477.484436'),
    ('Eiben, A. E., y Smith, J. E. (2015). Introduction to Evolutionary Computing. Springer.', 'https://doi.org/10.1007/978-3-662-44874-8'),
]

SUMMARY = ('En la primera parte comparamos GD, EA, PSO y DE en Rosenbrock y Rastrigin, '
           'en 2D y 3D, con 30 corridas por caso. GD no alcanzó el umbral de éxito y DE '
           'presentó la mayor confiabilidad en los cuatro casos. En la segunda parte '
           'comparamos ACO y GA en un TSP dirigido de 47 capitales y 2.162 rutas PTV, '
           'con 30 semillas y 20.000 evaluaciones por algoritmo y escenario. ACO logró '
           'menores medianas de costo y GA requirió mucho menos tiempo CPU. El análisis '
           'de 216 tours, tras 120 búsquedas ACO adicionales, conserva cambios de ruta '
           'en 0,60931416 y 16,90376645 EUR/h. Para la referencia salarial de 8,21826923 '
           'EUR/h recomendamos un ciclo desde Madrid de 6.616,481 km, 74,2375 horas '
           'y 1.327,88 EUR. Los resultados son condicionales al conjunto encontrado y '
           'a peajes aceptados como supuesto experimental, con contraste oficial pendiente.')


def content_blocks(model):
    c,s,w = model['comparison'],model['study'],model['winner']
    blocks=[]
    def p(text):blocks.append({'kind':'p','text':text})
    def h(text,level=1):blocks.append({'kind':'h','text':text,'level':level})
    def eq(text):blocks.append({'kind':'eq','text':text})
    def table(number,title,headers,rows,note):blocks.append({'kind':'table','number':number,'title':title,'headers':headers,'rows':rows,'note':note})
    def figure(number,title,file,note):blocks.append({'kind':'figure','number':number,'title':title,'file':file,'note':note})
    h('9. Pregunta y decisión que buscamos resolver')
    p('Estudiamos cómo ordenar la visita a las 47 capitales provinciales peninsulares y regresar al origen minimizando combustible, peajes y tiempo. Comparamos colonia de hormigas (ACO, Ant System) y algoritmo genético (GA) con la misma instancia, semillas y presupuesto. Además de comparar métodos, respondemos qué ciclo entregar al vendedor y cuándo cambia la recomendación al variar el valor de su hora.')
    p('La Parte 1 optimiza variables continuas mediante gradientes o poblaciones. Aquí la variable es una permutación: no calculamos una derivada respecto al orden de ciudades. ACO construye tours con probabilidades guiadas por costos y feromonas; GA modifica una población de permutaciones. Ambos buscan buenas soluciones bajo un presupuesto, sin garantizar el óptimo global.')
    h('10. Instancia vial y trazabilidad de los datos')
    p('La instancia actual contiene 47 nodos y 47 × 46 = 2.162 arcos dirigidos. Para cada par solicitamos a PTV los dos extremos viales y guardamos la geometría, distancia, duración y peaje de la misma respuesta. La revisión de accesos de Burgos y Granada sustituyó 182 arcos en una colección nueva. La colección revisada tiene cobertura completa, sin restricciones reportadas por el proveedor ni consultas exitosas duplicadas. Esto no equivale a una garantía legal de acceso en cualquier fecha.')
    p('El histórico ORS y sus matrices permanecen conservados. El experimento principal usa exclusivamente los componentes PTV revisados; no mezcla peajes PTV con duraciones o geometrías ORS. Se congela una sola alternativa vial por par: variar el valor de la hora puede cambiar el orden del tour, pero no vuelve a calcular la carretera entre dos capitales.')
    table(13,'Instancia y componentes congelados',['Elemento','Definición'],[
        ['Datos','spain_tsp_economic_ptv_20261209_r1; 47 ciudades; 2.162 arcos'],
        ['Costo fijo','fixed_cost_eur.csv = combustible + peaje con IVA'],
        ['Duración','duration_hours.csv, separada del costo fijo'],
        ['Combustible','5,4 L/100 km y 1,849098398 EUR/L; supuesto histórico conservado'],
        ['Geometrías','2.162 trazados PTV guardados; mapa de la recomendación con sus 47 arcos'],
        ['Control','Matrices 47 × 47, diagonal cero, valores finitos, componentes y sellos reconciliados'],
    ],'Fuente: freeze.json, metadata.json y auditorías de la colección y del paquete económico. La dirección de los arcos se conserva.')
    h('11. Costo económico y referencia del valor de la hora')
    eq('Bᵢⱼ = Fᵢⱼ + Pᵢⱼ;  Tᵢⱼ = duración en horas;  Cᵢⱼ(v) = Bᵢⱼ + v · Tᵢⱼ')
    eq('Fᵢⱼ = Dᵢⱼ · (5,4 / 100) · 1,849098398;  Cπ(v) = Σₖ₌₁⁴⁷ [Bπₖ,πₖ₊₁ + v · Tπₖ,πₖ₊₁],  π₄₈ = π₁')
    p('D se expresa en kilómetros; F, P y B, en euros; T, en horas; v, en EUR/h. Se suman 47 arcos, incluido el regreso. El costo fijo B y la duración T quedan congelados por separado: cada experimento combina ambos con su v, sin regenerar matrices ni consultar la API. El precio de combustible histórico no se interpreta como precio observado en diciembre de 2026.')
    p('PTV documenta importes de peaje sin IVA y dependientes de su cobertura y actualización de datos. Conservamos los netos originales y el desglose; el escenario utiliza importes con IVA reconstruidos por país, incluido Portugal cuando corresponde. Un cero del proveedor no certifica gratuidad. Se aceptaron estos importes para cerrar la adquisición experimental, dejando pendiente el contraste oficial de los 94 casos tarifarios, incluido AP-9. No se afirma que se haya demostrado su coincidencia con las concesionarias (PTV Logistics, s. f.; acuerdo tsp_ptv_acceptance.yaml).')
    p('La referencia es el SMI anual bruto de 2026: 17.094 EUR, dividido por 40 × 52 = 2.080 horas nominales, da v_ref = 8547/1040 = 8,21826923076923 EUR/h (BOE, RD 126/2026; Estatuto de los Trabajadores, art. 34.1). Las 52 semanas son un supuesto de normalización, sin descontar vacaciones ni festivos; no son horas efectivamente trabajadas medidas. Esta referencia no estima el salario de un conductor particular ni la disposición a pagar por ahorrar una hora.')
    h('12. Algoritmos y parámetros fijados')
    h('12.1. ACO: Ant System',2)
    p('Cada hormiga construye una permutación sin repetir ciudades. Desde i, elige entre las ciudades no visitadas Nᵢ con probabilidades normalizadas. La heurística favorece arcos baratos y la feromona refuerza arcos de tours de menor costo (Dorigo, Maniezzo y Colorni, 1996).')
    eq('ηᵢⱼ = 1/Cᵢⱼ(v);  pᵢⱼ = τᵢⱼ^α ηᵢⱼ^β / Σₗ∈Nᵢ τᵢₗ^α ηᵢₗ^β')
    eq('τᵢⱼ ← (1 − ρ)τᵢⱼ + Σₖ Δτᵢⱼᵏ;  Δτᵢⱼᵏ = Q/Cπᵏ(v) si (i,j) pertenece al tour k, y 0 en otro caso')
    p('El ajuste previo ensayó ocho configuraciones, cinco semillas de ajuste (100–104) y 3.000 evaluaciones por corrida: 40 corridas y 120.000 evaluaciones. Se eligieron 30 hormigas, α=1, β=2, ρ=0,2, Q=1 y τ₀=1, antes de las corridas finales. Estas últimas usan semillas distintas del ajuste y los parámetros no se retocan al examinar los umbrales.')
    h('12.2. GA: permutaciones, torneo, OX e inversión',2)
    p('GA mantiene 100 permutaciones. Selecciona padres por torneo de tamaño 3; aplica cruce OX con probabilidad 0,9 y mutación por inversión con probabilidad 0,2 por hijo. OX copia un segmento del primer padre y completa las ciudades faltantes en el orden del segundo. La inversión revierte un segmento, conservando la permutación. Pasan dos élites sin reevaluarlas; el presupuesto cuenta los tours efectivamente evaluados, incluida la población inicial. Se implementan estos operadores en src/tsp/ga.py; el contexto metodológico es Eiben y Smith (2015).')
    eq('padre = arg minπ∈torneo Cπ(v);  hijo = inversión(OX(padre₁,padre₂)), con las probabilidades indicadas')
    p('NN prueba los 47 orígenes y consume 47 evaluaciones; NN+2-opt mejora el ciclo respetando la dirección y agota 20.000 evaluaciones. Sirven como referencias deterministas, sin atribuirles treinta réplicas estocásticas.')
    h('13. Protocolo común y comparación estadística')
    table(14,'Protocolo efectivamente ejecutado',['Elemento','Configuración'],[
        ['Escenarios','0,5v_ref = 4,1091346154; v_ref = 8,2182692308; 2v_ref = 16,4365384615 EUR/h'],
        ['Réplicas finales','ACO y GA: semillas 0–29 por escenario; 180 corridas'],
        ['Presupuesto','20.000 evaluaciones completas por corrida; total ACO–GA: 3.600.000'],
        ['Referencias','Tres NN de 47 evaluaciones y tres NN+2-opt de 20.000'],
        ['Métricas','Costo final, mediana, media, desviación muestral, convergencia y tiempo CPU'],
        ['Contraste','Mann–Whitney bilateral no pareado; corrección Holm en tres escenarios; α=0,05'],
    ],'Fuente: configs/tsp_protocol.yaml, contrato y auditoría de final_smi2026_r1. Igual número de evaluaciones no implica igual tiempo de cómputo.')
    p('Las etiquetas de semilla iguales no convierten ACO y GA en observaciones pareadas: utilizan generadores y recorridos aleatorios diferentes. El contraste es no pareado; para rangos y empates se redondea el costo a ocho decimales de euro, conservando valores crudos. La probabilidad descriptiva de menor costo ACO cuenta medio empate. Se usa tiempo CPU como medida principal: ocho corridas finales presentaron tiempos transcurridos muy superiores al CPU, compatibles con espera o suspensión de causa no confirmada; se conservaron sus resultados de costo.')
    h('14. Resultados, sensibilidad y recomendación')
    h('14.1. Comparación ACO–GA a igual presupuesto',2)
    table(15,'Costo y tiempo de las 30 corridas por algoritmo y escenario',
        ['v (EUR/h)','Método','Mediana €','Media €','DE €','Mínimo €','CPU med. s'],
        [[fmt(r['hour_value_eur_per_hour'],4),r['algorithm'].upper(),fmt(r['median_cost_eur']),fmt(r['mean_cost_eur']),fmt(r['sample_std_eur']),fmt(r['min_cost_eur']),fmt(r['median_cpu_seconds'])] for r in c['summaries']],
        'DE: desviación estándar muestral. CPU observado por corrida en ejecución concurrente. Se comparan métodos dentro del mismo valor de v, no costos de escenarios distintos.')
    table(16,'Contraste de distribuciones y referencia NN+2-opt',
        ['v (EUR/h)','U ACO','p Holm','Pr(ACO < GA)¹','NN+2-opt €'],
        [[fmt(r['hour_value_eur_per_hour'],4),fmt(r['mann_whitney_u_aco'],0),f"{r['p_holm_three_scenarios']:.3e}",fmt(r['probability_aco_lower_cost_half_ties'],4),fmt(next(b['best_cost_eur'] for b in c['baseline_results'] if b['scenario']==r['scenario'] and b['algorithm']=='nn_2opt'))] for r in c['statistical_tests']],
        '¹ Incluye medio empate. Los tres contrastes rechazan igualdad de distribuciones a 0,05; no prueban superioridad universal ni optimalidad.')
    p('ACO obtiene menor mediana y menor dispersión que GA en los tres escenarios; GA tarda mucho menos CPU (aproximadamente 3,8 s frente a 86–88 s). ACO se eligió para ampliar la búsqueda por su costo, no por rapidez. NN+2-opt obtiene un costo inferior a la mediana ACO en los tres escenarios y alrededor de 2 s CPU: es una referencia fuerte que impide concluir que ACO domina todas las alternativas.')
    figure(8,'Distribución de costos finales de ACO y GA','performance.png','Fuente: comparación congelada, 30 semillas por método y escenario. Las referencias deterministas se identifican por separado.')
    h('14.2. Intervalos del valor de la hora',2)
    p('Revaluamos las 149 candidatas únicas de las corridas finales y referencias como rectas Cπ(v)=Bπ+vTπ. Solo las rotaciones del ciclo se consideran equivalentes; invertirlo cambia sus arcos. Reconstruimos combustible, peaje y segundos desde los datos congelados y usamos fracciones racionales para evitar umbrales espurios por redondeo. Un cruce por parejas solo cambia la recomendación si pertenece al mínimo de todas las rectas; se contrastan el casco de rectas y desigualdades independientes de optimalidad.')
    table(17,'Mejores rutas dentro del conjunto ampliado de 216 candidatas',
        ['Intervalo de v (EUR/h)','Ruta','Fijo B (EUR)','Duración (h)'],
        [['0 ≤ v < 0,6093141637662899','R1: c4731c8ae7fe…','716,696848','76,00583333'],
         ['0,6093141637662899 < v < 16,903766447704495','R2: 89435afa06dd…','717,774319','74,23750000'],
         ['v > 16,903766447704495','R3: 8f9d89c47a2a…','737,819368','73,05166667']],
        'En cada frontera empatan las dos rutas vecinas. Alcance: mejor entre candidatas encontradas para v ≥ 0, no óptimo global certificado.')
    eq('v₁ = 404051454847521/663125000000000 = 0,6093141637662899 EUR/h')
    eq('v₂ = 3006757456885437/177875000000000 = 16,903766447704495 EUR/h')
    p('Al pasar de R1 a R2 se pagan 1,07747055 EUR fijos adicionales y se ahorran 1 h 46 min 6 s. De R2 a R3 se pagan 20,04504971 EUR adicionales y se ahorran 1 h 11 min 9 s. El segundo cambio ocurre a 2,05685 veces la referencia salarial, ligeramente por encima del escenario final 2v_ref. Por eso los tres escenarios finales comparten R2 al revaluar todo el conjunto, aunque sí existe un cambio cercano por encima de ellos.')
    h('14.3. Nuevas búsquedas a ambos lados de los umbrales',2)
    p('Antes de ejecutar el refinamiento fijamos cuatro valores separados de cada umbral por ±0,01v_ref = ±0,0821826923076923 EUR/h. Ejecutamos 30 semillas (0–29) por valor, con 20.000 evaluaciones y los parámetros ACO elegidos: 120 corridas y 2.400.000 evaluaciones adicionales. Aparecieron 67 tours únicos nuevos; la unión tiene 216. Ninguno modifica el mínimo ni los empates para v ≥ 0: se conservan ambos intervalos de transición y sus ganadores.')
    table(18,'Búsquedas ACO cerca de los umbrales',
        ['v (EUR/h)','n','Mejor nueva €','Mínimo del conjunto €','Mejoras'],
        [[fmt(r['hour_eur_per_hour'],8),str(r['n']),fmt(r['min_search_cost_eur'],6),fmt(r['expanded_pool_min_eur'],6),str(r['runs_better_than_old_pool_at_native_probe'])] for r in s['probe_summaries']],
        'Cada nueva corrida consume 20.000 evaluaciones. Encontrar un tour diferente no implica mejorar el mejor conocido. El mínimo del conjunto conserva las candidatas anteriores.')
    figure(9,'Estabilidad de los intervalos al ampliar de 149 a 216 candidatas','envelope_comparison.png','La mejora del mínimo es cero y los intervalos anteriores y ampliados coinciden. Fuente: stability.json; comprobación exacta de todas las candidatas.')
    p('Este refinamiento es exploratorio y posterior a observar los umbrales; reutiliza las semillas del protocolo. Sus resultados se guardan separados de la comparación ACO–GA y no constituyen una prueba estadística independiente. El barrido estocástico completo de la malla de sensibilidad no se ha ejecutado.')
    h('14.4. Ruta recomendada para el vendedor',2)
    p('Para v_ref = 8,21826923076923 EUR/h entregamos R2, un ciclo que sale de Madrid, visita las 47 capitales y regresa a Madrid. Su identificación completa es '+REFERENCE_ID+'. Se encontró originalmente con ACO a 0,5v_ref en las semillas 10, 18 y 20; su revaluación en v_ref mejora el mínimo de las corridas lanzadas directamente a esa referencia. Esa revaluación no se agrega como si fuera otra réplica final.')
    table(19,'Desglose de la ruta recomendada a la referencia salarial',['Componente','Valor'],[
        ['Distancia','6.616,481 km'],['Duración de conducción','74,2375 h = 74 h 14 min 15 s'],
        ['Combustible','660,66431854 EUR'],['Peaje con IVA','57,11 EUR'],
        ['Costo fijo combustible + peaje','717,77431854 EUR'],
        ['Valoración del tiempo','610,10376202 EUR'],['Costo total','1.327,87808056 EUR'],
    ],'El tiempo corresponde a conducción agregada; no incluye visitas, descansos, alojamiento ni planificación de jornadas. Peajes sujetos al supuesto experimental aceptado.')
    p('Secuencia de visita (los números del mapa siguen este orden): '+ ' → '.join(model['route_names']+model['route_names'][:1])+'.')
    figure(10,'Ciclo recomendado con las geometrías PTV de los 47 arcos','recommended_route.png','Salida y llegada en Madrid. Rotar el inicio conserva arcos y costo; invertir el sentido no. El mapa utiliza solo geometrías almacenadas, sin nuevas consultas ni conexiones rectas inventadas.')
    h('15. Pruebas, límites y conclusión')
    table(20,'Evidencia de validación y reproducción',['Control','Resultado guardado'],[
        ['Corridas finales','180 ACO–GA; semillas 0–29; 20.000 evaluaciones cada una; fuentes sin cambios'],
        ['Refinamiento','120 ACO; cuatro escenarios; semillas 0–29; 2.400.000 evaluaciones; sin trabajos repetidos'],
        ['Candidatas','216 tours cerrados de 47 arcos; costo y componentes reconciliados'],
        ['Umbrales','23.220 pares; dos métodos exactos; 93 valores de contraste y empates'],
        ['Pruebas automatizadas','22 aprobadas, 0 fallos, 0 omitidas: 12 del refinamiento y 10 del álgebra'],
        ['Preservación','Resultados iniciales, contratos, código y matrices congeladas sin cambios; cero llamadas API'],
    ],'Las 22 pruebas incluyen presupuesto y semillas, deduplicación por rotación, conservación de coeficientes, empates persistentes y aislados, y exportación y verificación de evidencia. JUnit y código se archivan con el estudio.')
    p('La dispersión entre semillas mide variabilidad del optimizador, no incertidumbre tarifaria. Se mantienen pendientes la verificación oficial de los 94 casos de peaje y la cobertura de ceros del proveedor. Se fija una ruta por par y no se modelan tráfico dinámico, descuentos, descanso, servicios en cada ciudad ni alternativas gratuitas por conexión. El SMI normaliza un escenario, sin medir un valor individual del tiempo.')
    p('Con este protocolo, ACO consigue mejores costos que GA y GA es más rápido; NN+2-opt sigue siendo una alternativa competitiva. Recomendamos R2 al vendedor para la referencia adoptada. Las nuevas búsquedas mantienen los cambios R1→R2 y R2→R3 en 0,60931416 y 16,90376645 EUR/h. La conclusión es reproducible respecto a las matrices y candidatas encontradas, sin garantía de óptimo global ni de factura real de viaje.')
    return blocks


def publish_assets(model):
    ASSETS.mkdir(parents=True,exist_ok=True)
    sources={
        'performance.png':FINAL/'comparison/performance.png',
        'runtime_cpu.png':FINAL/'comparison/runtime_cpu.png',
        'comparison.json':FINAL/'comparison/comparison.json',
        'envelope_comparison.png':REFINEMENT/'stability/envelope_comparison.png',
        'probe_results.png':REFINEMENT/'stability/probe_results.png',
        'stability.json':REFINEMENT/'stability/stability.json',
        'unit_tests.xml':REFINEMENT/'stability/unit_tests.xml',
        'expanded_candidates.json':REFINEMENT/'stability/expanded_candidates.json',
        'probe_summary.csv':REFINEMENT/'stability/probe_summary.csv',
    }
    for name,path in sources.items():shutil.copyfile(path,ASSETS/name)
    map_arcs=recommendation_map(model,ASSETS/'recommended_route.png')
    candidate_by_id={c['candidate_id']:c for c in read(REFINEMENT/'stability/expanded_candidates.json')['candidates']}
    winning_routes=[]
    for interval in model['study']['expanded_intervals']:
        for cid in interval['candidate_ids']:
            r=list(candidate_by_id[cid]['tour_city_ids']);i=r.index('madrid');r=r[i:]+r[:i]
            winning_routes.append({**interval,'candidate_id':cid,'closed_tour_city_ids':r+r[:1],
                                   'closed_tour_names':[model['cities'][x]['name'] for x in r+r[:1]]})
    (ASSETS/'winning_routes.json').write_text(json.dumps(winning_routes,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    archive_sources=[]
    for collection in [FINAL,REFINEMENT]:
        archive_sources += list((collection/'runs').glob('*.json'))
        archive_sources += [collection/x for x in ['contract.json','audit.json']]
    archive_sources += [FINAL/'comparison/comparison.json',INITIAL/'envelope.json',
        REFINEMENT/'probe_plan.json',REFINEMENT/'stability/stability.json',
        REFINEMENT/'stability/expanded_candidates.json',REFINEMENT/'stability/new_coefficients.json',
        REFINEMENT/'stability/unit_tests.xml',REFINEMENT/'stability/test_code_snapshot.py',
        REFINEMENT/'stability/envelope_test_code_snapshot.py',REFINEMENT/'stability/review_freeze.json']
    for collection in [FINAL,REFINEMENT]:
        archive_sources += list((collection/'code_snapshot').rglob('*.py'))
    archive_sources += [ROOT/'configs/tsp_protocol.yaml',ROOT/'configs/tsp_hour_value.yaml']
    with ZipFile(ASSETS/'evidence.zip','w',compression=ZIP_DEFLATED) as archive:
        for path in sorted(set(archive_sources)):
            if not path.is_file():raise FileNotFoundError(path)
            archive.write(path,path.relative_to(ROOT).as_posix())
    manifest={'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in [
        FINAL/'comparison/comparison_freeze.json',INITIAL/'study_freeze.json',
        REFINEMENT/'stability/review_freeze.json',DATA/'freeze.json']},
        'files_sha256':{p.name:sha(p) for p in sorted(ASSETS.iterdir()) if p.is_file() and p.name!='publication_manifest.json'},
        'route_geometry_count':len(map_arcs),'recommended_route_id':REFERENCE_ID,
        'map_arcs':map_arcs,'new_api_requests':0,'new_optimizer_runs':0}
    (ASSETS/'publication_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return manifest


def blocks_html(blocks):
    out=[]
    old_ids={'14.1.':'h.liz6veopxomx','14.2.':'h.mlgkg5v4lttq','15. ':'h.227p2hpie4dp'}
    for b in blocks:
        kind=b['kind']
        if kind=='h':
            level=b['level']+1
            anchor=next((v for k,v in old_ids.items() if b['text'].startswith(k)), 'tsp-'+b['text'].split()[0].rstrip('.').replace('.','-'))
            out.append(f'<h{level} id="{anchor}">{escape(b["text"])}</h{level}>')
        elif kind in ['p','eq']:
            out.append(f'<p class="{"tsp-equation" if kind=="eq" else ""}">{escape(b["text"])}</p>')
        elif kind=='table':
            headers=''.join('<th scope="col">'+escape(x)+'</th>' for x in b['headers'])
            rows=''.join('<tr>'+''.join('<td>'+escape(str(x))+'</td>' for x in r)+'</tr>' for r in b['rows'])
            out.append(f'<div class="tsp-table"><table><caption>Tabla {b["number"]}. {escape(b["title"])}</caption><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table></div><p class="tsp-note">{escape(b["note"])}</p>')
        elif kind=='figure':
            out.append(f'<figure><img loading="lazy" src="{ASSET_REL.as_posix()}/{b["file"]}" alt="{escape(b["title"])}"><figcaption>Figura {b["number"]}. {escape(b["title"])}</figcaption><p class="tsp-note">{escape(b["note"])}</p></figure>')
    links=[('comparison.json','Comparación ACO–GA'),('stability.json','Intervalos y auditoría'),
           ('winning_routes.json','Recorridos de R1, R2 y R3'),('unit_tests.xml','22 pruebas JUnit'),
           ('evidence.zip','Corridas, contratos, código y pruebas'),('publication_manifest.json','Integridad de los archivos')]
    out.append('<h3 id="tsp-evidencia">Evidencia descargable y reproducción</h3><ul>'+''.join(f'<li><a href="{ASSET_REL.as_posix()}/{name}">{title}</a></li>' for name,title in links)+'</ul>')
    out.append('<p><a href="Informe_Trabajo1.docx">Descargar el informe actualizado en Word</a>. Los archivos publicados son una copia derivada; se conserva la evidencia original en results/tsp_ptv_correcciones/.</p>')
    out.append('<pre>python -m experiments.compare_tsp_final_results --verify-only\npython -m experiments.analyze_tsp_hour_value_candidates --verify-only\npython -m experiments.review_tsp_threshold_refinement --verify-only</pre>')
    out.append('<p>Las comprobaciones anteriores no ejecutan optimizadores ni consumen API. El barrido completo con nuevas corridas en todos los valores de la malla queda fuera de esta etapa.</p>')
    out.append('<h3>Fuentes de la Parte 2</h3><ul>'+''.join(f'<li><a href="{escape(url)}">{escape(title)}</a></li>' for title,url in REFERENCES)+'</ul>')
    return '\n'.join(out)


CSS = '''.tsp-current {font: 15px/1.55 Arial,sans-serif;color:#243447;max-width:100%;}
.tsp-current p {margin:9px 0;text-align:justify}.tsp-current h2 {font-size:22px;margin:28px 0 12px;color:#17365d}
.tsp-current h3 {font-size:18px;margin:22px 0 10px;color:#17365d}.tsp-table {overflow-x:auto;margin-top:15px}
.tsp-current table {width:100%;border-collapse:collapse;font-size:13px;table-layout:auto}
.tsp-current th,.tsp-current td {border:1px solid #cbd5e1;padding:8px;vertical-align:top}
.tsp-current th {background:#17365d;color:white;text-align:left}.tsp-current caption {text-align:left;font-weight:bold;margin-bottom:8px}
.tsp-current figure {margin:18px 0}.tsp-current img {max-width:100%;height:auto}.tsp-current figcaption {font-weight:bold;text-align:center}
.tsp-current .tsp-note {font-size:12px;color:#475569;text-align:left}.tsp-current .tsp-equation {font-family:Cambria,serif;text-align:center;overflow-wrap:anywhere}
.tsp-current pre {white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;background:#f1f5f9;padding:12px}.tsp-current li {margin:6px 0}
@media(max-width:760px){body.doc-content{padding:20px!important;width:auto!important;max-width:100%!important}.tsp-current table{font-size:12px}}'''


def update_blog(model, blocks):
    from lxml import html
    path=ROOT/'docs/index.html'
    # Modifica solo el bloque delimitado y el resumen; mantiene el HTML de Parte 1 byte a byte.
    original=path.read_text(encoding='utf-8')
    tree=html.fromstring(original)
    start=tree.xpath('//h1[contains(.,"Parte 2.")]')[0]
    stop=tree.xpath('//h2[starts-with(normalize-space(.),"16. Uso de inteligencia artificial")]')[0]
    def source_element(el):
        # Los encabezados de Google Docs están en una sola línea, con id único.
        import re
        tag=el.tag;id=el.get('id')
        pattern=rf'<{tag}\b[^>]*\bid="{re.escape(id)}"[^>]*>.*?</{tag}>'
        match=re.search(pattern,original,re.S)
        if not match:raise ValueError('No se encontró el límite de publicación')
        return match
    first,last=source_element(start),source_element(stop)
    section='<section class="tsp-current" id="tsp-resultados-actualizados"><p><strong>Actualización del 9 de diciembre de 2026.</strong> Resultados PTV, comparación final y refinamiento de los umbrales.</p>'+blocks_html(blocks)+'</section>'
    # Conserva aliases antiguos de discusión para enlaces externos existentes.
    section += '<span id="h.urgz4pilnntf"></span><span id="h.wk4ulnvn2uz4"></span><span id="h.qe2ver1wh9j1"></span>'
    updated=original[:first.end()]+section+original[last.start():]
    import re
    updated=re.sub(r'<style id="tsp-current-style">.*?</style>','',updated,flags=re.S)
    updated=updated.replace('</head>','<style id="tsp-current-style">'+CSS+'</style></head>',1)
    parsed=html.fromstring(updated)
    # Resumen mixto anterior: actualización acotada del párrafo posterior al título.
    heading=parsed.xpath('//h1[normalize-space(.)="Resumen"]')[0]
    summary=heading.getnext()
    while summary is not None and not summary.text_content().strip():summary=summary.getnext()
    if summary is None or summary.tag!='p':raise ValueError('No se localizó el resumen')
    # HTML fuente puede contener entidades/atributos que lxml normaliza; identificar por posición entre h1 y siguiente p.
    after=updated.find('</h1>',updated.find('id="'+heading.get('id')+'"'))+5
    summary_match=re.search(r'<p\b[^>]*>.*?</p>',updated[after:],re.S)
    if not summary_match:raise ValueError('Resumen no editable')
    a,b=after+summary_match.start(),after+summary_match.end()
    updated=updated[:a]+'<p>'+escape(SUMMARY)+'</p>'+updated[b:]
    # El blog no tiene páginas: sustituye el índice exportado de Word por enlaces
    # a los encabezados actuales, incluidos 9–15 y la nueva numeración 16–18.
    parsed=html.fromstring(updated)
    entries=[(el.get('id'),el.text_content()) for el in parsed.xpath('//h1[@id]|//h2[@id]|//h3[@id]')]
    navigation='<nav id="contenido" class="tsp-nav" aria-label="Contenido"><p><strong>Contenido</strong></p><ul>'+''.join(
        '<li><a href="#'+escape(identifier)+'">'+escape(title)+'</a></li>' for identifier,title in entries)+'</ul></nav>'
    previous=re.search(r'<nav id="contenido".*?</nav>',updated,re.S)
    if previous:
        updated=updated[:previous.start()]+navigation+updated[previous.end():]
    else:
        label=re.search(r'>Contenido<',updated)
        if not label:raise ValueError('No se encontró el índice del blog')
        a=updated.rfind('<p',0,label.start())
        b=re.search(r'<h1\b[^>]*id="h.8xkz2yu78rim"',updated).start()
        updated=updated[:a]+navigation+updated[b:]
    # Aviso en el apartado común: evita que una nota editorial histórica describa esta versión como pendiente de GA.
    updated=updated.replace('esta asistencia no ejecutó el GA ni generó adquisiciones externas.',
        'la actualización incorpora las corridas ACO–GA y el refinamiento reproducible del valor de la hora, sin nuevas adquisiciones externas durante la publicación.')
    path.write_text(updated,encoding='utf-8')
