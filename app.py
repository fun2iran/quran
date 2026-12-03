#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sqlite3, json, re, html
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
DB = ROOT / "quran_ai.db"
SCHEMA = (ROOT / "schema.sql").read_text(encoding="utf-8")

ANALYSIS_SCHEMA = """
CREATE TABLE IF NOT EXISTS morphology_analyses (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 surah_no INTEGER NOT NULL,
 ayah_no INTEGER NOT NULL,
 word_no INTEGER NOT NULL,
 surface_form TEXT NOT NULL,
 lemma TEXT,
 root_ar TEXT,
 pattern TEXT,
 part_of_speech TEXT,
 morphology_json TEXT,
 source_id TEXT NOT NULL,
 confidence TEXT DEFAULT 'unreviewed',
 notes TEXT,
 UNIQUE(surah_no,ayah_no,word_no,source_id)
);
CREATE INDEX IF NOT EXISTS idx_morphology_location
 ON morphology_analyses(surah_no,ayah_no,word_no);
CREATE TABLE IF NOT EXISTS syntax_analyses (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 surah_no INTEGER NOT NULL,
 ayah_no INTEGER NOT NULL,
 word_no INTEGER NOT NULL,
 syntactic_role TEXT,
 case_mark TEXT,
 grammatical_state TEXT,
 governor_word_no INTEGER,
 relation TEXT,
 source_id TEXT NOT NULL,
 confidence TEXT DEFAULT 'unreviewed',
 notes TEXT,
 UNIQUE(surah_no,ayah_no,word_no,source_id)
);
CREATE INDEX IF NOT EXISTS idx_syntax_location
 ON syntax_analyses(surah_no,ayah_no,word_no);
"""

def norm(s):
    """Normalize Arabic/Persian search text without changing stored Quran text."""
    import unicodedata
    s = unicodedata.normalize("NFKC", s or "").strip().lower()
    table = str.maketrans({
        "ي":"ی", "ى":"ی", "ئ":"ی", "ك":"ک",
        "أ":"ا", "إ":"ا", "آ":"ا", "ٱ":"ا",
        "ؤ":"و", "ة":"ه", "ۀ":"ه",
    })
    s = s.translate(table)
    # Remove all Unicode combining marks (including Quranic harakat), tatweel,
    # whitespace, zero-width marks and punctuation.
    kept = []
    for ch in s:
        if ch == "ـ" or ch.isspace() or ch in "\\u200c\\u200d\\u200e\\u200f":
            continue
        category = unicodedata.category(ch)
        if category.startswith("M") or category.startswith("P"):
            continue
        kept.append(ch)
    return "".join(kept)

def connect():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def init():
    c=connect()
    c.executescript(SCHEMA)
    c.executescript(ANALYSIS_SCHEMA)
    c.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?)",
      ("demo","نمونه نمایشی فاتحه","0.1","", "نمونه داخلی","متن نمونه؛ برای استفاده نهایی با متن رسمی تطبیق شود"))
    c.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?)",
      ("tanzil-uthmani","Tanzil Quran Text Uthmani","1.1","https://tanzil.net","CC BY 3.0","متن باید عیناً حفظ شود"))
    c.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?)",
      ("qac-0.4","Quranic Arabic Corpus Morphology","0.4","https://corpus.quran.com","GNU GPL / شروط منبع","فایل منبع را تغییر ندهید"))
    data=json.loads((ROOT/"data/demo_fatiha.json").read_text(encoding="utf-8"))
    for s in data["surahs"]:
        c.execute("INSERT OR IGNORE INTO surahs VALUES(?,?,?,?)",(s["surah_no"],s["name_ar"],s["name_fa"],s["ayah_count"]))
    for sn,an,txt in data["verses"]:
        c.execute("INSERT OR IGNORE INTO verses(surah_no,ayah_no,text_uthmani,source_id) VALUES(?,?,?,?)",(sn,an,txt,"demo"))
        vid=c.execute("SELECT id FROM verses WHERE surah_no=? AND ayah_no=?",(sn,an)).fetchone()["id"]
        for i,w in enumerate(txt.split(),1):
            c.execute("INSERT OR IGNORE INTO word_occurrences(surah_no,ayah_no,position,surface_uthmani,normalized_search,verse_id) VALUES(?,?,?,?,?,?)",
                      (sn,an,i,w,norm(w),vid))
    # Some Quran text feeds put pause/recitation signs in separate whitespace tokens.
    # They are not words; remove such rows from the word-occurrence table.
    candidates=c.execute("SELECT id,surface_uthmani FROM word_occurrences").fetchall()
    for row in candidates:
        if not re.search(r"[ء-يٮ-ۓ]", row[1] or ""):
            c.execute("DELETE FROM word_occurrences WHERE id=?", (row[0],))
    # Rebuild normalized forms for older database rows; original Quran spelling is untouched.
    for row in c.execute("SELECT id,surface_uthmani FROM word_occurrences").fetchall():
        c.execute("UPDATE word_occurrences SET normalized_search=? WHERE id=?",
                  (norm(row["surface_uthmani"]), row["id"]))
    c.commit(); c.close()

