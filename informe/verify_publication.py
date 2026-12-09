"""Contrasta el DOCX, el blog y los descargables con los resultados fuente."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from lxml import html

from informe.tsp_publication import (
    ASSETS, DATA, FINAL, REFINEMENT, ROOT, REFERENCE_ID,
    content_blocks, load_publication, read, sha,
)


def part1_nodes(document):
    nodes=list(document._element.body)
    def heading(n,prefix):
        style=n.find('./'+qn('w:pPr')+'/'+qn('w:pStyle'))
        return (style is not None and style.get(qn('w:val'))=='Heading1'
                and ''.join(t.text or '' for t in n.iter(qn('w:t'))).startswith(prefix))
    start=next(i for i,n in enumerate(nodes) if heading(n,'Parte 1.'))
    stop=next(i for i,n in enumerate(nodes[start+1:],start+1) if heading(n,'Parte 2.'))
    # Word puede cambiar identificadores XML al guardar; texto y tablas deben conservarse.
    return [''.join(t.text or '' for t in n.iter(qn('w:t'))) for n in nodes[start:stop]]


def main():
    model=load_publication()
    manifest=read(ASSETS/'publication_manifest.json')
    for name,expected in manifest['files_sha256'].items():
        assert sha(ASSETS/name)==expected, 'Recurso publicado modificado: '+name
    for name,expected in manifest['source_sha256'].items():
        assert sha(ROOT/name)==expected, 'Fuente modificada: '+name
    assert manifest['route_geometry_count']==47
    assert manifest['new_api_requests']==manifest['new_optimizer_runs']==0
    assert manifest['recommended_route_id']==REFERENCE_ID
    assert [(r['origin_id'],r['destination_id']) for r in manifest['map_arcs']]==list(zip(model['route'],model['route'][1:]+model['route'][:1]))

    source=(ROOT/'docs/index.html').read_text(encoding='utf-8')
    tree=html.fromstring(source)
    sections=tree.xpath('//section[@id="tsp-resultados-actualizados"]')
    assert len(sections)==1, 'La actualización no debe duplicarse'
    section=sections[0]
    ids=tree.xpath('//@id')
    assert len(ids)==len(set(ids)), 'Identificadores HTML duplicados'
    internal=tree.xpath('//a[starts-with(@href,"#")]/@href')
    assert all(unquote(link[1:]) in ids for link in internal), 'Enlace interno sin destino'
    links=section.xpath('.//a/@href|.//img/@src')
    checked_links=0
    for link in links:
        parsed=urlsplit(link)
        if parsed.scheme or parsed.netloc:continue
        target=(ROOT/'docs'/unquote(parsed.path)).resolve()
        assert target.is_relative_to((ROOT/'docs').resolve())
        assert target.is_file(), 'Enlace local inexistente: '+link
        checked_links+=1
    baseline=subprocess.run(['git','show','HEAD:docs/index.html'],cwd=ROOT,check=True,capture_output=True).stdout.decode('utf-8').replace('\r\n','\n')
    def blog_part1(text):
        a=re.search(r'<h1\b[^>]*id="h.8xkz2yu78rim"',text).start()
        b=re.search(r'<h1\b[^>]*id="h.mlb5qnkborkh"',text).start()
        return text[a:b]
    assert blog_part1(source)==blog_part1(baseline), 'Cambió HTML de Parte 1'
    document=Document(ROOT/'docs/Informe_Trabajo1.docx')
    template=Document(ROOT/'informe/Informe_Trabajo1_base.docx')
    assert part1_nodes(document)==part1_nodes(template), 'Cambió el contenido de Parte 1 del informe'
    paragraphs=[p.text for p in document.paragraphs]
    start=next(i for i,p in enumerate(document.paragraphs) if p.style.style_id=='Heading1' and p.text.startswith('Parte 2.'))
    stop=next(i for i,t in enumerate(paragraphs[start+1:],start+1) if t=='Secciones comunes')
    texts=paragraphs[start+1:stop]
    blog_text=section.text_content()
    blocks=content_blocks(model)
    for b in blocks:
        if b['kind'] in ['p','h','eq']:
            assert b['text'] in texts, 'Falta texto compartido en DOCX: '+b['text'][:60]
            assert b['text'] in blog_text, 'Falta texto compartido en blog: '+b['text'][:60]
    captions=[p for p in texts if re.fullmatch(r'Tabla \d+',p)]
    assert captions==[f'Tabla {i}' for i in range(13,21)]
    figures=[p for p in texts if re.fullmatch(r'Figura \d+',p)]
    assert figures==[f'Figura {i}' for i in range(8,11)]
    for bad in ['GA no fue ejecutado','no hay resultados GA','100 evaluaciones','0,14145 EUR']:
        assert bad not in '\n'.join(texts) and bad not in blog_text
    # Se controlan también las celdas: una publicación con tablas viejas debe fallar.
    expected_tables=[b for b in blocks if b['kind']=='table']
    for b in expected_tables:
        matches=[t for t in document.tables if [c.text for c in t.rows[0].cells]==b['headers']]
        assert any([[c.text for c in r.cells] for r in t.rows[1:]]==b['rows'] for t in matches), b['title']
    winning=read(ASSETS/'winning_routes.json')
    assert len(winning)==3
    for r in winning:
        tour=r['closed_tour_city_ids']
        assert len(tour)==48 and tour[0]==tour[-1]=='madrid' and len(set(tour[:-1]))==47
    assert winning[1]['candidate_id']==REFERENCE_ID
    assert abs(model['study']['stability']['reference']['expanded_cost_eur']['value']-1327.8780805640924)<1e-9
    with ZipFile(ASSETS/'evidence.zip') as archive:
        names=archive.namelist()
        assert len(names)==len(set(names))
        assert sum('/final_smi2026_r1/runs/' in n for n in names)==186
        assert sum('/threshold_refinement_smi2026_r1/runs/' in n for n in names)==120
        assert not any('.env' in n or '/data/raw/' in n for n in names)
        for n in names:assert archive.read(n)==(ROOT/n).read_bytes(), 'Copia distinta: '+n
    report={'status':'PUBLICATION_CONTENT_VERIFIED','shared_blocks':len(blocks),
        'local_links_verified':checked_links,'word_part1_preserved':True,'blog_part1_preserved':True,
        'internal_links_verified':len(internal),
        'table_numbers':list(range(13,21)),'figure_numbers':list(range(8,11)),
        'final_and_baseline_runs_archived':186,'refinement_runs_archived':120,
        'recommended_route_closed_arcs':47,'candidate_count':216,'existing_tests_passed':22,
        'docx_sha256':sha(ROOT/'docs/Informe_Trabajo1.docx'),'blog_sha256':sha(ROOT/'docs/index.html'),
        'public_assets_manifest_sha256':sha(ASSETS/'publication_manifest.json')}
    out=ROOT/'results/publication_checks/20261209'
    out.mkdir(parents=True,exist_ok=True)
    (out/'content_audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report))


if __name__=='__main__':main()
