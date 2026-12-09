"""Integra la Parte 2 en el informe del equipo y regenera sus figuras desde datos locales.

Uso desde la raíz del repositorio:
    .venv\\Scripts\\python.exe -m informe.build_informe_trabajo1 --blog

La plantilla preserva la Parte 1 y los anexos. La Parte 2 se genera desde las
colecciones PTV congeladas; --blog actualiza también docs/index.html. No ejecuta
optimizadores ni consulta APIs.
"""
from __future__ import annotations

import csv
import argparse
import gzip
import json
import math
from pathlib import Path
from statistics import median

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    import sys
    sys.path.insert(0, str(ROOT))
BASE = ROOT / "informe" / "Informe_Trabajo1_base.docx"
OUT = ROOT / "docs" / "Informe_Trabajo1.docx"
FIG_DIR = ROOT / "informe" / "figures"
ECON = ROOT / "data" / "datasets" / "spain_tsp_economic_20261013"
RESULTS = ROOT / "results" / "tsp" / "model_a_experimental_aco_30_runs.json"
ECON_META = ECON / "metadata.json"
DATA = ROOT / "data" / "datasets" / "spain_tsp_2026"
FIG_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def font(size: int, bold: bool = False):
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default()


def city_catalog():
    with (DATA / "cities.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {r["city_id"]: {**r, "latitude": float(r["latitude"]), "longitude": float(r["longitude"])} for r in rows}


def route_catalog():
    rows = {}
    for file in sorted((DATA / "routes" / "ors_enriched").glob("*.jsonl.gz")):
        with gzip.open(file, "rt", encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                rows[(row["origin_id"], row["destination_id"])] = row
    return rows


def result_data():
    data = load_json(RESULTS)
    assert len(data["runs"]) == 90 and data["budget_each"] == 100
    assert all(s["runs"] == 30 and s["objective_budget_each"] == 100 for s in data["summaries"])
    return data


def draw_best_tour(data, cities, routes):
    runs = [r for r in data["runs"] if r["hour_value_eur_per_hour"] == 25]
    best = min(runs, key=lambda r: r["best_cost_eur"])
    order = list(best["tour_city_ids"])
    madrid = order.index("madrid")
    order = order[madrid:] + order[:madrid]
    best = {**best, "tour_city_ids": order}
    closed = order + [order[0]]
    W, H = 1900, 1210
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    title_font, subtitle_font = font(42, True), font(24)
    d.text((100, 45), "Mejor tour ACO del escenario experimental (v = 25 EUR/h)", fill="#17365D", font=title_font)
    d.text((100, 105), f"Semilla {best['seed']} · {best['best_cost_eur']:,.2f} EUR · 47 ciudades y retorno al origen", fill="#444444", font=subtitle_font)
    left, top, right, bottom = 105, 175, 1785, 1025
    lon_min, lon_max, lat_min, lat_max = -10.0, 4.4, 35.4, 44.3
    # Ajuste cosenoidal simple para que el eje longitudinal conserve proporción geográfica.
    coslat = math.cos(math.radians(40.0))
    def xy(lon, lat):
        x = left + ((lon - lon_min) * coslat) / ((lon_max - lon_min) * coslat) * (right - left)
        y = bottom - (lat - lat_min) / (lat_max - lat_min) * (bottom - top)
        return (int(x), int(y))
    for lon in range(-10, 5, 2):
        x, _ = xy(lon, lat_min)
        d.line((x, top, x, bottom), fill="#E7EDF2", width=1)
        d.text((x - 18, bottom + 12), f"{lon}°", fill="#62717D", font=font(18))
    for lat in range(36, 45, 2):
        _, y = xy(lon_min, lat)
        d.line((left, y, right, y), fill="#E7EDF2", width=1)
        d.text((left - 55, y - 10), f"{lat}°", fill="#62717D", font=font(18))
    d.rectangle((left, top, right, bottom), outline="#AAB7C4", width=2)

    # La figura usa exclusivamente geometrías Directions guardadas para los arcos del tour.
    for a, b in zip(closed[:-1], closed[1:]):
        route = routes.get((a, b))
        if not route:
            raise ValueError(f"Falta geometría publicada para el arco del tour {a}->{b}")
        coords = route["geometry"]["coordinates"]
        points = [xy(float(c[0]), float(c[1])) for c in coords]
        d.line(points, fill="#9FBAD0", width=3, joint="curve")
    for a, b in zip(closed[:-1], closed[1:]):
        route = routes[(a, b)]
        pts = [xy(float(c[0]), float(c[1])) for c in route["geometry"]["coordinates"]]
        d.line(pts, fill="#1464A5", width=5, joint="curve")

    # Marcas numeradas en cada capital; se rotulan seis referencias para conservar legibilidad.
    labels = {"madrid", "barcelona", "valencia", "sevilla", "bilbao", "a_coruna", "zaragoza"}
    for idx, city_id in enumerate(order, 1):
        city = cities[city_id]
        x, y = xy(city["longitude"], city["latitude"])
        r = 9
        is_start = city_id == order[0]
        color = "#B22222" if is_start else "#F3C969"
        d.ellipse((x-r, y-r, x+r, y+r), fill=color, outline="#17365D", width=2)
        d.text((x + 8, y - 23), str(idx), fill="#17365D", font=font(17, True))
        if city_id in labels:
            d.text((x + 14, y + 7), city["name"], fill="#17212B", font=font(19, True), stroke_width=2, stroke_fill="white")
    d.text((100, 1090), "Madrid es el inicio (marcador rojo); la numeración indica el orden. El ciclo vuelve a Madrid.", fill="#404B55", font=font(21))
    d.text((100, 1130), "Fuente: geometrías ORS de las rutas fastest; © openrouteservice by HeiGIT | Data from OpenStreetMap.", fill="#404B55", font=font(18))
    path = FIG_DIR / "tsp_best_tour_v25.png"
    im.save(path, dpi=(220, 220), optimize=True)
    return path, best


def draw_convergence(data):
    W, H = 1900, 1240
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    d.text((100, 32), "Convergencia de Ant System: mediana y rango intercuartílico", fill="#17365D", font=font(39, True))
    d.text((100, 84), "Mejor costo acumulado frente a evaluaciones de tours cerrados; n = 30 por escenario", fill="#444444", font=font(22))
    colors = {10: "#1769AA", 25: "#198754", 50: "#BD4A3A"}
    for panel, value in enumerate((10, 25, 50)):
        y0 = 150 + panel * 345
        x0, x1, y1 = 155, 1770, y0 + 270
        runs = [r for r in data["runs"] if r["hour_value_eur_per_hour"] == value]
        curves = []
        for run in runs:
            history = run["convergence"]
            j, current, curve = 0, history[0]["best_cost_eur"] if isinstance(history[0], dict) else history[0]["best_cost_eur"], []
            for ev in range(1, 101):
                while j + 1 < len(history) and history[j + 1]["evaluations"] <= ev:
                    j += 1
                    current = history[j]["best_cost_eur"]
                curve.append(float(current))
            curves.append(curve)
        finals = [r["best_cost_eur"] for r in runs]
        ymax = max(max(c[0] for c in curves), max(finals)) * 1.06
        ymin = min(finals) * 0.94
        d.rectangle((x0, y0, x1, y1), outline="#AAB7C4", width=2)
        d.text((x0, y0 - 34), f"v = {value} EUR/h", fill=colors[value], font=font(24, True))
        for fraction in (0.0, 0.5, 1.0):
            yy = int(y1 - fraction * (y1 - y0))
            d.line((x0, yy, x1, yy), fill="#E7EDF2", width=1)
            val = ymin + fraction * (ymax - ymin)
            d.text((x0 - 94, yy - 10), f"{val:,.0f}", fill="#62717D", font=font(16))
        d.text((x0, y1 + 7), "1", fill="#62717D", font=font(16))
        d.text((x1 - 34, y1 + 7), "100", fill="#62717D", font=font(16))
        low, mid, high = [], [], []
        for k in range(100):
            vals = sorted(c[k] for c in curves)
            low.append(vals[7])
            mid.append(vals[14])
            high.append(vals[22])
        def point(k, v):
            return (int(x0 + k * (x1 - x0) / 99), int(y1 - (v - ymin) / (ymax - ymin) * (y1 - y0)))
        polygon = [point(k, high[k]) for k in range(100)] + [point(k, low[k]) for k in range(99, -1, -1)]
        d.polygon(polygon, fill="#D9E5F0")
        d.line([point(k, mid[k]) for k in range(100)], fill=colors[value], width=4)
    d.text((155, 1205), "Eje x: evaluaciones de tours cerrados; eje y: EUR. Banda: percentiles 25–75; línea: mediana. Mejor valor acumulado.", fill="#404B55", font=font(17))
    path = FIG_DIR / "tsp_aco_convergence_30_runs.png"
    im.save(path, dpi=(220, 220), optimize=True)
    return path


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_repeat_table_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def make_table(doc, headers, rows, widths):
    table = doc.add_table(rows=1, cols=len(headers))
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "A6A6A6")
        borders.append(element)
    tbl_pr.append(borders)
    set_repeat_table_header(table.rows[0])
    for idx, text in enumerate(headers):
        cell = table.rows[0].cells[idx]
        cell.text = str(text)
        set_cell_shading(cell, "1F4E79")
    for row in rows:
        cells = table.add_row().cells
        for idx, text in enumerate(row):
            cells[idx].text = str(text)
    for row_idx, row in enumerate(table.rows):
        for idx, cell in enumerate(row.cells):
            cell.width = Inches(widths[idx])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for para in cell.paragraphs:
                para.alignment = WD_ALIGN_PARAGRAPH.CENTER if row_idx == 0 else WD_ALIGN_PARAGRAPH.LEFT
                para.paragraph_format.space_after = Pt(1)
                para.paragraph_format.line_spacing = 1.0
                for run in para.runs:
                    run.font.name = "Calibri"
                    run.font.size = Pt(8.5)
                    if row_idx == 0:
                        run.font.bold = True
                        run.font.color.rgb = RGBColor(255, 255, 255)
    for row in table.rows:
        tr_pr = row._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))
    return table._tbl


