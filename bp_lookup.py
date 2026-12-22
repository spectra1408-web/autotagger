# bp_lookup.py — поиск релиза на Beatport: каталожник, дата, лейбл, жанры треков
# Запуск: bp_lookup.bat <артист и альбом через пробел>
#   или без аргументов — спросит строку поиска.
import json, pathlib, sys, urllib.request, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
TOKEN_FILE = HERE / "bp_token.json"
STATE = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))

def out(*a):
    print(*a)
    sys.stdout.flush()

def _call(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json",
        "Authorization": "Bearer " + STATE["access_token"]})
    return urllib.request.build_opener().open(req, timeout=20).read().decode()

def bp_get(url):
    global STATE
    try:
        return json.loads(_call(url))
    except urllib.error.HTTPError as e:
        if e.code != 401 or "refresh_token" not in STATE:
            out(f"HTTP {e.code} — если это 401, запусти bp_token.bat")
            raise
        out("  токен протух — обновляю...")
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": STATE["refresh_token"],
            "client_id": STATE["client_id"]}).encode()
        req = urllib.request.Request(
            "https://api.beatport.com/v4/auth/o/token/", data=body,
            headers={"User-Agent": UA,
                     "Content-Type": "application/x-www-form-urlencoded"})
        fresh = json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
        fresh["client_id"] = STATE["client_id"]
        STATE = fresh
        TOKEN_FILE.write_text(json.dumps(STATE, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        return json.loads(_call(url))

def show_release(rel):
    out(f"\n=== {rel['name']} [{rel.get('catalog_number', '?')}] id={rel['id']} ===")
    full = bp_get(f"https://api.beatport.com/v4/catalog/releases/{rel['id']}/")
    out(f"    лейбл:      {full['label']['name']}")
    out(f"    каталожник: {full.get('catalog_number')}")
    out(f"    дата:       {full.get('publish_date')}")
    if full.get("upc"):
        out(f"    UPC:        {full['upc']}")
    tr = bp_get(f"https://api.beatport.com/v4/catalog/tracks/?release_id={rel['id']}")
    tracks = tr.get("results", []) or tr.get("data", [])
    out(f"    треков:     {len(tracks)}")
    for t in tracks:
        g = (t.get("genre") or {}).get("name", "—")
        sg = (t.get("sub_genre") or {}).get("name", "")
        bpm = t.get("bpm") or "—"
        key = (t.get("key") or {}).get("name", "")
        num = t.get("number") or "?"
        line = f"    {num:>2}. {t['name']}"
        if t.get("mix_name"):
            line += f" ({t['mix_name']})"
        line += f"  |  жанр: {g}" + (f" / {sg}" if sg else "")
        line += f"  |  BPM: {bpm}" + (f"  |  тональность: {key}" if key else "")
        out(line)

query = " ".join(sys.argv[1:]).strip()
if not query:
    query = input("Артист + альбом: ").strip()
if not query:
    out("Пустой запрос — выход")
    sys.exit(1)

res = bp_get("https://api.beatport.com/v4/catalog/search/?q="
             + urllib.parse.quote(query))
releases = res.get("releases", [])
out(f"Найдено релизов: {len(releases)}")
if not releases:
    out("Ничего не нашлось — проверь написание или добавь лейбл")
    sys.exit(1)

for i, r in enumerate(releases[:3], 1):
    out(f"  {i}. {r['name']} [{r.get('catalog_number', '?')}] "
        f"({(r.get('label') or {}).get('name', '?')})")
show_release(releases[0])
out("\nГОТОВО")
