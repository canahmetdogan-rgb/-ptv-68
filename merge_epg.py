#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import gzip, re, unicodedata
from pathlib import Path
import xml.etree.ElementTree as ET
from collections import defaultdict

SOURCES = [
    "dsmart.xml",
    "tvplus.xml",
    "tivibu.xml",
    "turksat.xml",
    "showmax.xml",
    "kozatv.xml",
    "openepg.xml",
]

def norm(name):
    n = (name or "").upper()
    for a, b in [("İ","I"),("Ğ","G"),("Ü","U"),("Ş","S"),("Ö","O"),("Ç","C")]:
        n = n.replace(a, b)
    n = unicodedata.normalize("NFKD", n)
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = re.sub(r"\b(HD|SD|FHD|4K)\b", "", n)
    return re.sub(r"[^A-Z0-9]", "", n)

def slug(name):
    return norm(name).lower() or "channel"

def text(el):
    return "".join(el.itertext()).strip() if el is not None else ""

# norm -> {name, sources: {dosya: [programlar]}}
data = {}

for src in SOURCES:
    p = Path(src)
    if not p.exists():
        print(f"ATLANDI yok: {src}")
        continue
    try:
        root = ET.parse(p).getroot()
    except Exception as e:
        print(f"ATLANDI bozuk: {src} {e}")
        continue

    id_to_norm = {}
    for ch in root.findall("channel"):
        old_id = ch.get("id")
        name = text(ch.find("display-name")) or old_id
        key = norm(name)
        if not old_id or not key:
            continue
        id_to_norm[old_id] = key
        if key not in data:
            data[key] = {"name": name, "sources": defaultdict(list)}
        # Uzun / düzgün ismi koru: "Kanal D" > "KANALD"
        if len(name) > len(data[key]["name"]):
            data[key]["name"] = name
        if src not in data[key]["sources"]:
            data[key]["sources"][src] = []

    for pr in root.findall("programme"):
        key = id_to_norm.get(pr.get("channel"))
        if not key:
            continue
        start, stop = pr.get("start"), pr.get("stop")
        title = text(pr.find("title"))
        if not start or not stop or not title:
            continue
        data[key]["sources"][src].append({
            "start": start, "stop": stop, "title": title,
            "desc": text(pr.find("desc")),
            "sub": text(pr.find("sub-title")),
            "cats": [text(c) for c in pr.findall("category") if text(c)],
        })
    print(f"{src} okundu")

if not data:
    raise SystemExit("HATA: hic kaynak okunamadi, eski epg.xml korundu")

# Her kanal icin en buyuk kaynagi sec, esitlikte SOURCES sirasi kazanir
selected = {}
for key, ch in data.items():
    best_src, best_progs = None, []
    for src in SOURCES:
        progs = ch["sources"].get(src, [])
        # Ayni saat tekrarini temizle
        uniq = {(x["start"], x["stop"], x["title"]): x for x in progs}
        progs = sorted(uniq.values(), key=lambda x: x["start"])
        if len(progs) > len(best_progs):
            best_src, best_progs = src, progs
    selected[key] = {
        "name": ch["name"],
        "id": slug(ch["name"]),
        "source": best_src or "-",
        "programs": best_progs,
        "all_sources": {s: len(v) for s, v in ch["sources"].items()},
    }

# tvg-id cakismasi
seen = {}
for key in sorted(selected):
    base, i = selected[key]["id"], 2
    while base in seen and seen[base] != key:
        base = f"{selected[key]['id']}_{i}"; i += 1
    selected[key]["id"] = base
    seen[base] = key

ordered = sorted(selected.values(), key=lambda x: x["name"].casefold())
total = sum(len(x["programs"]) for x in ordered)
if total == 0:
    raise SystemExit("HATA: hic program yok, eski epg.xml korundu")

# epg.xml
tv = ET.Element("tv", {"generator-info-name": "MIRTI68 EPG"})
for ch in ordered:
    el = ET.SubElement(tv, "channel", {"id": ch["id"]})
    ET.SubElement(el, "display-name", {"lang": "tr"}).text = ch["name"]

for ch in ordered:
    for pr in ch["programs"]:
        el = ET.SubElement(tv, "programme", {
            "start": pr["start"], "stop": pr["stop"], "channel": ch["id"]})
        ET.SubElement(el, "title", {"lang": "tr"}).text = pr["title"]
        if pr["sub"]:
            ET.SubElement(el, "sub-title", {"lang": "tr"}).text = pr["sub"]
        if pr["desc"]:
            ET.SubElement(el, "desc", {"lang": "tr"}).text = pr["desc"]
        for c in pr["cats"]:
            ET.SubElement(el, "category", {"lang": "tr"}).text = c

tree = ET.ElementTree(tv)
ET.indent(tree, space="  ")
tree.write("epg.xml", encoding="utf-8", xml_declaration=True)
with open("epg.xml", "rb") as f, gzip.open("epg.xml.gz", "wb", compresslevel=9) as g:
    g.write(f.read())

# kanal_listesi.txt
with open("kanal_listesi.txt", "w", encoding="utf-8") as f:
    f.write(f"TOPLAM KANAL: {len(ordered)} | TOPLAM PROGRAM: {total}\n")
    f.write("=" * 90 + "\n")
    for i, ch in enumerate(ordered, 1):
        diger = ", ".join(f"{s}:{n}" for s, n in ch["all_sources"].items())
        f.write(f"{i:4} | {ch['name']} | tvg-id={ch['id']} | "
                f"secilen={ch['source']} ({len(ch['programs'])} program) | {diger}\n")

# tvg_id_listesi.txt
with open("tvg_id_listesi.txt", "w", encoding="utf-8") as f:
    for ch in ordered:
        f.write(f"{ch['name']}={ch['id']}\n")

bos = [c["name"] for c in ordered if not c["programs"]]
print(f"\nTAMAM: {len(ordered)} kanal, {total} program")
print("Dosyalar: epg.xml, epg.xml.gz, kanal_listesi.txt, tvg_id_listesi.txt")
if bos:
    print(f"UYARI programsiz kanal ({len(bos)}): {', '.join(bos)}")
