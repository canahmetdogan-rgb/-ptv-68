#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import gzip, os, re, unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup

IST = ZoneInfo("Europe/Istanbul")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
DATA = {}

def norm(name):
    n = (name or "").upper()
    for a,b in [("İ","I"),("Ğ","G"),("Ü","U"),("Ş","S"),("Ö","O"),("Ç","C")]:
        n = n.replace(a,b)
    n = unicodedata.normalize("NFKD", n)
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = re.sub(r"\b(HD|SD|FHD|4K)\b", "", n)
    return re.sub(r"[^A-Z0-9]", "", n)

def slug(name): return norm(name).lower() or "channel"
def xt(dt): return dt.strftime("%Y%m%d%H%M%S %z")
def clean(s): return re.sub(r"\s+", " ", str(s or "")).strip()

def add(source, name, programs):
    name = clean(name); key = norm(name)
    if not key: return
    if key not in DATA:
        DATA[key] = {"name": name, "sources": defaultdict(list)}
    if len(name) > len(DATA[key]["name"]):
        DATA[key]["name"] = name
    if source not in DATA[key]["sources"]:
        DATA[key]["sources"][source] = []
    DATA[key]["sources"][source].extend(programs)

def prog(start, stop, title, desc="", sub="", cats=None):
    return {"start": start, "stop": stop, "title": clean(title),
            "desc": clean(desc), "sub": clean(sub), "cats": cats or []}

# ---------------- D-SMART ----------------
def fetch_dsmart():
    key = os.environ.get("DS_MART_API_KEY")
    if not key: raise RuntimeError("DS_MART_API_KEY yok")
    channels = [
        ("Movie Smart Classic",246150),("Movie Smart Türk",246147),("Sport Smart",246003),
        ("Sport Smart 2",246171),("Çocuk Smart",246012),("Dizi Smart Max",246015),
        ("National Geographic",246180),("National Geographic WILD",246183),("Cosmo En",1301767),
        ("Viasat History",246054),("Docu Screen",245976),("Love Nature",246189),
        ("Discovery Channel",245964),("Discovery ID",245955),("Fashion TV",245982),
        ("SZC TV",246240),("Show Max",246165),("Dream TV",246093),("Baby TV",245952),
        ("Azoomee",246168),("BBC FIRST",1314412),("Kanal D",245931),("FX",246186),
    ]
    today = datetime.now(IST).date()
    for name, cms in channels:
        try:
            r = requests.get("https://global-epg-prod.erstream.com/Epg/GetChannelEpgWithRange",
                params={"includeEnding":"true","fillResponse":"true","key":key,"cmsId":cms,
                        "startDate":str(today),"endDate":str(today+timedelta(days=6)),
                        "timezone":"03","lang":"tr"}, headers=UA, timeout=60)
            r.raise_for_status(); out = []
            for it in r.json():
                if int(it.get("statusCode",0)) != 200: continue
                d = str(it.get("date",""))[:10]
                try:
                    st = datetime.strptime(d+" "+str(it["startHour"])[:5], "%Y-%m-%d %H:%M").replace(tzinfo=IST)
                    en = datetime.strptime(d+" "+str(it["endHour"])[:5], "%Y-%m-%d %H:%M").replace(tzinfo=IST)
                except Exception: continue
                if en <= st: en += timedelta(days=1)
                if clean(it.get("name")):
                    out.append(prog(xt(st), xt(en), it["name"], it.get("description","")))
            add("dsmart", name, out); print(f"dsmart {name}: {len(out)}")
        except Exception as e: print(f"dsmart {name} HATA: {e}")

# ---------------- OPEN-EPG ----------------
def fetch_openepg():
    r = requests.get("https://www.open-epg.com/files/turkey.xml.gz", headers=UA, timeout=60)
    r.raise_for_status()
    try: raw = gzip.decompress(r.content)
    except Exception: raw = r.content
    root = ET.fromstring(raw); names = {}
    for ch in root.findall("channel"):
        dn = ch.find("display-name")
        names[ch.get("id")] = clean("".join(dn.itertext())) if dn is not None else ch.get("id")
        add("openepg", names[ch.get("id")], [])
    tmp = defaultdict(list)
    for p in root.findall("programme"):
        t = p.find("title"); d = p.find("desc")
        if p.get("channel") in names and t is not None and clean("".join(t.itertext())):
            tmp[names[p.get("channel")]].append(prog(p.get("start"), p.get("stop"),
                "".join(t.itertext()), "".join(d.itertext()) if d is not None else ""))
    for name, ps in tmp.items(): add("openepg", name, ps)
    print(f"openepg: {len(names)} kanal")