def stats():
    c=connect()
    out={}
    for table,key in [("surahs","surahs"),("verses","verses"),("word_occurrences","word_occurrences"),("morphology_segments","morphology_segments")]:
        out[key]=c.execute(f"SELECT COUNT(*) n FROM {table}").fetchone()["n"]
    c.close(); return out

def search_word(q):
    qn = norm(q)
    if not qn:
        return []
    c = connect()
    # Search both Arabic word occurrences and Persian/Arabic verse text.
    rows = c.execute("""SELECT w.*,v.text_uthmani,t.translation_text
        FROM word_occurrences w
        LEFT JOIN verses v ON v.surah_no=w.surah_no AND v.ayah_no=w.ayah_no
        LEFT JOIN verse_translations t ON t.surah_no=w.surah_no AND t.ayah_no=w.ayah_no
             AND t.edition_id='fa.makarem'
        ORDER BY w.surah_no,w.ayah_no,w.position""").fetchall()

    # Count normalized surface-form occurrences across the entire Quran database.
    occurrence_counts = {}
    for row in rows:
        key = norm(row["surface_uthmani"])
        if key:
            occurrence_counts[key] = occurrence_counts.get(key, 0) + 1

    # Identify verses matching either the Arabic text or Persian translation.
    matching_verses = set()
    verse_texts = c.execute("""SELECT v.surah_no,v.ayah_no,v.text_uthmani,
            t.translation_text
        FROM verses v LEFT JOIN verse_translations t
          ON t.surah_no=v.surah_no AND t.ayah_no=v.ayah_no
          AND t.edition_id='fa.makarem'""").fetchall()
    for v in verse_texts:
        if qn in norm(v["text_uthmani"]) or qn in norm(v["translation_text"] or ""):
            matching_verses.add((v["surah_no"],v["ayah_no"]))

    results = []
    seen = set()
    for r in rows:
        word_key = norm(r["surface_uthmani"])
        arabic_match = qn in word_key
        verse_match = (r["surah_no"],r["ayah_no"]) in matching_verses
        if not arabic_match and not verse_match:
            continue
        identity = (r["surah_no"],r["ayah_no"],r["position"])
        if identity in seen:
            continue
        seen.add(identity)
        seg = c.execute("""SELECT segment_no,segment_form,tag,features,source_id
            FROM morphology_segments WHERE surah_no=? AND ayah_no=? AND word_no=?
            ORDER BY segment_no""",
            (r["surah_no"],r["ayah_no"],r["position"])).fetchall()
        results.append({
            "surah":r["surah_no"],"ayah":r["ayah_no"],"position":r["position"],
            "word":r["surface_uthmani"],"verse":r["text_uthmani"],
            "translation":r["translation_text"],
            "occurrence_count":occurrence_counts.get(word_key,0),
            "matched_in":"word" if arabic_match else "verse_or_translation",
            "segments":[dict(x) for x in seg]
        })
        if len(results) >= 250:
            break
    c.close()
    return results

def surah_list():
    c=connect()
    rows=c.execute("SELECT surah_no,name_ar,name_fa,ayah_count FROM surahs ORDER BY surah_no").fetchall()
    c.close()
    return [dict(r) for r in rows]

