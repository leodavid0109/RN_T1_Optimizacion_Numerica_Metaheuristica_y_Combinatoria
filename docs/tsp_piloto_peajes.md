# Piloto de peajes HERE (2026-12-08)

**Estado:** aplazado porque el usuario prefiere no registrar tarjeta. La
[evaluación de alternativas sin tarjeta](tsp_alternativas_peajes.md) prioriza
PTV Map Matching + Routing y conserva ORS + tarifas oficiales como alternativa.
Este documento describe el cliente HERE ya preparado. Para la alternativa
actual sin tarjeta, seguir la [guía del piloto PTV](tsp_piloto_ptv.md).

Objetivo: comprobar si HERE devuelve importes utilizables para cinco recorridos
españoles antes de ampliar la adquisición. El cliente y el comando se pueden
probar sin clave, cuenta ni red. No se ha consultado la API real en esta fase.

## Casos y procedencia

`configs/tsp_toll_pilot.yaml` selecciona Madrid-Barcelona, Bilbao-Zaragoza,
A Coruña-Pontevedra, Barcelona-Tarragona y Sevilla-Cádiz. Se sustituyó Vigo
por Pontevedra porque Vigo no es nodo del TSP. Barcelona-Tarragona permite
examinar un candidato C-32; HERE podría seleccionar otra carretera. Ningún
nombre de corredor demuestra por sí solo el paso por un tramo tarifado.

El plan identifica para cada caso la geometría ORS publicada, su hash,
distancia, duración y fecha de adquisición. HERE calcula un recorrido propio:
solicitamos juntos `summary,polyline,tolls`, turismo `car`, ruta `fast`, EUR,
sin alternativas y tráfico desactivado. El peaje retornado no se transfiere
a la matriz ORS. Una eventual adopción de HERE exige conservar su propia
geometría, distancia y duración y recalcular el combustible correspondiente.

## Preparación offline

Desde la raíz, con las dependencias del repositorio:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot
```

Genera `plan.json`, `run.json` y `validation.csv` en
`data/raw/here_toll_pilot/preparation/` (ignorado por Git). Debe informar
`http_requests_made: 0`. Para repetir, elegir una carpeta nueva con `--output`.
No reemplaza una preparación o consulta anterior.

## Qué necesitamos para una consulta real

1. Una cuenta HERE con aplicación y clave habilitada para Routing v8 y peajes.
   Comprobar cupo y facturación del producto en la cuenta: el límite del piloto
   cuenta solicitudes HTTP, no transacciones facturables del proveedor.
   El alta puede exigir un medio de pago incluso con franquicia gratuita.
   La opción «Add billing details later» aplaza ese paso; no demuestra acceso
   habilitado a Routing/peajes. HERE confirma que el antiguo Limited Plan sin
   pago fue retirado el 31-08-2025. Comprobar el acceso efectivo antes de consultar.
2. Cargar `HERE_API_KEY` en el entorno local del proceso. No pegarla en el chat,
   YAML, comandos compartidos ni archivos versionados. En una consola local
   interactiva puede cargarse con `$env:HERE_API_KEY = Read-Host 'HERE_API_KEY' -MaskInput`.
3. Una fecha y hora de viaje con zona explícita de España. El ejemplo de abajo
   usa 2026-12-09 a las 10:00 (+01:00); es solo un ejemplo de prueba.
   Una consulta actual no valida tarifas históricas del 12-10-2026. Si no se
   acredita esa vigencia, mantener separado el nuevo escenario del histórico.
4. Revisar en la respuesta la categoría efectiva de vehículo y las opciones de
   pago. El objetivo del contraste es turismo ligero, tarjeta bancaria ordinaria,
   sin descuentos personales, abonos o telepeaje. `payment_method_for_review`
   indica qué opción revisar, no un filtro de tarifas aplicado por la API.

Primero una sola solicitud, por ejemplo AP-9:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot --execute --case a_coruna_pontevedra --max-requests 1 --departure-time '2026-12-09T10:00:00+01:00' --output data/raw/here_toll_pilot/ap9_prueba_1
```