# ---------------- TURKSAT ----------------
def fetch_turksat():
    today = datetime.now(IST).date()
    for i in range(7):
        day = today + timedelta(days=i)
        try:
            data = requests.get(f"https://www.turksatkablo.com.tr/userUpload/EPG/{day.day}.json",
                                headers=UA, timeout=60, verify=False).json()
        except Exception as e:
            print(f"turksat {day} HATA: {e}"); continue
        for item in data.get("k", []):
            name = clean(item.get("n")); out = []; prev = None
            for p in item.get("p", []):
                try:
                    sh,sm = map(int,str(p["c"]).split(":")); eh,em = map(int,str(p["d"]).split(":"))
                except Exception: continue
                st = datetime(day.year,day.month,day.day,sh,sm,tzinfo=IST)
                en = datetime(day.year,day.month,day.day,eh,em,tzinfo=IST)
                if prev and st < prev: st += timedelta(days=1); en += timedelta(days=1)
                if en <= st: en += timedelta(days=1)
                prev = st
                out.append(prog(xt(st), xt(en), p.get("b","-")))
            if name: add("turksat", name, out)
    print("turksat tamam")

# ---------------- TV+ ----------------
def fetch_tvplus():
    base = "https://izmaottvsc14.tvplus.com.tr:33207/EPG/JSON"
    s = requests.Session()
    r = s.post(base+"/Authenticate", json={"terminaltype":"webtv",
        "terminalvendor":"5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/103.0 Safari/537.36",
        "osversion":"Win32","userType":"3","utcEnable":"1","timezone":"Europe/Istanbul"}, timeout=30)
    r.raise_for_status()
    cmap = {"2":"A2","3":"A SPOR","8":"DISCOVERY CHANNEL","11":"S SPORT","18":"NBA TV","21":"TRT BELGESEL",
    "30":"TRT HABER","31":"TRT SPOR","32":"24","34":"TGRT HABER","81":"NTV","83":"TRT 2","87":"HABERTÜRK",
    "88":"KANAL D","89":"STAR TV","90":"KANAL 7","91":"HALK TV","93":"NOW","95":"TEVE2","96":"BLOOMBERG HT",
    "99":"TRT ÇOCUK","100":"EKOTÜRK","101":"A NEWS","124":"ATV","129":"SİNEMA TV AKSİYON","130":"SHOW TV",
    "134":"TV8","144":"TRT1","145":"ÜLKE TV","153":"DREAM TÜRK","154":"SİNEMA KOMEDİ","155":"SİNEMA AİLE",
    "156":"TRT TÜRK","158":"CNN TÜRK","159":"TRT MÜZİK","160":"A HABER","166":"SİNEMA TV","170":"S SPORT 2",
    "173":"SPORTS TV","174":"TLC","179":"TV100","180":"DMAX","181":"SİNEMA TV 1001","188":"TV8,5",
    "189":"TELE1","190":"SİNEMA 1002","193":"TRT AVAZ","199":"SİNEMA TV 2","2799":"NATIONAL GEOGRAPHIC"}
    today = datetime.now(IST).replace(hour=0,minute=0,second=0,microsecond=0)
    for cid, name in cmap.items():
        out = []
        for i in range(7):
            b = today + timedelta(days=i); e = b + timedelta(days=1)
            try:
                rr = s.post(base+"/PlayBillList", json={"type":"2","channelid":cid,
                    "begintime":b.strftime("%Y%m%d%H%M%S"),"endtime":e.strftime("%Y%m%d%H%M%S"),
                    "isFillProgram":1}, headers={**UA,"Referer":"https://tvplus.com.tr/"}, timeout=30)
                items = rr.json().get("playbilllist", []) or []
            except Exception: continue
            for it in items:
                try:
                    def parse(v):
                        m = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) UTC([+-]\d{2})(\d{2})", str(v))
                        return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{m.group(3)}:{m.group(4)}")
                    st, en = parse(it["starttime"]), parse(it["endtime"])
                except Exception: continue
                if clean(it.get("name")):
                    cats = [c.strip() for c in str(it.get("genres","")).split("/") if c.strip()]
                    out.append(prog(xt(st), xt(en), it["name"], it.get("introduce",""), cats=cats))
        add("tvplus", name, out); print(f"tvplus {name}: {len(out)}")

