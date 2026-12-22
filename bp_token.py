# bp_token.py — вход в Beatport API v4: скрейп client_id из доков, логин, токен
# v2: при живом токене перелогин не делается — можно звать хоть каждый прогон
import json, re, sys, time, pathlib, http.cookiejar, urllib.request, urllib.parse

HERE     = pathlib.Path(__file__).resolve().parent
DOCS     = "https://api.beatport.com/v4/docs/"
LOGIN    = "https://api.beatport.com/v4/auth/login/"
AUTHORIZE = "https://api.beatport.com/v4/auth/o/authorize/"
TOKEN    = "https://api.beatport.com/v4/auth/o/token/"
REDIRECT = "https://api.beatport.com/v4/auth/o/post-message/"   # их же колбэк — свой не сработает
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

TOKEN_FILE = HERE / "bp_token.json"
MARGIN = 120  # считаем токен протухшим за 2 минуты до конца

# --- 0. если токен ещё жив — выходим, ничего не делаем ---
if TOKEN_FILE.exists():
    try:
        tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        left = tok.get("expires_in", 0) - (time.time() - tok.get("saved_at", 0))
        if left > MARGIN:
            print(f"Токен жив, до обновления ~{left/3600:.1f} ч — перелогин не нужен")
            sys.exit(0)
        print(f"Токен истёк или на исходе ({left:.0f} с) — обновляю...")
    except Exception:
        pass  # файл битый — идём на полный вход

creds = json.loads((HERE / "bp_creds.json").read_text(encoding="utf-8"))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None

def fetch(url, data=None, headers=None, opener=None):
    req = urllib.request.Request(url, data=data,
                                 headers=headers or {"User-Agent": UA})
    op = opener or urllib.request.build_opener()
    return op.open(req, timeout=30).read().decode("utf-8", "replace")

# --- 1. client_id из JS-бандлов доков ---
cid = creds.get("client_id") or ""
if not cid:
    print("Скрейп client_id из доков...")
    html = fetch(DOCS)
    bundles = sorted(set(re.findall(r'/static/btprt/[^"\']+\.js', html)))
    print(f"  найдено JS-файлов: {len(bundles)}")
    for p in bundles:
        try:
            js = fetch("https://api.beatport.com" + p)
        except Exception:
            continue
        m = re.search(r"API_CLIENT_ID\s*[:=]\s*['\"]([^'\"]+)['\"]", js)
        if m:
            cid = m.group(1)
            print(f"  client_id найден: {cid[:6]}... ({len(cid)} символов)")
            break
if not cid:
    sys.exit("client_id не найден — пришли вывод, покопаем вместе")

# --- 2. логин → сессионные куки ---
print("Логин на Beatport...")
cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj), NoRedirect())
try:
    login_body = json.dumps({"username": creds["username"],
                             "password": creds["password"]}).encode()
    fetch(LOGIN, data=login_body,
          headers={"User-Agent": UA, "Content-Type": "application/json"},
          opener=op)
except urllib.error.HTTPError as e:
    sys.exit(f"Логин не принят: HTTP {e.code} — проверь логин/пароль в bp_creds.json")

# --- 3. authorize без перехода по редиректу → код из Location ---
print("Получаю код авторизации...")
auth_url = AUTHORIZE + "?" + urllib.parse.urlencode(
    {"client_id": cid, "response_type": "code", "redirect_uri": REDIRECT})
code = ""
try:
    fetch(auth_url, headers={"User-Agent": UA}, opener=op)
except urllib.error.HTTPError as e:
    loc = e.headers.get("Location", "")
    m = re.search(r"[?&]code=([^&\s]+)", loc)
    if m:
        code = m.group(1)
if not code:
    sys.exit("Код не получен — пришли вывод (нужен он или ещё что-то)")

# --- 4. обмен кода на токен ---
print("Меняю код на токен...")
body = urllib.parse.urlencode({
    "grant_type": "authorization_code",
    "code": code,
    "client_id": cid,
    "redirect_uri": REDIRECT,
}).encode()
try:
    data = json.loads(fetch(TOKEN, data=body,
                            headers={"User-Agent": UA,
                                     "Content-Type": "application/x-www-form-urlencoded"}))
except urllib.error.HTTPError as e:
    sys.exit(f"Обмен токена не удался: HTTP {e.code} — пришли вывод")

data["client_id"] = cid    # сохраняем ID рядом с токеном — он понадобится для обновления
data["saved_at"] = int(time.time())   # когда токен получен — bp_token.py проверяет по нему свежесть
TOKEN_FILE.write_text(
    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("Готово: bp_token.json сохранён")
print("refresh_token доступен:", bool(data.get("refresh_token")))
