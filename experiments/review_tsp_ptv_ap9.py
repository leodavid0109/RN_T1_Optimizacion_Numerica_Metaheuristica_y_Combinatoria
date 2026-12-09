"""Contraste offline del primer piloto AP-9; no consulta proveedores.

La referencia del recorrido estándar se deriva de dos bloques oficiales.
No equivale a una confirmación del operador sobre los accesos de la geometría.
"""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
from html import escape
import json
from pathlib import Path

REFERENCE = Path("data/reference/ap9_tariff_check_2026.csv")
MAPPING = {
    "A Coruña/A Barcala - Sigüeiro": "coruna_sigueiro",
    "Sigüeiro - Santiago Norte": "sigueiro_santiago",
    "Santiago Norte - Santiago Sur": "santiago_santiago",
    "Santiago Sur - Pontevedra Norte": "santiago_pontevedra",
}


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def review(inspection: dict, tariffs: dict) -> dict:
    sections = inspection.get("toll_sections", [])
    if len(sections) != len(MAPPING) or {s.get("displayName") for s in sections} != set(MAPPING):
        raise ValueError("el desglose difiere del caso AP-9 revisado; requiere otro emparejamiento")
    rows = []
    for section in sections:
        # La primera tarifa es la usada por PTV en el total. No sumar opciones alternativas.
        cost = section["costs"][0]
        if cost.get("currency") != "EUR":
            raise ValueError("el contraste AP-9 requiere precios en EUR")
        reference = tariffs[MAPPING[section["displayName"]]]
        if reference["tax_basis"] != "INCLUDING_VAT" or reference["vehicle_category"] != "ligero":
            raise ValueError("base fiscal o categoría de referencia incompatible")
        gross = money(Decimal(str(cost["price"])) * Decimal("1.21"))
        rows.append({"section": section["displayName"], "provider_net_eur": str(money(cost["price"])),
                     "provider_gross_eur": str(gross), "official_partial_fare_eur": reference["amount_eur"],
                     "partial_fare_matches": gross == money(reference["amount_eur"])})
    net = Decimal(str(inspection["provider_total_excl_vat_eur"]))
    gross = money(net * Decimal("1.21"))
    standard = money(Decimal(tariffs["coruna_santiago"]["amount_eur"])
                     + Decimal(tariffs["santiago_pontevedra"]["amount_eur"]))
    difference = gross - standard
    status = ("DISCREPANCY_REQUIRES_ROUTE_TARIFF_CONFIRMATION" if abs(difference) > Decimal("0.10")
              else "REFERENCE_MATCH_PENDING_ACCESS_VERIFICATION")
    return {"status": status,
            "provider_net_eur": str(money(net)), "provider_gross_eur": str(gross),
            "standard_journey_reference_gross_eur": str(standard),
            "reference_derivation": "A Coruña/A Barcala-Santiago + Santiago-Pontevedra",
            "reference_is_direct_full_journey_row": False,
            "difference_vs_standard_reference_eur": str(difference),
            "difference_vs_standard_reference_percent": str(money(difference / standard * 100)),
            "rows": rows, "official_source": tariffs["coruna_santiago"]["source_url"], "official_source_page": 1,
            "source_pdf_sha256": "db30ec2a1d61f226d22354663e6d0408693e3a9994f4a310578ca70b441be006",
            "secondary_full_journey_check": "https://www.elidealgallego.com/a-coruna/2026-01-02/cuanto-cuesta-la-autopista-entre-a-coruna-y-vigo-827871.html",
            "operator_full_journey_confirmation": None, "exact_ors_accesses_verified": False,
            "ready_to_expand_pilot": False,
            "notes": ["Partial-fare matches do not validate their sum for a through journey.",
                      "The discrepancy is compatible with a tariff aggregation issue; provider cause remains unconfirmed.",
                      "Keep the original provider answer and original ORS geometry unchanged."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-dir", type=Path, default=Path("data/raw/ptv_toll_pilot/ap9_prueba_1"))
    args = parser.parse_args(argv)
    inspection = json.loads((args.pilot_dir / "inspection.json").read_text(encoding="utf-8"))
    with REFERENCE.open(encoding="utf-8", newline="") as stream:
        tariffs = {row["tariff_id"]: row for row in csv.DictReader(stream)}
    result = review(inspection, tariffs)
    output = args.pilot_dir / "official_review"
    output.mkdir(exist_ok=True)
    (output / "tariff_comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rows = "".join("<tr>" + "".join(f"<td>{escape(str(row[key]))}</td>" for key in
                   ["section", "provider_net_eur", "provider_gross_eur", "official_partial_fare_eur"])
                   + "</tr>" for row in result["rows"])
    html = f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Revisión AP-9</title>
<style>body{{font:17px/1.5 system-ui;max-width:1000px;margin:40px auto;padding:0 24px;color:#172b3a}}td,th{{padding:10px;border-bottom:1px solid #ddd;text-align:left}}table{{border-collapse:collapse}}strong{{color:#9c381f}}</style>
<h1>Contraste AP-9: A Coruña-Pontevedra</h1>
<p><strong>Discrepancia pendiente de resolver. No ampliar el piloto todavía.</strong></p>
<p>PTV: {result['provider_net_eur']} EUR sin IVA; {result['provider_gross_eur']} EUR al aplicar 21 %.
Referencia del trayecto estándar: {result['standard_journey_reference_gross_eur']} EUR con IVA.
Diferencia: {result['difference_vs_standard_reference_eur']} EUR ({result['difference_vs_standard_reference_percent']} %).</p>
<table><tr><th>Sección PTV</th><th>PTV sin IVA</th><th>PTV con IVA</th><th>Tarifa parcial oficial</th></tr>{rows}</table>
<p>Las cuatro tarifas parciales coinciden individualmente con filas publicadas. Eso no valida sumarlas
como precio del recorrido completo. A Coruña-Santiago figura con 8,80 EUR y Santiago-Pontevedra con
7,55 EUR. Su suma de 16,35 EUR es una referencia derivada, corroborada para el trayecto completo
por prensa; no una fila directa del PDF ni una respuesta de la calculadora del operador.</p>
<p>El exceso se descompone en 1,40 EUR al dividir A Coruña-Santiago en Sigüeiro y 4,55 EUR
por añadir Santiago-Santiago. Es una explicación aritmética, pendiente de confirmar las reglas
del operador y su aplicación a los accesos exactos del trazado.</p>
<p>PTV identifica entrada A Coruña/A Barcala y salida Pontevedra Norte. Para cerrar el caso se requiere
confirmación de AUDASA de la tarifa total para turismo sin remolque, el 09-12-2026 a las 10:00 (+01:00),
tarjeta ordinaria, viaje solo de ida y sin descuentos de Vía-T/recurrencia, permaneciendo en la AP-9.</p>
<p><a href="{escape(result['official_source'])}">Tarifario oficial del Ministerio</a> ·
<a href="ministerio_ap9_2026.pdf">Copia local</a> ·
<a href="{escape(result['secondary_full_journey_check'])}">Comprobación del trayecto completo en prensa</a> ·
<a href="https://www.audasa.es/contacto/">Contacto oficial AUDASA</a></p>
<h2>Geometrías</h2><p>Se enviaron 1.708 puntos ORS, no solo extremos. Map Matching devolvió un trazado
ajustado y Routing devolvió su polyline de 1.342 puntos junto con los peajes. El original está intacto.</p>
<img src="../comparison.png" alt="Comparación entre el trazado ORS y el devuelto por PTV" style="max-width:100%">
<p>Equivalencia y cobertura tarifaria todavía pendientes. Ninguna matriz fue actualizada.</p></html>'''
    (output / "tariff_comparison.html").write_text(html, encoding="utf-8")
    print(json.dumps({k: result[k] for k in ["status", "provider_gross_eur", "standard_journey_reference_gross_eur",
                                          "difference_vs_standard_reference_eur", "ready_to_expand_pilot"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