# ---------------- SHOWMAX ----------------
def fetch_showmax():
    html = requests.get("https://www.showmax.com.tr/yayin-akisi/", headers=UA, timeout=30).text
    dates = list(dict.fromkeys(re.findall(r"\b\d{2}\.\d{2}\.\d{4}\b", html)))
    tabs = list(re.finditer(r'<div\b[^>]*class="[^"]*\btab-content\b[^"]*"[^>]*>', html, re.I))
    if len(dates) != len(tabs) or not dates: raise RuntimeError("ShowMax tarih/bolum eslesmedi")
    rows = []
    for i, tab in enumerate(tabs):
        sec = html[tab.start(): tabs[i+1].start() if i+1 < len(tabs) else len(html)]
        base = datetime.strptime(dates[i], "%d.%m.%Y").date()
        for tm, nm in re.findall(r"<span[^>]*>\s*(\d{1,2}:\d{2})\s*</span>\s*<span[^>]*>\s*([\s\S]*?)\s*</span>", sec, re.I):
            name = clean(re.sub(r"<[^>]*>", "", nm).replace("&amp;","&"))
            h, m = map(int, tm.split(":"))
            d = base + timedelta(days=1) if h < 7 else base
            rows.append((datetime(d.year,d.month,d.day,h,m,tzinfo=IST), name))
    rows = sorted({r[0]: r for r in rows if r[1]}.values())
    out = [prog(xt(rows[i][0]), xt(rows[i+1][0] if i+1 < len(rows) else rows[i][0]+timedelta(hours=2)), rows[i][1])
           for i in range(len(rows))]
    add("showmax", "Show Max", out); print(f"showmax: {len(out)}")

# ---------------- KOZA TV ----------------
def fetch_koza():
    html = requests.get("https://www.kozatv.com.tr/canli", headers=UA, timeout=30).text
    soup = BeautifulSoup(html, "html.parser"); today = datetime.now(IST).date(); out = {}
    pat = re.compile(r"(\d{2}:\d{2})\s*[–-]\s*(\d{2}:\d{2})\s+(.+?)\s*[·•]\s*(.+)")
    for a in soup.find_all("a", title=True):
        m = pat.search(a.get("title",""))
        if not m: continue
        st = datetime.strptime(m.group(1),"%H:%M").replace(year=today.year,month=today.month,day=today.day,tzinfo=IST)
        en = datetime.strptime(m.group(2),"%H:%M").replace(year=today.year,month=today.month,day=today.day,tzinfo=IST)
        if en <= st: en += timedelta(days=1)
        out[m.group(1)] = prog(xt(st), xt(en), m.group(3), f"{clean(m.group(3))} - {clean(m.group(4))}", clean(m.group(4)))
    add("kozatv", "Koza TV", list(out.values())); print(f"kozatv: {len(out)}")

# ---------------- TIVIBU ----------------
EXTRACT_JS = r"""() => {
 const timeRe=/\d{1,2}:\d{2}\s*(?:→|➜|[-–])\s*\d{1,2}:\d{2}/;
 const norm=s=>(s||'').replace(/\s+/g,' ').trim();
 const groups=new Map();
 for(const a of document.querySelectorAll('a')){
   const t=norm(a.innerText||a.textContent);
   if(!a.href||!timeRe.test(t))continue;
   if(!groups.has(a.href))groups.set(a.href,[]);
   groups.get(a.href).push({text:t,element:a});
 }
 const logos=[];
 for(const img of document.querySelectorAll('img[alt]')){
   const alt=norm(img.getAttribute('alt'));
   if(/^Kanal\s*:/i.test(alt)){const n=alt.replace(/^Kanal\s*:\s*/i,'').trim();
     if(n&&!logos.includes(n))logos.push(n);}
 }
 const usable=logos.filter(n=>!['BENİM KANALIM','FAVORİ KANALLARIM'].includes(n.toLocaleUpperCase('tr-TR')));
 const out=[]; const entries=[...groups.entries()];
 for(let i=0;i<entries.length;i++){
   const [href,items]=entries[i]; let name=''; let node=items[0].element;
   for(let d=0;d<14&&node;d++,node=node.parentElement){
     const imgs=[...node.querySelectorAll('img[alt]')].map(x=>norm(x.getAttribute('alt'))).filter(x=>/^Kanal\s*:/i.test(x));
     const hrefs=new Set([...node.querySelectorAll('a')].filter(a=>timeRe.test(norm(a.innerText||a.textContent))).map(a=>a.href));
     if(imgs.length===1&&hrefs.size===1&&hrefs.has(href)){name=imgs[0].replace(/^Kanal\s*:\s*/i,'').trim();break;}
   }
   if(!name&&i<usable.length)name=usable[i];
   if(name)out.push({name,items:items.map(x=>x.text)});
 }
 return out;
}"""

