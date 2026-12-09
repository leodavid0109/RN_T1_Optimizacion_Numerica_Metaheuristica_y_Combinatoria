# Regeneración del informe

**Estado editorial desde el 9 de diciembre de 2026.** El blog se restauró
al HTML anterior a `dbee80a` para revisar la Parte 2 sección por sección,
conservando los estilos y el formato APA de esa versión. El informe Word
y los resultados nuevos se mantienen como material de consulta. Mientras
dure esta revisión, no ejecutar el generador con `--blog`: sustituye toda
la Parte 2 y no conserva la edición incremental solicitada. La auditoría
`informe.verify_publication` corresponde a la publicación conjunta anterior
y exige igualdad de contenido Word/HTML; no describe el estado editorial
actual, donde ambos formatos son deliberadamente distintos. El orden y
los pendientes están en `docs/decisiones.md`.

`build_informe_trabajo1.py` utiliza `Informe_Trabajo1_base.docx` como plantilla preservada para la Parte 1 y los anexos. La Parte 2 comparte su contenido con el blog mediante `tsp_publication.py`: comparación final ACO–GA, estudio exacto de las 216 candidatas, refinamiento y ruta recomendada con geometrías PTV. Antes de publicar verifica los resultados congelados. No repite optimizaciones ni consulta servicios externos.

Desde la raíz del repositorio, después de instalar `requirements.txt`:

```bash
python -m informe.build_informe_trabajo1
```

El comando genera `docs/Informe_Trabajo1.docx` y sus figuras de apoyo en `informe/figures/`. Para guardar una edición regenerada sin reemplazar el informe publicado, indique otro destino:

```bash
python -m informe.build_informe_trabajo1 --output results/reproducible/report/Informe_Trabajo1.docx --figure-dir figures/reproducible/report
```

La fuente histórica `build_parte1.js` genera un borrador de Parte 1 y no es la fuente del informe integrado. El script Python es el generador de esta versión completa.

Para actualizar también `docs/index.html`:

```powershell
python -m informe.build_informe_trabajo1 --blog
```

Se conserva el HTML de Parte 1. Los recursos web y la evidencia descargable se copian a `docs/assets/tsp_ptv_20261209/`, de forma que los enlaces funcionen dentro de GitHub Pages, sin apuntar a archivos externos al directorio publicado. `evidence.zip` contiene los resultados de las 186 corridas finales y referencias, las 120 del refinamiento, contratos, código y pruebas; no incluye claves ni respuestas crudas de la API. `winning_routes.json` conserva los tres recorridos y los intervalos. `publication_manifest.json` registra sus hashes y los 47 arcos usados en el mapa recomendado.

La generación necesita las dependencias de `informe/requirements.txt` y el entorno del proyecto para la verificación de los estudios. El índice de Word se conserva como campo nativo correcto; se actualiza al abrir. En Windows se puede completar la revisión visual y actualizar su paginación con Word instalado:

```powershell
powershell -File informe/render_informe.ps1
```

El PDF y las imágenes de inspección permanecen en `results/publication_checks/`; el archivo entregable es el DOCX. La publicación en línea depende del flujo habitual de commits y GitHub Pages del repositorio.

La auditoría de contenido compara Word y HTML con los mismos 52 bloques fuente, verifica tablas, numeración y enlaces, comprueba la conservación de Parte 1 y contrasta las copias descargables con las 306 corridas originales:

```powershell
python -m informe.verify_publication
```

Su resultado queda en `results/publication_checks/20261209/content_audit.json`. La edición de esta fecha se inspeccionó visualmente en el navegador y en las 48 páginas renderizadas con Word. La auditoría del contenido y las 22 pruebas del estudio son verificaciones distintas; no se suman como réplicas experimentales.

Los archivos sujetos a sellos de integridad conservan sus bytes mediante `.gitattributes`, incluidos código, contratos y recursos publicados. No deben renormalizarse sus saltos de línea después de congelar un estudio. El paquete de componentes y las respuestas PTV se mantienen locales mientras se revisa su redistribución: una clonación nueva conserva los resultados y la evidencia publicada, pero necesita ese paquete local para repetir optimizaciones o regenerar el informe desde las fuentes.