def verse(sn,an):
    c=connect()
    v=c.execute("SELECT * FROM verses WHERE surah_no=? AND ayah_no=?",(sn,an)).fetchone()
    if not v: c.close(); return None
    tr=c.execute("SELECT translation_text FROM verse_translations WHERE surah_no=? AND ayah_no=? AND edition_id='fa.makarem'",(sn,an)).fetchone()
    words=c.execute("SELECT * FROM word_occurrences WHERE surah_no=? AND ayah_no=? ORDER BY position",(sn,an)).fetchall()
    occurrence_counts={}
    for item in c.execute("SELECT surface_uthmani FROM word_occurrences").fetchall():
        key=norm(item[0])
        if key: occurrence_counts[key]=occurrence_counts.get(key,0)+1
    result=[]
    for w in words:
        seg=c.execute("SELECT segment_no,segment_form,tag,features,source_id FROM morphology_segments WHERE surah_no=? AND ayah_no=? AND word_no=? ORDER BY segment_no",(sn,an,w["position"])).fetchall()
        m_analyses=c.execute("SELECT lemma,root_ar,pattern,part_of_speech,morphology_json,source_id,confidence FROM morphology_analyses WHERE surah_no=? AND ayah_no=? AND word_no=?",(sn,an,w["position"])).fetchall()
        s_analyses=c.execute("SELECT syntactic_role,case_mark,grammatical_state,governor_word_no,relation,source_id,confidence FROM syntax_analyses WHERE surah_no=? AND ayah_no=? AND word_no=?",(sn,an,w["position"])).fetchall()
        normalized=norm(w["surface_uthmani"])
        # Count matching normalized forms in Python to handle Arabic/Persian spelling variants.
        occurrence_count=occurrence_counts.get(normalized,0)
        result.append({"position":w["position"],"word":w["surface_uthmani"],
            "occurrence_count":occurrence_count,"segments":[dict(x) for x in seg],
            "morphology_analyses":[dict(x) for x in m_analyses],
            "syntax_analyses":[dict(x) for x in s_analyses]})
    meta=c.execute("SELECT name_ar,name_fa,ayah_count FROM surahs WHERE surah_no=?",(sn,)).fetchone()
    c.close()
    return {"surah":sn,"ayah":an,"ayah_count":meta["ayah_count"] if meta else None,
            "surah_name_ar":meta["name_ar"] if meta else None,
            "surah_name_fa":meta["name_fa"] if meta else None,
            "text":v["text_uthmani"],"translation":tr["translation_text"] if tr else None,"words":result}