def fetch_tivibu():
    from playwright.sync_api import sync_playwright
    cats = ["/canli-tv","/canli-tv/diger","/canli-tv/global","/canli-tv/ulusal","/canli-tv/muzik",
            "/canli-tv/yasam-stil","/canli-tv/dizi","/canli-tv/spor","/canli-tv/haber",
            "/canli-tv/belgesel","/canli-tv/cocuk","/canli-tv/sinema"]
    today = datetime.now(IST).date()
    tre = re.compile(r"(?P<t>.+?)\s+(?P<sh>\d{1,2}):(?P<sm>\d{2})\s*(?:→|➜|[-–])\s*(?P<eh>\d{1,2}):(?P<em>\d{2})")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox","--disable-dev-shm-usage"])
        page = browser.new_page(locale="tr-TR", timezone_id="Europe/Istanbul",
                                viewport={"width":1440,"height":1100})
        for path in cats:
            try:
                page.goto("https://www.tivibu.com.tr"+path, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(1500)
            except Exception as e:
                print(f"tivibu {path} HATA: {e}"); continue
            for off in range(7):
                day = today + timedelta(days=off)
                label = "Bugün" if off == 0 else "Yarın" if off == 1 else day.strftime("%d.%m.%Y")
                try:
                    loc = page.get_by_text(label, exact=True)
                    if loc.count() == 0: continue
                    loc.first.click(timeout=15000, force=True); page.wait_for_timeout(1100)
                    rows = page.evaluate(EXTRACT_JS)
                except Exception: continue
                for row in rows:
                    parsed = [m for m in (tre.search(clean(x)) for x in row["items"]) if m]
                    if not parsed: continue
                    first = int(parsed[0].group("sh"))*60+int(parsed[0].group("sm"))
                    roll = any(int(parsed[i].group("sh"))*60+int(parsed[i].group("sm")) <
                               int(parsed[i-1].group("sh"))*60+int(parsed[i-1].group("sm"))
                               for i in range(1,len(parsed)))
                    cur = day - timedelta(days=1) if first >= 1080 and roll else day
                    prev, out = None, []
                    for m in parsed:
                        smin = int(m.group("sh"))*60+int(m.group("sm"))
                        if prev is not None and smin < prev: cur += timedelta(days=1)
                        st = datetime(cur.year,cur.month,cur.day,int(m.group("sh")),int(m.group("sm")),tzinfo=IST)
                        ed = cur + timedelta(days=1) if int(m.group("eh"))*60+int(m.group("em")) <= smin else cur
                        en = datetime(ed.year,ed.month,ed.day,int(m.group("eh")),int(m.group("em")),tzinfo=IST)
                        title = re.sub(r"\s+(Yaşam|Film|Dizi|Spor|Haber|Çocuk|Müzik|Belgesel|Sinema|Ulusal|Global|Diğer)\s*-?\s*$","",m.group("t"),flags=re.I).strip(" -")
                        if title and en > st: out.append(prog(xt(st), xt(en), title))
                        prev = smin
                    add("tivibu", row["name"], out)
            print(f"tivibu {path} tamam")
        browser.close()

# ---------------- M3U TVG-ID DUZELT ----------------
ALIAS = {"star":"startv","show":"showtv","beyaz":"beyaztv",
         "tabiitv":"tabii","tabiitvtr":"tabii","tv2":"teve2",
         "gzt":"gzttv","flash":"flashtv"}

def fix_m3u(selected):
    m3u = Path("mirti68.m3u")
    if not m3u.exists():
        print("mirti68.m3u yok, tvg-id duzeltme atlandi"); return
    epg, ids = {}, set()
    for ch in selected:
        epg[norm(ch["name"]).lower()] = ch["id"]
        epg[ch["id"]] = ch["id"]; ids.add(ch["id"])
    def find(display, tvg_name, old_id):
        for aday in [display, tvg_name, old_id]:
            k = norm(re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü ]", " ", aday or "")).lower()
            if k in epg: return epg[k]
            if k in ALIAS and ALIAS[k] in ids: return ALIAS[k]
        return None
    lines = m3u.read_text(encoding="utf-8", errors="ignore").splitlines()
    out, duzelen, eklenen, eslesmeyen = [], 0, 0, []
    for line in lines:
        if not line.startswith("#EXTINF"):
            out.append(line); continue
        display = line.rsplit(",", 1)[-1] if "," in line else ""
        m_name = re.search(r'tvg-name="([^"]*)"', line)
        m_id = re.search(r'tvg-id="([^"]*)"', line)
        tid = find(display, m_name.group(1) if m_name else "",
                   m_id.group(1) if m_id else "")
        if not tid:
            eslesmeyen.append(display.strip()); out.append(line); continue
        if m_id:
            if m_id.group(1) != tid:
                line = line[:m_id.start(1)] + tid + line[m_id.end(1):]; duzelen += 1
        else:
            line = line.replace("#EXTINF:-1", f'#EXTINF:-1 tvg-id="{tid}"', 1); eklenen += 1
        out.append(line)
    m3u.write_text("\n".join(out) + "\n", encoding="utf-8")
    Path("eslesmeyen.txt").write_text("\n".join(sorted(set(eslesmeyen))), encoding="utf-8")
    print(f"M3U tvg-id duzelen: {duzelen} | eklenen: {eklenen} | eslesmeyen: {len(set(eslesmeyen))}")

# ---------------- BIRLESTIR ----------------
def build():
    if not DATA: raise SystemExit("HATA: hic yayin cekilemedi, eski epg.xml korundu")
    order = ["dsmart","tvplus","tivibu","turksat","showmax","kozatv","openepg"]
    selected = []
    for key, ch in DATA.items():
        best_src, best = "-", []
        for src in order:
            uniq = {(x["start"],x["stop"],x["title"]): x for x in ch["sources"].get(src,[])}
            ps = sorted(uniq.values(), key=lambda x: x["start"])
            if len(ps) > len(best): best_src, best = src, ps
        selected.append({"name":ch["name"],"id":slug(ch["name"]),"source":best_src,
                         "programs":best,"all":{s:len(v) for s,v in ch["sources"].items()}})
    seen = set()
    for ch in sorted(selected, key=lambda x: x["id"]):
        base, i = ch["id"], 2
        while base in seen: base = f"{ch['id']}_{i}"; i += 1
        ch["id"] = base; seen.add(base)
    selected.sort(key=lambda x: x["name"].casefold())
    total = sum(len(c["programs"]) for c in selected)
    if not total: raise SystemExit("HATA: program yok, eski epg.xml korundu")

    tv = ET.Element("tv", {"generator-info-name":"MIRTI68 EPG"})
    for ch in selected:
        el = ET.SubElement(tv,"channel",{"id":ch["id"]})
        ET.SubElement(el,"display-name",{"lang":"tr"}).text = ch["name"]
    for ch in selected:
        for p in ch["programs"]:
            el = ET.SubElement(tv,"programme",{"start":p["start"],"stop":p["stop"],"channel":ch["id"]})
            ET.SubElement(el,"title",{"lang":"tr"}).text = p["title"]
            if p["sub"]: ET.SubElement(el,"sub-title",{"lang":"tr"}).text = p["sub"]
            if p["desc"]: ET.SubElement(el,"desc",{"lang":"tr"}).text = p["desc"]
            for c in p["cats"]: ET.SubElement(el,"category",{"lang":"tr"}).text = c
    tree = ET.ElementTree(tv); ET.indent(tree, space="  ")
    tree.write("epg.xml", encoding="utf-8", xml_declaration=True)
    with open("epg.xml","rb") as f, gzip.open("epg.xml.gz","wb",compresslevel=9) as g:
        g.write(f.read())
    with open("kanal_listesi.txt","w",encoding="utf-8") as f:
        f.write(f"TOPLAM KANAL: {len(selected)} | TOPLAM PROGRAM: {total}\n"+"="*90+"\n")
        for i,ch in enumerate(selected,1):
            diger = ", ".join(f"{s}:{n}" for s,n in ch["all"].items())
            f.write(f"{i:4} | {ch['name']} | tvg-id={ch['id']} | secilen={ch['source']} ({len(ch['programs'])} program) | {diger}\n")
    with open("tvg_id_listesi.txt","w",encoding="utf-8") as f:
        for ch in selected: f.write(f"{ch['name']}={ch['id']}\n")
    fix_m3u(selected)
    print(f"\nTAMAM: {len(selected)} kanal, {total} program")

if __name__ == "__main__":
    for fn in [fetch_dsmart, fetch_tvplus, fetch_showmax, fetch_koza,
               fetch_openepg, fetch_turksat, fetch_tivibu]:
        print(f"\n=== {fn.__name__} ===")
        try: fn()
        except Exception as e: print(f"HATA {fn.__name__}: {e}")
    build()