Tras comprobar su utilidad, los cinco casos:

```powershell
.venv/Scripts/python.exe -m experiments.tsp_toll_pilot --execute --max-requests 5 --departure-time '2026-12-09T10:00:00+01:00' --output data/raw/here_toll_pilot/cinco_prueba_1
```

No hay reintentos. El cliente se detiene ante error HTTP, error de estructura,
geometría incompleta o avisos de datos de peaje/moneda no disponibles. Escribe
evidencia recibida y el estado de detención. Una ejecución detenida devuelve
código de salida distinto de cero. No ejecutar de nuevo sobre la misma carpeta.

## Contraste y criterio de continuación

Cada respuesta se conserva localmente como `*_raw.json`; `*_inspection.json`
lista distancia, duración, avisos y todas las opciones de tarifa. No suma tarifas
alternativas de efectivo/tarjeta/telepeaje; un fare.id repetido entre secciones
debe deduplicarse al revisar. El total queda vacío hasta esa revisión.
Un arreglo de peajes vacío, tarifa ausente o advertencia no equivale a cero.

Completar `validation.csv` con total API revisado, total oficial, fuente y página,
vigencia, vehículo, pago, estaciones/eventos y cobertura del recorrido completo.
Para el total oficial también deben verificarse los tramos realmente usados;
los enlaces del YAML son puntos de consulta, no tarifas ya verificadas.
Registrar quién revisó cada caso. Conservar por separado fecha solicitada,
fecha real de consulta y vigencia acreditada del tarifario.

Criterio fijado antes del piloto: continuar a 20-30 arcos solo si los cinco
recorridos tienen geometría y resumen completos, cobertura y categoría
interpretables, y todos los totales comparables difieren como máximo 0.10 EUR
del total oficial bajo las mismas condiciones. Es una tolerancia operativa de
redondeo, no una garantía del proveedor. Un caso sin tarifa oficial compatible
se marca pendiente y no se cuenta como coincidencia. Un cero requiere evidencia
oficial de gratuidad de todo el recorrido. Informar MAE y error absoluto máximo,
número de casos comparables y discrepancias; explicar una diferencia antes de
escalar. Cinco coincidencias solo justifican ampliar la muestra, no certificar
una matriz de 2.162 arcos.

No se publican respuestas reales ni datos derivados hasta aclarar las condiciones
de almacenamiento y redistribución aplicables a la cuenta. Sí se versionan
configuración, código y pruebas simuladas. El cliente TollGuru existente queda
disponible como alternativa; su cobertura española requiere validación separada.

## Documentación consultada el 2026-12-08

- [HERE: creación de cuenta y clave](https://docs.here.com/routing/docs/routing-v8-get-started).
  En Access Manager, Apps, registrar la aplicación y crear su API key en Credentials.
- [HERE: retirada de Limited Plan](https://knowledge.here.com/csm_kb?id=public_kb_csm_details&number=KB0028268).
  No asumir que aplazar la facturación permite utilizar las APIs sin medio de pago.
- [HERE: peajes por ruta](https://docs.here.com/routing/docs/routing-v8-tolls-for-route).
  `return=tolls`, opciones por pago y precio aproximado; solicitar peajes cuenta
  como transacción adicional. No demuestra cobertura tarifaria de España.
- [HERE: parámetros Routing v8](https://docs.here.com/routing/reference/routing-api-v8-calculateroutes).
  Endpoint, coordenadas latitud/longitud, alternativas y avisos de indisponibilidad.
- [HERE: tráfico](https://docs.here.com/routing/docs/routing-v8-traffic-in-routing).
  `traffic[mode]=disabled` desactiva los datos de tráfico; no certifica tarifas históricas.
- Tarifarios oficiales ya transcritos: paquete
  `data/datasets/spain_tsp_economic_20261013/official_tariff_transcriptions_source.csv`.
  Son referencias históricas; su vigencia/aplicabilidad debe contrastarse de nuevo.