PAGE = """<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>قرآن‌پژوه هوشمند</title>
<style>
*{box-sizing:border-box}body{font-family:Tahoma,Arial,sans-serif;background:#f3f5f6;color:#20252a;margin:0}.wrap{max-width:900px;margin:18px auto;padding:12px}
header{background:#183c50;color:white;padding:18px 20px;border-radius:14px}h1{margin:0 0 6px;font-size:23px}
.panel{background:white;padding:16px;border-radius:12px;margin:12px 0;box-shadow:0 2px 10px #0000000b}
input,select{padding:11px;border:1px solid #ccd2d8;border-radius:8px;font-size:15px;max-width:100%}
button{padding:11px 15px;border:0;border-radius:8px;background:#176b61;color:white;font-size:14px;cursor:pointer}
button.secondary{background:#e9eef0;color:#26343b}button:disabled{opacity:.35;cursor:not-allowed}
.small{color:#69727c;font-size:12px}.arabic{font-family:"Noto Naskh Arabic","Amiri",serif;font-size:30px;line-height:2.1;text-align:center;direction:rtl;padding:12px 4px}
.item{border:1px solid #e2e6e9;padding:11px;border-radius:9px;margin:8px 0}.word{font-size:22px;font-weight:bold}
.badge{display:inline-block;background:#edf2f4;padding:4px 8px;border-radius:6px;font-size:12px;margin:3px}
.warning{background:#fff4dc;border-right:4px solid #d99b22;padding:12px;border-radius:8px}
.nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px}.nav button{flex:1;min-width:105px}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.controls input{width:82px}
.verse-head{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
.word-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:7px;margin-top:12px}
.word-card{border:1px solid #e1e6e8;border-radius:9px;padding:9px;min-height:74px}
.word-card .w{font-size:21px;font-weight:bold;display:block;margin-bottom:5px}
@media(max-width:600px){.arabic{font-size:25px}.wrap{padding:8px}.panel{padding:12px}}
a{color:#145e91}
</style></head><body><div class="wrap">
<header><h1>قرآن‌پژوه هوشمند</h1><div>پایگاه دانش صرفی و واژگانی قرآن</div></header>
<div class="panel"><div class="verse-head"><b>وضعیت پایگاه داده</b><span id="stats" class="small">در حال بارگذاری…</span></div></div>
<div class="panel">
  <div class="verse-head"><h3 style="margin:0">مطالعه آیات</h3><span id="location" class="small"></span></div>
  <div class="controls" style="margin-top:12px">
    <label for="surahSelect">سوره</label><select id="surahSelect" onchange="selectSurah()"><option>در حال بارگذاری…</option></select>
    <label for="an">آیه</label><input id="an" type="number" min="1" value="1">
    <button onclick="showVerse()">برو</button>
  </div>
  <div class="nav">
    <button class="secondary" id="prevSurah" onclick="changeSurah(-1)">سوره قبل</button>
    <button class="secondary" id="prevAyah" onclick="changeAyah(-1)">آیه قبل</button>
    <button id="nextAyah" onclick="changeAyah(1)">آیه بعد</button>
    <button id="nextSurah" onclick="changeSurah(1)">سوره بعد</button>
  </div>
  <div id="verse"><div class="small">برای نمایش آیه، سوره و شماره آیه را انتخاب کن.</div></div>
</div>
<div class="panel"><h3>جست‌وجوی واژه قرآنی</h3><div class="controls"><input id="q" placeholder="مثلاً الْحَمْدُ یا الحمد" style="flex:1;min-width:180px"><button onclick="search()">جست‌وجو</button></div><div id="results"></div></div>
<div class="warning">این نسخه هنوز مترجم یا مفسر خودکار نیست. تحلیل صرفی فقط پس از ورود داده مرجع نمایش داده می‌شود.</div>
<div class="small" style="margin:12px 4px">منابع: <a href="https://tanzil.net">Tanzil</a> · <a href="https://corpus.quran.com">Quranic Arabic Corpus</a></div>
</div>
<script>
let surahs=[];let currentSurah=1;let currentAyah=1;
async function getJSON(url){let r=await fetch(url);if(!r.ok)throw new Error('خطا در دریافت اطلاعات');return await r.json();}
async function stats(){let d=await getJSON('/api/stats');document.getElementById('stats').textContent=`سوره: ${d.surahs} | آیه: ${d.verses} | وقوع کلمه: ${d.word_occurrences} | تحلیل صرفی: ${d.morphology_segments}`;}
async function loadSurahs(){
  surahs=await getJSON('/api/surahs');
  let sel=document.getElementById('surahSelect');
  sel.innerHTML=surahs.map(s=>`<option value="${s.surah_no}">${s.surah_no}. ${s.name_fa||s.name_ar||('سوره '+s.surah_no)} (${s.ayah_count||'?'} آیه)</option>`).join('');
  if(surahs.length){currentSurah=surahs[0].surah_no;sel.value=currentSurah;currentAyah=1;await showVerse();}
}
function surahName(number){
  let s=surahs.find(x=>x.surah_no===number);
  return s ? (s.name_fa||s.name_ar||('سوره '+number)) : '';
}
function updateNav(){
  let meta=surahs.find(s=>s.surah_no===currentSurah);let max=meta?.ayah_count||1;
  document.getElementById('location').textContent=`${surahName(currentSurah)} | سوره ${currentSurah}، آیه ${currentAyah} از ${max}`;
  document.getElementById('an').value=currentAyah;
  let prev=document.getElementById('prevSurah'), next=document.getElementById('nextSurah');
  prev.textContent=currentSurah>1 ? `← ${surahName(currentSurah-1)}` : 'ابتدای قرآن';
  next.textContent=currentSurah<114 ? `${surahName(currentSurah+1)} →` : 'پایان قرآن';
  prev.disabled=currentSurah<=1 || !surahs.some(s=>s.surah_no===currentSurah-1);
  next.disabled=currentSurah>=114 || !surahs.some(s=>s.surah_no===currentSurah+1);
  document.getElementById('prevAyah').disabled=currentAyah<=1 && prev.disabled;
  document.getElementById('nextAyah').disabled=currentAyah>=max && next.disabled;
}
async function selectSurah(){
  currentSurah=Number(document.getElementById('surahSelect').value);
  currentAyah=1;
  await loadVerse(currentSurah,currentAyah);
}
async function changeAyah(delta){
  let meta=surahs.find(s=>s.surah_no===currentSurah);let max=meta?.ayah_count||1;
  let targetSurah=currentSurah, targetAyah=currentAyah+delta;
  if(targetAyah>max){
    if(currentSurah>=114 || !surahs.some(s=>s.surah_no===currentSurah+1))return;
    targetSurah=currentSurah+1;targetAyah=1;
  } else if(targetAyah<1){
    if(currentSurah<=1 || !surahs.some(s=>s.surah_no===currentSurah-1))return;
    targetSurah=currentSurah-1;
    targetAyah=surahs.find(s=>s.surah_no===targetSurah)?.ayah_count||1;
  }
  await loadVerse(targetSurah,targetAyah);
}
async function changeSurah(delta){
  let n=currentSurah+delta;if(n<1||n>114||!surahs.some(s=>s.surah_no===n))return;
  await loadVerse(n,1);
}
async function showVerse(){
  let sn=Number(document.getElementById('surahSelect').value||currentSurah);
  let an=Number(document.getElementById('an').value||1);
  await loadVerse(sn,an);
}
async function loadVerse(sn,an){
  currentSurah=sn;currentAyah=an;
  let meta=surahs.find(s=>s.surah_no===currentSurah);
  let max=meta?.ayah_count||currentAyah;
  currentAyah=Math.min(Math.max(1,currentAyah),max);
  document.getElementById('surahSelect').value=String(currentSurah);
  document.getElementById('an').value=currentAyah;
  let el=document.getElementById('verse');
  el.innerHTML='<div class="small">در حال بارگذاری آیه…</div>';
  let d=await getJSON(`/api/verse?s=${currentSurah}&a=${currentAyah}`);
  if(!d.text){
    el.textContent='این آیه هنوز در دیتابیس موجود نیست. دانلود سوره را کامل کن.';
    updateNav();return;
  }
  let words=d.words.filter(w=>w.word&&/[ء-يٮ-ۓ]/.test(w.word));
  el.innerHTML=`<div class="arabic">${d.text}</div><div style="text-align:center;font-size:16px;line-height:1.9;padding:4px 8px">${d.translation||'ترجمه این آیه هنوز وارد نشده است.'}</div>
  <div class="small" style="margin-top:12px">واژه‌های آیه</div>
  <div class="word-grid">${words.map(w=>`<div class="word-card"><span class="w">${w.word}</span><span class="small">تکرار در قرآن: ${w.occurrence_count||0} بار</span><span class="small" style="display:block;margin-top:5px">${w.morphology_analyses?.length?w.morphology_analyses.map(x=>`${x.root_ar||''} · ${x.pattern||''} · ${x.part_of_speech||''}`).join(' / '):w.segments.length?w.segments.map(x=>`${x.segment_form} · ${x.tag||''}`).join(' / '):'تحلیل صرفی وارد نشده'}</span><span class="small" style="display:block">${w.syntax_analyses?.length?w.syntax_analyses.map(x=>`${x.syntactic_role||''} · ${x.case_mark||''}`).join(' / '):''}</span></div>`).join('')}</div>`;
  updateNav();
}
async function search(){
  let q=document.getElementById('q').value.trim();if(!q)return;
  let d=await getJSON('/api/search?q='+encodeURIComponent(q));let el=document.getElementById('results');
  el.innerHTML=d.length?d.map(x=>`<div class="item"><span class="word">${x.word}</span><div class="small">سوره ${x.surah}، آیه ${x.ayah}، کلمه ${x.position} · تکرار این صورت: ${x.occurrence_count} بار · ${x.matched_in==='word'?'تطبیق با خود واژه':'تطبیق در متن آیه یا ترجمه'}</div><div>${x.segments.length?x.segments.map(s=>`<span class="badge">${s.segment_form} · ${s.tag||''} · ${s.features||''}</span>`).join(''):'تحلیل صرفی هنوز وارد نشده است.'}</div><div class="small">${x.verse}</div><div>${x.translation||'ترجمه هنوز وارد نشده است.'}</div><button class="secondary" onclick="goToVerse(${x.surah},${x.ayah})">نمایش آیه</button></div>`).join(''):'نتیجه‌ای پیدا نشد.';
}
async function goToVerse(s,a){currentSurah=s;currentAyah=a;document.getElementById('surahSelect').value=s;document.getElementById('an').value=a;await showVerse();document.getElementById('verse').scrollIntoView({behavior:'smooth',block:'start'});}
document.getElementById('an').addEventListener('keydown',e=>{if(e.key==='Enter')showVerse();});
document.getElementById('q').addEventListener('keydown',e=>{if(e.key==='Enter')search();});
stats();loadSurahs();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p=urlparse(self.path); qs=parse_qs(p.query)
        if p.path=="/":
            body=PAGE.encode()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body); return
        if p.path=="/api/stats": data=stats()
        elif p.path=="/api/surahs": data=surah_list()
        elif p.path=="/api/search": data=search_word(qs.get("q",[""])[0])
        elif p.path=="/api/verse":
            try: data=verse(int(qs.get("s",["1"])[0]),int(qs.get("a",["1"])[0])) or {}
            except ValueError: data={}
        else:
            self.send_error(404); return
        body=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(200); self.send_header("Content-Type","application/json; charset=utf-8"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self,*args): pass

if __name__=="__main__":
    init()
    print("Quran AI Starter: http://127.0.0.1:8765")
    HTTPServer(("127.0.0.1",8765),Handler).serve_forever()
