# ruff: noqa: E501
"""Read-only HTML topology prediction viewer for verified FASTA records."""

from __future__ import annotations

import json

from transept import topology_predictions as predictions


def viewer_data(proteins: dict, records: dict) -> dict:
    """Return display-only regions for predictions matching the current FASTA."""
    items = {}
    for key, protein in proteins.items():
        record = records.get(key, {})
        raw = record.get("originalTopology", "")
        if not record.get("sequenceVerified") or not raw:
            continue
        if len(raw) != len(protein["sequence"]):
            continue
        if set(raw) - set("MIOS"):
            continue
        if record.get("sequenceSha256") != protein.get("sha256"):
            continue
        items[key] = {
            "length": len(raw),
            "classification": record.get("classification") or "Unknown",
            "regions": [
                {"kind": kind, "start": start, "end": end}
                for kind, start, end in predictions.runs(raw)
            ],
        }
    return items


def viewer_html(items: dict) -> str:
    """Embed data as escaped JSON, without external network or scripts."""
    payload = json.dumps(items, ensure_ascii=True).replace("<", "\\u003c")
    return HTML.replace("__TOPOLOGY_DATA__", payload)


HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<style>
:root{--ink:#1a2937;--muted:#5d6a78;--line:#dfe7ee;--tm:#0f9685;--inside:#6c84d3;--outside:#e5ad56}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,Segoe UI,Arial,sans-serif;color:var(--ink);background:#f7f9fc}
.wrap{padding:15px}.card{background:white;border:1px solid var(--line);border-radius:12px;padding:17px;margin:0 0 13px}
h2{margin:0 0 5px;font-size:19px}h3{font-size:16px;margin:0 0 10px}.muted{color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.stat{font-size:24px;font-weight:750}
.toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
select{border:1px solid #cbd6e2;border-radius:8px;padding:7px 11px;max-width:100%;background:white}
.legend{display:flex;gap:16px;flex-wrap:wrap;margin:12px 0}.dot{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:5px}
.M{background:var(--tm)}.I{background:var(--inside)}.O{background:var(--outside)}.S{background:#e6c24d}
.map{display:flex;height:43px;width:100%;border:1px solid var(--line);border-radius:7px;overflow:hidden}
.piece{height:100%;min-width:0;cursor:pointer}.piece:hover{filter:brightness(.9)}.piece:focus-visible{outline:2px solid #173e59;outline-offset:-2px}
.axis{display:flex;justify-content:space-between;font-size:12px;color:var(--muted)}.chips{display:flex;gap:7px;flex-wrap:wrap;margin:12px 0}
.chips span{font-size:12px;padding:3px 7px;background:#eef8f5;border:1px solid #c6ddd7;border-radius:7px}
table{border-collapse:collapse;width:100%}th,td{padding:8px;text-align:left;border-bottom:1px solid var(--line)}th{font-size:12px;color:var(--muted)}
@media(max-width:540px){.stats{grid-template-columns:1fr}.card{padding:12px}}
</style></head><body><main class="wrap">
<h2>DeepTMHMM — Prediction Viewer</h2><p class="muted">Topology · Results · Read-only report</p>
<div class="stats"><div class="card"><div class="muted">Proteins</div><div id="nproteins" class="stat"></div></div>
<div class="card"><div class="muted">TM helices</div><div id="nhelices" class="stat"></div></div>
<div class="card"><div class="muted">Proteins with TM</div><div id="ntm" class="stat"></div></div></div>
<section class="card"><div class="toolbar"><h3>Protein topology</h3><label>Protein <select id="protein"></select></label></div>
<div class="legend"><span><i class="dot M"></i>TM helix (M)</span><span><i class="dot I"></i>Inside (I)</span><span><i class="dot O"></i>Outside (O)</span><span><i class="dot S"></i>Signal (S)</span></div>
<p id="caption" class="muted"></p><div id="map" class="map" role="group" aria-label="Topology map"></div>
<div id="axis" class="axis"></div><div id="helices" class="chips"></div><p id="focus" aria-live="polite"></p></section>
<section class="card"><h3>Predicted intervals</h3><table><thead><tr><th>Region</th><th>Start</th><th>End</th><th>Length</th></tr></thead><tbody id="intervals"></tbody></table></section>
<p class="muted">One-based inclusive residue positions. From sequence-verified topology records. Display only; prediction files remain unchanged.</p>
</main><script>
const proteins=__TOPOLOGY_DATA__;
const names={M:'TM helix',I:'Inside',O:'Outside',S:'Signal peptide'};
const keys=Object.keys(proteins),sel=document.getElementById('protein');
for(const k of keys)sel.add(new Option(k,k));
document.getElementById('nproteins').textContent=keys.length;
document.getElementById('nhelices').textContent=keys.reduce((n,k)=>n+proteins[k].regions.filter(r=>r.kind==='M').length,0);
document.getElementById('ntm').textContent=keys.filter(k=>proteins[k].regions.some(r=>r.kind==='M')).length;
function render(){const p=proteins[sel.value],map=document.getElementById('map'),table=document.getElementById('intervals'),chips=document.getElementById('helices'),focus=document.getElementById('focus');
map.replaceChildren();table.replaceChildren();chips.replaceChildren();focus.textContent='';
document.getElementById('caption').textContent=sel.value+' · '+p.length+' residues · '+p.classification;
let tm=0;for(const r of p.regions){const n=r.end-r.start+1,txt=(names[r.kind]||r.kind)+': '+r.start+'–'+r.end+' ('+n+' aa)';
const piece=document.createElement('div');piece.className='piece '+r.kind;piece.style.width=(n/p.length*100)+'%';piece.title=txt;piece.tabIndex=0;piece.setAttribute('role','button');piece.setAttribute('aria-label',txt);
const show=()=>{focus.textContent=txt};piece.addEventListener('click',show);piece.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show()}});map.appendChild(piece);
const tr=document.createElement('tr');for(const value of [names[r.kind]||r.kind,r.start,r.end,n]){const td=document.createElement('td');td.textContent=value;tr.appendChild(td)}table.appendChild(tr);
if(r.kind==='M'){tm++;const c=document.createElement('span');c.textContent='TM'+tm+': '+r.start+'–'+r.end;chips.appendChild(c)}}
document.getElementById('axis').textContent='';const a=document.getElementById('axis');for(const value of ['Residue 1','Residue '+p.length]){const s=document.createElement('span');s.textContent=value;a.appendChild(s)}}
sel.addEventListener('change',render);if(keys.length)render();
</script></body></html>'''
