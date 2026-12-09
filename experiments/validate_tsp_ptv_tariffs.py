"""Contraste tarifario offline, separado de las respuestas PTV y las matrices.

Preserva los 94 identificadores del inventario y enlaza todos sus recorridos.
Una coincidencia de importe NO certifica la aplicación ni el precio del viaje.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sqlite3

from src.tsp.etl.ptv_collection import atomic_json, digest, load_json

ROOT = Path("data/raw/ptv_routes/spain_access_revision_20261209_r1")
ORIGINAL = Path("data/raw/ptv_routes/spain_20261209")
REFERENCE = Path("data/reference/ap9_validation_2026.json")
OUTPUT = Path("data/raw/tolls/validation_2026")
IDENTITY = ("country_code", "section", "system", "operator", "tariff_version",
            "tariff_valid_from", "profile", "costs")


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def file_hash(path):
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def compare_case(case, reference, departure_time):
    result = deepcopy(case)
    result.update(official_gross_eur=None, provider_net_eur=None,
                  reconstructed_gross_eur=None, difference_eur=None,
                  price_status="PENDING_OFFICIAL_TARIFF",
                  application_status="PENDING_ROUTE_AND_ACCESS_CONFIRMATION",
                  whole_journey_verified=False, approved_override_eur=None)
    if case["system"] != "AUDASA":
        return result
    fare = next((f for f in reference["fares"] if case["section"] in
                 [" - ".join(f["ptv_endpoints"]), " - ".join(reversed(f["ptv_endpoints"]))]), None)
    if fare is None:
        raise ValueError(f"Sección AUDASA no emparejada: {case['section']}")
    costs = case["costs"]
    compatible = (case["country_code"] == "ES" and case["profile"] == reference["profile"]
                  and reference["vehicle_category"] == "ligero"
                  and reference["tax_basis"] == "INCLUDING_VAT"
                  and Decimal(reference["vat_rate"]) == Decimal("0.21")
                  and reference["payment_method"] == "CREDIT_CARD"
                  and reference["discounts"] == "NONE_ORDINARY_ONE_WAY"
                  and len(costs) == 1 and costs[0].get("currency") == "EUR"
                  and "CREDIT_CARD" in costs[0].get("paymentMethods", [])
                  and not costs[0].get("etcSubscriptions")
                  and reference["valid_from"] <= departure_time[:10] <= reference["valid_until"]
                  and case["tariff_valid_from"][:10] == reference["valid_from"]
                  and case["tariff_version"] == "2026-01 rate")
    if not compatible:
        raise ValueError("Fecha, perfil, tarifa, moneda o condición de pago incompatible con AP-9 ordinaria")
    net = Decimal(str(costs[0]["price"]))
    if not net.is_finite() or net < 0 or net != money(net):
        raise ValueError("Base neta no compatible con el contraste a céntimos")
    official = money(fare["gross_eur"])
    gross = money(net * (1 + Decimal(reference["vat_rate"])))
    # Sin tolerancia arbitraria: el céntimo debe explicarse exactamente por el neto redondeado.
    status = ("GROSS_MATCH" if gross == official else
              "NET_ROUNDING_COMPATIBLE" if money(official / (1 + Decimal(reference["vat_rate"]))) == net
              else "PRICE_MISMATCH")
    result.update(provider_net_eur=str(net), reconstructed_gross_eur=str(gross),
                  official_gross_eur=str(official), difference_eur=str(gross - official),
                  official_source=reference["source_url"], source_page=fare["source_page"],
                  source_pdf_sha256=reference["source_sha256"], tariff_id=fare["tariff_id"],
                  official_row=fare["official_row"], price_status=status,
                  validation_status="SECTION_AMOUNT_REVIEWED_ROUTE_PENDING",
                  application_status=("CONDITIONAL_SANTIAGO_THROUGH_JOURNEY_REVIEW" if fare["conditional_santiago"]
                                      else "PENDING_ROUTE_AND_ACCESS_CONFIRMATION"))
    return result


def snapshot(paths):
    return {str(p): file_hash(p) for p in paths}


def prepare(root, original, reference_path, output):
    reference = load_json(reference_path)
    source_pdf = Path(reference["source_local_path"])
    if file_hash(source_pdf) != reference["source_sha256"]:
        raise ValueError("El PDF oficial no coincide con la copia revisada")
    # Comprobar los sellos existentes ANTES de generar cualquier salida.
    protected = [reference_path, source_pdf]
    for collection in (original, root):
        seal = load_json(collection / "acquisition_snapshot.json")
        for name, expected in seal["sha256"].items():
            path = collection / name
            if file_hash(path) != expected:
                raise ValueError(f"Fuente modificada desde la adquisición: {path}")
            protected.append(path)
        protected.append(collection / "acquisition_snapshot.json")
    for parent in (root, original, source_pdf.parent, reference_path.parent):
        if output.resolve().is_relative_to(parent.resolve()):
            raise ValueError("La revisión debe guardarse separada de las fuentes")
    before = snapshot(protected)
    plan = load_json(root / "manifest.json")
    inventory = load_json(root / "validation_queue.json")["tariff_sections"]
    cases = {c["case_id"]: compare_case(c, reference, plan["departure_time"]) for c in inventory}
    if len(cases) != len(inventory) or any(digest({k: c[k] for k in IDENTITY}) != cid for cid, c in cases.items()):
        raise ValueError("Identificadores tarifarios duplicados o alterados")
    occurrences = defaultdict(list)
    route_reviews = []
    db = sqlite3.connect((root / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        for row in db.execute("SELECT request_id, ordinal, response_sha256, normalized_json FROM routes ORDER BY ordinal"):
            normalized = json.loads(row["normalized_json"])
            route = plan["routes"][row["ordinal"]]
            linked = []
            for index, section in enumerate(normalized["toll_sections"]):
                system = normalized["toll_systems"][section["tollSystemIndex"]]
                identity = dict(country_code=section.get("countryCode"), section=section.get("displayName"),
                                system=system.get("name"), operator=system.get("operatorName"),
                                tariff_version=system.get("tariffVersion"), tariff_valid_from=system.get("tariffVersionValidFrom"),
                                profile=plan["profile"], costs=section["costs"])
                cid = digest(identity)
                if cid not in cases:
                    raise ValueError("La base contiene una tarifa que no figura en el inventario")
                occurrences[cid].append({"request_id": row["request_id"], "origin_id": route["origin_id"],
                    "destination_id": route["destination_id"], "section_index": index,
                    "response_sha256": row["response_sha256"]})
                if system.get("name") == "AUDASA":
                    linked.append(cid)
            if linked:
                prices = [cases[cid] for cid in linked]
                route_reviews.append({"request_id": row["request_id"], "origin_id": route["origin_id"],
                    "destination_id": route["destination_id"], "response_sha256": row["response_sha256"],
                    "provider_total_net_eur": normalized["toll_excl_vat_eur"],
                    "provider_total_gross_estimate_eur": normalized["toll_incl_vat_eur"],
                    "ap9_case_ids": linked,
                    "official_ap9_rows_sum_eur": str(money(sum(Decimal(c["official_gross_eur"]) for c in prices))),
                    "rows_sum_is_certified_journey_fare": False,
                    "includes_santiago_internal_section": any(c["tariff_id"] == "santiago_santiago" for c in prices),
                    "official_whole_journey_eur": None, "status": "PENDING_WHOLE_JOURNEY_CONFIRMATION"})
    finally:
        db.close()
    for cid, case in cases.items():
        case["occurrences"] = occurrences[cid]
        if len(occurrences[cid]) != case["route_count"]:
            raise ValueError(f"Cobertura del caso {cid} incompatible con el inventario")
    after = snapshot(protected)
    if before != after:
        raise ValueError("Una fuente cambió durante el contraste; no se publicará la revisión")
    summary = dict(case_count=len(cases), system_count=len({c["system"] for c in cases.values()}),
                   ap9_case_count=sum(c["system"] == "AUDASA" for c in cases.values()),
                   price_status_counts=dict(Counter(c["price_status"] for c in cases.values())),
                   ap9_routes=len(route_reviews),
                   ap9_routes_with_santiago=sum(r["includes_santiago_internal_section"] for r in route_reviews),
                   original_sources_unchanged=True, new_ptv_requests=0, economic_matrix_updated=False,
                   official_whole_journeys_certified=0)
    result = {"schema_version": 1, "review_date_local": reference["review_date_local"],
              "collection": str(root), "reference": str(reference_path), "departure_time": plan["departure_time"],
              "assumptions": {k: reference[k] for k in ["vehicle_category", "profile", "tax_basis", "payment_method", "discounts"]},
              "summary": summary, "source_sha256_before": before, "source_sha256_after": after,
              "legal_review": {k: reference[k] for k in ["legal_source_url", "legal_locator", "legal_interpretation", "mapping_scope", "operator_calculator_status"]},
              "system_worklist": [{"system": name, "case_count": len(group),
                  "pending_official_amounts": sum(c["price_status"] == "PENDING_OFFICIAL_TARIFF" for c in group),
                  "whole_journey_validation_pending": True}
                  for name in sorted({c["system"] for c in cases.values()})
                  for group in [[c for c in cases.values() if c["system"] == name]]],
              "cases": sorted(cases.values(), key=lambda c: (c["system"] != "AUDASA", -c["route_count"], c["case_id"]))}
    output.mkdir(parents=True, exist_ok=True)
    atomic_json(output / "tariff_registry.json", result)
    atomic_json(output / "ap9_route_review.json", {"summary": summary, "routes": route_reviews})
    render_html(result, route_reviews, output / "tariff_review.html", reference)
    return summary


def render_html(result, routes, path, reference):
    def td(value):
        return f"<td>{escape(str(value if value is not None else 'Pendiente'))}</td>"
    rows = []
    for c in result["cases"]:
        values = [c["case_id"][:12], c["system"], c["section"], c["route_count"], c["provider_net_eur"],
                  c["reconstructed_gross_eur"], c["official_gross_eur"], c["price_status"], c["application_status"]]
        source = (f'<a href="{escape(c["official_source"])}#page={c["source_page"]}">PDF p. {c["source_page"]}</a>'
                  if c["official_source"] else "Pendiente")
        rows.append('<tr>' + ''.join(map(td, values)) + f'<td>{source}</td></tr>')
    example = next((r for r in routes if r["origin_id"] == "a_coruna" and r["destination_id"] == "pontevedra"), None)
    example_text = (f"PTV conserva {example['provider_total_gross_estimate_eur']} € con IVA estimado. "
                    "Sus tres bloques coinciden con 8,80 + 4,55 + 7,55 = 20,90 €. "
                    "La suma alternativa de 16,35 € omite Santiago–Santiago; ninguna de estas sumas se certifica "
                    "como cobro del recorrido completo sin comprobar su aplicación y accesos.") if example else "Caso no presente."
    s = result["summary"]
    path.write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Contraste tarifario PTV 2026</title>
<style>body{{font:16px/1.5 system-ui;margin:35px;color:#203343}}table{{border-collapse:collapse;font-size:13px;width:100%}}td,th{{padding:9px;border-bottom:1px solid #ccc;text-align:left;vertical-align:top}}input{{font:inherit;padding:10px;width:min(600px,90%)}}.scroll{{overflow:auto}}.notice{{padding:16px;background:#fff1d4}}</style>
<h1>Contraste de los {s['case_count']} casos tarifarios</h1>
<p>Consulta documental: {escape(result['review_date_local'])}. Viaje: {escape(result['departure_time'])}.
Turismo ligero, tarjeta ordinaria, sin descuentos de recurrencia ni Vía-T.</p>
<p>{s['ap9_case_count']} variantes AP-9:
{s['price_status_counts'].get('GROSS_MATCH', 0)} coincidencias del bruto y
{s['price_status_counts'].get('NET_ROUNDING_COMPATIBLE', 0)} compatibles con redondeo del neto.
Otros {s['price_status_counts'].get('PENDING_OFFICIAL_TARIFF', 0)} casos pendientes.
Se enlazan todos los recorridos, no solo las tres muestras del inventario.</p>
<p class="notice">La coincidencia de una fila tarifaria no certifica el viaje completo. No se han sustituido precios,
respuestas ni geometrías. Cero consultas nuevas a PTV; fuentes preservadas mediante SHA-256.</p>
<h2>A Coruña–Pontevedra</h2><p>{escape(example_text)}</p>
<p>{escape(reference['legal_interpretation'])} <a href="{reference['legal_source_url']}">BOE: apartado Quinto</a>.</p>
<p>La calculadora oficial no pudo consultarse por fallo de conexión. Los alias Norte/Sur son emparejamientos
explícitos para comparar filas; su aplicación al viaje permanece pendiente.</p>
<h2>Cola de revisión</h2><p>Hay {s['ap9_routes']} rutas con AP-9; {s['ap9_routes_with_santiago']} incluyen el bloque Santiago–Santiago.
Prioridad: confirmar estos viajes completos; revisar el redondeo de Macenda; continuar por los otros sistemas,
las 18 rutas con Portugal y los ceros. Una ruta puede usar varios casos: no sumar sus coberturas como rutas únicas.</p>
<p><a href="tariff_registry.json">Registro completo con hashes y ocurrencias</a> ·
<a href="ap9_route_review.json">Revisión de viajes AP-9</a> ·
<a href="{reference['operator_tariff_url']}">Tarifario AUDASA</a> ·
<a href="{reference['operator_calculator_url']}">Calculadora AUDASA</a></p>
<label>Filtrar por tramo, sistema o estado <input id="filter" type="search"></label><div class="scroll">
<table><thead><tr>{''.join('<th>'+v+'</th>' for v in ['Caso','Sistema','Sección','Rutas','PTV neto €','Bruto reconstruido €','Fila oficial €','Importe','Aplicación','Fuente'])}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<script>document.getElementById('filter').addEventListener('input',e=>{{for(const row of document.querySelectorAll('tbody tr'))row.hidden=!row.textContent.toLocaleLowerCase('es').includes(e.target.value.toLocaleLowerCase('es'));}});</script></html>''', encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", type=Path, default=ROOT)
    parser.add_argument("--original", type=Path, default=ORIGINAL)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    print(json.dumps(prepare(args.collection, args.original, args.reference, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