def add_paragraph(doc, text, style="Normal", bold_lead=None, small=False):
    p = doc.add_paragraph(style=style)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if style == "Normal" else WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_after = Pt(6 if not small else 3)
    p.paragraph_format.line_spacing = 1.08
    if bold_lead and text.startswith(bold_lead):
        p.add_run(bold_lead).bold = True
        p.add_run(text[len(bold_lead):])
    else:
        p.add_run(text)
    if small:
        for r in p.runs:
            r.font.size = Pt(9)
    return p._p


def add_equation(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run(text)
    r.italic = True
    r.font.name = "Cambria Math"
    r.font.size = Pt(11)
    return p._p


def add_caption(doc, label, title, note=None):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(label)
    r.bold = True
    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p2.paragraph_format.space_after = Pt(4)
    p2.add_run(title).italic = True
    nodes = [p._p, p2._p]
    if note:
        nodes.append(add_paragraph(doc, note, small=True))
    return nodes


def add_heading(doc, text, level=1):
    p = doc.add_paragraph(text, style=f"Heading {level}")
    p.paragraph_format.keep_with_next = True
    return p._p


def add_figure(doc, path, width=6.35):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(3)
    p.add_run().add_picture(str(path), width=Inches(width))
    return p._p


def append_nodes_before(body, anchor, nodes):
    index = body.index(anchor)
    for offset, node in enumerate(nodes):
        body.insert(index + offset, node)


def main():
    from informe.tsp_publication import (
        ASSETS, REFERENCES, SUMMARY, content_blocks, load_publication,
        publish_assets, update_blog,
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', type=Path, default=BASE)
    parser.add_argument('--output', type=Path, default=OUT)
    parser.add_argument('--figure-dir', type=Path, default=FIG_DIR)
    parser.add_argument('--blog', action='store_true', help='Actualizar también la Parte 2 del blog')
    args = parser.parse_args()
    model = load_publication()
    manifest = publish_assets(model)
    blocks = content_blocks(model)
    doc = Document(args.template)
    paragraphs = list(doc.paragraphs)
    part2 = next(p for p in paragraphs if p.text.startswith('Parte 2.'))
    common = next(p for p in paragraphs if p.text.startswith('Secciones comunes'))
    body = doc._element.body
    start, stop = body.index(part2._p), body.index(common._p)
    for node in list(body)[start+1:stop]:
        body.remove(node)
    for p in doc.paragraphs:
        if p.text.startswith('Comparamos el descenso'):
            p.text = SUMMARY
        if p.text.startswith('Palabras clave:'):
            p.text = 'Palabras clave: gradiente, metaheurísticas, ACO, algoritmo genético, TSP dirigido, valor de la hora'
        if 'conclusiones generales del trabajo' in p.text:
            p.text = ('Conclusión general. El desempeño depende del problema y del presupuesto. '
                      'En el TSP, ACO obtiene menores costos que GA y GA consume menos CPU; '
                      'NN+2-opt es una referencia competitiva. La recomendación a la referencia '
                      'salarial conserva su optimalidad dentro de las 216 candidatas entre '
                      '0,60931416 y 16,90376645 EUR/h. Los peajes son supuestos experimentales '
                      'aceptados, con verificación oficial pendiente.')
        for old, new in [('9. Uso de inteligencia artificial','16. Uso de inteligencia artificial'),
                         ('10. Cacería de la alucinación','17. Cacería de la alucinación'),
                         ('11. Reproducibilidad','18. Reproducibilidad')]:
            if p.text.startswith(old): p.text = new
    nodes = []
    args.figure_dir.mkdir(parents=True, exist_ok=True)
    widths = {13:[1.45,4.9],14:[1.45,4.9],15:[.64,.55,1.05,1.05,.75,1.05,1.26],
              16:[1.0,.65,1.15,1.65,1.85],17:[2.9,1.35,1.05,1.05],
              18:[1.45,.4,1.5,1.8,1.2],19:[3.7,2.65],20:[1.5,4.85]}
    for b in blocks:
        if b['kind']=='h':
            nodes.append(add_heading(doc,b['text'],b['level']+1))
        elif b['kind']=='p':
            nodes.append(add_paragraph(doc,b['text']))
        elif b['kind']=='eq':
            nodes.append(add_equation(doc,b['text']))
        elif b['kind']=='table':
            captions = add_caption(doc,f"Tabla {b['number']}",b['title'])
            for node in captions:
                from docx.text.paragraph import Paragraph
                Paragraph(node,doc._body).paragraph_format.keep_with_next = True
            nodes.extend(captions)
            nodes.append(make_table(doc,b['headers'],b['rows'],widths[b['number']]))
            nodes.append(add_paragraph(doc,b['note'],small=True))
        elif b['kind']=='figure':
            import shutil
            picture=args.figure_dir/b['file']
            shutil.copyfile(ASSETS/b['file'],picture)
            captions=add_caption(doc,f"Figura {b['number']}",b['title'])
            for node in captions:
                from docx.text.paragraph import Paragraph
                Paragraph(node,doc._body).paragraph_format.keep_with_next=True
            nodes.extend(captions)
            nodes.append(add_figure(doc,picture))
            nodes.append(add_paragraph(doc,b['note'],small=True))
    append_nodes_before(body,common._p,nodes)
    # Fuente APA y enlaces conservados en el apartado común de referencias.
    ref_heading=next(p for p in doc.paragraphs if p.text.strip()=='Referencias')
    anchor=next(p for p in doc.paragraphs if p.text.startswith('Eiben, A. E.'))
    existing=' '.join(p.text for p in doc.paragraphs)
    for title,url in REFERENCES:
        if url in existing:continue
        p=doc.add_paragraph(title+' '+url,style=anchor.style)
        p.alignment=WD_ALIGN_PARAGRAPH.LEFT
        anchor._p.addprevious(p._p)
    for p in list(doc.paragraphs):
        if p.text.startswith('[PENDIENTE: referencias de la Parte 2'):
            p._p.getparent().remove(p._p)
    support=doc.add_paragraph('En esta revisión, Codex apoyó la implementación, ejecución y auditoría de las correcciones TSP y la integración editorial de sus resultados. Los registros conservan las corridas y sus parámetros; no se generaron nuevas adquisiciones externas para publicar esta versión.')
    impact=next((p for p in doc.paragraphs if p.text.startswith('Impacto.')),None)
    (impact._p if impact is not None else ref_heading._p).addprevious(support._p)
    repro = [
        'La Parte 2 se genera desde los resultados locales congelados, sin repetir optimizaciones ni consultar APIs. El informe y el blog comparten la misma fuente de contenido y cifras. Evidencia publicable: docs/assets/tsp_ptv_20261209/evidence.zip; publication_manifest.json y JUnit se acompañan en ese directorio.',
        'python -m informe.build_informe_trabajo1 --blog',
        'python -m experiments.compare_tsp_final_results --verify-only',
        'python -m experiments.analyze_tsp_hour_value_candidates --verify-only',
        'python -m experiments.review_tsp_threshold_refinement --verify-only',
        'python -m pytest -q -p no:cacheprovider tests/test_tsp_threshold_refinement.py tests/test_tsp_hour_value_envelope.py',
    ]
    for text in repro:
        p=doc.add_paragraph(text)
        if text.startswith('python '):
            for run in p.runs:run.font.name='Consolas';run.font.size=Pt(8)
        ref_heading._p.addprevious(p._p)
    settings=doc.settings._element
    # La plantilla histórica tenía barras duplicadas: Word no encontraba entradas.
    for instruction in doc._element.xpath('//w:instrText'):
        if instruction.text and instruction.text.strip().startswith('TOC'):
            instruction.text = ' TOC \\o "1-3" \\h \\z \\u '
    for p in list(doc.paragraphs):
        if p.text.startswith('Si el índice aparece vacío'):
            p._p.getparent().remove(p._p)
    update=settings.find(qn('w:updateFields'))
    if update is None:
        update=OxmlElement('w:updateFields');settings.append(update)
    update.set(qn('w:val'),'true')
    doc.core_properties.title='Del gradiente a las hormigas: optimización numérica, metaheurística y combinatoria'
    doc.core_properties.subject='Trabajo 1: comparación ACO–GA, valor de la hora y recomendación TSP'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    doc.save(args.output)
    if args.blog:update_blog(model,blocks)
    print(json.dumps({'output':str(args.output),'blog_updated':args.blog,'final_runs':180,
        'refinement_runs':120,'candidates':216,'unit_tests':22,
        'route_geometry_count':manifest['route_geometry_count']},ensure_ascii=True))


if __name__ == "__main__":
    main()
