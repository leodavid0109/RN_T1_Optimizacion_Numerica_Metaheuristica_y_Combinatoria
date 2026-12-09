# Peajes sin tarjeta y conservación de rutas (2026-12-08)

Preferencia del usuario: no introducir datos de tarjeta. Se prioriza conservar
las geometrías ORS originales y la capacidad de mostrar mapas y animaciones.
No se realizaron consultas autenticadas a ningún proveedor en esta evaluación.

## Resultado de la búsqueda

| Alternativa | Acceso | Geometría | Estado para este trabajo |
|---|---|---|---|
| PTV Developer, Map Matching + Routing | La FAQ oficial permite activar el producto gratuito sin datos de pago; destinado a pruebas/integración | Recibe posiciones del trazado existente, obtiene una ruta ajustada y permite recalcular peajes sobre ella | Candidato prioritario para un piloto; faltan cuenta/clave y validación real |
| ORS + inventario OSM + tarifas oficiales | Sin tarjeta; se pueden usar los datos ORS ya publicados | Conserva exactamente la geometría original | Alternativa independiente de una API de precios; exige verificar accesos, sentido, vigencia y todos los eventos de cobro |
| TollGuru/TollTally | No se confirmó una combinación suficiente de acceso sin tarjeta y tarifas españolas activas | Acepta un trazado existente | Candidato secundario, sujeto a resolver su cobertura y producto |
| HERE directo | El alta observada pide datos de pago | Devuelve su propio trazado y ya hay cliente de piloto | Aplazado por la preferencia de no registrar tarjeta |

## Por qué PTV merece una prueba

PTV documenta explícitamente el flujo de Map Matching + Routing para calcular
peajes de un trazado proporcionado por el usuario. También publica España en
su cobertura de peajes y dispone de un perfil de turismo `EUR_CAR` en su ejemplo
de cálculo. Esto permite plantear el piloto; todavía no demuestra que los cinco
casos tengan tarifas completas, vigentes y correctas para el vehículo del curso.

El procedimiento documentado requiere al menos tres solicitudes por trazado:

1. `POST /mapmatch/v1/tracks` con las posiciones originales en latitud/longitud.
2. `GET /mapmatch/v1/tracks/{id}` para consultar el estado y obtener los `routeId`
   de los paths cuando termina. Si devuelve pendiente, hay que presupuestar
   consultas adicionales explícitas; no son tres peticiones garantizadas.
3. `GET /routing/v1/routes?routeId=...` con perfil de turismo y los resultados
   `POLYLINE,TOLL_COSTS,TOLL_SECTIONS,TOLL_SYSTEMS,TOLL_EVENTS`. Si se producen
   varios paths, evaluar cada uno y revisar discontinuidades antes de sumar.

El routeId de un trazado ajustado tiene una validez documentada de 12 horas.
La comparación entre geometrías y el cálculo deben realizarse dentro de esa
ventana; el identificador no sustituye el almacenamiento de las respuestas.
La tabla de límites gratuita fija 16.200 posiciones por track, además de los
límites de cuenta y transacciones. No asumir que el plan gratuito permite la
adquisición nacional completa o redistribuir datos del proveedor.

## Comprobación offline de nuestros cinco casos

| Recorrido | Posiciones de geometría ORS | Distancia ORS (km) |
|---|---:|---:|
| Madrid-Barcelona | 5.222 | 618,46 |
| Bilbao-Zaragoza | 2.769 | 304,11 |
| A Coruña-Pontevedra | 1.708 | 134,95 |
| Barcelona-Tarragona | 1.219 | 96,92 |
| Sevilla-Cádiz | 936 | 120,59 |

Las cinco geometrías caben individualmente en ese límite de posiciones;
no es necesario simplificarlas para ese límite concreto. Los conteos proceden
de los shards `data/datasets/spain_tsp_2026/routes/ors_enriched/*.jsonl.gz`.
La aceptación real de la API, longitud y demás límites quedan por comprobar.

## Reglas para conservar la geometría y valorar correctamente

- Mantener inmutables los puntos, hash e identificación originales ORS.
- Conservar por separado el trazado ajustado que devuelve PTV y contrastar
  continuidad, carretera, accesos, sentido y posibles saltos respecto de ORS.
  Un ajuste al mapa no demuestra automáticamente que sea la misma ruta.
- No trasladar un precio a ORS cuando PTV haya seguido otra carretera o acceso.
  En ese caso, revisar el emparejamiento o tratarlo como alternativa distinta,
  conservando sus propios componentes. Los mapas y GIF originales se mantienen.
- PTV documenta importes de peajes sin IVA. El contraste con el total oficial
  requiere igualar la base fiscal y las condiciones; no aplicar un factor
  nacional indiscriminadamente ni confundir neto con importe final a pagar.
- Verificar fuente, fecha, categoría y modalidades de pago y cualquier sección
  aproximada. Un cero, datos incompletos o una lista vacía requieren revisión.
- La validación de 20-30 recorridos y las tarifas oficiales siguen siendo
  necesarias antes de extender a 2.162 arcos y afirmar cobertura de precios.

## Próximo paso y alternativa sin registro

Crear cuenta en PTV Developer, activar el producto gratuito sin pago y obtener
una clave local. Revisar el cupo efectivo de Map Matching y Routing. Preparar
el adaptador y empezar por el trazado ORS A Coruña-Pontevedra, sin reemplazarlo.
La [guía del piloto PTV](tsp_piloto_ptv.md) documenta el adaptador ya preparado,
su prueba simulada, clave local, presupuesto y reanudación de una sola ruta.
La consulta real y el contraste con tarifas oficiales siguen pendientes.

Si el producto gratuito no resulta utilizable, continuar con geometría ORS,
inventario de accesos/peajes y tarifarios oficiales. El repositorio ya tiene
importación de tarifas y valoración por evidencia en `toll_tariffs.py` y
`toll_operation.py`; falta completar la evidencia por recorrido. Esta opción
ahorra dependencia de una API de precios, pero requiere más revisión manual.

## Fuentes primarias consultadas el 2026-12-08

- [FAQ PTV: activación sin datos de pago, finalidad y límites](https://developer.myptv.com/en/help/faq-help).
- [PTV: recalcular peajes de un trazado ajustado](https://developer.myptv.com/en/documentation/map-matching-api/concepts/recalculate-toll-and-emissions).
- [PTV: cobertura de mapas y peajes, incluida España](https://developer.myptv.com/en/resources/map-data/map-data).
- [PTV: ejemplo de peajes y perfil EUR_CAR](https://developer.myptv.com/en/resources/tutorials/routing/toll-routing).
- [PTV: semántica de tarifas, aproximaciones e importes sin IVA](https://developer.myptv.com/en/documentation/routing-api/concepts/toll-routing).
