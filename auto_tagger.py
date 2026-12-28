#!/usr/bin/env python3
_PHANTOM_MISS_LIMIT = 3  # промахов подряд до none
_PHANTOM_MISS_TTL = 14*24*3600  # TTL счётчика промахов
_PHANTOM_KEEP = set()  # fkey 'artist||album' — белый список
# -*- coding: utf-8 -*-
"""auto_tagger.py — автотегирование MP3 и FLAC (yutipy + прямой iTunes API + artist-hop + Beatport + Bandcamp) со сверкой длительности."""

import datetime
import hashlib
import json
import os
import re
import sys
import shutil
import ssl
import time

# --- учёт времени пауз (счётчик всех time.sleep) ---
_PAUSE_TOTAL = {"sec": 0.0}
_real_sleep = time.sleep

# --- правка №19: счётчик сети и контрфактической экономии --------------------
# Сколько HTTP-запросов сделал прогон (Beatport считает отдельно в bp_patch),
# и сколько запросов мы НЕ сделали, потому что сработали алиасы по artistId
# или офлайн-пропуски ленивых кандидатов (№18.4) — это ответ на вопрос
# «а что было бы без artistId»: сравнение уходит в лог как оценка.
_REQ_TOTAL = {"itunes": 0, "other": 0}
_REQ_SAVED = {"req": 0, "alias": 0, "lazy": 0}
_LAZY_SKIP_NORM = {}   # счётчик пропущенных ленивых кандидатов за прогон (в памяти)
def _sanitize_catalog_dates(cat, save_path=None):
    """Фантом-фильтр: bare-дату каталога (без времени — от скрапера) сверяем
    с iTunes API, если тот же альбом встречается и с датой с временем.
    iTunes-дата канонична; чинится на месте и сохраняется обратно."""
    import json as _json, re as _re, urllib.request as _uq, urllib.parse as _up
    def _toks(name):
        ws = [t for t in _re.split(r'[^a-zа-я0-9]+', (name or '').lower()) if len(t) > 2]
        return set(ws) or {''}
    _map_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache', 'phantom_fixed.json')
    _net = {"calls": 0, "cap": 20}
    try:
        _fixed = _json.load(open(_map_path, encoding='utf-8'))
    except Exception:
        _fixed = {}
    def _itunes_date(artist, album):
        try:
            url = 'https://itunes.apple.com/search?' + _up.urlencode(
                {'term': f'{artist} {album}', 'entity': 'song', 'limit': 10, 'country': 'GB'})
            req = _uq.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            res = _json.loads(_uq.urlopen(req, timeout=15).read().decode('utf-8')).get('results', [])
        except Exception:
            return None
        want = _toks(album)
        best = None
        for r in res:
            rd = r.get('releaseDate') or ''
            if not rd or 'T' not in rd:
                continue
            got = _toks(r.get('collectionName') or '')
            if len(want) and len(want & got) / len(want) >= 0.5:
                if best is None or rd < best:
                    best = rd
        return best
    changed = 0
    try:
        for pref, entry in list((cat or {}).items()):
            rels = entry.get('releases') or []
            artist = (entry.get('artist') or (pref[2:] if str(pref).startswith('a:') else pref) or '').strip()
            for rel in rels:
                d = str(rel.get('date') or '')
                if not d or 'T' in d:
                    continue
                alb = rel.get('album') or ''
                if not alb:
                    continue
                want = _toks(alb)
                dup = any(r2 is not rel and 'T' in str(r2.get('date') or '')
                          and len(want & _toks(r2.get('album') or '')) / max(len(want), 1) >= 0.5
                          for r2 in rels)
                if not dup:
                    continue
                fkey = f'{artist}||{alb}'.lower()
                _cached = _fixed.get(fkey)
                if fkey in _PHANTOM_KEEP or _cached == 'none':
                    continue
                if isinstance(_cached, int): _cached = {'n': _cached, 't': 0}
                if isinstance(_cached, dict):
                    _n = _cached.get('n', 0)
                    if _n and __import__('time').time() - _cached.get('t', 0) > _PHANTOM_MISS_TTL: _n = 0
                if _cached and not isinstance(_cached, dict):
                    itd = _cached
                else:
                    _miss_n = _n if isinstance(_cached, dict) else 0
                    if _net["calls"] >= _net["cap"]: continue
                    _net["calls"] += 1
                    _net["pf_att"] = _net.get("pf_att", 0) + 1
                    _tracked_sleep(15.0 if _miss_n >= _PHANTOM_MISS_LIMIT - 1 else 3.0)
                    _neterr = False
                    try: itd = _itunes_date(artist, alb)
                    except Exception as _e:
                        itd = None; _neterr = True
                        _net["pf_neterr"] = _net.get("pf_neterr", 0) + 1
                        print(f'  [фантом-фильтр] {artist} — {alb}: сетевой сбой ({_e})')
                    if not _neterr:
                        if itd is None:
                            _n2 = _miss_n + 1
                            if _n2 >= _PHANTOM_MISS_LIMIT:
                                _fixed[fkey] = 'none'
                                _net["pf_closed"] = _net.get("pf_closed", 0) + 1
                                print(f'  [фантом-фильтр] {artist} — {alb}: {_PHANTOM_MISS_LIMIT} прогонов без даты')
                            else:
                                _fixed[fkey] = {'n': _n2, 't': int(__import__('time').time())}
                                _net["pf_new"] = _net.get("pf_new", 0) + 1
                            try:
                                _json.dump(_fixed, open(_map_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                            except OSError: pass
                        else:
                            _net["pf_found"] = _net.get("pf_found", 0) + 1
                if itd:
                    rel['date'] = itd
                    for r2 in rels:
                        if r2 is not rel and len(want & _toks(r2.get('album') or '')) / max(len(want), 1) >= 0.5:
                            r2['date'] = itd
                    changed += 1
                    if _fixed.get(fkey) != itd:
                        print(f'  [фантом-фильтр] {artist} — {alb}: bare-дата заменена на {itd}')
                        _fixed[fkey] = itd
                        try:
                            _json.dump(_fixed, open(_map_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                        except OSError:
                            pass
    except Exception as _e:
        print(f'  [фантом-фильтр] сбой, каталог не тронут: {_e}')
    if changed and save_path:
        try:
            _json.dump(cat, open(save_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        except OSError:
            pass
    if _net["calls"]:
        print(f'  [фантом-фильтр] сетевых запросов за прогон: {_net["calls"]}')
        if _net.get("pf_att"):
            print(f'  [фантом-фильтр] итог: попыток {_net.get("pf_att",0)}, найдено {_net.get("pf_found",0)}, новые промахи {_net.get("pf_new",0)}, none {_net.get("pf_closed",0)}, сбоев {_net.get("pf_neterr",0)}')
    try:
        _json.dump(_fixed, open(_map_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    except OSError:
        pass
    return cat


def _tracked_sleep(sec):
    try: sec = float(sec)
    except (TypeError, ValueError): sec = 0.0
    _PAUSE_TOTAL["sec"] += sec
    return _real_sleep(sec)

def _pause_fmt(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"

import traceback
try:
    import bp_patch as _BP_MOD
    from bp_patch import bp_enrich_release
except Exception as _bp_import_e:  # bp_patch.py не найден или бит — обогащение отключено
    _BP_MOD = None
    def bp_enrich_release(*_a, **_k):
        raise RuntimeError(f"bp_patch не загружен ({_bp_import_e})")
    print(f"!!! bp_patch не загружен — Beatport-обогащение отключено: {_bp_import_e}")

def _bp_req_n():
    """№19: счётчик запросов Beatport из bp_patch (нет модуля/нет атрибута — 0)."""
    try:
        return int(getattr(_BP_MOD, "_BP_REQ", {"n": 0})["n"])
    except Exception:
        return 0
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher

try:
    from yutipy.itunes import Itunes
    HAS_YUTIPY = True
except Exception:
    Itunes = None
    HAS_YUTIPY = False



BASE_DIR = os.path.dirname(os.path.abspath(__file__))

IS_ANDROID = "android" in sys.platform.lower() or os.path.exists("/data/data/com.termux")
if IS_ANDROID:
    INBOX_DIR = "/storage/emulated/0/Music/Inbox"
    DONE_DIR = "/storage/emulated/0/Music/Done"
else:
    INBOX_DIR = r"E:\Music\Inbox"
    DONE_DIR = r"E:\Music\Done"
NOFOUND_DIR = os.path.join(DONE_DIR, "Не найдено")
REPORT_PATH = os.path.join(BASE_DIR, "not_found.txt")
# вся служебная жизнь скрипта (кэши и обложки) живёт в одной папке cache/
import shutil as _shutil
CACHE_DIR = os.path.join(BASE_DIR, "cache")
try:
    os.makedirs(CACHE_DIR, exist_ok=True)
    # разовый перенос старых файлов из BASE_DIR в cache/ (если ещё там)
    for _name in ("cache.json", "artist_cache.json", "album_cache.json", "time_slots.json"):
        _old = os.path.join(BASE_DIR, _name)
        _new = os.path.join(CACHE_DIR, _name)
        if os.path.exists(_old) and not os.path.exists(_new):
            _shutil.move(_old, _new)
    _old_dir = os.path.join(BASE_DIR, "cover_cache")
    _new_dir = os.path.join(CACHE_DIR, "cover_cache")
    if os.path.isdir(_old_dir) and not os.path.isdir(_new_dir):
        _shutil.move(_old_dir, _new_dir)
except OSError:
    CACHE_DIR = BASE_DIR  # не смогли создать папку — работаем по-старому

CACHE_PATH = os.path.join(CACHE_DIR, "cache.json")
ARTIST_CACHE_PATH = os.path.join(CACHE_DIR, "artist_cache.json")  # каталоги артистов (скан релизов)
ARTIST_CACHE_TTL_DAYS = 5   # через столько дней каталог артиста обновляется из сети
ALBUM_CACHE_PATH = os.path.join(CACHE_DIR, "album_cache.json")  # треклисты альбомов/сборников по названию
ALBUM_CACHE_TTL_DAYS = 30   # через столько дней треклист альбома обновляется из сети

TIME_SLOTS_PATH = os.path.join(CACHE_DIR, "time_slots.json")

# --- Схема времени релиза в комментарии ---
# Типовых блоков больше нет. Первый релиз дня занимает 01:00:00; следующий
# релиз ставится на минуту позже старта предыдущего (01:01:00 и т. д.).
# Если эти секунды уже заняты другим релизом — шаг в минуту делается от
# конца занятого слота, и так пока не найдётся свободное место. Треки
# внутри релиза идут с шагом SLOT_STEP секунд. Слоты фиксируются в
# time_slots.json — повторные прогоны дают то же время. Старые записи
# блочной схемы (блоки 0-3) читаются как есть: их время = блок*BLOCK_LEN
# + смещение. Если у файла уже есть комментарий с той же датой релиза —
# время сохраняется, реестр не пересчитывается (уточнение релиза — сингл
# оказался треком EP и т. п. — время не двигает).
TRACK_TIME_DESC = True   # True: трек 1 получает наибольшее время в релизе

RELEASE_DATE_FIX = {  # ручные поправки дат: norm_rel(альбом) -> дата релиза
    "freqs volume 3 album sampler": "12 November 2026",
}
SLOT_STEP = 2            # шаг между треками внутри релиза, сек
RELEASE_GAP = 60         # шаг между релизами одного дня, сек (1 минута)
DAY_START = 3600         # первый релиз дня начинается в 01:00:00
DAY_LEN = 24 * 3600      # длительность суток для распределения слотов, сек
BLOCK_LEN = 6 * 3600     # длина блока старой схемы (только для чтения старых записей реестра)
TYPE_BLOCK = {"Single": 0, "EP": 1, "Album": 2, "LP": 2, "Compilation": 3}  # легаси старой схемы
SCRIPT_VERSION = (
    "v6.7: правка №30 — (№30, bp_patch) устранена маскировка сноса пары дат свежим штампом: "
    "предштамп data[\"pv\"] = _PV_STAMP перед _apply (cache-маршрут и сетевой маршрут) убран — "
    "штамп стоял ДО вердикта pair-чека и делал _stale_pair ложью, из-за чего фантомная пара "
    "переживала вердикт «раннего не найдено» (кейс Para — IKR: фантом «9 октября» выжил после "
    "Beatport-проверки); теперь _apply сам сносит неподтверждённую пару, возвращает дату на релиз "
    "и штампует на обоих исходах; легитимные пары (кейс Kung Fu Jive) каждый прогон честно "
    "переписываются свежим вердиктом — регрессии нет; "
    "(№30, тегер №2) при pair_checked_no_early чистятся не только файловая вторая дата, "
    "но и поля пары в data (second_released, single_confirmed, first_type) — страховка для "
    "офлайн-маршрутов; "
    "(№30, тегер №3) антифантом в _ep_single_reverse: дата EP, взятая из карточки релиза, "
    "помечается ep_from_card; кандидаты раннего сингла той же коллекции (collectionId) или той же "
    "трековой записи (trackId) пропускаются в сетевом поиске и в обоих каталоговых переборах "
    "(это трековая запись самого EP, а не «сингл»); потолок треков кандидата смягчён tc > 6 → tc > 2 "
    "(настоящая карточка сингла — 1–2 трека); ветка «дата трека раньше даты EP» распознаёт фантом "
    "преордера и возвращает дату на карточку релиза без записи пары; "
    "(№30, тегер №4) антифантом в finalize_release: дата трековой записи той же коллекции "
    "не попадает в all_dated, res_d < first_d берёт этот флаг под гвард — фантомная ранняя дата и "
    "маркер first_type «EP» при раннем сингле больше не воспроизводятся; в ветке «пары нет» "
    "заодно чистится single_confirmed; "
    "(№30, тегер №5) убран дубль вызова _fetch_itunes_catalog в _fetch_catalog_live — "
    "каждая сборка каталога дешевле вдвое (включая монстров на 91 релиз); "
    "(№30, тегер №6) алиасы имён артистов: хелперы _alias_pin / _artist_aid_for_name / "
    "_catalog_by_aid / _alias_copy_catalog; пин написания имени (и ведущего артиста коллаба) за "
    "artistId ставится в _catalog_sync_artist — только из доверенного источника (artistId из "
    "карточки трека файла) и на artistId-маршруте _fetch_catalog_live (по-именная сборка может "
    "resolve-нуть чужого одноимённика — закреплять нельзя); перед сборкой каталога по имени — "
    "проверка пина: artistId уже закреплён → каталог переиспользуется без сети и без паузы "
    "(сборка по имени с риском чужого одноимённика не выполняется в принципе: кейсы «Para» "
    "1305366492 и «Myriad» 1435373169); в ветке одноимённика _catalog_sync_artist перед "
    "пересборкой — копирование свежего каталога по artistId (кейс Firepower: 53 запр. -> 0, "
    "соло-файлы коллабов — в ноль); записи alias: безопасны для всех сканеров кеша — проходят "
    "скреры _sanitize_catalog_dates и _heal_catalog_types пустыми циклами, TTL-проверки их не "
    "задевают; ошибочный пин самолечится — каждый файл перепроверяет artistId и перезаписывает; "
    "эффект прогона Para: 167 запр. -> 2 на четыре файла, дата EP чистая 20.11.2026 без пары, "
    "один общий слот EP; прогон на старом кеше дал тот же результат — патчи не зависят от свежести кеша; "

    "v6.6.15: Bandcamp — фолбэк-парсер exclusive-страниц (data-tralbum пуст: "
    "треклист/дата/обложка из видимой разметки, оба порядка даты), "
    "фолбэки номера трека (tracknum → позиция в trackinfo → видимый треклист); "

    "v6.6.14: №21.1 — вторая дата из файла/кеша ПОЗЖЕ первой при пустом single_confirmed "
    "сверяется офлайн со свежим каталогом артиста; релиза с этим треком и этой датой нет — "
    "дата не пишется и не хранится в кеше (кейс «Spend It All»: в теги попала дата "
    "промо-поста Dispatch вместо релиза); каталог недоступен — дата не трогается; "
    "compilation-файлы пропускаются, как в later_rescan; "

    "правка №19.1–19.5 — (№19.1) неудачная сборка каталога по имени запоминается за прогон "
    "и не повторяется (кейс «Genic & Gusto»: три попытки по имени перед artistId-сборкой), "
    "строка «сохранён» печатается и на artistId-маршруте; "
    "(№19.2) кандидат пары дат обязан нести всех артистов файла; "
    "(№19.3) приоритет кандидата с ожидаемой датой — подтверждён в сортировке _search_release_all (dr), "
    "без правок; "
    "(№19.4) диагностика: имя/id/дата релиза-источника в строке «добрал» Beatport, "
    "при паре дат — имя и артисты раннего релиза, отклонённые по артистам кандидаты видны в логе; "
    "(№19.5) file_dur уходит в bp_enrich_release, треки пары дат сверяются по времени ±3 с; "

    "v6.6.11: правка №19 — секундомер: счётчик HTTP-запросов (iTunes/Beatport/прочее) и паузы "
    "в итог прогона, пофайловая строка «сеть: N запр. / пауза M с» после каждого файла; "
    "контрфактическая экономия сети: алиас каталога по artistId печатает «сэкономлено ~N запр.» "
    "(мера — реальная стоимость сборки build_req, у старых записей оценка ~2 запр./релиз, минимум 20), "
    "офлайн-пропуски ленивых кандидатов (№18.4) считаются по порогу повторов в памяти прогона; "
    "итог: строка «Сеть: X запр. (...)» и «Сэкономлено сетью (оценка)»; "

    "v6.6.10: правка №18.6 — маркер «первого релиза» (first_type) пишется только для релиза "
    "строго раньше источника тегов (<= → < во всех точках: скан по кешу, _later_rescan, "
    "автообновление каталога, finalize_release); гигиена: маркер без строго более раннего кандидата "
    "при релизе той же даты стирается — кейс Sprouted (first_type «Single» при тегах от LP той же даты) "
    "больше не воспроизводится; строка «первая дата — релиз» не врёт при равных датах; "

    "v6.6.9: правка №18.3–18.5 — ретрай none-кеша Beatport при пустом каталожнике; "
    "ленивый кандидат не строит каталог при подтверждённом офлайн-треке; "
    "тег artist/USLT/композитор от имени файла, а не от сплющенной кеш-записи; "
    "«(Single)» в USLT при EP/LP убран; "

    "v6.6.8: правка №17 — полный ключ артиста первым в скане: разрез «&» остаётся для ПОИСКА "
    "(коллаб может жить на сольном релизе участника), но сетевая сборка каталога идёт по полному имени, "
    "а разрезанные части стали ленивыми кандидатами как фиты (кеш + счётчик порога) — "
    "«Gabriel»-монстр на 100 запросов больше не собирается; "
    "точное совпадение имени артиста приоритетнее same_artist-подстроки при выборе из выдачи musicArtist; "
    "метка [EP]/[LP] в имени альбома главнее счётчика треков (Kinetic Cinema [EP] — EP, а не LP; "
    "исключение: [Single] при 3 треках — Apple-случай, исправляется в EP, как в v6.4; "
    "для VA-сборников метка не главнее is_compilation); "

    "v6.6.7: правка №16 — каталоги коллабораций алиасятся по artistId: свежий каталог с тем же штампом "
    "под другим ключом («GLXY & DRS», «GLXY & Degs», «GLXY & Halogenix» — один и тот же artistId GLXY) "
    "переиспользуется без сети и без паузы 10 с; сообщения о переезде тегов называют трек "
    "и отличают переезд от подтверждения на том же релизе; "

    "v6.6.5: правка №13 — сверка каталога по artistId работает и на кеш-попадании: "
    "artistId берётся lookup'ом по trackId (один запрос) и сохраняется в cache.json — "
    "следующие прогоны сверяются без запроса; "

    "v6.6.4: правка №12 — каталог артиста сверяется с artistId трека из резолва "
    "(жанр судьёй не служит: у iTunes жанры расставляет дистрибьютор, одноимённые артисты могут "
    "совпасть по жанру); чужой одноимённый каталог пересобирается по ID трека, "
    "каталог штампуется artist_id, записи релизов — aid; "

    "v6.6.3: правка №11 — фолбэк альбома для Beatport-патча больше не глотает NameError: "
    "album на момент вызова обогащения не определён, из-за чего каталожник брался от одноимённого сингла; "
    "правка №10 — продолжения-треки (Pt. II, Part 2) в скане каталога считаются другим треком, "
    "а не совпадением (пара дат «Don't Tell» больше не уезжает в 28 May 2021); "

    "v6.6.2: правка №7 — альбом из кеша передаётся Beatport-патчу как фолбэк, когда альбома в файле нет "
    "(каталожник больше не берётся от одноимённого сингла); "
    "правка №8 — убраны дубли строк лога «Обложка: из кэша» и «Тип релиза» "
    "(пометка «из кеша релиза» теперь в одной строке); "
    "правка №9 — сбой загрузки bp_patch печатается в шапке прогона, а не глотается молча; "

    "v6.6.1: правка №6.1 — ремикс-подсказка альбома не отбрасывается молча, "
    "а передается Beatport-патчу под проверкой треклиста; кандидат названия берется из тега файла; "

    "v6.6: правка №6 — зеркальный маркер (Single)/(EP) из файла сверяется с датой релиза "
    "(совпала — флаг не поднимается); бронь «1 слот вместо N» только при подтверждённой паре дат "
    "(second_released/first_type); "

    "v6.5: правка №5 — контракт «альбом в файле» сквозь finalize_release "
    "(misматч Single/EP -> один повторный заход в фолбэк альбома с отыгрышем compilation_single_override); "

    "v6.4: альбом-кеш (треклисты альбомов/сборников на диске, TTL 30 дней; офлайн-поиск трека "
    "в кеш-сборнике до сети; офлайн-lookup треклиста по collectionId); каталог-first (офлайн-скан до сети); "
    "полный скан релизов с треком; теги от первого альбома; лейбл через «/»; досмотр кэша later_checked; "
    "автообновление кэша из каталога; TTL 6 дней; допуск ±3 с; Apple «- Single» у 3-трековых EP "
    "исправляется в EP; типы релизов по числу треков; дедуп дублей каталогов; SSL-фолбэк обложек; "
    "повторы треклистов при сборке каталога — неполный каталог не кешируется; лимит каталога 200 релизов; "
    "маркер (Single)/(EP) в Released — только при отличии от типа релиза; автопауза 403 с бюджетом "
    "и отложкой файлов; гэп 3 с и окно 20 запросов к iTunes; пауза 20 с после сборки каталога; "
    "каталог, собранный в прогоне, не пересобирается; ленивые фиты — каталог из кеша, сборка на пороге "
    "повторов; автообновление кэша принимает более раннюю дату; ключи брони по collectionId "
    "с легаси-фолбэком по имени; кеш типа релиза по collectionId; нормализация жанра и альбомного "
    "артиста из RU-стора; честные сообщения обложек; файл без номера трека — в «Не найдено»"
)
print(f"=== Автотегирование — {SCRIPT_VERSION} ===")


COVER_SIZE = 1200
DUR_TOL = 3              # допуск при сверке длительности файла и трека из поиска
CAT_DUR_TOL = 3          # допуск при сверке с каталогом артиста (±3 с, как у файла)
CAT_DUR_NEAR = 10        # расхождения 3–10 с не участвуют в выборе, но видны в логе
ARTIST_CACHE_VERSION = 3 # версия формата artist_cache.json (v3: + лейбл и жанр релиза)
DEBUG = False  # True — печатать подробную диагностику [DEBUG]

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

try:
    from mutagen.id3 import (ID3, TIT2, TPE1, TALB, TPE2, TCON, TCOM, TPUB,
                             TRCK, TYER, USLT, APIC, COMM)
    HAS_MUTAGEN = True
except Exception:
    HAS_MUTAGEN = False

try:
    from mutagen.flac import FLAC, Picture as FLAC_PICTURE
    HAS_FLAC = True
except Exception:
    HAS_FLAC = False

try:
    from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
    HAS_MP4 = True
except Exception:
    HAS_MP4 = False

_COPYRIGHT_LOOKUP_CACHE = {}
_RELEASE_TYPE_CACHE = {}  # collectionId -> тип релиза (единый для всех треков релиза)

# ---------------------------------------------------------------- Сетевые функции

# --- Предохранитель iTunes (403) и повторные заходы ---
ITUNES_BLOCK_BASE = 60      # первый 403 — запросы к iTunes приостанавливаются на минуту
ITUNES_BLOCK_MAX = 900      # потолок паузы — 15 минут (эскалация при повторных 403)
ITUNES_MIN_GAP = 3.0        # интервал между запросами в осторожном режиме (после 403), с
ITUNES_COOLDOWN_RESET = 300 # столько секунд без 403 — и осторожный режим снимается
ITUNES_RETRY_PAUSE = 60     # дополнительная пауза перед повторным заходом в iTunes, с
ITUNES_MAX_RETRIES = 2      # сколько раз трек повторно ищется в iTunes после 403
_ITUNES_BLOCK = {"until": 0.0, "level": 0, "last_403": 0.0}
_ITUNES_LAST_REQUEST = {"t": 0.0}
# --- Постоянная вежливость к Apple: гэп + окно запросов ---
ITUNES_GAP_NOMINAL = 2    # постоянный интервал между запросами к iTunes, с (~20/мин — лимит Apple)
ITUNES_BURST_LIMIT = 20     # сколько запросов в окне до паузы
ITUNES_BURST_PAUSE = 5     # пауза после окна запросов, с
ITUNES_CATALOG_PAUSE = 10   # пауза после сборки каталога артиста, с
_ITUNES_BURST = {"n": 0}
# --- Автопауза при 403 и отложка файлов ---
ITUNES_TOTAL_WAIT_MAX = 600 # суммарный бюджет ожидания при 403 на один файл, с
DEFER_COOLDOWN = 300        # кулдаун отложенного файла в Inbox, с
DEFER_MAX_ATTEMPTS = 2      # максимум отложек файла за прогон
_DEFER = {}                 # имя файла -> время, когда можно снова обрабатывать
_DEFERRED = {}              # имя файла -> сколько раз отложен за прогон
_PROCESS_NOW = {"ok": False}  # флаг «провал из-за блокировки iTunes», читается в process_file
_ARTIST_JUST_BUILT = set()  # артисты, каталог которых собран из сети в этом прогоне
_TRACK_ARTIST_ID = {}   # artistId треков по trackId за прогон (правка №12)
_CAT_SYNC_LOCK = set()  # артисты, чей каталог уже пересобран по artistId в этом прогоне
_CATALOG_BYNAME_FAILED = set()  # №19.1: артисты, чья сборка каталога по имени провалилась за прогон
_CATALOG_BYNAME_SKIP_NOTE = set()  # №19.1: чтобы «пропускаю» печатался один раз на артиста

def itunes_blocked():
    return time.time() < _ITUNES_BLOCK["until"]

_SSL_FAIL = {"hit": False}
_SSL_CTX = None

def _ssl_context(verify=True):
    global _SSL_CTX
    if not verify:
        return ssl._create_unverified_context()
    if _SSL_CTX is None:
        try:
            import certifi
            _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            _SSL_CTX = ssl.create_default_context()
    return _SSL_CTX

def http_get(url, timeout=15, extra_headers=None, verify=True):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }
    if extra_headers:
        headers.update(extra_headers)
    is_itunes = "itunes.apple.com" in url
    if is_itunes:
        if itunes_blocked():
            return None  # предохранитель: запросы к iTunes приостановлены, не штормим
        # Гэп: постоянный номинальный интервал между запросами к iTunes
        # (~20/мин — официальный потолок Search API). В осторожном режиме
        # (был 403 недавно) интервал не меньше ITUNES_MIN_GAP.
        if _ITUNES_BLOCK["level"] > 0:
            if time.time() - _ITUNES_BLOCK["last_403"] > ITUNES_COOLDOWN_RESET:
                _ITUNES_BLOCK["level"] = 0
        gap_need = ITUNES_GAP_NOMINAL if _ITUNES_BLOCK["level"] == 0 else max(ITUNES_GAP_NOMINAL, ITUNES_MIN_GAP)
        gap = time.time() - _ITUNES_LAST_REQUEST["t"]
        if gap < gap_need:
            _tracked_sleep(gap_need - gap)
        _ITUNES_BURST["n"] += 1
        if _ITUNES_BURST["n"] >= ITUNES_BURST_LIMIT:
            _ITUNES_BURST["n"] = 0
            print(f"  iTunes: {ITUNES_BURST_LIMIT} запросов — пауза {ITUNES_BURST_PAUSE} с")
            _tracked_sleep(ITUNES_BURST_PAUSE)
        _ITUNES_LAST_REQUEST["t"] = time.time()
    # правка №19: счёт запроса — после предохранителя блокировки, заблокированные не считаются
    _REQ_TOTAL["itunes" if is_itunes else "other"] += 1
    delays = [3, 8, 15]  # паузы при ответе 429 (Apple лимитирует частоту запросов)
    for attempt in range(len(delays) + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context(verify)) as resp:
                if is_itunes:
                    _ITUNES_BLOCK["level"] = 0  # успешный ответ — эскалация сброшена
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < len(delays):
                _tracked_sleep(delays[attempt])
                continue
            if e.code == 403 and is_itunes:
                now = time.time()
                _ITUNES_BLOCK["last_403"] = now
                if now >= _ITUNES_BLOCK["until"]:
                    _ITUNES_BLOCK["level"] = min(_ITUNES_BLOCK["level"] + 1, 5)
                    block = min(ITUNES_BLOCK_BASE * (2 ** (_ITUNES_BLOCK["level"] - 1)), ITUNES_BLOCK_MAX)
                    _ITUNES_BLOCK["until"] = now + block
                    print(f"  iTunes: 403 — Apple ограничил запросы с этого IP. Запросы к iTunes приостановлены на {int(block)} с")
            print(f"  Сеть: ошибка получения {url} ({e})")
            return None
        except Exception as e:
            if isinstance(e, ssl.SSLError) or (isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), ssl.SSLError)) or "certificate verify failed" in str(e).lower():
                _SSL_FAIL["hit"] = True
            print(f"  Сеть: ошибка получения {url} ({e})")
            return None
    return None

_URL_CACHE = {}

def get_json(url, extra_headers=None):
    if url in _URL_CACHE:
        return _URL_CACHE[url]
    raw = http_get(url, extra_headers=extra_headers)
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception as e:
        print(f"  Сеть: ошибка разбора ответа ({e})")
        return None
    _URL_CACHE[url] = data
    return data


# ---------------------------------------------------------------- нормализация и сравнение

def norm_rel(s):
    s = (s or "").lower().replace("_", " ").replace("\u2019", "'")
    s = re.sub(r"[^\w\s]+", " ", s)
    s = re.sub(r"\bvol\.?\b", "volume", s)
    s = re.sub(r"\bpt\.?\b", "part", s)
    return re.sub(r"\s+", " ", s).strip()

def norm_key(artist, title):
    return f"{norm_rel(artist)}||{norm_rel(title)}"

def _strip_feat(s):
    if not s:
        return ""
    s = re.sub(r'[\(\[]\s*(?:feat\.?|ft\.?|featuring)\s+[^\)\]]*[\)\]]', ' ', s, flags=re.I)
    return s

def fuzzy_ratio(a, b):
    return SequenceMatcher(None, a, b).ratio() * 100

NUM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
             "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
             "twenty": 20}
ROMAN_RE = re.compile(r"^(?:i{1,3}|iv|vi{0,3}|ix|x|xi{0,3}|xii{0,2}|xli?v?i{0,3}|l|xci?i{0,2}|c)$", re.I)

def _num_tokens(s):
    out = []
    for w in re.findall(r"\w+", s):
        if w.isdigit():
            out.append(int(w))
        elif w in NUM_WORDS:
            out.append(NUM_WORDS[w])
    return out

def _nums_agree(na, nb):
    xa, xb = _num_tokens(na), _num_tokens(nb)
    if xa and xb:
        return sorted(xa) == sorted(xb)
    return True

def _strip_volume_tokens(s):
    return re.sub(r"\bvolume\b", "", s).strip()

def _token_digit_diff(na, nb):
    ta, tb = re.findall(r"\w+", na), re.findall(r"\w+", nb)
    if len(ta) != len(tb) or not ta:
        return False
    if len(ta) < 2:
        return False
    diffs = [i for i, (x, y) in enumerate(zip(ta, tb)) if x != y]
    if len(diffs) != 1:
        return False
    x, y = ta[diffs[0]], tb[diffs[0]]
    if ROMAN_RE.fullmatch(x) or ROMAN_RE.fullmatch(y):
        return False
    return x.isdigit() != y.isdigit()

REMIXER_RE = re.compile(r"\b(?:remix(?:es)?|remixed|rework(?:ed)?|flip|bootleg|vip)\b", re.I)
MIXPAREN_RE = re.compile(r"\s*[\(\[][^)\]]*(?:mix|edit|version)[^)\]]*[\)\]]", re.I)
QUALITY_RE = re.compile(r"\b(?:original|radio|extended|club|album|instrumental|main|short|single|clean|explicit|continuous|mix|mixes|edit|edits|version|versions)\b", re.I)

def _strip_mix_suffix(s):
    prev = None
    while prev != s:
        prev = s
        m = MIXPAREN_RE.search(s)
        if m:
            content = m.group(0).strip("()[] ")
            residue = QUALITY_RE.sub(" ", content).strip()
            if not residue and not REMIXER_RE.search(content):
                s = (s[:m.start()] + s[m.end():]).strip()
                continue
        break
    return s.strip()

def _mask_words(s):
    return re.findall(r"[\w*]+", (s or "").replace("_", " "))

def _mask_match(a, b):
    wa, wb = _mask_words(a), _mask_words(b)
    if len(wa) != len(wb):
        return False
    for x, y in zip(wa, wb):
        if x == y:
            continue
        if len(x) != len(y):
            return False
        for cx, cy in zip(x, y):
            if cx != cy and cx != "*" and cy != "*":
                return False
    return True

def is_censored_pair(a, b):
    a, b = (a or ""), (b or "")
    if "*" not in a and "*" not in b:
        return False
    return _mask_match(a, b)

def compare_release(a, b):
    a, b = _strip_feat(a or ""), _strip_feat(b or "")
    na, nb = norm_rel(a), norm_rel(b)
    if not na or not nb:
        return None
    if na == nb:
        return 1
    if not _nums_agree(na, nb):
        return None
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    if long_.startswith(short + " ") or (len(short) >= 3 and re.search(r"(?<!\w)" + re.escape(short) + r"(?!\w)", long_)):
        return 2
    if fuzzy_ratio(na, nb) >= 85:
        return 3
    if _strip_volume_tokens(na) and _strip_volume_tokens(na) == _strip_volume_tokens(nb):
        return 4
    if _token_digit_diff(na, nb):
        return 4
    if _mask_match(a, b):
        return 6
    return None

def same_artist(a, b):
    na, nb = norm_rel(a), norm_rel(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    pa = {norm_rel(x) for x in split_artists(a) if norm_rel(x)}
    pb = {norm_rel(x) for x in split_artists(b) if norm_rel(x)}
    if pa and pb and (pa == pb or pb < pa or pa < pb):
        return True
    if re.search(r"(?<!\w)" + re.escape(na) + r"(?!\w)", nb):
        return True
    if re.search(r"(?<!\w)" + re.escape(nb) + r"(?!\w)", na):
        return True
    first_a = re.split(r"[,;&]|\bfeat\.?\b|\bft\.?\b|\bvs\.?\b|\bwith\b", na)[0].strip()
    first_b = re.split(r"[,;&]|\bfeat\.?\b|\bft\.?\b|\bvs\.?\b|\bwith\b", nb)[0].strip()
    if first_a and (first_a == nb or first_b == na):
        return True
    if first_a and first_a == first_b:
        return True
    sa, sb = (na, nb) if len(na) <= len(nb) else (nb, na)
    ta, tb = re.split(r"\s+", sa), re.split(r"\s+", sb)
    if len(ta) < len(tb) and tb[:len(ta)] == ta:
        return True
    return False

def same_artists_strict(a, b):
    na, nb = (a or "").strip(), (b or "").strip()
    if not na or not nb:
        return False
    if norm_rel(na) == norm_rel(nb):
        return True
    if is_censored_pair(na, nb):
        return True
    pa = {norm_rel(x) for x in split_artists(na) if norm_rel(x)}
    pb = {norm_rel(x) for x in split_artists(nb) if norm_rel(x)}
    if pa and pb and (pa == pb or pa < pb or pb < pa):
        return True
    return False

_VARIANT_RE = re.compile(
    r"\b(?:instrumental(?:\s+(?:mix|edit|version))?|radio\s+(?:edit|mix|version)|club\s+(?:mix|edit)|"
    r"extended\s+(?:mix|edit|version)|dub\s+(?:mix|version)|original\s+(?:mix|version)|"
    r"album\s+(?:mix|version)|acapella|a\s?cappella|short\s+(?:mix|edit|version)|"
    r"continuous\s+(?:mix|dj\s+mix)|dj\s+mix|clean\s+(?:mix|edit)|explicit\s+(?:mix|edit)|"
    r"main\s+(?:mix|version)|single\s+version|vip\s+mix)\b", re.I)

def _variant_content(s):
    m = _VARIANT_RE.search(s or "")
    return m.group(0).lower() if m else ""

def _variant_penalty(text, base):
    vt, vb = _variant_content(text), _variant_content(base)
    if vt and vt != vb:
        return 1
    return 0

def _hint_shares_title(album_name, title):
    """True, если имя альбома-подсказки состоит из слов самого трека
    (кандидат в «оригинал этого трека»). Сборники с чужими именами — False."""
    ta = set(re.findall(r"[a-z0-9а-яё]+", (title or "").lower()))
    tb = set(re.findall(r"[a-z0-9а-яё]+", (album_name or "").lower()))
    if not ta or not tb:
        return False
    ta.discard("remix"); tb.discard("remix")
    return len(ta & tb) >= 2 or (len(tb) == 1 and len(ta & tb) == 1)

REMIX_MARKER_RE = re.compile(r"\b(?:remix|remixed|rework|reworked|edit|vip|bootleg|flip)\b", re.I)
EDIT_VERSION_RE = re.compile(r"\b(?:radio|extended|club|original|album|explicit|clean|single|main|instrumental|continuous)\s+edits?\b", re.I)
def has_remix_marker(s): return bool(REMIX_MARKER_RE.search(s or ""))

UNOFFICIAL_RE = re.compile(r"\b(?:bootleg|unofficial(?:\s+remix)?|unreleased|flip)\b", re.I)
def is_unofficial(title):
    return bool(UNOFFICIAL_RE.search(title or ""))

SUFFIX_RE = re.compile(r"\s*(?:\[\s*(single|ep|lp|album|compilation)\s*\]|-\s*(single|ep|lp|album|compilation))\s*$", re.I)
TYPE_MAP = {"single": "Single", "ep": "EP", "lp": "Album", "album": "Album", "compilation": "Compilation"}

def clean_album(album):
    a = (album or "").strip()
    a = SUFFIX_RE.sub("", a)
    if re.fullmatch(r"\[\s*(?:single|ep|lp|album|compilation)\s*\]", a, re.I): return ""
    return a.strip()

def derive_type(album_str, track_count, cached_type, is_compilation=False):
    """ПРАВКА №17: метка [EP]/[LP]/[Album]/[Compilation] в имени альбома из
    файла главнее счётчика треков. Раньше count-derived Album перебивал метку
    («Kinetic Cinema [EP]» с 8 треками уходил в LP). Исключения: метка
    [Single] при трёх треках — это Apple-случай «- Single» у 3-трекового EP
    (v6.4) и исправляется в EP; для сборников (VA) метка EP/LP не главнее —
    is_compilation решает по-старому."""
    n = None
    if track_count:
        try:
            n = int(track_count)
        except (TypeError, ValueError):
            n = None
    st = None
    m = SUFFIX_RE.search((album_str or "").strip())
    if m:
        st = TYPE_MAP[(m.group(1) or m.group(2)).lower()]
    if st and st != "Single" and not is_compilation:
        return st
    if n is not None:
        if n > 6:
            return "Compilation" if is_compilation else "Album"
        if n <= 2:
            return "Single"
        if st == "Single" and n == 3:
            return "EP"  # Apple «- Single» у 3-трекового EP (v6.4)
        return "EP"
    if st == "Single" and n == 3:
        return "EP"
    if is_compilation:
        return "Compilation"
    if st:
        return st
    if cached_type in ("Single", "EP", "Album", "Compilation"):
        return cached_type
    return "Single"

def type_suffix(t):
    return {"Single": " [Single]", "EP": " [EP]", "Album": " [LP]", "Compilation": " [Compilation]"}.get(t, " [Single]")

# Локализованные строки из русского стора Apple -> каноничные значения
GENRE_MAP = {
    "джангл/драм-н-бэйс": "Drum & Bass",
    "драм-н-бэйс": "Drum & Bass",
    "джангл": "Drum & Bass",
    "электронная музыка": "Electronic",
    "танцевальная музыка": "Dance",
    "хип-хоп/рэп": "Hip-Hop",
    "хип-хоп": "Hip-Hop",
    "рэп": "Hip-Hop",
    "дабстеп": "Dubstep",
    "хаус": "House",
    "техно": "Techno",
    "электро": "Electro",
    "альтернативная музыка": "Alternative",
    "альтернативный": "Alternative",
    "рок": "Rock",
    "поп": "Pop",
}
ARTIST_MAP = {
    "разные исполнители": "Various Artists",
    "разные артисты": "Various Artists",
    "различные исполнители": "Various Artists",
    "various": "Various Artists",
}

def _norm_albumartist(s):
    return ARTIST_MAP.get(norm_rel(s), (s or "").strip())

_SENTINELS = {"none", "null", "?", "-", "unknown"}
def _clean_uslt(v):
    # №20.3: литералы-заглушки ("none" и пр.), записанные старыми прогонами,
    # не должны выживать в тегах и кеше - при чтении из файла глушим их
    v = (v or "").strip()
    return "" if v.lower() in _SENTINELS else v

def normalize_genre(g):
    g = (g or "").strip()
    if not g:
        return ""
    low = g.lower()
    if low in GENRE_MAP:
        return GENRE_MAP[low]
    if "drum" in low or "jungle" in low or "d&b" in low: return "Drum & Bass"
    if "dubstep" in low: return "Dubstep"
    if re.search(r"\b(?:hip[-\s]?hop|rap)\b", low): return "Hip-Hop"
    if "house" in low: return "House"
    if "techno" in low: return "Techno"
    if re.search(r"\belectro\b", low): return "Electro"
    if "танцев" in low: return "Dance"
    if "электрон" in low: return "Electronic"
    return g

def format_released(date_str):
    s = (date_str or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31: return f"{d} {MONTHS[mo - 1]} {y}"
    return s

def year_of(date_str):
    d = _parse_date(date_str)
    if d: return str(d.year)
    s = (date_str or "").strip()
    m = re.match(r"(\d{4})", s)
    return m.group(1) if m else ""

def split_artists(name):
    if not name: return []
    s = name.strip()
    s = re.sub(r"\s*(?:feat\.?|ft\.?|featuring)\s+", " ; ", s, flags=re.I)
    s = re.sub(r"\s*(?:vs\.?|versus)\s+", " ; ", s, flags=re.I)
    s = re.sub(r"\s+w/\s+", " ; ", s, flags=re.I)
    s = re.sub(r"\s+with\s+", " ; ", s, flags=re.I)
    parts = re.split(r"\s*[;&/,]\s*|\s+x\s+|\s*;\s*", s)
    out, seen = [], set()
    for p in parts:
        p = p.strip(" -\u2013\u2014.")
        if p and p.lower() not in seen:
            seen.add(p.lower()); out.append(p)
    return out

def join_artists(parts): return "; ".join(parts)

FEAT_RE = re.compile(r"\b(?:featuring|feat|ft)\.?\s*[:\-]?\s*(.+?)(?=\s*\)|\s*\]|$)", re.I)

def extract_feats(text):
    feats = []
    for m in FEAT_RE.finditer(text or ""):
        seg = m.group(1)
        for p in re.split(r"\s*(?:,|&|;|/|\bwith\b)\s*", seg, flags=re.I):
            p = p.strip(" -\u2013\u2014.")
            if p: feats.append(p)
    return feats

NON_REMIXERS = {"radio", "club", "extended", "original", "dub", "instrumental", "short", "single", "album", "main", "vip", "bootleg", "flip"}

def detect_remixer(title, artist):
    t = (title or "").strip()
    if not t: return "", False
    t = EDIT_VERSION_RE.sub(" ", t)
    segs = [s.strip() for s in re.split(r"\s*[-\u2013\u2014]\s*|\(|\)|\[|\]", t) if s.strip()]
    for i, seg in enumerate(segs):
        m = re.fullmatch(r"(?:by\s+)?(.+?)\s+(?:remix|rework|edit)s?", seg, re.I)
        if m:
            raw = m.group(1).strip(" -\u2013\u2014,.")
            raw = re.sub(r"^(?:feat|ft)\.?\s+", "", raw, flags=re.I)
            others = [o.lower() for j, o in enumerate(segs) if j != i]
            if raw and raw.lower() in NON_REMIXERS:
                continue
            explicit = len(segs) > 1 or any(c in raw for c in "&,;/") or re.search(r"\bx\b|\bfeat\.?\b|\bft\.?\b|\bvs\.?\b", raw, re.I)
            if raw and raw.lower() not in NON_REMIXERS and raw.lower() not in others and explicit:
                return join_artists(split_artists(raw)), True
            return join_artists(split_artists(artist)) if artist else "", True
        if re.fullmatch(r"(?:remix|rework|edit|vip|bootleg|flip)s?", seg, re.I):
            return join_artists(split_artists(artist)) if artist else "", True
    if re.search(r"\b(?:vip|bootleg|flip|remix|rework|edit)s?\b", t, re.I):
        return join_artists(split_artists(artist)) if artist else "", True
    return "", False

def build_composer(title, artist):
    remixer, is_remix = detect_remixer(title, artist)
    if is_remix:
        parts = split_artists(remixer) if remixer else split_artists(artist)
        note = "ремикс"
    else:
        parts = split_artists(artist)
        note = "исполнитель"
    out, seen = [], set()
    for p in parts:
        if p.lower() not in seen: seen.add(p.lower()); out.append(p)
    for f in extract_feats(title):
        if f.lower() not in seen: seen.add(f.lower()); out.append(f)
    return join_artists(out), note

def parse_filename(path):
    base = re.split(r"[\\/]", str(path))[-1]
    stem = os.path.splitext(base)[0]
    m = re.match(r"^(\d{1,3})\s*[-.)]\s+(.+?)\s+-\s+(.+)$", stem)
    if m: return m.group(2).strip(), m.group(3).strip()
    if " - " in stem: artist, title = stem.split(" - ", 1)
    elif " \u2013 " in stem: artist, title = stem.split(" \u2013 ", 1)
    else: artist, title = "", stem
    return artist.strip(), title.strip()

# ---------------------------------------------------------------- длительность

def get_file_duration(path):
    """Длительность аудиофайла в секундах или None."""
    try:
        from mutagen import File as MutagenFile
        m = MutagenFile(path)
        if m is not None and getattr(m, "info", None) and getattr(m.info, "length", None):
            return float(m.info.length)
    except Exception:
        pass
    return None

def fmt_time(sec):
    if sec is None: return "?:??"
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"

def result_duration(tr):
    """Длительность трека-кандидата в секундах или None."""
    if not tr: return None
    def _s(v, is_ms):
        try: v = float(v)
        except (TypeError, ValueError): return None
        if is_ms: v /= 1000.0
        if v <= 0 or v >= 36000: return None
        return v
    for k in ("duration_ms", "trackTimeMillis", "lengthMs"):
        v = _s(tr.get(k), True)
        if v: return v
    for k in ("duration", "duration_sec", "length"):
        v = _s(tr.get(k), False)
        if v: return v
    return None

FEAT_PAREN_RE = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring)\s+[^\)\]]*[\)\]]", re.I)
FEAT_WORD_RE = re.compile(r"\b(?:feat\.?|ft\.?|featuring)\b", re.I)

def simplify_search_term(s):
    t = (s or "").strip()
    if not t: return ""
    t = FEAT_PAREN_RE.sub(" ", t)
    t = FEAT_WORD_RE.sub(" ", t)
    t = re.sub(r"\(\s*\)|\[\s*\]", " ", t)
    t = re.sub(r"[\(\)\[\]]", " ", t)
    t = t.replace("&", " and ")
    t = re.sub(r"[\u2013\u2014]", " ", t)
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t

# ---------------------------------------------------------------- JSON-ремонт

def _balance_brackets(t):
    out, in_str, esc, stack = [], False, False, []
    for ch in t:
        if in_str:
            out.append(ch)
            if esc: esc = False
            elif ch == "\\": esc = True
            elif ch == '"': in_str = False
            continue
        if ch == '"': in_str = True; out.append(ch)
        elif ch in "{[": out.append(ch); stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            while stack and stack[-1] != ch: out.append(stack.pop())
            if stack: stack.pop(); out.append(ch)
        else: out.append(ch)
    if in_str: out.append('"')
    while stack: out.append(stack.pop())
    return "".join(out)

def repair_variants(text):
    t = text.strip()
    i = t.find("{")
    if i > 0: t = t[i:]
    variants = [t]
    closed = _balance_brackets(t)
    if closed != t: variants.append(closed)
    work = closed
    for _ in range(8):
        changed = False
        n = re.sub(r",\s*,+", ",", work)
        n = re.sub(r",\s*([\]}])", r"\1", n)
        n = re.sub(r",?\s*\"[^\"]*\"\s*:\s*(?=[\]}])", "", n)
        if n != work: work = n; changed = True
        if work not in variants: variants.append(work)
        if not changed: break
    work2 = work
    for _ in range(4):
        n = re.sub(r",\s*\"[^\"]*\"\s*(?=[\]}])", "", work2)
        if n != work2:
            work2 = n
            if work2 not in variants: variants.append(work2)
        else: break
    return variants

def load_json_repair(path):
    try:
        with open(path, "r", encoding="utf-8") as f: text = f.read()
    except FileNotFoundError: return {}
    except Exception as e:
        print(f"  Кэш: не удалось прочитать {path} ({e})")
        return {}
    for variant in repair_variants(text):
        try:
            data = json.loads(variant)
            if isinstance(data, dict):
                if variant != text: print(f"  {os.path.basename(path)}: файл восстановлен")
                return data
        except: continue
    print(f"  {os.path.basename(path)}: не удалось восстановить — начинаю с пустого")
    return {}

def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)

# ---------------------------------------------------------------- лейбл

COPYRIGHT_SIGN_RE = re.compile(r"(?:\u00a9|\u2117|\(c\)|\(p\)|&copy;|&#169;)\s*(?:\d{4}\s*)?(.*)", re.I)
LABEL_SUFFIX_RE = re.compile(
    r"(?:\s*,?\s*(?:Ltd\.?|Limited|LLC|L\.L\.C\.?|Inc\.?|Incorporated|GmbH|Co\.?|Corp\.?|Corporation|"
    r"S\.A\.?|B\.V\.?|N\.V\.?|SARL|SAS|PLC|Pty\.?(?:\s+Ltd\.?)?|AG|Oy|AB))\s*$", re.I)

def clean_label(label):
    s = (label or "").strip()
    if not s: return ""
    prev = None
    while prev != s:
        prev = s
        m = LABEL_SUFFIX_RE.search(s)
        if not m: break
        candidate = s[:m.start()].rstrip(" ,;.")
        if not candidate: break
        s = candidate
    return s

def parse_copyright(s):
    s = (s or "").strip()
    if not s: return ""
    m = re.search(r"under\s+(?:exclusive\s+)?licen[cs]e(?:d)?\s+(?:to|by)\s+(.*)", s, re.I)
    if m: s = m.group(1)
    else:
        m = COPYRIGHT_SIGN_RE.search(s)
        if m: s = m.group(1)
    s = re.sub(r",?\s*(?:all\s+rights\s+reserved.*)$", "", s, flags=re.I)
    s = re.sub(r",\s*$", "", s)
    return clean_label(s.strip(" ,;.|"))

def itunes_lookup_copyright(track_id, collection_id=None):
    cache_key = ("c", collection_id or "", track_id or "")
    if cache_key in _COPYRIGHT_LOOKUP_CACHE:
        return _COPYRIGHT_LOOKUP_CACHE[cache_key]
    if itunes_blocked():
        return ""  # не кешируем пустой результат — после блокировки попробует снова
    result = ""
    for params in ({"id": collection_id}, {"id": track_id}):
        if not params.get("id"): continue
        for country in ("US", "GB", "RU"):
            q = dict(params)
            q["country"] = country
            data = get_json("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(q))
            for r in (data or {}).get("results") or []:
                if (r.get("copyright") or "").strip():
                    result = r["copyright"].strip()
                    break
            if result: break
        if result: break
    _COPYRIGHT_LOOKUP_CACHE[cache_key] = result
    return result

# ---------------------------------------------------------------- yutipy

def _get(obj, *keys, default=None):
    if obj is None: return default
    for k in keys:
        if isinstance(obj, dict):
            v = obj.get(k)
            if v is not None: return v
        else:
            v = getattr(obj, k, None)
            if v is not None: return v
    return default

def _yutipy_search(klass, artist, title, source):
    if klass is None:
        return None, False
    try:
        try:
            client = klass(location="US")
        except (TypeError, ValueError):
            client = klass()

        with client as y:
            try:
                result = y.search(artist, None, title)
            except TypeError:
                try:
                    result = y.search(artist=artist, track=title)
                except TypeError:
                    result = y.search(artist, title)
    except Exception as e:
        if "does not match format" in str(e):
            return None, False
        print(f"  yutipy {source}: ошибка ({e})")
        return None, False

    if not result: return None, False

    tracks = []
    if isinstance(result, dict):
        tracks = result.get("tracks") or result.get("results") or []
    elif isinstance(result, list):
        tracks = result
    if not tracks: return None, False

    best = None
    for tr in tracks:
        tr_artist = _get(tr, "artist", "artistName", "artist_name") or ""
        if isinstance(tr_artist, dict):
            tr_artist = tr_artist.get("name") or ""
        if isinstance(tr_artist, list):
            tr_artist = ", ".join(x.get("name", "") if isinstance(x, dict) else str(x) for x in tr_artist)

        tr_title = _get(tr, "title", "trackName", "track_name") or ""
        if not tr_title: continue
        if artist and not same_artist(tr_artist, artist): continue
        r = compare_release(tr_title, title)
        if r is None: continue

        tr_album = _get(tr, "album", "collectionName", "albumName") or ""
        if isinstance(tr_album, dict):
            tr_album = tr_album.get("title") or tr_album.get("name") or ""

        tr_cover = _get(tr, "cover", "artworkUrl100", "albumCover", "image") or ""
        if isinstance(tr_cover, dict):
            tr_cover = tr_cover.get("large") or tr_cover.get("xl") or tr_cover.get("url") or tr_cover.get("medium") or ""

        tr_date = _get(tr, "release_date", "releaseDate", "date", "year") or ""
        tr_tn = _get(tr, "track_number", "trackNumber", "track_position")
        tr_tc = _get(tr, "track_count", "trackCount", "tracks_count", "nb_tracks")
        tr_cp = _get(tr, "copyright", "label") or ""
        tr_genre = _get(tr, "genre", "primaryGenreName", "primary_genre_name") or ""

        comp = norm_rel(tr_artist) == "various artists"
        if tr_cover and "1000x1000" in str(tr_cover):
            tr_cover = str(tr_cover).replace("1000x1000", f"{COVER_SIZE}x{COVER_SIZE}")
        if tr_cover and "100x100bb" in str(tr_cover):
            tr_cover = str(tr_cover).replace("100x100bb", f"{COVER_SIZE}x{COVER_SIZE}bb")

        tr_dur = None
        for dk in ("duration", "trackTimeMillis", "length", "track_time_millis", "track_time"):
            v = _get(tr, dk)
            if v is not None:
                try: v = float(v)
                except (TypeError, ValueError): continue
                if v > 0:
                    tr_dur = v / 1000.0 if v >= 10000 else v
                    break

        entry = {
            "artistName": tr_artist, "trackName": tr_title,
            "collectionName": str(tr_album), "releaseDate": str(tr_date),
            "artworkUrl100": str(tr_cover), "trackNumber": tr_tn, "trackCount": tr_tc,
            "copyright": str(tr_cp), "primaryGenreName": str(tr_genre),
            "duration": tr_dur,
            "source": source,
            "artistId": tr.get("artistId"),
            "trackId": _get(tr, "trackId", "track_id"),
            "collectionId": _get(tr, "collectionId", "collection_id"),
        }
        key = (r, 0 if has_remix_marker(tr_title) == has_remix_marker(title) else 1)
        if best is None or key < best[0]:
            best = (key, entry, comp)
    if best:
        return best[1], best[2]
    return None, False

def yutipy_itunes(artist, title):
    if itunes_blocked(): return None, False
    return _yutipy_search(Itunes, artist, title, "iTunes")

# ---------------------------------------------------------------- iTunes API Fallbacks

def _result_valid(tr):
    if not tr: return False
    return bool((tr.get("trackName") or "").strip() and (tr.get("artistName") or "").strip())

def _itunes_pick(tracks, artist, title):
    title_remix = has_remix_marker(title)

    search_artists = set()
    if artist:
        for a in split_artists(artist):
            search_artists.add(norm_rel(a))

    feats = extract_feats(title)
    for f in feats:
        for a in split_artists(f):
            search_artists.add(norm_rel(a))

    remixer, is_remix = detect_remixer(title, artist)
    if is_remix and remixer:
        for a in split_artists(remixer):
            search_artists.add(norm_rel(a))
    base_var = _variant_content(title)

    cands = []
    for tr in tracks:
        tr_artist = tr.get("artistName", "")
        tr_title = tr.get("trackName", "")

        r = compare_release(tr_title, title)
        if r is None:
            continue

        tr_artists = [norm_rel(x) for x in split_artists(tr_artist)]

        match_artist = False
        if not search_artists:
            match_artist = True
        else:
            for ta in tr_artists:
                if ta in search_artists:
                    match_artist = True
                    break
                for sa in search_artists:
                    if same_artist(ta, sa) or same_artists_strict(ta, sa):
                        match_artist = True
                        break
                if match_artist: break

        if not match_artist:
            continue

        comp = norm_rel(tr_artist) == "various artists"
        remix_agree = has_remix_marker(tr_title) == title_remix
        var_pen = _variant_penalty(tr_title, title)
        cands.append((r, 0 if remix_agree else 1, var_pen, tr, comp))

    if not cands:
        return None, False

    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    return cands[0][3], cands[0][4]


def _itunes_lookup_collection(cid):
    if cid is not None:
        ent = _album_cid_index().get(str(cid))
        if ent and ent.get("l_data"):
            return ent["l_data"]
    for country in ("US", "GB", "RU"):
        l_url = "https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
            {"id": cid, "entity": "song", "limit": 200, "country": country})
        data = get_json(l_url)
        results = (data or {}).get("results") or []
        if any(r.get("wrapperType") == "collection" for r in results):
            return data
    return None

def _itunes_collection_card(cid):
    if not cid:
        return {}
    for country in ("US", "GB", "RU"):
        data = get_json("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
            {"id": cid, "country": country}))
        for r in (data or {}).get("results") or []:
            if r.get("wrapperType") == "collection":
                return r
    return {}

_CARD_DATE_CACHE = {}


def _track_date_with_card(tr):
    """Дата трека из выдачи, сверенная с карточкой его релиза;
    расхождение — дейт выдачи/предзаказа. Возвращает (дата, флаг_замены)."""
    td = str(tr.get("releaseDate") or "")
    tdp = _parse_date(td)
    if not tdp:
        return td, False
    cid = tr.get("collectionId")
    if not cid:
        return td, False
    key = str(cid)
    if key in _CARD_DATE_CACHE:
        cd = _CARD_DATE_CACHE[key]
    else:
        card = _itunes_collection_card(cid)
        cd = (card.get("releaseDate") or "").strip()
        _CARD_DATE_CACHE[key] = cd
    cdp = _parse_date(cd)
    if cdp and cdp != tdp:
        print(f"  Дата сингла: на треке {format_released(td)} — на карточке релиза {format_released(cd)} — дейт выдачи/предзаказа, беру карточку")
        return cd, True
    return td, False


def _album_collection(l_data):
    for r in (l_data or {}).get("results", []):
        if r.get("wrapperType") == "collection":
            return r
    return {}

def _album_tracks(l_data):
    return [r for r in (l_data or {}).get("results", []) if r.get("wrapperType") == "track"]

def ensure_release_date(info):
    if not info or (info.get("releaseDate") or "").strip():
        return info
    cid = info.get("collectionId")
    if not cid:
        return info
    l_data = _itunes_lookup_collection(cid)
    collection = _album_collection(l_data)
    date = (collection.get("releaseDate") or "").strip()
    if date:
        info = dict(info)
        info["releaseDate"] = date
        print(f"  Дата релиза: добрана из карточки альбома ({date})")
    return info

def _album_is_compilation(collection, tracks):
    if norm_rel(collection.get("artistName", "")) == "various artists":
        return True
    if _looks_like_mix_compilation(collection.get("collectionName", "")):
        return True
    if (collection.get("collectionType") or "").lower() == "compilation":
        return True
    artists = {norm_rel(t.get("artistName", "")) for t in tracks if t.get("artistName")}
    return len(artists) >= 3

def _artist_tokens(a):
    return {t for t in re.split(r"[^a-zа-я0-9]+", (a or "").lower()) if t}

def _artist_covered(needle, hay_parts):
    """Артист needle покрыт одним из hay_parts: все его токены входят
    в токены артиста из hay_parts (пропускает «Nasser UK» вместо «Nasser»
    и доб. коллабов «HOAX» в кредите сборника)."""
    nt = _artist_tokens(needle)
    if not nt:
        return False
    for h in hay_parts:
        if nt <= _artist_tokens(h):
            return True
    return False

def _pick_track_in_album(tracks, artist, title, is_comp):
    title_remix = has_remix_marker(title)
    file_parts = [p for p in split_artists(artist) if p] if artist else []
    best = None
    for tr in tracks:
        tr_title = tr.get("trackName", "")
        r = compare_release(tr_title, title)
        if r is None:
            continue
        tr_artist = tr.get("artistName", "")
        if artist and same_artist(tr_artist, artist):
            agree = has_remix_marker(tr_title) == title_remix
            key = (r, 0 if agree else 1)
        elif is_comp and artist and file_parts and all(
                _artist_covered(p, split_artists(tr_artist)) for p in file_parts):
            # Сборник: кредит трека шире имени файла (ремиксер среди артистов,
            # «Nasser UK» вместо «Nasser») — принимаем, но с пенальти.
            agree = has_remix_marker(tr_title) == title_remix
            key = (r, 1 if agree else 2)
        elif is_comp and not artist:
            key = (r, 2)
        else:
            continue
        if best is None or key < best[0]:
            best = (key, tr)
    return best

# ---------------------------------------------------------------- кеш альбомов (персистентный)

# Сборники и «чужие» релизы не попадают в каталоги артистов (VA исключён по
# дизайну), а треклист сборника без этого кеша ищется в сети на каждый трек.
# Здесь треклист хранится на диске: нормализованное название альбома ->
# карточка релиза + полный треклист. Следующие треки того же релиза
# находятся офлайн, без единого запроса. Существующая запись с тем же
# названием не перезаписывается — не затираем правильный сборник одноимённым
# синглом из выдачи (запись чистится вручную или по TTL).

_ALBUM_CACHE = None
_ALBUM_CID_INDEX = None

def _album_cache_load():
    global _ALBUM_CACHE
    if _ALBUM_CACHE is None:
        _ALBUM_CACHE = load_json_repair(ALBUM_CACHE_PATH)
    return _ALBUM_CACHE

def _album_cid_index():
    global _ALBUM_CID_INDEX
    if _ALBUM_CID_INDEX is None:
        idx = {}
        for k, ent in _album_cache_load().items():
            cid = ent.get("cid")
            if cid: idx[str(cid)] = ent
        _ALBUM_CID_INDEX = idx
    return _ALBUM_CID_INDEX

def _album_cache_get(album_name):
    """Свежая запись альбом-кеша по нормализованному названию или None."""
    if not album_name: return None
    ent = _album_cache_load().get(norm_rel(album_name))
    if not ent: return None
    ts = ent.get("ts") or 0
    if time.time() - ts > ALBUM_CACHE_TTL_DAYS * 86400:
        return None
    return ent

def _album_cache_put(l_data, album_copyright, album_name=None):
    """Сохраняет треклист альбома/сборника в альбом-кеш."""
    collection = _album_collection(l_data)
    tracks = _album_tracks(l_data)
    if not collection or not tracks: return
    cid = collection.get("collectionId")
    if not cid: return
    name = clean_album(collection.get("collectionName") or "") or (album_name or "")
    name_key = norm_rel(name)
    if not name_key: return
    d = _album_cache_load()
    if name_key in d: return
    d[name_key] = {
        "ts": int(time.time()),
        "cid": cid,
        "copyright": (album_copyright or "").strip(),
        "is_comp": 1 if _album_is_compilation(collection, tracks) else 0,
        "l_data": l_data,
    }
    save_json(ALBUM_CACHE_PATH, d)
    global _ALBUM_CID_INDEX
    _ALBUM_CID_INDEX = None  # индекс пересоберётся при следующем обращении
    print(f"  Кеш альбома: сохранён «{name}» ({len(tracks)} треков, TTL {ALBUM_CACHE_TTL_DAYS} дней)")

def itunes_album_fallback(album_name, artist=None, title=None):
    if album_name:
        # Кеш альбомов раньше всего — в том числе при активной блокировке 403:
        # сохранённый треклист позволяет тегировать файл без сети.
        ent = _album_cache_get(album_name)
        if ent:
            l_data = ent.get("l_data") or {}
            collection = _album_collection(l_data)
            tracks = _album_tracks(l_data)
            is_comp = bool(ent.get("is_comp")) or _album_is_compilation(collection, tracks)
            pick = _pick_track_in_album(tracks, artist, title, is_comp)
            if pick:
                key, tr = pick
                print(f"  Кеш альбома: «{clean_album(collection.get('collectionName') or '') or album_name}» найден офлайн ({len(tracks)} треков)")
                if is_comp:
                    tr = dict(tr)
                    tr["collectionArtistName"] = collection.get("artistName", "")
                return l_data, ent.get("copyright") or (collection.get("copyright") or "").strip(), tr
    if not album_name or itunes_blocked(): return None, "", None

    queries = []
    s = simplify_search_term(album_name)
    if artist:
        a_s = simplify_search_term(artist)
        if a_s:
            queries.append(f"{a_s} {s or album_name}")
    queries.append(album_name)
    if s and s != album_name:
        queries.append(s)

    if "volume" in (s or album_name).lower():
        queries.append(re.sub(r"\bvolume\b", "vol", s, flags=re.I))
        queries.append(re.sub(r"\bvolume\b", "vol.", s, flags=re.I))
    if "vol" in (s or album_name).lower():
        queries.append(re.sub(r"\bvol\b", "volume", s, flags=re.I))

    words = (s or album_name).split()
    if len(words) >= 2:
        queries.append(" ".join(words[:2]))
        if len(words) >= 3:
            queries.append(" ".join(words[:3]))

    candidates = []
    seen_q = set()
    order = 0
    for q in queries:
        if not q or q in seen_q: continue
        seen_q.add(q)
        for country in ["US", "GB", "RU"]:
            params = {"term": q, "media": "music", "entity": "song", "limit": 200, "country": country}
            data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
            if data is not None:
                if DEBUG: print(f"    [DEBUG] Search '{q}' (song, {country}): {len(data.get('results', []))} results")
                for tr in data.get("results", []):
                    r = compare_release(tr.get("collectionName", ""), album_name)
                    if r is not None and tr.get("collectionId"):
                        candidates.append((r, order, tr["collectionId"], tr.get("collectionName", ""), tr.get("artistName", "")))
                        order += 1

            params = {"term": q, "media": "music", "entity": "album", "limit": 50, "country": country}
            data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
            if data is not None:
                if DEBUG: print(f"    [DEBUG] Search '{q}' (album, {country}): {len(data.get('results', []))} results")
                for al in data.get("results", []):
                    r = compare_release(al.get("collectionName", ""), album_name)
                    if r is not None and al.get("collectionId"):
                        candidates.append((r, order, al["collectionId"], al.get("collectionName", ""), al.get("artistName", "")))
                        order += 1

    seen_ids = set()
    dedup = []
    for item in sorted(candidates, key=lambda c: (c[0], c[1])):
        if item[2] in seen_ids: continue
        seen_ids.add(item[2])
        dedup.append(item)

    processed = set()
    opened = 0
    MAX_OPEN = 25
    for rank, order, cid, name, al_artist in dedup:
        if cid in processed: continue
        processed.add(cid)
        if opened >= MAX_OPEN:
            if DEBUG: print(f"    [DEBUG] Достигнут лимит открытий кандидатов ({MAX_OPEN}) — стоп")
            break
        opened += 1

        l_data = _itunes_lookup_collection(cid)
        if not l_data: continue
        collection = _album_collection(l_data)
        tracks = _album_tracks(l_data)
        is_comp = _album_is_compilation(collection, tracks)

        if not is_comp:
            if artist and not same_artist(al_artist, artist):
                continue
            if DEBUG: print(f"    [DEBUG] Открываю альбом: '{name}' / {al_artist or 'артист неизвестен'} (ID {cid})")
        else:
            if DEBUG: print(f"    [DEBUG] Открываю сборник: '{name}' / {al_artist or 'Various Artists'} (ID {cid})")

        if not tracks:
            continue

        pick = _pick_track_in_album(tracks, artist, title, is_comp)
        if not pick:
            if is_comp and artist:
                if DEBUG: print(f"    [DEBUG] В сборнике нет трека с совпадающим артистом — ищу дальше")
            continue

        key, tr = pick
        if DEBUG: print(f"    [DEBUG] Трек найден: '{tr.get('trackName')}' / {tr.get('artistName')} (№{tr.get('trackNumber')}/{tr.get('trackCount')})")
        album_copyright = (collection.get("copyright") or "").strip()
        if is_comp:
            tr = dict(tr)
            tr["collectionArtistName"] = collection.get("artistName", "")
        _album_cache_put(l_data, album_copyright, album_name)
        return l_data, album_copyright, tr

    return None, "", None

def itunes_artist_fallback(artist_name, title):
    if not artist_name or not title or itunes_blocked(): return None, False

    params = {"term": artist_name, "media": "music", "entity": "musicArtist", "limit": 5}
    data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
    if not data: return None, False

    best = None
    for af in data.get("results", []):
        aid = af.get("artistId")
        if not aid: continue
        if DEBUG: print(f"    [DEBUG] Artist-hop: нашёл артиста '{af.get('artistName')}' (ID {aid}) — смотрю его треки")

        l_url = "https://itunes.apple.com/lookup?" + urllib.parse.urlencode({"id": aid, "entity": "song", "limit": 200})
        l_data = get_json(l_url)
        if not l_data: continue

        for tr in l_data.get("results", []):
            if tr.get("wrapperType") != "track": continue
            tr_title = tr.get("trackName", "")
            r = compare_release(tr_title, title)
            if r is None: continue

            tr_artist = tr.get("artistName", "")
            artist_ok = same_artist(tr_artist, artist_name) or any(
                same_artist(x, artist_name) for x in split_artists(tr_artist))
            if not artist_ok:
                if DEBUG: print(f"    [DEBUG] Artist-hop: '{tr_title}' / {tr_artist} — артист не совпал, мимо")
                continue

            comp = norm_rel(tr_artist) == "various artists"
            key = (r, 0 if has_remix_marker(tr_title) == has_remix_marker(title) else 1)
            if best is None or key < best[0]:
                best = (key, tr, comp)

    if best:
        key, tr, comp = best
        if DEBUG: print(f"    [DEBUG] Artist-hop: выбран трек '{tr.get('trackName')}' / {tr.get('artistName')}")
        return {
            "artistName": tr.get("artistName", ""),
            "trackName": tr.get("trackName", ""),
            "collectionName": tr.get("collectionName", ""),
            "releaseDate": tr.get("releaseDate", ""),
            "artworkUrl100": tr.get("artworkUrl100", ""),
            "trackNumber": tr.get("trackNumber"),
            "trackCount": tr.get("trackCount"),
            "copyright": tr.get("copyright", ""),
            "primaryGenreName": tr.get("primaryGenreName", ""),
            "collectionArtistName": tr.get("collectionArtistName", ""),
            "source": "iTunes (Artist)",
            "artistId": tr.get("artistId"),
            "trackId": tr.get("trackId"),
            "collectionId": tr.get("collectionId"),
            "trackTimeMillis": tr.get("trackTimeMillis"),
        }, comp
    return None, False

def itunes_api_search(artist, title, album=None, fallback_artist=None):
    title_s = simplify_search_term(title)
    artist_s = simplify_search_term(artist)
    if not title_s: return None, False
    if itunes_blocked(): return None, False  # блокировка активна — сразу к другим источникам

    attempts = []
    if artist:
        attempts.append((artist, "artistTerm", 200))
        attempts.append((artist_s or artist, None, 200))
        attempts.append((f'"{artist_s or artist}" {title_s}', None, 200))
    if artist_s and artist_s != artist:
        attempts.append((artist_s, "artistTerm", 200))

    if artist_s:
        attempts.append((f"{artist_s} {title_s}", None, 200))
    if artist:
        attempts.append((f"{artist} {title_s}", None, 200))

    remixer, is_remix = detect_remixer(title, artist)
    if is_remix and remixer:
        r_s = simplify_search_term(remixer)
        if r_s:
            attempts.append((f"{r_s} {title_s}", None, 200))
            title_nf = simplify_search_term(_strip_feat(title))
            if title_nf and title_nf != title_s:
                attempts.append((f"{r_s} {title_nf}", None, 200))

    title_no_feat = _strip_feat(title)
    title_no_feat_s = simplify_search_term(title_no_feat)
    if title_no_feat_s and title_no_feat_s != title_s:
        attempts.append((title_no_feat_s, "songTerm", 200))
        if artist_s:
            attempts.append((f"{artist_s} {title_no_feat_s}", None, 200))
        if artist:
            attempts.append((f"{artist} {title_no_feat_s}", None, 200))

    attempts.append((title_s, "songTerm", 200))
    attempts.append((title_s, None, 200))

    feats = extract_feats(title)
    for f in feats:
        f_s = simplify_search_term(f)
        if f_s:
            attempts.append((f_s, "artistTerm", 200))
            attempts.append((f"{f_s} {title_no_feat_s or title_s}", None, 200))
            for part in split_artists(f_s):
                p_s = simplify_search_term(part)
                if p_s:
                    attempts.append((p_s, "artistTerm", 200))
                    attempts.append((f"{p_s} {title_no_feat_s or title_s}", None, 200))

    all_artists = []
    if artist: all_artists.extend(split_artists(artist))
    for f in feats: all_artists.extend(split_artists(f))
    if all_artists:
        all_artists_str = " ".join(simplify_search_term(a) for a in all_artists)
        attempts.append((all_artists_str, None, 200))
        attempts.append((f"{all_artists_str} {title_no_feat_s or title_s}", None, 200))

    if fallback_artist:
        fb_s = simplify_search_term(fallback_artist)
        if fb_s:
            attempts.append((fb_s, "artistTerm", 200))
            attempts.append((f"{fb_s} {title_s}", None, 200))

    if album:
        album_s = simplify_search_term(album)
        if album_s:
            attempts.append((album_s, None, 200))
            if "volume" in album_s.lower():
                attempts.append((re.sub(r"\bvolume\b", "vol", album_s, flags=re.I), None, 200))
            if "vol" in album_s.lower():
                attempts.append((re.sub(r"\bvol\b", "volume", album_s, flags=re.I), None, 200))
            if artist_s:
                attempts.append((f"{album_s} {artist_s}", None, 200))
            attempts.append((f"{album_s} {title_s}", None, 200))

    seen = set()
    fallback_result = None

    countries = ["US", "GB", "RU", "DE", "NL", "FR", "CA", "AU", "JP"]
    quick_countries = ["US", "GB", "RU"]

    for term, attribute, limit in attempts:
        key = (term, attribute, limit)
        if key in seen: continue
        seen.add(key)

        for country in (countries if len(seen) == 1 else quick_countries):
            params = {"term": term, "media": "music", "entity": "song",
                      "limit": limit, "country": country}
            if attribute: params["attribute"] = attribute
            url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(params)
            data = get_json(url)
            if data is None:
                continue

            results = data.get("results") or []
            tr, comp = _itunes_pick(results, artist, title)
            if tr:
                res_dict = {
                    "artistName": tr.get("artistName", ""),
                    "trackName": tr.get("trackName", ""),
                    "collectionName": tr.get("collectionName", ""),
                    "releaseDate": tr.get("releaseDate", ""),
                    "artworkUrl100": tr.get("artworkUrl100", ""),
                    "trackNumber": tr.get("trackNumber"),
                    "trackCount": tr.get("trackCount"),
                    "copyright": tr.get("copyright", ""),
                    "primaryGenreName": tr.get("primaryGenreName", ""),
                    "collectionArtistName": tr.get("collectionArtistName", ""),
                    "source": "iTunes API",
                    "artistId": tr.get("artistId"),
                    "trackId": tr.get("trackId"),
                    "collectionId": tr.get("collectionId"),
                    "trackTimeMillis": tr.get("trackTimeMillis"),
                }
                if has_remix_marker(title) == has_remix_marker(tr.get("trackName", "")) \
                        and not _variant_penalty(tr.get("trackName", ""), title):
                    return res_dict, comp
                elif has_remix_marker(title) == has_remix_marker(tr.get("trackName", "")) \
                        and not fallback_result:
                    fallback_result = (res_dict, comp)

    if fallback_result:
        return fallback_result

    if album:
        print(f"  iTunes API: пробую поиск по альбому '{album}'...")
        l_data, album_copyright, chosen = itunes_album_fallback(album, artist, title)
        if l_data and chosen:
            collection = _album_collection(l_data)
            comp = _album_is_compilation(collection, _album_tracks(l_data))
            return {
                "artistName": chosen.get("artistName", ""),
                "trackName": chosen.get("trackName", ""),
                "collectionName": chosen.get("collectionName", "") or collection.get("collectionName", ""),
                "releaseDate": chosen.get("releaseDate", "") or collection.get("releaseDate", ""),
                "artworkUrl100": chosen.get("artworkUrl100", "") or collection.get("artworkUrl100", ""),
                "trackNumber": chosen.get("trackNumber"),
                "trackCount": chosen.get("trackCount"),
                "copyright": chosen.get("copyright", "") or album_copyright,
                "primaryGenreName": chosen.get("primaryGenreName", "") or collection.get("primaryGenreName", ""),
                "collectionArtistName": chosen.get("collectionArtistName", ""),
                "source": "iTunes API (Album)",
                "artistId": chosen.get("artistId"),
                "trackId": chosen.get("trackId"),
                "collectionId": chosen.get("collectionId"),
                "trackTimeMillis": chosen.get("trackTimeMillis"),
            }, comp

    return None, False

# ---------------------------------------------------------------- Bandcamp (последний резерв)

_QUALITY_TOKENS = {"original", "radio", "extended", "club", "album", "instrumental",
                   "main", "short", "single", "clean", "explicit", "continuous", "dj", "dub"}
_MIXWORD_TOKENS = {"mix", "mixes", "edit", "edits", "version", "versions"}

def _strip_quality_suffix(s):
    """Для поисковых запросов: срезает ОДИН последний quality-блок вида
    «Original Mix» / «Extended Mix» / «DJ Mix» — по токенам. Ремиксы не трогает:
    «remix» не входит в списки, поэтому «Teddy Killerz Remix» остаётся целым,
    а «Song Remix Extended Mix» теряет только Extended Mix."""
    toks = (s or "").strip().split()
    if len(toks) < 2: return s or ""
    if toks[-1].lower() not in _MIXWORD_TOKENS:
        return s
    j = len(toks) - 2
    while j >= 0 and toks[j].lower() in _QUALITY_TOKENS:
        j -= 1
    if j == len(toks) - 2:  # перед mix/edit/version нет quality-слова — не режем
        return s
    out = " ".join(toks[:j + 1])
    return out if out else s

import html as _htmllib

_BC_PAGE_CACHE = {}

def _bc_post_json(url, payload):
    """POST к Bandcamp API: GET-версия autocomplete отдаёт 404, рабочая — POST."""
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        print(f"  Сеть: ошибка POST {url.split('?')[0]} ({e.__class__.__name__}: {e})")
        return None

_BC_AC_CACHE = {}
_BC_ROOT_CACHE = {}
_BC_API_CACHE = {}

def _bc_ac(q):
    """Autocomplete (POST) с кешем на прогон: одинаковые запросы не повторяются.
    Попутно запоминает корневой домен артиста (у KOAN Sound — music.koansound.com)."""
    key = (q or "").strip().lower()
    if key in _BC_AC_CACHE:
        return _BC_AC_CACHE[key]
    data = _bc_post_json(
        "https://bandcamp.com/api/bcsearch_public_api/1/autocomplete_elastic",
        {"search_text": q or "", "search_filter": "", "full_page": False, "fan_id": None},
    )
    res = (data or {}).get("auto", {}).get("results") or []
    _BC_AC_CACHE[key] = res
    for r in res:
        if isinstance(r, dict) and r.get("type") == "b":
            nm = str(r.get("name") or "").strip().lower()
            root = str(r.get("item_url_root") or "").strip().rstrip("/")
            if nm and root.startswith("http") and nm not in _BC_ROOT_CACHE:
                _BC_ROOT_CACHE[nm] = root
    return res

_BC_HTTP_RE = re.compile(r"http", re.I)

def _bc_norm_url(u):
    """Нормализация URL: срез query, разворот двойной склейки вида
    https://x.bandcamp.comhttps://x.bandcamp.com/track/y (item_url_path бывает
    уже полным URL)."""
    u = (u or "").strip().split("?")[0]
    i = u.find("http", 1)
    if i > 0:
        u = u[i:]
    return u.rstrip("/")

def _bc_slugify(name):
    """Слаг в стиле Bandcamp: нижний регистр, дефисы; метки [EP]/(LP) срезаны
    отдельным проходом (вариант с ними отдаёт _bc_album_slugs)."""
    s = (name or "").lower()
    s = re.sub(r"[\[\(\{][^)\]\}]*[)\]\}]", " ", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")

def _bc_subdomains(artist):
    """Корневые домены артиста по имени: слитно (koansound) и через дефис
    (koan-sound) — autocomplete не индексирует всех артистов, а поддомен
    собирается прямо из имени."""
    s = re.sub(r"[^a-z0-9]+", " ", (artist or "").lower()).strip()
    out = []
    for u in (s.replace(" ", ""), s.replace(" ", "-")):
        if u:
            url = f"https://{u}.bandcamp.com"
            if url not in out:
                out.append(url)
    return out

def _bc_album_slugs(album):
    """Варианты слага альбома: без метки («glyph») и с ней («glyph-ep») —
    Bandcamp встречает оба варианта пути."""
    out = []
    base = _bc_slugify(album)
    if base:
        out.append(base)
    m = re.search(r"[\[\(]([^\]\)]+)[\]\)]", album or "")
    if m:
        withmark = _bc_slugify((album or "").replace(m.group(0), " ")) + "-" + _bc_slugify(m.group(1))
        withmark = withmark.strip("-")
        if withmark and withmark not in out:
            out.append(withmark)
    return out[:3]

_BC_HOST_RE = re.compile(r"https?://([A-Za-z0-9-]+\.bandcamp\.com)", re.I)

def _bc_artist_known_root(artist):
    """Корневой домен артиста из autocomplete-кеша (кастомные домены важны:
    item_url_root бывает music.<name>.com, а не <name>.bandcamp.com)."""
    if not artist:
        return None
    return _BC_ROOT_CACHE.get(artist.strip().lower())

def _bc_artist_roots(artist, limit=4):
    """Домены артистов из autocomplete (POST с кешем) — резерв, если прямые
    поддомены по имени не открылись."""
    out = []
    for r in _bc_ac(artist or ""):
        if not isinstance(r, dict):
            continue
        root = _bc_norm_url(str(r.get("item_url_root") or ""))
        if root.startswith("http") and root not in out:
            out.append(root)
        if len(out) >= limit:
            break
    return out

def _bc_album_urls(artist, album, a_s, album_s):
    """Кандидаты-URL релиза: корень из autocomplete (если уже известен), затем
    прямые зонды (поддомен по имени + слаг альбома), затем поддомены из
    autocomplete, затем слаг-варианты."""
    urls = []
    roots = []
    kr = _bc_artist_known_root(artist)
    if kr:
        roots.append(kr)
    for r in (_bc_subdomains(artist) if artist else []):
        if r not in roots:
            roots.append(r)
    for r in (_bc_artist_roots(artist) if artist else []):
        if r not in roots:
            roots.append(r)
    for r in roots:
        for sl in _bc_album_slugs(album or album_s):
            u = _bc_norm_url(r + "/album/" + sl)
            if u not in urls:
                urls.append(u)
    return urls

def _bc_track_urls(artist, title, t_s):
    """Кандидаты-URL трека: корень из autocomplete (если уже известен), затем
    прямые зонды (поддомен по имени + слаг трека), затем поддомены из
    autocomplete."""
    urls = []
    slugs = []
    for s in (_bc_slugify(title), _bc_slugify(t_s)):
        if s and s not in slugs:
            slugs.append(s)
    roots = []
    kr = _bc_artist_known_root(artist)
    if kr:
        roots.append(kr)
    for r in (_bc_subdomains(artist) if artist else []):
        if r not in roots:
            roots.append(r)
    for r in (_bc_artist_roots(artist) if artist else []):
        if r not in roots:
            roots.append(r)
    for r in roots:
        for sl in slugs:
            u = _bc_norm_url(r + "/track/" + sl)
            if u not in urls:
                urls.append(u)
    return urls

_BC_RELEASE_URL_RE = re.compile(r'href="(https?://[A-Za-z0-9-]+\.bandcamp\.com/(?:album|track)/[^"#?]+)"', re.I)
_BC_ALBUM_LINK_RE = re.compile(r'href="(https?://[^"]+/album/[^"#?]+)"', re.I)
_BC_TAG_RE = re.compile(r'<a[^>]*class="tag[^"]*"[^>]*>([^<]+)</a>', re.I)
_BC_MONTH_MAP = {name.lower()[:3]: i + 1 for i, name in enumerate(MONTHS)}

def _bc_get_html(url):
    """HTML страницы Bandcamp с кешем на прогон (get_json кеширует только JSON)."""
    if url in _BC_PAGE_CACHE:
        return _BC_PAGE_CACHE[url]
    raw = http_get(url)
    if raw is None:
        return None
    txt = raw.decode("utf-8", "replace")
    _BC_PAGE_CACHE[url] = txt
    return txt

def _bc_search_candidates(q, kind):
    """Кандидаты-страницы релизов: autocomplete API (POST-версия — GET умер с 404)
    + резерв HTML-поиск. Фильтр по пути /album/ или /track/ — типы в выдаче
    Bandcamp плавают между версиями API. До 6 URL."""
    out = []
    for r in _bc_ac(q):
        if not isinstance(r, dict):
            continue
        path = str(r.get("item_url_path") or "")
        root = str(r.get("item_url_root") or "")
        u = _bc_norm_url(path if path.startswith("http") else root + path)
        if (kind == "album" and "/album/" not in u) or (kind == "track" and "/track/" not in u):
            continue
        if u not in out:
            out.append(u)
    html_txt = _bc_get_html("https://bandcamp.com/search?q=" + urllib.parse.quote(q)
                            + "&item_type=" + ("a" if kind == "album" else "t"))
    for m in _BC_RELEASE_URL_RE.finditer(html_txt or ""):
        u = _bc_norm_url(m.group(1).replace("&amp;", "&"))
        ok = ("/album/" in u) if kind == "album" else ("/track/" in u)
        if ok and u not in out:
            out.append(u)
    return out[:6]

def _bc_parse_tralbum(html_txt, url=""):
    """data-tralbum со страницы релиза → dict. Четыре эшелона: JSON в одинарных
    кавычках, в двойных (эскейпы), <script id="tralbum-data">, и фолбэк по
    видимой разметке — для exclusive-страниц, где data-tralbum не отдаётся."""
    if not html_txt:
        return None
    # эшелон 1: data-tralbum='...'
    m = re.search(r"data-tralbum='(.*?)'", html_txt, re.S)
    if m:
        try:
            tr = json.loads(_htmllib.unescape(m.group(1)))
            if isinstance(tr, dict) and tr.get("item_type") in ("album", "track"):
                return tr
        except Exception:
            pass
    # эшелон 2: data-tralbum="..." (&quot;-эскейпы)
    m = re.search(r'data-tralbum="(.*?)"', html_txt, re.S)
    if m:
        raw = m.group(1).replace("&quot;", '"').replace("&#39;", "'")
        try:
            tr = json.loads(_htmllib.unescape(raw))
            if isinstance(tr, dict) and tr.get("item_type") in ("album", "track"):
                return tr
        except Exception:
            pass
    # эшелон 3: <script id="tralbum-data" type="application/json">
    m = re.search(r'<script[^>]*\bid="tralbum-data"[^>]*>(.*?)</script>', html_txt, re.S | re.I)
    if m:
        try:
            tr = json.loads(_htmllib.unescape(m.group(1)))
            if isinstance(tr, dict) and tr.get("item_type") in ("album", "track"):
                return tr
        except Exception:
            pass
    # эшелон 4: фолбэк по видимой разметке
    return _bc_fallback_tralbum(html_txt, url)


def _bc_fallback_tralbum(html_txt, url):
    """№23: разбор видимой разметки страницы, когда data-tralbum пуст
    (exclusive-релизы Bandcamp). Треки — из строк треклиста (track-title +
    ближайшая длительность), название/артист — из заголовка страницы,
    дата — из строки «released ...» (оба порядка слов), обложка — из og:image.
    Для track-страниц защита: если треков в разметке несколько — не принимаем."""
    if not html_txt:
        return None
    is_track = "/track/" in (url or "")
    page_title, page_artist = "", ""
    m = re.search(r"<title[^>]*>([^<]+)</title>", html_txt)
    if m:
        parts = [_htmllib.unescape(p).strip() for p in m.group(1).split("|")]
        if parts and parts[0]:
            page_title = parts[0]
            if len(parts) > 1 and parts[1]:
                page_artist = parts[1]
    rows, seen = [], set()
    for row in re.split(r"<tr[^>]*>", html_txt):
        if "track-title" not in row:
            continue
        m_t = re.search(r'class="track-title[^"]*"[^>]*>([^<]+)', row)
        if not m_t:
            continue
        t_name = _htmllib.unescape(m_t.group(1)).strip()
        if not t_name or t_name in seen:
            continue
        m_d = re.search(r'(?<!\d)(\d{1,2}):(\d{2})(?!\d)', row)
        dur = int(m_d.group(1)) * 60 + int(m_d.group(2)) if m_d else None
        if dur is not None and dur > 7200:
            dur = None  # слишком долго для трека — случайное время в тексте
        seen.add(t_name)
        rows.append({"title": t_name, "duration": dur, "artist": page_artist, "id": None})
    if not rows:
        return None
    if is_track and len(rows) > 1:
        return None
    rel_date = ""
    m = re.search(r'released\s+([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4})', html_txt)
    if m:
        d = m.group(1).strip()
        dm = re.match(r"([A-Za-z]+)\s+(\d{1,2}),?\s*(\d{4})", d)
        if dm and _BC_MONTH_MAP.get(dm.group(1).lower()[:3]):
            d = f"{int(dm.group(2))} {dm.group(1)} {dm.group(3)}"
        rel_date = d
    art_id = None
    m = re.search(r'<meta[^>]*property="og:image"[^>]*content="([^"]+)"', html_txt)
    if not m:
        m = re.search(r'<meta[^>]*content="([^"]+)"[^>]*property="og:image"', html_txt)
    if m:
        ma = re.search(r"/img/a(\d+)_", m.group(1))
        if ma:
            art_id = int(ma.group(1))
    return {
        "item_type": "track" if is_track else "album",
        "artist": page_artist,
        "album_title": "" if is_track else page_title,
        "current": {"title": page_title, "artist": page_artist,
                    "release_date": rel_date, "art_id": art_id},
        "trackinfo": rows,
        "id": None,
        "art_id": art_id,
    }


def _bc_track_nums_from_html(html_txt):
    """№23: карта «название трека → номер» из видимого треклиста страницы:
    в строках треклиста class="track-number">N. рядом с track-title."""
    out = {}
    if not html_txt:
        return out
    for row in re.split(r"<tr[^>]*>", html_txt):
        if "track-title" not in row:
            continue
        m_n = re.search(r'class="track-number[^"]*"[^>]*>\s*(\d+)', row)
        m_t = re.search(r'class="track-title[^"]*"[^>]*>([^<]+)', row)
        if m_n and m_t:
            t = _htmllib.unescape(m_t.group(1)).strip()
            if t and t not in out:
                out[t] = int(m_n.group(1))
    return out

def _bc_load_release(url):
    html_txt = _bc_get_html(url)
    tr = _bc_parse_tralbum(html_txt, url)
    if not tr or tr.get("item_type") not in ("album", "track"):
        return None, html_txt
    return tr, html_txt

def _bc_artist_of(tr):
    return str(tr.get("artist") or (tr.get("current") or {}).get("artist") or "").strip()

def _bc_album_title(tr):
    cur = tr.get("current") or {}
    return str(tr.get("album_title") or cur.get("title") or "").strip()

def _bc_pick_track(tr, title):
    for t in tr.get("trackinfo") or []:
        if not isinstance(t, dict):
            continue
        t_title = str(t.get("title") or "").strip()
        if t_title and compare_release(t_title, title):
            return t
    return None

def _bc_date_to_iso(s):
    s = (s or "").strip()
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m:
        mo = _BC_MONTH_MAP.get(m.group(2).lower()[:3])
        if mo:
            try:
                return datetime.date(int(m.group(3)), mo, int(m.group(1))).isoformat()
            except ValueError:
                return ""
    d = _parse_date(s)
    return d.isoformat() if d else ""

def _bc_tag_genre(html_txt):
    for tag in _BC_TAG_RE.findall(html_txt or ""):
        pg = prettify_genre(tag.strip())
        if pg and pg.lower() not in COARSE_GENRES:
            return pg
    return ""

def _bc_entry_from(tr, track, html_txt):
    cur = tr.get("current") or {}
    artist_name = _bc_artist_of(tr)
    track_name = str(track.get("title") or "").strip()
    if tr.get("item_type") == "track" and not artist_name:
        artist_name = str(track.get("artist") or artist_name).strip()
    dur = track.get("duration")
    try:
        dur = float(dur)
    except (TypeError, ValueError):
        dur = None
    if dur is not None and (dur <= 0 or dur >= 36000):
        dur = None
    num = track.get("tracknum")
    try:
        num = int(num)
    except (TypeError, ValueError):
        num = None
    tinfo = [t for t in tr.get("trackinfo") or [] if isinstance(t, dict)]
    if not num:
        # №23: tracknum не отдался — позиция трека в trackinfo
        try:
            num = tinfo.index(track) + 1
        except ValueError:
            num = None
    if not num:
        # №23: последняя опора — номер из видимого треклиста страницы
        num = _bc_track_nums_from_html(html_txt).get(track_name) or None
    if num is not None and num < 1:
        num = None
    cnt = len(tinfo) or num
    if num and cnt and num > cnt:
        cnt = num
    art_id = tr.get("art_id") or cur.get("art_id")
    return {
        "artistName": artist_name,
        "trackName": track_name,
        "collectionName": _bc_album_title(tr),
        "releaseDate": _bc_date_to_iso(cur.get("release_date") or tr.get("album_release_date")
                                       or cur.get("publish_date") or ""),
        "artworkUrl100": (f"https://f4.bcbits.com/img/a{art_id}_0.jpg" if art_id else ""),
        "trackNumber": num,
        "trackCount": cnt if tr.get("item_type") == "album" else None,
        "copyright": str(cur.get("copyright") or "").strip(),
        "primaryGenreName": _bc_tag_genre(html_txt),
        "duration": dur,
        "source": "Bandcamp",
        "trackId": str(track.get("id") or ""),
        "collectionId": str(tr.get("id") or ""),
    }


def _bc_api_tralbum(band_id, tralbum_id, ttype):
    """Мобильный API tralbum_details — первоисточник данных: точный track_num,
    release_date, теги. Работает и для exclusive-релизов (проверено вживую)."""
    u = ("https://bandcamp.com/api/mobile/24/tralbum_details?tralbum_type=%s&tralbum_id=%s&band_id=%s"
         % (ttype, tralbum_id, band_id))
    raw = http_get(u)
    if raw is None:
        return None
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("error"):
        return None
    return d

_BC_BANDID_CACHE = {}

def _bc_api_band_id(artist, html_txt=None):
    """band_id артиста: сначала из HTML найденной страницы, затем autocomplete
    (POST): band-запись несёт id, альбомные/трековые — band_id. Кеш на прогон."""
    if html_txt:
        m = re.search(r'data-band-id="(\d+)"', html_txt) or re.search(r'"band_id"\s*:\s*(\d+)', html_txt)
        if m:
            try:
                bid = int(m.group(1))
                _BC_BANDID_CACHE[(artist or "").strip().lower()] = bid
                return bid
            except ValueError:
                pass
    a = (artist or "").strip().lower()
    if not a:
        return None
    if a in _BC_BANDID_CACHE:
        return _BC_BANDID_CACHE[a]
    bid = None
    res = _bc_ac(artist)
    for r in res:
        if isinstance(r, dict) and r.get("type") == "b" and str(r.get("name") or "").strip().lower() == a:
            bid = r.get("id")
            break
    if bid is None:
        for r in res:
            if (isinstance(r, dict) and r.get("type") in ("a", "t")
                    and str(r.get("band_name") or "").strip().lower() == a):
                bid = r.get("band_id")
                break
    try:
        bid = int(bid)
    except (TypeError, ValueError):
        bid = None
    _BC_BANDID_CACHE[a] = bid
    return bid

def _bc_api_enrich(ent, html_txt=None):
    """Добор из API tralbum_details: точный номер трека и дата. Заполняет ТОЛЬКО
    пустые поля — логика EP/сингла и дат выше не трогается. Ошибки сети молча
    оставляют entry как есть."""
    if not isinstance(ent, dict):
        return ent
    try:
        band_id = _bc_api_band_id(ent.get("artistName"), html_txt)
        if not band_id:
            return ent
        trid = None
        try:
            trid = int(ent.get("collectionId") or 0) or None
        except (TypeError, ValueError):
            trid = None
        if not trid:
            return ent
        m = re.search(r'"item_type"\s*:\s*"(a|t)"', html_txt or "")
        ttype = m.group(1) if m else ("a" if ent.get("trackCount") else "t")
        d = _bc_api_tralbum(band_id, trid, ttype)
        if not d:
            return ent
        if not ent.get("trackNumber"):
            want = (ent.get("trackName") or "").strip().lower()
            num = None
            for tr in d.get("tracks") or []:
                if isinstance(tr, dict) and str(tr.get("title") or "").strip().lower() == want:
                    try:
                        num = int(tr.get("track_num"))
                    except (TypeError, ValueError):
                        num = None
                    break
            if not num:
                tracks = d.get("tracks") or []
                if len(tracks) == 1:
                    try:
                        num = int(tracks[0].get("track_num"))
                    except (TypeError, ValueError):
                        num = None
            if num:
                ent["trackNumber"] = num
                print(f"  Bandcamp: API: номер трека {num}")
        # №24: жанр — гео-теги (города) жанром не являются; у API-тегов есть isloc
        tags_api = [t for t in (d.get("tags") or []) if isinstance(t, dict) and (t or {}).get("name")]
        nonloc = [str(t["name"]).strip() for t in tags_api if not t.get("isloc")]
        locs = {str(t["name"]).strip().lower() for t in tags_api if t.get("isloc")}
        cur_g = str(ent.get("primaryGenreName") or "").strip()
        pg = _bc_pick_genre(nonloc)
        if pg:
            if not cur_g:
                ent["primaryGenreName"] = pg
                print(f"  Bandcamp: API: жанр {pg}")
            elif cur_g.lower() in locs and pg.lower() != cur_g.lower():
                print(f"  Bandcamp: API: жанр {cur_g} — это гео-тег, меняю на {pg}")
                ent["primaryGenreName"] = pg
            if not locs or cur_g.lower() in locs or not cur_g:
                # №24: запоминаем не-гео теги для bandcamp_genre (без новых запросов)
                _key = ((ent.get("artistName") or "").lower(), (ent.get("collectionName") or "").lower(),
                        (ent.get("trackName") or "").lower())
                if all(_key):
                    _BC_API_CACHE[_key] = nonloc
        if not ent.get("releaseDate") and d.get("release_date"):
            try:
                g = time.gmtime(int(d["release_date"]))
                ent["releaseDate"] = "%04d-%02d-%02d" % (g.tm_year, g.tm_mon, g.tm_mday)
                print(f"  Bandcamp: API: дата {ent['releaseDate']}")
            except (TypeError, ValueError, OverflowError):
                pass
    except Exception as e:
        print(f"  Bandcamp: API: пропуск добора ({e.__class__.__name__})")
    return ent

def _bc_api_candidates(artist, q, kind):
    """Кандидаты-релизы из autocomplete: (tralbum_id, band_id, url). Отбираем
    записи нужного типа, чей артист совпадает с искомым."""
    out = []
    want_a = (artist or "").strip()
    for r in _bc_ac(q):
        if not isinstance(r, dict) or r.get("type") != ("a" if kind == "album" else "t"):
            continue
        try:
            trid = int(r.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not trid:
            continue
        if want_a and not same_artist(str(r.get("band_name") or ""), want_a):
            continue
        path = str(r.get("item_url_path") or "")
        root = str(r.get("item_url_root") or "")
        u = _bc_norm_url(path if path.startswith("http") else root + path)
        if (kind == "album" and "/album/" not in u) or (kind == "track" and "/track/" not in u):
            continue
        try:
            bid = int(r.get("band_id") or 0) or None
        except (TypeError, ValueError):
            bid = None
        trip = (trid, bid, u)
        if trip not in out:
            out.append(trip)
    return out

def _bc_entry_from_api(d, track_row, kind):
    """Entry из ответа tralbum_details — тот же словарь, что даёт _bc_entry_from."""
    if not isinstance(d, dict) or d.get("error"):
        return None
    band = d.get("band") or {}
    artist_name = str(d.get("tralbum_artist") or band.get("name") or "").strip()
    track_name = str((track_row or {}).get("title") or "").strip()
    if kind == "track" and not artist_name:
        artist_name = str((track_row or {}).get("band_name") or artist_name).strip()
    try:
        dur = float((track_row or {}).get("duration"))
    except (TypeError, ValueError):
        dur = None
    if dur is not None and (dur <= 0 or dur >= 36000):
        dur = None
    try:
        num = int((track_row or {}).get("track_num"))
    except (TypeError, ValueError):
        num = None
    tracks = [t for t in (d.get("tracks") or []) if isinstance(t, dict)]
    cnt = len(tracks) or num
    if num and cnt and num > cnt:
        cnt = num
    art_id = d.get("art_id")
    date_iso = ""
    try:
        g = time.gmtime(int(d.get("release_date")))
        date_iso = "%04d-%02d-%02d" % (g.tm_year, g.tm_mon, g.tm_mday)
    except (TypeError, ValueError, OverflowError):
        date_iso = ""
    album_name = str(d.get("album_title") or d.get("title") or "").strip()
    tags_raw = [t for t in (d.get("tags") or []) if isinstance(t, dict) and (t or {}).get("name")]
    tags = [str(t["name"]).strip() for t in tags_raw]
    islocs = [bool(t.get("isloc")) for t in tags_raw]
    # №24: гео-теги (города) жанром не считаем — Bristol не жанр
    genre = _bc_pick_genre(tags, islocs)
    ent = {
        "artistName": artist_name,
        "trackName": track_name,
        "collectionName": album_name,
        "releaseDate": date_iso,
        "artworkUrl100": (f"https://f4.bcbits.com/img/a{art_id}_0.jpg" if art_id else ""),
        "trackNumber": num,
        "trackCount": cnt if kind == "album" else None,
        "copyright": "",
        "primaryGenreName": genre,
        "duration": dur,
        "source": "Bandcamp",
        "trackId": str((track_row or {}).get("track_id") or ""),
        "collectionId": str(d.get("id") or ""),
    }
    if tags and album_name and track_name:
        # №24: в кеш жанра — только не-гео теги (город жанром быть не должен)
        _BC_API_CACHE[(artist_name.lower(), album_name.lower(), track_name.lower())] = \
            [t for t, l in zip(tags, islocs) if not l]
    return ent

def _bc_api_try(artist, title, album, kind):
    """API-первый путь: autocomplete даёт (band_id, tralbum_id) → tralbum_details
    отдаёт полный JSON без единого захода на HTML-страницу. Для индексируемых
    релизов это закрывает всю задачу; exclusive-релизы в autocomplete не видны —
    их подбирает ветка HTML-зондов ниже."""
    a_s = simplify_search_term(artist or "")
    if kind == "album":
        if not (album and a_s):
            return None
        alb_s = simplify_search_term(album)
        cands = _bc_api_candidates(artist, a_s + " " + alb_s, "album")
        if not cands:
            cands = _bc_api_candidates(artist, alb_s, "album")
    else:
        t_s = simplify_search_term(_strip_feat(title))
        if not t_s:
            return None
        cands = _bc_api_candidates(artist, (a_s + " " + t_s).strip(), "track")
        if not cands:
            cands = _bc_api_candidates(artist, t_s, "track")
    for trid, bid, url in cands[:6]:
        bid = bid or _bc_api_band_id(artist)
        if not bid:
            continue
        ttype = "a" if kind == "album" else "t"
        d = _bc_api_tralbum(bid, trid, ttype)
        if not d:
            continue
        tracks = [t for t in (d.get("tracks") or []) if isinstance(t, dict)]
        track = None
        for t in tracks:
            if compare_release(str(t.get("title") or ""), title):
                track = t
                break
        if track is None:
            continue
        if kind == "track" and d.get("album_id"):
            # у трека добираем родительский релиз: номер и счётчик точнее там
            d2 = _bc_api_tralbum(bid, d["album_id"], "a")
            if d2:
                for t in [x for x in (d2.get("tracks") or []) if isinstance(x, dict)]:
                    if str(t.get("title") or "") == str(track.get("title") or ""):
                        ent = _bc_entry_from_api(d2, t, "album")
                        if ent and _result_valid(ent):
                            print(f"  Bandcamp: API: релиз «{ent['collectionName']}» — трек «{ent['trackName']}»")
                            return ent
                        break
        ent = _bc_entry_from_api(d, track, kind)
        if ent and _result_valid(ent):
            label = "релиз" if kind == "album" else "трек"
            print(f"  Bandcamp: API: {label} «{ent['trackName'] if kind == 'track' else ent['collectionName']}»")
            return ent
    return None

def _bc_pick_genre(tags, isloc=None):
    """№24: жанр из тегов Bandcamp. Гео-теги (города: Bristol и т.п.) жанром не
    считаются вовсе — у API-тегов есть isloc; без него опираемся на порядок
    (не-гео теги идут первыми). Среди не-гео: не-грубый тег важнее грубого."""
    if isloc is None:
        isloc = [False] * len(tags)
    pool = [t for t, l in zip(tags, isloc) if not l]
    first = ""
    for tag in pool:
        pg = prettify_genre((tag or "").strip())
        if not pg:
            continue
        if pg.lower() not in COARSE_GENRES:
            return pg
        if not first:
            first = pg
    return first

def _bc_api_cached_genre(artist, album, title):
    """Жанр из API-ответов этого прогона — без новых запросов."""
    for (ca, cal, ct), tags in _BC_API_CACHE.items():
        if cal and album and compare_release(cal, clean_album(album)) \
                and (not artist or same_artist(ca, artist)):
            for tag in tags:
                pg = prettify_genre(tag)
                if pg and pg.lower() not in COARSE_GENRES:
                    return pg
    if title:
        for (ca, cal, ct), tags in _BC_API_CACHE.items():
            if ct and compare_release(ct, title) and (not artist or same_artist(ca, artist)):
                for tag in tags:
                    pg = prettify_genre(tag)
                    if pg and pg.lower() not in COARSE_GENRES:
                        return pg
    return ""

def bandcamp_search(artist, title, album=None):
    """Последний резерв: если iTunes/artist-hop/yutipy/суффиксы ничего не дали —
    прямой поиск по страницам релизов Bandcamp. С альбомом — ищем релиз и матчим
    трек в треклисте; без альбома — трек, затем добираем его альбом (номер,
    счётчик, дата, жанр). Лейбл/каталожник Bandcamp в структурированном виде не
    отдаёт — их не пишем."""
    t_s = simplify_search_term(_strip_feat(title))
    if not t_s:
        return None, False
    a_s = simplify_search_term(artist or "")
    album_s = simplify_search_term(clean_album(album)) if album else ""
    tried = set()

    def _artist_ok(tr):
        bc_artist = _bc_artist_of(tr)
        return not (artist and bc_artist and not same_artist(bc_artist, artist))

    if album_s and a_s:
        ent_api = _bc_api_try(artist, title, album or album_s, "album")
        if ent_api:
            return ent_api, False
        urls = _bc_album_urls(artist, album, a_s, album_s)
        for u in _bc_search_candidates(a_s + " " + album_s, "album"):
            if u not in urls:
                urls.append(u)
        for url in urls:
            if url in tried:
                continue
            tried.add(url)
            print(f"  Bandcamp: пробую {url}")
            tr, html_txt = _bc_load_release(url)
            if not tr or not _artist_ok(tr):
                continue
            track = _bc_pick_track(tr, title)
            if track:
                ent = _bc_entry_from(tr, track, html_txt)
                ent = _bc_api_enrich(ent, html_txt)
                if _result_valid(ent):
                    print(f"  Bandcamp: релиз «{ent['collectionName']}» — трек «{ent['trackName']}»")
                    return ent, False
    ent_api = _bc_api_try(artist, title, None, "track")
    if ent_api:
        return ent_api, False
    track_urls = _bc_track_urls(artist, title, t_s)
    for q in ((a_s + " " + t_s) if a_s else t_s, t_s):
        for u in _bc_search_candidates(q, "track"):
            if u not in track_urls:
                track_urls.append(u)
    for url in track_urls:
        if url in tried:
            continue
        tried.add(url)
        print(f"  Bandcamp: пробую {url}")
        tr, html_txt = _bc_load_release(url)
        if not tr or not _artist_ok(tr):
            continue
        if tr.get("item_type") == "track":
            # у трек-страницы нет счётчика релиза — добираем его альбом
            m = _BC_ALBUM_LINK_RE.search(html_txt or "")
            if m:
                tr2, html2 = _bc_load_release(m.group(1).replace("&amp;", "&"))
                if tr2 and _bc_pick_track(tr2, title):
                    tr, html_txt = tr2, html2
        track = _bc_pick_track(tr, title)
        if track:
            ent = _bc_entry_from(tr, track, html_txt)
            ent = _bc_api_enrich(ent, html_txt)
            if _result_valid(ent):
                print(f"  Bandcamp: найден трек «{ent['trackName']}»")
                return ent, False
    return None, False

def bandcamp_genre(artist, title, album=None):
    """Жанр из тегов Bandcamp — уточнение грубого жанра. Страницы, скачанные
    bandcamp_search в этом прогоне, берутся из кеша — повторного трафика нет."""
    t_s = simplify_search_term(_strip_feat(title))
    a_s = simplify_search_term(artist or "")
    album_s = simplify_search_term(clean_album(album)) if album else ""

    def _artist_ok(tr):
        bc_artist = _bc_artist_of(tr)
        return not (artist and bc_artist and not same_artist(bc_artist, artist))

    g_cached = _bc_api_cached_genre(artist, album, title)
    if g_cached:
        return g_cached
    if album_s and a_s:
        urls = _bc_album_urls(artist, album, a_s, album_s)
        for u in _bc_search_candidates(a_s + " " + album_s, "album"):
            if u not in urls:
                urls.append(u)
        for url in urls[:4]:
            tr, html_txt = _bc_load_release(url)
            if tr and _artist_ok(tr):
                g = _bc_tag_genre(html_txt)
                if g:
                    return g
    track_urls = _bc_track_urls(artist, title, t_s)
    for q in ((a_s + " " + t_s) if a_s else t_s, t_s):
        for u in _bc_search_candidates(q, "track"):
            if u not in track_urls:
                track_urls.append(u)
    for url in track_urls[:4]:
        tr, html_txt = _bc_load_release(url)
        if tr and _artist_ok(tr):
            g = _bc_tag_genre(html_txt)
            if g:
                return g
    return ""

# ---------------------------------------------------------------- ежегодные компиляции

ANNUAL_RE = re.compile(r"\b(?:annual|yearmix|year\s*mix|best\s*of|sampler|mix\s*compilation|lost\s+lands)\b|\b(?:19|20)\d{2}\s+compilation\b", re.I)

def looks_annual_compilation(name):
    return bool(ANNUAL_RE.search(name or ""))

# --- предохранитель: микс-сборники с именем диджея в исполнителе ---
_MIX_COMP_RE = re.compile(
    r"\b(mix\s+compilation|compilation\s+mix|mixtape|dj\s+mix|dj\s+mixtape|"
    r"mixed\s+by|minimix|megamix|mix\s+series)\b", re.I)

def _looks_like_mix_compilation(name):
    return bool(_MIX_COMP_RE.search(name or ""))

def _parse_date(s):
    s = (s or "").strip()
    try:
        return datetime.date.fromisoformat(s[:10])
    except Exception:
        pass
    m = re.match(r"(\d{1,2})\s+(\w+)\s+(\d{4})", (s or "").strip())
    if m:
        mo = next((i + 1 for i, name in enumerate(MONTHS)
                   if m.group(2).lower() == name.lower() or m.group(2).lower() == name.lower()[:3]), None)
        if mo:
            try:
                return datetime.date(int(m.group(3)), mo, int(m.group(1)))
            except ValueError:
                return None
    return None

def compilation_single_override(res, artist, title, file_dur=None):
    if not res:
        return res, None
    album = clean_album(str(res.get("collectionName") or ""))
    try:
        n = int(res.get("trackCount") or 0)
    except (TypeError, ValueError):
        n = 0
    is_present = bool(PRESENTS_RE.search(album))
    aa = res.get("collectionArtistName") or ""
    mism = bool(artist) and bool(aa) and not same_artist(aa, artist)
    mixc = _looks_like_mix_compilation(album)
    if (n < 7 and not (is_present or mism)) or not (looks_annual_compilation(album)
                     or is_present or mism or mixc
                     or norm_rel(aa) in ("various artists", "various")):
        return res, None

    print(f"  Сборник/чужой релиз '{album}': проверяю, есть ли отдельный сингл/EP")
    comp_date = _parse_date(res.get("releaseDate") or "")
    card = _itunes_collection_card(res.get("collectionId"))
    card_date = (card.get("releaseDate") or "").strip()
    if card_date:
        cd = _parse_date(card_date)
        if cd and (not comp_date or cd != comp_date):
            print(f"  Дата сборника: из карточки релиза ({format_released(card_date)}) — дата в выдаче ({format_released(str(res.get('releaseDate') or ''))}) — дата оригинала")
            res = dict(res)
            res["releaseDate"] = card_date
            comp_date = cd

    title_remix = has_remix_marker(title)
    t_s = simplify_search_term(title)
    queries = []
    a_s = simplify_search_term(artist or "")
    if a_s and t_s:
        queries.append(f"{a_s} {t_s}")
    parts_a = split_artists(artist) if artist else []
    if parts_a:
        f_s = simplify_search_term(parts_a[0])
        if f_s and f_s != a_s and t_s:
            queries.append(f"{f_s} {t_s}")
    remixer, is_remix = detect_remixer(title, artist)
    if is_remix and remixer:
        r_s = simplify_search_term(remixer)
        if r_s and t_s:
            queries.append(f"{r_s} {t_s}")
    if t_s:
        queries.append(t_s)

    best = None
    seen_q = set()
    for q in queries:
        if q in seen_q: continue
        seen_q.add(q)
        for country in ["US", "GB", "RU"]:
            params = {"term": q, "media": "music", "entity": "song", "limit": 200, "country": country}
            data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
            if not data: continue
            results = []
            for tr in data.get("results") or []:
                try: tc = int(tr.get("trackCount") or 0)
                except (TypeError, ValueError): tc = 0
                if tc and tc <= 6: results.append(tr)
            if not results: continue
            tr, _ = _itunes_pick(results, artist, title)
            if not tr: continue
            if has_remix_marker(tr.get("trackName", "")) != title_remix: continue
            if _variant_penalty(tr.get("trackName", ""), title): continue
            _al = (tr.get("artistName") or "").strip()
            _own = (not _al) or (not (artist or parts_a)) or any(same_artist(_al, x) for x in ([artist] + parts_a + ([remixer] if (is_remix and remixer) else [])))
            if not _own: continue  # сингл чужого артиста — не «свой сингл» (фикс фантома Zulu)
            _cid = str(tr.get("collectionId") or "")
            if (not looks_annual_compilation(album)) and _cid and _cid == str(res.get("collectionId") or ""): continue  # кандидат — сам трек сборника, не отдельный сингл
            if file_dur:  # кандидат — тот же трек на другом релизе: сверяем длительность
                tr_dur = result_duration(tr)
                if tr_dur and abs(tr_dur - file_dur) > DUR_TOL: continue
            r_date = _parse_date(tr.get("releaseDate") or "")
            if comp_date and r_date and r_date > comp_date: continue
            r = compare_release(tr.get("trackName", ""), title) or 5
            key = (r, 0 if has_remix_marker(tr.get("trackName", "")) == title_remix else 1)
            if best is None or key < best[0]:
                best = (key, tr)

    if not best:
        print("  Сборник/чужой релиз: отдельный сингл/EP не найден — оставляю теги релиза (это нормально для эксклюзивов)")
        return res, "checked"

    tr = best[1]
    if looks_annual_compilation(album):
        same_rel = (str(tr.get("collectionId") or "") == str(res.get("collectionId") or "")) or norm_rel(clean_album(str(tr.get("collectionName") or ""))) == norm_rel(album)
        if same_rel:
            base = re.sub(r"\s*\([^()]*\)\s*$", "", album).strip()
            parent_name = base if base and norm_rel(base) != norm_rel(album) else ""
            if parent_name:
                print(f"  Ежегодник '{album}': отдельный релиз — сам же релиз; ищу родительский сборник «{parent_name}» в iTunes (сеть, без кеша)")
                _blocked = False
                try: _blocked = bool(itunes_blocked())
                except NameError: pass
                p_coll, p_tr = None, None
                if not _blocked:
                    def _net_parent(term):
                        import json as _j, time as _t, urllib.parse as _up, urllib.request as _ur
                        got = []
                        for cty in ("US", "GB"):
                            try:
                                u = "https://itunes.apple.com/search?" + _up.urlencode({"term": term, "media": "music", "entity": "album", "limit": 25, "country": cty})
                                _REQ_TOTAL["itunes"] += 1  # №19
                                r_ = _ur.urlopen(_ur.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=15)
                                got.extend(_j.loads(r_.read().decode("utf-8", "replace")).get("results") or [])
                            except Exception as e:
                                print(f"  iTunes (net-parent {cty}): ошибка {e}")
                            try: _tracked_sleep(1.0)
                            except Exception: _t.sleep(1.0)
                        return got
                    for term in (parent_name, f"{artist} {parent_name}".strip()):
                        for cand in _net_parent(term):
                            if not cand.get("collectionId"):
                                continue
                            nm = clean_album(str(cand.get("collectionName") or ""))
                            if not nm or norm_rel(nm) == norm_rel(album):
                                continue
                            try: tc = int(cand.get("trackCount") or 0)
                            except (TypeError, ValueError): tc = 0
                            va = norm_rel(str(cand.get("artistName") or "")) == "various artists"
                            if not (tc >= 7 or va):
                                continue
                            p_coll = cand
                            break
                        if p_coll is not None:
                            break
                    if p_coll is not None:
                        try:
                            import json as _j2, urllib.parse as _up2, urllib.request as _ur2
                            u2 = "https://itunes.apple.com/lookup?" + _up2.urlencode({"id": p_coll.get("collectionId"), "entity": "song", "limit": 200})
                            r2 = _ur2.urlopen(_ur2.Request(u2, headers={"User-Agent": "Mozilla/5.0"}), timeout=15)
                            for t3 in (_j2.loads(r2.read().decode("utf-8", "replace")).get("results") or []):
                                if t3.get("wrapperType") != "track":
                                    continue
                                if not compare_release(str(t3.get("trackName") or ""), title):
                                    continue
                                arts = [norm_rel(x) for x in split_artists(str(t3.get("artistName") or ""))]
                                if artist and artist.lower() not in arts and not any(same_artist(x, artist) for x in split_artists(str(t3.get("artistName") or ""))):
                                    continue
                                p_tr = t3
                                break
                        except Exception as e2:
                            print(f"  iTunes (net-parent tracks): ошибка {e2}")
                if p_coll is not None and p_tr is not None:
                    p_name = clean_album(str(p_coll.get("collectionName") or ""))
                    out = dict(p_tr)
                    if tr.get("trackNumber"): out["orig_track"] = f"{tr.get('trackNumber')}/{tr.get('trackCount') or ''}"
                    out["orig_track_count"] = tr.get("trackCount") or 0
                    out["collectionName"] = str(p_coll.get("collectionName") or "")
                    out["collectionArtistName"] = str(p_coll.get("artistName") or "Various Artists")
                    out["artworkUrl100"] = str(p_coll.get("artworkUrl100") or p_tr.get("artworkUrl100") or "")
                    out["collectionId"] = p_coll.get("collectionId")
                    if p_tr.get("trackNumber") is not None: out["trackNumber"] = p_tr.get("trackNumber")
                    if p_tr.get("trackCount"): out["trackCount"] = p_tr.get("trackCount")
                    cp = (p_coll.get("copyright") or "").strip()
                    if cp: out["copyright"] = cp
                    _cd_fix = _parse_date(str(res.get("releaseDate") or "")) or _parse_date(RELEASE_DATE_FIX.get(norm_rel(album), ""))
                    if _cd_fix: out["releaseDate"] = _cd_fix.isoformat()
                    else:
                        _d_a, _sw_a = _track_date_with_card(tr)
                        out["releaseDate"] = _d_a
                    pf = ""
                    pd = _parse_date(str(p_coll.get("releaseDate") or ""))
                    if pd: pf = format_released(str(pd))
                    elif str(p_coll.get("releaseDate") or "").strip(): pf = str(p_coll.get("releaseDate")).strip()
                    if pf and pf != format_released(out.get("releaseDate", "")):
                        out["second_released"] = pf
                    ft = derive_type("", tr.get("trackCount"), "")
                    out["first_type"] = ft if ft in ("Single", "EP") else ""
                    out["single_confirmed"] = 1
                    out["orig_album"] = album
                    out["orig_artist"] = artist
                    print(f"  Ежегодник '{album}': теги от родительского сборника «{p_name}»; дата релиза — {format_released(out.get('releaseDate', ''))}, дата сборника — {pf or 'неизвестна'}")
                    return out, True
                print("  Ежегодник: родительский сборник в сети не найден — остаются теги отдельного релиза")
        sd = _parse_date(tr.get("releaseDate") or "")
        if (not same_rel) and sd and comp_date:
            cf = format_released(str(comp_date))
            if cf and cf != format_released(tr.get("releaseDate") or ""):
                tr_out = dict(tr)
                tr_out["second_released"] = cf
                _d_b, _sw_b = _track_date_with_card(tr)
                if _sw_b: tr_out["releaseDate"] = _d_b
                ft = derive_type("", tr.get("trackCount"), "")
                if ft in ("Single", "EP"): tr_out["first_type"] = ft
                tr_out["single_confirmed"] = 1
                print(f"  Ежегодник '{album}': теги сингла/EP; дата релиза — {format_released(_d_b)}, вторая дата — {cf}")
                return tr_out, False
        print(f"  Ежегодник '{album}': трек есть и отдельным синглом/EP — беру только теги сингла/EP, сборник не трогаю")
        tr_out = dict(tr)
        _d_d, _sw_d = _track_date_with_card(tr)
        if _sw_d: tr_out["releaseDate"] = _d_d
        ft = derive_type("", tr.get("trackCount"), "")
        if ft in ("Single", "EP"): tr_out["first_type"] = ft
        tr_out["single_confirmed"] = 1
        return tr_out, False
    _coln = clean_album(str(tr.get("collectionName") or ""))
    _mv_a = re.search(r"(?i)\bvol\.?\s*(\d+)\b", album)
    _mv_t = re.search(r"(?i)\bvol\.?\s*(\d+)\b", _coln)
    _is_samp = bool(re.search(r"(?i)album\s+sampler", _coln)) and not re.search(r"(?i)album\s+sampler", album)
    if _is_samp and _mv_a and _mv_t and _mv_a.group(1) == _mv_t.group(1):
        _card_s = _itunes_collection_card(tr.get("collectionId"))
        _cd_s = (_card_s.get("releaseDate") or "").strip()
        if _cd_s:
            out = dict(res)
            out["releaseDate"] = _cd_s
            out["orig_album"] = _coln
            out["orig_track"] = f"{tr.get('trackNumber')}/{tr.get('trackCount') or 0}"
            out["orig_track_count"] = tr.get("trackCount") or 0
            _ft_s = derive_type("", tr.get("trackCount"), "")
            out["first_type"] = _ft_s if _ft_s in ("Single", "EP") else ""
            out["single_confirmed"] = 1
            _cf_s = format_released(str(comp_date)) if comp_date else ""
            if _cf_s and _cf_s != format_released(out.get("releaseDate", "")):
                out["second_released"] = _cf_s
            print(f"  Компиляция '{album}': трек найден в сэмплере серии «{_coln}» — дата релиза из карточки сэмплера {format_released(_cd_s)}, сборник {_cf_s or 'неизвестен'}")
            return out, "checked"
    out = dict(res)
    single_date = _parse_date(tr.get("releaseDate") or "")
    if single_date:
        _d_c, _sw_c = _track_date_with_card(tr)
        comp_f = format_released(str(comp_date)) if comp_date else ""
        if comp_f and comp_f != format_released(_d_c):
            out["releaseDate"] = _d_c
            out["second_released"] = comp_f
            out["single_confirmed"] = 1
            print(f"  Компиляция '{album}': теги остаются от сборника; дата сингла — {format_released(out.get('releaseDate', ''))}, дата сборника — {comp_f}")
        else:
            print(f"  Компиляция '{album}': дата сингла-кандидата совпадает с датой сборника — зеркало релиза, сингл не подтверждаю")
    else:
        print(f"  Компиляция '{album}': отдельный сингл найден, но без даты — оставляю дату сборника")
    return out, "checked"

# ---------------------------------------------------------------- EP/LP артиста поверх одноимённого сингла

EP_EXCLUDE_RE = re.compile(r"\b(?:greatest|best\s+of|anthology|the\s+singles)\b", re.I)
# «X Presents: …» — кураторский сборник: исполнитель альбома — куратор, а не артист трека
PRESENTS_RE = re.compile(r"\bpresents\b", re.I)

# ---------------------------------------------------------------- каталог артиста: первое появление трека

# Скан ищет у артиста все релизы (синглы, EP, альбомы), где встречается трек,
# и возвращает самый ранний. Каталоги хранятся на диске в artist_cache.json
# с TTL ARTIST_CACHE_TTL_DAYS: другие треки того же артиста ищутся по кешу
# без сети. Если кеш свежий, а трека в нём нет — каталог основного артиста
# один раз за прогон обновляется принудительно (новый релиз).
_ARTIST_CACHE = None
_ARTIST_REFETCHED = set()  # артисты, каталог которых обновлён принудительно в этом прогоне
_CAT_NEAR = []            # совпадения по названию с длительностью 3–10 с от файла (только лог)
_RTYPE_MAP = {"single": "Single", "ep": "EP", "album": "Album", "lp": "Album",
              "compile": "Compilation", "compilation": "Compilation"}

def _norm_release_type(rtype, n, tracks=None):
    """Тип релиза по числу треков: Single с 3+ треками — это EP (Apple
    помечают короткие EP как «single»). Понижения типов нет."""
    try: n = int(n or 0)
    except (TypeError, ValueError): n = 0
    if not n and isinstance(tracks, list): n = len(tracks)
    if rtype == "Single" and n >= 3: return "EP"
    return rtype

def _heal_catalog_types():
    """Лечение каталога при каждой загрузке: типы релизов по числу треков и
    дедуп дублей одного релиза из разных источников (остаётся запись с самой
    ранней датой), затем починка first_type в cache.json по каталогу."""
    if not isinstance(_ARTIST_CACHE, dict): return
    changed = False
    for ent in _ARTIST_CACHE.values():
        if not isinstance(ent, dict): continue
        rels = ent.get("releases") or []
        if not isinstance(rels, list): continue
        seen = {}
        order = []
        for rel in rels:
            if not isinstance(rel, dict): continue
            rel["rtype"] = _norm_release_type(rel.get("rtype"), rel.get("n"), rel.get("tracks"))
            name = norm_rel(_strip_feat(clean_album(rel.get("album") or "")))
            if not name or (rel.get("rtype") or "") == "Compilation":
                order.append(rel); continue
            key = (name, rel.get("rtype") or "")
            prev = seen.get(key)
            if prev is None:
                seen[key] = rel; order.append(rel); continue
            changed = True
            pd = _parse_date(prev.get("date") or "")
            d = _parse_date(rel.get("date") or "")
            if d and (not pd or d < pd): prev["date"] = rel["date"]
            for f in ("cover", "label", "genre"):
                if not prev.get(f) and rel.get(f): prev[f] = rel[f]
        if len(order) != len(rels):
            ent["releases"] = order
    if changed: _save_artist_cache()
    cache_changed = False
    try:
        cache = load_cache()
        for k, e in cache.items():
            if not isinstance(e, dict): continue
            t_clean = _strip_feat(e.get("title") or "")
            cent = _ARTIST_CACHE.get(f"a:{norm_rel(e.get('artist') or '')}")
            if not t_clean or not isinstance(cent, dict): continue
            rels = cent.get("releases") or []
            if not rels: continue
            try: fdur = float(e.get("file_dur") or 0) or None
            except (TypeError, ValueError): fdur = None
            try: cands = _match_in_catalog(rels, t_clean, fdur)
            except Exception: cands = []
            if not cands: continue
            fd = _parse_date(cands[0].get("date") or "")
            known_d = _parse_date(e.get("released") or e.get("date") or "")
            if fd and known_d and fd < known_d and cands[0]["type"] in ("Single", "EP"):
                if e.get("first_type") != cands[0]["type"]:
                    e["first_type"] = cands[0]["type"]; cache_changed = True
            # правка №18.6: гигиена маркера — если теги уже от релиза той же даты
            # и строго более раннего кандидата этого типа нет, маркер несостоятелен
            if (e.get("first_type") in ("Single", "EP") and not e.get("second_released")
                    and not e.get("single_confirmed") and known_d):
                _early = [c for c in cands if _parse_date(c.get("date") or "")
                          and _parse_date(c["date"]) < known_d
                          and c.get("type") == e["first_type"]]
                _same = [c for c in cands if _parse_date(c.get("date") or "")
                         and _parse_date(c["date"]) == known_d]
                if _same and not _early:
                    e["first_type"] = ""; cache_changed = True
        if cache_changed:
            save_json(CACHE_PATH, cache)
            print("  Кэш: first_type исправлен по каталогу")
    except Exception as ex:
        print(f"  Кэш: first_type не обновлён ({ex})")

def _load_artist_cache():
    global _ARTIST_CACHE
    if _ARTIST_CACHE is None:
        d = load_json_repair(ARTIST_CACHE_PATH)
        _ARTIST_CACHE = d if isinstance(d, dict) else {}
        d = _sanitize_catalog_dates(d, ARTIST_CACHE_PATH)
        _heal_catalog_types()
    return _ARTIST_CACHE

def _save_artist_cache():
    try:
        save_json(ARTIST_CACHE_PATH, _ARTIST_CACHE)
    except Exception as e:
        print(f"  Кэш артистов: ошибка сохранения ({e})")

def _itunes_album_type(col, n):
    m = SUFFIX_RE.search((col.get("collectionName") or "").strip())
    if m:
        t = TYPE_MAP[(m.group(1) or m.group(2)).lower()]
        if t == "Single" and n and n >= 3:
            t = "EP"  # Apple помечает 3-трековые EP суффиксом «- Single» — тип по числу треков
        return t
    if n and n <= 2: return "Single"
    if 3 <= n <= 6: return "EP"
    return "Album"

_TRACKLIST_RETRIES = 3   # попыток получить треклист/карточку релиза при сборке каталога
_TRACKLIST_PAUSE = 2.0   # пауза между попытками, сек

def _json_retry(url):
    """get_json с повторами: возвращает (data, ok). ok=False — сеть не дала
    ответ ни разу; валидный пустой ответ — это ok (релиз без треков в регионе,
    артист не найден и т.п.). Проваленные ответы get_json не кеширует."""
    for attempt in range(_TRACKLIST_RETRIES):
        data = get_json(url)
        if data is not None:
            return data, True
        if attempt < _TRACKLIST_RETRIES - 1:
            print(f"    Каталог: ответ не получен — повторяю ({attempt + 2}/{_TRACKLIST_RETRIES})")
            _tracked_sleep(_TRACKLIST_PAUSE)
    return None, False

def _itunes_track_artist_id(track_id):
    """Правка №12: artistId трека по trackId через lookup. Один запрос на трек
    за весь прогон (кеш в _TRACK_ARTIST_ID). Для не-iTunes ID вернёт None."""
    if not track_id: return None
    key = str(track_id)
    if key in _TRACK_ARTIST_ID: return _TRACK_ARTIST_ID[key]
    if itunes_blocked():
        _TRACK_ARTIST_ID[key] = None
        return None
    for country in ("US", "GB", "RU"):
        data = get_json("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
            {"id": track_id, "country": country}))
        for r in (data or {}).get("results") or []:
            if r.get("wrapperType") == "track" and r.get("artistId"):
                _TRACK_ARTIST_ID[key] = r["artistId"]
                return r["artistId"]
    _TRACK_ARTIST_ID[key] = None
    return None

def _same_release_col(c, res):
    """№30: кандидат — та же коллекция (или та же трековая запись), что и res.
    Фантом даты преордера живёт НА ТРЕКОВОЙ ЗАПИСИ самого релиза: трек «IKR»
    в RU-стор несёт 9 октября при карточке релиза 20 ноября. Такая запись —
    не «более ранний релиз», и в выборку дат она попадать не должна."""
    cid = str(res.get("collectionId") or "")
    tid = str(res.get("trackId") or "")
    if cid and str(c.get("cid") or c.get("collectionId") or "") == cid:
        return True
    if tid and str(c.get("track_id") or c.get("trackId") or "") == tid:
        return True
    return False

def _alias_pin(name, aid):
    """№30: закрепляет написание имени артиста за его artistId в artist_cache.json.
    Пин ставится только из доверенного источника — artistId из карточки трека
    самого файла (_catalog_sync_artist) или из artistId-маршрута сборки каталога.
    Записи alias:* не содержат releases и не участвуют в сканах каталога
    (фильтры перебора требуют ключей a: и наличия releases)."""
    if not name or not aid: return
    key = f"alias:{norm_rel(name)}"
    ent = _load_artist_cache().get(key)
    if isinstance(ent, dict) and str(ent.get("aid") or "") == str(aid):
        return
    _load_artist_cache()[key] = {"aid": str(aid)}
    _save_artist_cache()

def _artist_aid_for_name(name):
    """№30: возвращает закреплённый за именем artistId или None."""
    ent = _load_artist_cache().get(f"alias:{norm_rel(name)}")
    if isinstance(ent, dict):
        aid = ent.get("aid")
        if aid: return str(aid)
    return None

def _catalog_by_aid(aid):
    """№30: свежий каталог (TTL) с данным штампом artist_id. Тот же критерий,
    что у алиас-поиска правки №16: версия, дата fetched, наличие релизов."""
    for _k, _e in _load_artist_cache().items():
        if not (str(_k).startswith("a:") and isinstance(_e, dict)):
            continue
        if str(_e.get("artist_id") or "") != str(aid):
            continue
        _fetched = _parse_date(_e.get("fetched") or "")
        if _fetched and (datetime.date.today() - _fetched).days < ARTIST_CACHE_TTL_DAYS \
                and (_e.get("releases") or []):
            return _e
    return None

def _alias_copy_catalog(artist, aid, _alias):
    """№30: копирует собранный каталог под ключ текущего имени без сети.
    Общая логика алиаса №16 и алиаса одноимённика: копия перетирает старую
    запись ключа (в том числе каталог чужого одноимённика)."""
    key = f"a:{norm_rel(artist)}"
    _load_artist_cache()[key] = {
        "version": ARTIST_CACHE_VERSION,
        "fetched": _alias.get("fetched") or datetime.date.today().isoformat(),
        "releases": list(_alias.get("releases") or []),
        "artist_id": str(aid)}
    _save_artist_cache()
    # №19: контрфактическая экономия — сколько стоила бы сборка этого
    # каталога из сети. Если исходный каталог собирался в этом мире
    # уже с патчем №19, у него записана реальная стоимость (build_req);
    # старые записи оцениваем грубо: ~2 запр. на релиз, минимум 20.
    try: _save_n = int(_alias.get("build_req") or 0)
    except (TypeError, ValueError): _save_n = 0
    if not _save_n:
        _save_n = max(20, 2 * len(_alias.get("releases") or []))
    _REQ_SAVED["req"] += _save_n
    _REQ_SAVED["alias"] += 1
    print(f"  Каталог «{artist}»: алиас по artistId {aid} — каталог уже собран под другим ключом, сеть не трогаю (сэкономлено ~{_save_n} запр.)")
    _ARTIST_JUST_BUILT.add(norm_rel(artist))
    _cache_update_from_catalog(artist, _alias.get("releases") or [])

def _catalog_sync_artist(artist, res):
    """Правка №12: каталог артиста сверяется с artistId трека, а не по имени.
    Жанр судьёй не служит: у iTunes жанры расставляет дистрибьютор —
    одноимённые артисты и разные релизы одного артиста могут иметь любой
    жанр. iTunes-резолв несёт artistId бесплатно из выдачи; для каталог-first
    и карточек без artistId — lookup по trackId (кеш на прогон). Каталог с
    чужим artistId признаётся каталогом одноимённого артиста и пересобирается
    по ID трека (lookup по ID — поиск по имени пропускается)."""
    if not res: return
    s_src = str(res.get("source") or "")
    if "Bandcamp" in s_src:
        return  # не-iTunes источники: их ID несовместимы с iTunes lookup
    aid = res.get("artistId")
    if not aid and res.get("trackId"):
        aid = _itunes_track_artist_id(res.get("trackId"))
    if not aid:
        cn = (res.get("collectionArtistName") or "").strip()
        if cn and "various" in cn.lower(): return  # сборник: artistId там компилятора
        aid = (_itunes_collection_card(res.get("collectionId")) or {}).get("artistId")
    if not aid: return
    # №30: закрепляем написание имени за artistId трека — доверенный источник.
    # Ведущий артист коллаба («Para» из «Para & Brief») пинится тем же aid:
    # соло-файлы коллаба дальше находят каталог без сети. Ошибочный пин
    # самолечится: _catalog_sync_artist каждого файла перепроверяет aid по
    # карточке трека и перезаписывает пин.
    _alias_pin(artist, aid)
    try:
        _lead = (split_artists(artist) or [""])[0]
    except Exception:
        _lead = ""
    if _lead and _lead != artist:
        _alias_pin(_lead, aid)
    key = f"a:{norm_rel(artist)}"
    ent = _load_artist_cache().get(key)
    if not isinstance(ent, dict) or not (ent.get("releases") or []):
        # правка №14: каталога нет (чистка кеша, TTL или первый прогон), но
        # artistId трека уже известен — собираю каталог сразу по нему. Раньше
        # здесь был тихий выход в расчёте на «соберётся штатно»: на деле
        # later_checked=1 глушил и пересборку, и сборку, и ключ оставался
        # свободным до трека без альбома — который построил бы каталог по
        # имени (риск одноимённика).
        if aid and norm_rel(artist) not in _CAT_SYNC_LOCK:
            # правка №16: алиас по artistId — каталог этого артиста мог быть
            # уже собран под другим ключом («GLXY & DRS», «GLXY & Degs», ...).
            # Свежий каталог с тем же штампом копируется под новый ключ без
            # сети: коллаборации одного артиста больше не собирают каталог
            # заново (по 20+ запросов и пауза 10 с на каждый ключ).
            _CAT_SYNC_LOCK.add(norm_rel(artist))
            _alias = _catalog_by_aid(aid)
            if _alias:
                _alias_copy_catalog(artist, aid, _alias)
            else:
                print(f"  Каталог «{artist}»: каталога нет — собираю по artistId трека ({aid})")
                _fetch_catalog_live(artist, artist_id=aid)
        return aid
    stamp = str(ent.get("artist_id") or "")
    if stamp == str(aid):
        return aid  # штамп совпал — каталог верный
    if not stamp and any(str(r.get("aid") or "") == str(aid) for r in ent["releases"]):
        ent["artist_id"] = str(aid)
        _save_artist_cache()
        print(f"  Каталог «{artist}»: штампую artistId {aid} — содержимое каталога совпало")
        return aid
    if norm_rel(artist) in _CAT_SYNC_LOCK:
        return aid  # в этом прогоне уже пересобирали — не дублируем
    _CAT_SYNC_LOCK.add(norm_rel(artist))
    # №30: каталог с этим artistId уже собран под другим именем — одноимённик
    # не нужен, копируем без сети (кейс «Firepower»: 53 запр. -> 0)
    _alias = _catalog_by_aid(aid)
    if _alias:
        _alias_copy_catalog(artist, aid, _alias)
        return aid
    print(f"  Каталог «{artist}»: найден одноимённый артист — artistId каталога "
          f"({stamp or 'нет штампа'}) ≠ artistId трека ({aid}) — пересобираю по ID трека")
    _fetch_catalog_live(artist, artist_id=aid)
    return aid

def _fetch_itunes_catalog(artist_name, artist_id=None):
    """Каталог релизов артиста из iTunes (поиск артиста + его альбомы + треклисты).
    Правка №12: если передан artist_id (ID подтверждённого трека), поиск по имени
    пропускается — каталог собирается ровно одного артиста, без одноимёнников.
    Возвращает (список релизов, meta): meta["incomplete"] — часть каталога получить
    не удалось (сетевой сбой или блокировка 403); такой каталог кешировать нельзя,
    иначе дыра из пропущенных релизов проживёт весь TTL."""
    out = []
    meta = {"incomplete": False, "notes": [], "skipped": 0}
    def _mark(note):
        meta["incomplete"] = True
        if note: meta["notes"].append(note)
    a_s = simplify_search_term(artist_name)
    if not a_s and not artist_id: return out, meta
    if itunes_blocked():
        _mark("iTunes заблокирован (403) — дискография iTunes пропущена")
        return out, meta
    aid = artist_id
    if not aid:
        params = {"term": a_s, "media": "music", "entity": "musicArtist", "limit": 3}
        data, ok = _json_retry("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
        if not ok:
            _mark("Каталог: iTunes не ответил (поиск артиста) — дискография iTunes пропущена")
            return out, meta
        # ПРАВКА №17: точное совпадение имени приоритетно — иначе для
        # «Gabriel & Dresden» первым мог подойти сольно-именной «Gabriel»
        # (same_artist пропускает подстроку) со своим каталогом.
        for r in (data or {}).get("results") or []:
            if not r.get("artistId"): continue
            if norm_rel(r.get("artistName", "")) == norm_rel(artist_name):
                aid = r["artistId"]; break
        if not aid:
            for r in (data or {}).get("results") or []:
                if not r.get("artistId"): continue
                nm = r.get("artistName", "")
                if same_artist(nm, artist_name) or any(same_artist(x, artist_name) for x in split_artists(nm)):
                    aid = r["artistId"]; break
        if not aid: return out, meta
    meta["artist_id"] = aid
    l_data, ok = _json_retry("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
        {"id": aid, "entity": "album", "limit": 200}))
    if not ok:
        _mark("Каталог: iTunes не ответил (список альбомов) — дискография iTunes пропущена")
        return out, meta
    collections = [r for r in (l_data or {}).get("results") or []
                   if r.get("wrapperType") == "collection"]
    if len(collections) >= 200:
        meta["notes"].append("Каталог: у артиста 200+ альбомов в iTunes — список обрезан лимитом API, часть релизов может отсутствовать")
    for col in collections:
        cid = col.get("collectionId")
        if not cid: continue
        l2, ok = _json_retry("https://itunes.apple.com/lookup?" + urllib.parse.urlencode(
            {"id": cid, "entity": "song", "limit": 200}))
        tracks = [r for r in (l2 or {}).get("results") or []
                  if r.get("wrapperType") == "track"]
        if not tracks:
            if ok:
                continue  # валидный пустой ответ: релиз без треков в этом регионе
            _mark(None)
            meta["skipped"] += 1
            print(f"    Каталог: релиз '{clean_album(col.get('collectionName') or '')}' пропущен — треклист не получен")
            continue
        n = col.get("trackCount") or len(tracks)
        cover = (col.get("artworkUrl100") or "").replace("100x100bb", f"{COVER_SIZE}x{COVER_SIZE}bb")
        out.append({
            "source": "iTunes", "rid": cid,
            "aid": col.get("artistId"),
            "album": clean_album(col.get("collectionName") or ""),
            "artist": col.get("artistName") or "",
            "date": str(col.get("releaseDate") or ""),
            "n": n, "rtype": _norm_release_type(_itunes_album_type(col, n), n, tracks),
            "ctype": (col.get("collectionType") or ""),
            "label": clean_label(parse_copyright(col.get("copyright") or "")),
            "genre": (col.get("primaryGenreName") or "").strip(),
            "cover": cover,
            "tracks": [{"title": t.get("trackName", ""),
                        "pos": f"{t.get('trackNumber', '')}/{t.get('trackCount', '')}" if t.get("trackNumber") else "",
                        "tid": t.get("trackId"),
                        "dur": (float(t.get("trackTimeMillis")) / 1000.0) if t.get("trackTimeMillis") else None} for t in tracks],
        })
    return out, meta

def _fetch_catalog_live(artist_name, artist_id=None):
    """Каталог артиста из сети + запись в дисковый кеш (обновляет дату fetched).
    Возвращает (релизы, incomplete). Неполный каталог (источник потерян, часть
    релизов пропущена из-за сети) в кеш не пишем: он живёт только в памяти
    прогона, а следующий запуск пересоберёт его целиком — дыра не проживёт
    весь TTL. Пустой результат тоже не кешируем (сеть не дала ничего)."""
    # №19.1: сборка по имени, уже провалившаяся в этом прогоне, не повторяется —
    # как в кейсе «Genic & Gusto»: две попытки по имени перед artistId-сборкой.
    # artistId-маршрут (artist_id задан) не считается по-именным и не пропускается.
    # №30: имя закреплено за artistId (алиасы) и каталог с этим artistId
    # уже собран — by-name сборка с риском одноимённика не выполняется вовсе
    if artist_id is None:
        _pin_aid = _artist_aid_for_name(artist_name)
        if _pin_aid:
            _pin_cat = _catalog_by_aid(_pin_aid)
            if _pin_cat:
                _alias_copy_catalog(artist_name, _pin_aid, _pin_cat)
                return list(_pin_cat.get("releases") or []), False
    if artist_id is None and norm_rel(artist_name) in _CATALOG_BYNAME_FAILED:
        if norm_rel(artist_name) not in _CATALOG_BYNAME_SKIP_NOTE:
            _CATALOG_BYNAME_SKIP_NOTE.add(norm_rel(artist_name))
            print(f"  Каталог «{artist_name}»: по имени не собирается в этом прогоне — пропускаю повторные попытки")
        return [], True
    _req0 = _REQ_TOTAL.get("itunes", 0) + _REQ_TOTAL.get("other", 0) + _bp_req_n()  # №19
    itunes, meta_i = _fetch_itunes_catalog(artist_name, artist_id)
    # №30: дубль вызова удалён — второй сбор каталога перетирал первый
    # (каждая сборка платила двойную цену)
    meta_d = {"notes": [], "skipped": 0}
    rels = itunes
    incomplete = meta_i.get("incomplete", False)
    if incomplete:
        for note in meta_i.get("notes", []) + meta_d.get("notes", []):
            print(f"  {note}")
        total_skipped = meta_i.get("skipped", 0) + meta_d.get("skipped", 0)
        if total_skipped:
            print(f"  Каталог артиста '{artist_name}': собран с пропусками (релизов пропущено: {total_skipped}) — в кеш не сохранён, пересоберу на следующем прогоне")
    if rels and not incomplete:
        _load_artist_cache()[f"a:{norm_rel(artist_name)}"] = {
            "version": ARTIST_CACHE_VERSION,
            "fetched": datetime.date.today().isoformat(), "releases": rels,
            "artist_id": str(meta_i.get("artist_id") or artist_id or ""),
            "build_req": _REQ_TOTAL.get("itunes", 0) + _REQ_TOTAL.get("other", 0) + _bp_req_n() - _req0}  # №19: реальная стоимость сборки — алиас возьмёт её как меру экономии
        _save_artist_cache()
        # №30: пин только на artistId-маршруте — по-именная сборка может
        # resolve-нуть чужого одноимённика, закреплять её нельзя
        if artist_id is not None:
            _alias_pin(artist_name, artist_id)
        _cache_update_from_catalog(artist_name, rels)
        _ARTIST_JUST_BUILT.add(norm_rel(artist_name))
        # №19.1: строка «сохранён» печатается в самом месте сохранения —
        # в том числе для artistId-маршрута, где раньше она терялась
        print(f"  Каталог артиста '{artist_name}': {len(rels)} релизов — сохранён в {os.path.basename(ARTIST_CACHE_PATH)}")
        print(f"  Пауза {ITUNES_CATALOG_PAUSE} с после сборки каталога «{artist_name}»")
        _tracked_sleep(ITUNES_CATALOG_PAUSE)
    if not rels and not incomplete and artist_id is None:
        _CATALOG_BYNAME_FAILED.add(norm_rel(artist_name))  # №19.1
    return rels, incomplete

def _artist_catalog_one(artist_name):
    """Каталог одного артиста: из дискового кеша (если свежий) или из сети."""
    cache = _load_artist_cache()
    key = f"a:{norm_rel(artist_name)}"
    ent = cache.get(key)
    if isinstance(ent, dict):
        if ent.get("version", 1) >= ARTIST_CACHE_VERSION:
            fetched = _parse_date(ent.get("fetched") or "")
            if fetched and (datetime.date.today() - fetched).days < ARTIST_CACHE_TTL_DAYS:
                return ent.get("releases") or [], False
    rels, incomplete = _fetch_catalog_live(artist_name)
    if incomplete:
        pass  # подробности уже напечатаны в _fetch_catalog_live
    elif not rels:
        print(f"  Каталог артиста '{artist_name}': не сохранён, повторю на следующем прогоне")
    return rels, True

FEAT_CATALOG_THRESHOLD = 3  # после стольких появлений фита без каталога каталог собирается из сети

def _artist_catalog_cached_only(artist_name, allow_network=True):
    """Каталог фита без лишней сети: только свежий дисковый кеш. Нет кеша —
    считаем появления (f:имя в artist_cache.json) и на пороге
    FEAT_CATALOG_THRESHOLD собираем каталог из сети один раз. Часто гостящие
    артисты (продюсеры на вокалистках) получают каталог, одноразовые фиты не
    тратят запросы и паузы."""
    cache = _load_artist_cache()
    key = f"a:{norm_rel(artist_name)}"
    ent = cache.get(key)
    if isinstance(ent, dict) and ent.get("version", 1) >= ARTIST_CACHE_VERSION:
        fetched = _parse_date(ent.get("fetched") or "")
        if fetched and (datetime.date.today() - fetched).days < ARTIST_CACHE_TTL_DAYS:
            return ent.get("releases") or []
    if not allow_network:
        # ПРАВКА №18.4: трек уже подтверждён офлайн — ленивому кандидату
        # каталог только из дискового кеша: счётчик не двигаем, сеть не тратим
        # №19: экономию считаем честно по порогу повторов — старый мир строил
        # каталог на том же пороге, считаем один «виртуальный» пройденный порог
        _ls = _LAZY_SKIP_NORM.get(norm_rel(artist_name), 0) + 1
        _LAZY_SKIP_NORM[norm_rel(artist_name)] = _ls
        if _ls >= FEAT_CATALOG_THRESHOLD:
            _REQ_SAVED["req"] += 20
            _REQ_SAVED["lazy"] += 1
            _LAZY_SKIP_NORM[norm_rel(artist_name)] = 0
        return []
    # Свежего каталога нет: инкремент счётчика, на пороге — одна сборка из сети
    fkey = f"f:{norm_rel(artist_name)}"
    fent = cache.get(fkey)
    try: n = int(fent.get("feat_seen") or 0) if isinstance(fent, dict) else 0
    except (TypeError, ValueError): n = 0
    n += 1
    if n >= FEAT_CATALOG_THRESHOLD:
        print(f"  Фит «{artist_name}» встречается {n}-й раз без каталога — собираю каталог из сети")
        rels, incomplete = _fetch_catalog_live(artist_name)
        if not incomplete and rels:
            print(f"  Каталог артиста '{artist_name}': {len(rels)} релизов — сохранён в {os.path.basename(ARTIST_CACHE_PATH)}")
            cache.pop(fkey, None)  # счётчик больше не нужен: каталог кеширован
        else:
            print(f"  Каталог фита '{artist_name}' не собран — счётчик сброшен, повтор на {FEAT_CATALOG_THRESHOLD}-м появлении")
            cache[fkey] = {"version": ARTIST_CACHE_VERSION, "feat_seen": 1}
            rels = []
    else:
        cache[fkey] = {"version": ARTIST_CACHE_VERSION, "feat_seen": n}
        rels = []
    _save_artist_cache()
    return rels or []


_PART_NUM_RE = re.compile(r"\b(?:part|pt|pts)\.?\s*([0-9]+|[a-z]+)\b", re.I)
_PART_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_ROMAN_MAP = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}

def _roman_int(s):
    total, prev = 0, 0
    for ch in reversed((s or "").lower()):
        v = _ROMAN_MAP.get(ch, 0)
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total if total else None

def _part_num(s):
    """Номер продолжения из названия трека: 'Pt. II' -> 2, 'Part 2' -> 2,
    'Part Two' -> 2. Нет продолжения — None. 'Part of Me' -> None (не часть)."""
    m = _PART_NUM_RE.search(s or "")
    if not m:
        return None
    tok = (m.group(1) or "").strip().lower()
    if tok.isdigit():
        return int(tok)
    if tok in _PART_WORDS:
        return _PART_WORDS[tok]
    if re.fullmatch(r"[ivxl]+", tok):
        return _roman_int(tok)
    return None

def _match_in_catalog(rels, t_clean, file_dur=None):
    """Релизы из каталога, где встречается трек (без сборников и ремикс-вариантов).
    Если известна длительность файла, отсекаем совпадения по названию с другой
    длительностью — это отсекает одноимённые треки у того же артиста."""
    _CAT_NEAR.clear()
    target_remix = has_remix_marker(t_clean)
    cands, seen_r = [], set()
    for rel in rels:
        rk = (rel.get("source"), rel.get("rid"))
        if rk in seen_r: continue
        seen_r.add(rk)
        album = rel.get("album") or ""
        rel["rtype"] = _norm_release_type(rel.get("rtype"), rel.get("n"), rel.get("tracks"))
        if norm_rel(rel.get("artist") or "") == "various artists": continue
        if (rel.get("ctype") or "").lower() == "compilation": continue
        if looks_annual_compilation(album) or EP_EXCLUDE_RE.search(album): continue
        if _looks_like_mix_compilation(album): continue
        if not (rel.get("date") or ""): continue
        _rel_tracks = rel.get("tracks") or []
        for _ti, tr in enumerate(_rel_tracks):
            if not (tr.get("pos") or ""):
                tr["pos"] = f"{_ti + 1}/{len(_rel_tracks)}"

            if compare_release(tr.get("title", ""), t_clean) is None: continue
            if has_remix_marker(tr.get("title", "")) != target_remix: continue
            # ПРАВКА №10: продолжение-трек (Pt. II, Part 2) — это другой трек,
            # а не совпадение: у «Don't Tell» и «Don't Tell, Pt. II» разные даты
            # и разные каталожники. Совпадение только при равных номерах частей.
            if _part_num(tr.get("title", "")) != _part_num(t_clean): continue
            tr_dur = tr.get("dur")
            if file_dur and tr_dur:
                _diff = abs(tr_dur - file_dur)
                if _diff > CAT_DUR_TOL:
                    if _diff <= CAT_DUR_NEAR:
                        _CAT_NEAR.append((rel.get("album") or "", tr.get("title") or "", fmt_time(tr_dur)))
                    continue
            cands.append((rel, tr))
    if not cands: return []
    def _sort_key(pair):
        rel, tr = pair
        d = _parse_date(rel.get("date") or "")
        ordv = d.toordinal() if d else 99999999
        pen = _variant_penalty(tr.get("title", ""), t_clean)
        trank = {"Single": 0, "EP": 1, "Album": 2}.get(rel.get("rtype") or "Single", 3)
        return (ordv, pen, trank)
    cands.sort(key=_sort_key)
    out = []
    for rel, tr in cands:
        out.append({
            "album": rel.get("album") or "", "type": rel.get("rtype") or "Single",
            "date": rel.get("date") or "", "n": rel.get("n") or 0,
            "source": rel.get("source") or "", "cid": rel.get("rid"),
            "cover": rel.get("cover") or "", "artist": rel.get("artist") or "",
            "track_name": tr.get("title") or "", "track_pos": tr.get("pos") or "",
            "track_id": tr.get("tid"), "dur": tr.get("dur"),
            "label": rel.get("label") or "", "genre": rel.get("genre") or "",
        })
    # дедуп дублей: один релиз в каталогах нескольких артистов (Boss: iTunes у
    # iTunes у AFK и Carbin) — остаётся запись с самой ранней датой
    by_key = {}
    dedup = []
    for c in out:
        name = norm_rel(_strip_feat(clean_album(c.get("album") or "")))
        key = (name, c.get("type") or "")
        prev = by_key.get(key)
        if prev is None:
            by_key[key] = c; dedup.append(c); continue
        pd = _parse_date(prev.get("date") or "")
        d = _parse_date(c.get("date") or "")
        if d and (not pd or d < pd):
            for f in ("date", "cover", "label", "genre", "cid", "track_id",
                      "track_pos", "n", "source", "artist", "dur"):
                if c.get(f): prev[f] = c[f]
    return dedup

def _scan_track_releases(artist, title, file_dur=None):
    """Полный скан каталогов артистов: все собственные релизы с этим треком
    (сборники и annual-релизы исключены на этапе сверки), отсортированные по дате.
    Возвращает (кандидаты, complete): complete=True, если каталог основного
    артиста был доступен (свежий кеш или успешное обновление). Если complete
    False — скан мог пропустить релизы из-за недоступной сети, и по такому
    скану нельзя ставить флаги «проверено навсегда»."""
    _CAT_NEAR.clear()
    if not artist or not title:
        return [], True
    t_clean = _strip_feat(title)
    if not t_clean:
        return [], True
    # ПРАВКА №17: полный ключ артиста — первый кандидат сети; разрезанные
    # части («Gabriel» из «Gabriel & Dresden») — ленивые кандидаты, как фиты:
    # каталог только из дискового кеша, сборка на пороге повторов. Раньше
    # ordered[0] была ПЕРВАЯ ЧАСТЬ разреза, и каталог строился по имени без
    # якоря: одноимённик «Gabriel» съедал ~100 запросов и писал мусорный
    # ключ a:gabriel. Полное имя ищется по musicArtist точнее, а после
    # подтверждения трека каталог всё равно пересобирается по artistId
    # (_catalog_sync_artist, правка №12) — под тем же ключом.
    parts = split_artists(artist)
    feats = extract_feats(title)
    full = (artist or "").strip()
    seen_names = {norm_rel(x) for x in parts} | {norm_rel(full)}
    ordered = ([full] if full else []) + parts         + [f for f in feats if norm_rel(f) not in seen_names]
    _seen_ord, _ordered2 = set(), []
    for a in ordered:
        k = norm_rel(a)
        if k and k not in _seen_ord:
            _seen_ord.add(k)
            _ordered2.append(a)
    ordered = _ordered2
    if not ordered:
        return [], True
    complete = True
    all_rels = []
    _confirmed_offline = False
    for i, a in enumerate(ordered):
        if i == 0:
            rels, fresh = _artist_catalog_one(a)
            all_rels.extend(rels)
            # ПРАВКА №18.4: трек подтверждён офлайн, если нашёлся в каталоге
            # основного артиста — тогда ленивым кандидатам сеть не нужна
            _confirmed_offline = bool(_match_in_catalog(rels, t_clean, file_dur))
        else:
            # Ленивые кандидаты (части разреза и фиты): каталог только из
            # дискового кеша, сеть не тратим
            all_rels.extend(_artist_catalog_cached_only(a, allow_network=not _confirmed_offline))
    cands = _match_in_catalog(all_rels, t_clean, file_dur)
    if cands:
        arts = list(ordered) + feats
        ok = []
        for c in cands:
            ra = c.get("artist") or ""
            if norm_rel(ra) == "various artists":
                continue
            if any(same_artist(ra, a) or same_artist(a, ra) for a in arts):
                ok.append(c)
        cands = ok
    if not cands:
        # Новый релиз мог выйти после последнего обновления кеша: один раз
        # за прогон обновляем каталог основного артиста прямо из сети.
        main = ordered[0]
        if norm_rel(main) in _ARTIST_JUST_BUILT:
            print(f"  Каталог: трека в каталоге нет (собран в этом прогоне) — обновление не требуется")
        elif norm_rel(main) not in _ARTIST_REFETCHED:
            _ARTIST_REFETCHED.add(norm_rel(main))
            print(f"  Каталог: трека в свежем кеше нет — обновляю каталог «{main}» из сети")
            rels, _inc = _fetch_catalog_live(main)
            cands = _match_in_catalog(rels, t_clean, file_dur)
        if not cands and not _artist_catalog_one(main)[0]:
            complete = False  # каталог пуст: сеть недоступна или артист не найден
    if not cands and _CAT_NEAR:
        printed = set()
        for alb, t, dur in _CAT_NEAR:
            if (alb, t) in printed: continue
            printed.add((alb, t))
            print(f"  Каталог: близко к допуску (3–10 с): «{alb}» — {t} ({dur}) — в выбор не попало")
    return cands, complete

def find_first_release_with_track(artist, title, file_dur=None):
    """Самый ранний релиз артиста (iTunes), где встречается этот трек.

    Артист может быть коллаборацией: основные артисты проверяются первыми,
    фичи — следом. Список возвращается отсортированным по дате: самый
    ранний — первый."""
    cands, _complete = _scan_track_releases(artist, title, file_dur)
    return cands


def _pick_later_tag(newer):
    """Из более поздних релизов выбираем источник тегов: первый альбом,
    иначе самый поздний релиз (сингл → EP тоже двигает теги)."""
    albums = [c for c in newer if c["type"] == "Album"]
    return albums[0] if albums else newer[-1]

def _apply_retag(data, tag_c):
    """Переезд тегов на более поздний релиз tag_c (dict из _match_in_catalog):
    имя релиза, исполнитель альбома, обложка, номер трека, количество,
    лейбл через «/», жанр (если пусто), вторая дата. Меняет data по месту."""
    tag_d = _parse_date(tag_c.get("date") or "")
    tag_date = format_released(tag_d.isoformat()) if tag_d else ""
    if tag_c.get("album"):
        data["album"] = tag_c["album"]
    if tag_c.get("artist"):
        data["albumartist"] = tag_c["artist"]
    if tag_c.get("cover"):
        data["cover"] = tag_c["cover"]
    cur_tr = data.get("track") or ""
    if cur_tr and not data.get("orig_track"):
        data["orig_track"] = cur_tr
        data["orig_track_count"] = data.get("track_count") or 0
    data["track"] = tag_c.get("track_pos") or ""
    data["track_count"] = tag_c.get("n") or 0
    new_label = (tag_c.get("label") or "").strip()
    if new_label:
        old = (data.get("label") or "").strip()
        if not old:
            data["label"] = new_label
        elif norm_rel(old) != norm_rel(new_label):
            data["label"] = f"{old} / {new_label}"
    if tag_c.get("genre") and not (data.get("genre") or "").strip():
        data["genre"] = tag_c["genre"]
    if tag_date:
        data["second_released"] = tag_date
        data["single_confirmed"] = 1
    # правка №16: сообщение называет трек и отличает переезд от подтверждения
    _tt = (data.get("title") or "").strip()
    _who = f" «{_tt}»:" if _tt else ":"
    _same_alb = bool((data.get("album") or "").strip()) and bool((tag_c.get("album") or "").strip()) \
        and norm_rel(data["album"]) == norm_rel(tag_c["album"])
    if _same_alb:
        print(f"  Каталог{_who} трек подтверждён на {tag_c['type']} «{tag_c['album']}» ({tag_date}) — теги уже на нём, вторая дата обновлена")
    else:
        print(f"  Каталог{_who} позже вышел {tag_c['type']} «{tag_c['album']}» ({tag_date}) — теги переезжают на него")

def _later_rescan(data, artist, title, file_dur):
    """Досмотр кэш-записи: не вышел ли ПОЗЖЕ релиз с этим треком (сингл → EP →
    альбом). Сборники исключены. known date — из кэша; позже неё — кандидаты.
    Возвращает (изменено, complete)."""
    cands, complete = _scan_track_releases(artist, title, file_dur)
    if not cands:
        return False, complete
    known_d = _parse_date(data.get("released") or "")
    if not known_d:
        known_d = _parse_date(data.get("date") or "")
    if not known_d:
        return False, complete
    try: cur_cid = int(data.get("collection_id") or 0)
    except (TypeError, ValueError): cur_cid = 0
    newer = []
    for c in cands:
        cd = _parse_date(c["date"] or "")
        if not cd or cd <= known_d: continue
        if cur_cid and c.get("source") == "iTunes" and c.get("cid") == cur_cid: continue
        newer.append(c)
    if newer:
        tag_c = _pick_later_tag(newer)
        _apply_retag(data, tag_c)
    # маркер типа первого релиза: из самого раннего кандидата, дата которого
    # строго раньше известной первой даты (правка №18.6: равная дата — не «первый»)
    if not data.get("first_type"):
        first_c = cands[0]
        fd = _parse_date(first_c["date"] or "")
        if fd and fd < known_d and first_c["type"] in ("Single", "EP"):
            data["first_type"] = first_c["type"]
        elif not newer and data.get("single_confirmed"):
            data["first_type"] = "Single"
    return bool(newer), complete

def _cache_entries_for_artist(artist_name):
    """Ключи cache.json, где этот артист — основной или фича."""
    out = []
    try: cache = load_cache()
    except Exception: return out
    for k, v in cache.items():
        if not isinstance(v, dict): continue
        names = split_artists(v.get("artist") or "") + extract_feats(v.get("title") or "")
        if any(same_artist(x, artist_name) for x in names):
            out.append(k)
    return out

def _cache_update_from_catalog(artist_name, rels):
    """Автообновление кэша после рефреша каталога: если в новых релизах
    артиста встречается трек из кэша с более поздней датой — теги записи
    переезжают (следующий прогон/перенос файла сразу даст правильные теги)."""
    if not rels:
        return
    try: cache = load_cache()
    except Exception: return
    changed = False
    touched = []   # правка №16: имена треков, чьи теги переезжали
    for k in _cache_entries_for_artist(artist_name):
        ent = cache.get(k)
        if not isinstance(ent, dict): continue
        t_clean = _strip_feat(ent.get("title") or "")
        if not t_clean: continue
        try: fdur = float(ent.get("file_dur") or 0) or None
        except (TypeError, ValueError): fdur = None
        known_d = _parse_date(ent.get("released") or ent.get("date") or "")
        cands = _match_in_catalog(rels, t_clean, fdur)

        # --- Ранняя дата: каталог принес релиз РАНЬШЕ известного (свой сингл
        # фита вышел раньше альбома основного артиста). Трогаем только записи
        # без подтверждённой пары дат — там порядок уже выверен.
        early_c = early_d = None
        if known_d and not ent.get("single_confirmed"):
            for c in cands:  # cands отсортированы по дате, первый — самый ранний
                cd = _parse_date(c["date"] or "")
                if cd and cd < known_d:
                    early_c, early_d = c, cd
                    break
        newer = [c for c in cands
                 if _parse_date(c["date"] or "") and (not known_d or _parse_date(c["date"]) > known_d)]
        if not newer and not early_c: continue
        if early_c:
            ent["second_released"] = format_released(known_d.isoformat())
            ent["released"] = format_released(early_d.isoformat())
            ent["date"] = year_of(early_c["date"])
            ent["single_confirmed"] = 1
            if early_c["type"] in ("Single", "EP"):
                ent["first_type"] = early_c["type"]
            ent["later_checked"] = ""   # досмотр пройдёт заново по новой первой дате
            known_d = early_d
            print(f"  Кэш: «{t_clean}» — найден более ранний релиз ({ent['released']} {early_c['type']}), «{ent['second_released']}» уходит вторым")
            touched.append(t_clean)
        if newer:
            tag_c = _pick_later_tag(newer)
            _apply_retag(ent, tag_c)
            touched.append(t_clean)
        first_c = cands[0]
        fd = _parse_date(first_c["date"] or "")
        if fd and known_d and fd < known_d and first_c["type"] in ("Single", "EP"):
            if ent.get("first_type") != first_c["type"]:
                ent["first_type"] = first_c["type"]
        # правка №18.6: гигиена маркера — теги от релиза той же даты, строго
        # более раннего кандидата этого типа нет — маркер несостоятелен
        if (ent.get("first_type") in ("Single", "EP") and not ent.get("second_released")
                and not ent.get("single_confirmed") and known_d):
            _early = [c for c in cands if _parse_date(c.get("date") or "")
                      and _parse_date(c["date"]) < known_d
                      and c.get("type") == ent["first_type"]]
            _same = [c for c in cands if _parse_date(c.get("date") or "")
                     and _parse_date(c["date"]) == known_d]
            if _same and not _early:
                ent["first_type"] = ""; changed = True
        changed = True
    if changed:
        if touched:
            print(f"  Кэш: записи обновлены по каталогу «{artist_name}»: " +
                  "; ".join(f"«{t}»" for t in dict.fromkeys(touched)))
        else:
            print(f"  Кэш: записи обновлены по каталогу «{artist_name}»")
        try: save_json(CACHE_PATH, cache)
        except Exception as e: print(f"  Кэш: ошибка сохранения ({e})")

def _catalog_first(artist, title, album_clean, file_dur):
    """Каталог-first: офлайн-скан свежих каталогов артиста до сетевого поиска.
    Если трек найден — res собирается из записи каталога (лейбл/жанр — v3).
    Подсказка альбома из файла приоритетна; иначе берём первый альбом,
    иначе самый поздний релиз. Возвращает (res, is_compilation) или (None, False)."""
    if not artist or not title:
        return None, False
    cands, _complete = _scan_track_releases(artist, title, file_dur)
    if not cands:
        return None, False
    if album_clean:
        hint = [c for c in cands if compare_release(c["album"] or "", album_clean)]
        if hint:
            cands = hint
    albums = [c for c in cands if c["type"] == "Album"]
    tag_c = albums[0] if albums else cands[-1]
    if album_clean and compare_release(tag_c.get("album") or "", album_clean) is None:
        # Альбом в файле не совпал ни с одним релизом скана (сборники и VA в
        # скан не входят по дизайну). Каталог-first не должен перебивать
        # подсказку своим синглом — уходим в сеть: там поиск по альбому
        # найдёт сборник, а compilation_single_override оставит теги
        # сборника и запишет обе даты (сингл — первой).
        print(f"  Каталог: трек есть на «{tag_c.get('album')}», но альбом в файле — "
              f"«{album_clean}» — ищу релиз из файла в сети")
        return None, False
    tn = tc = None
    pos = tag_c.get("track_pos") or ""
    if "/" in pos:
        tn, tc = pos.split("/", 1)
    res = {
        "artistName": tag_c["artist"] or artist,
        "trackName": tag_c["track_name"] or title,
        "collectionName": tag_c["album"] or "",
        "collectionArtistName": tag_c["artist"] or artist,
        "releaseDate": format_released(tag_c["date"] or ""),
        "artworkUrl100": tag_c["cover"] or "",
        "trackNumber": int(tn) if tn and tn.isdigit() else None,
        "trackCount": tag_c.get("n") or None,
        "copyright": tag_c.get("label") or "",
        "primaryGenreName": tag_c.get("genre") or "",
        "trackTimeMillis": int(tag_c["dur"] * 1000) if tag_c.get("dur") else None,
        "trackId": tag_c.get("track_id"),
        "collectionId": tag_c.get("cid"),
        "source": "Каталог артиста",
    }
    print(f"  Каталог артиста: трек найден офлайн — «{tag_c['album']}» [{tag_c['type']}] ({format_released(tag_c['date'] or '')})")
    return res, False

# ============================================================================
# ПРАВКА №5 (v6.5) — контракт «альбом в файле» сквозь finalize_release
# Проблема (кейс Emz — Free (Hoax Remix), HOSPITAL30): фолбэк альбома не сумел
# взять трек из сборника (кеш альбома ещё не существовал — файл шёл первым),
# контракт «альбом в файле» молча исчезал, finalize_release завершал тегами
# сингла: track 1/1, только сингловая дата и обложка.
# Решение: finalize_release получает подсказку альбома (album_clean) и, если
# итоговый альбом — Single/EP, а файл хочет другой релиз, возвращает
# complete="file_album_mismatch". Вызывающий делает ОДИН повторный заход в
# фолбэк альбома (к тому моменту альбом-кеш может уже существовать — фолбэк
# кеширует открытые треклисты) и при успехе отыгрывает compilation_single_override,
# иначе ретрайный сборник проскочил бы мимо него (в сетевом блоке он стоит раньше).
# Сигнатура complete расширяется: True | False | "file_album_mismatch".
# Проверка мисматча стоит ПОСЛЕ обеих веток скана (теги остаются / теги
# переезжают) — иначе кейс «скан нашёл сингл Emz с тем же треком» уходил бы
# без сигнала. ep_checked ставится только при _fin_complete is True
# (complete из _scan_track_releases — всегда bool, строка отсекается).
# ============================================================================

def finalize_release(res, artist, title, file_dur=None, album_clean=""):
    """Полный скан каталога артиста после находки: все собственные релизы с
    этим треком. Теги — от первого альбома (иначе от самого позднего релиза;
    сингл → EP → альбом — каждый шаг двигает теги), дата — самый ранний релиз
    с пометкой типа, вторая дата — более поздний релиз. Сборники не участвуют.
    Возвращает (res, complete): complete=True, если скану можно доверять;
    complete="file_album_mismatch" — теги остались от Single/EP, а файл хочет
    другой релиз (правка №5): вызывающий делает один повторный заход в фолбэк
    альбома."""

    if not res or not artist or not title:
        return res, True
    albumartist = res.get("collectionArtistName") or res.get("artistName") or ""
    if norm_rel(albumartist) == "various artists":
        return res, True
    cands, complete = _scan_track_releases(artist, title, file_dur)
    if not cands:
        return res, complete
    res_d = _parse_date(res.get("releaseDate") or "")

    def _cd(c): return _parse_date(c.get("date") or "")
    # №30: res — трековая запись той же коллекции, что уже есть в каталоге:
    # её дата (шум преордера на уровне песни) не участвует в выборке дат
    _same_col = any(_same_release_col(c, res) for c in cands)
    dated = sorted([c for c in cands if _cd(c)], key=_cd)
    all_dated = [(_cd(c), c) for c in dated] + ([(res_d, None)] if res_d and not _same_col else [])
    all_dated.sort(key=lambda x: x[0].toordinal())
    first_d, first_c = all_dated[0]
    if first_c is None:
        first_type = derive_type(clean_album(res.get("collectionName") or ""), res.get("trackCount"), "", False)
    else:
        first_type = first_c["type"]
    first_date = format_released(first_d.isoformat())

    albums = [c for c in dated if c["type"] == "Album"]
    tag_c = albums[0] if albums else all_dated[-1][1]
    if res_d and tag_c is not None and res_d > _cd(tag_c):
        tag_c = None  # res новее любого тег-кандидата — теги остаются от него

    out = dict(res)
    if tag_c is not None and not (out.get("collectionId") and tag_c.get("cid") == out.get("collectionId")):
        # переезд идентификации на другой релиз
        out["collectionName"] = tag_c["album"] or out.get("collectionName", "")
        out["collectionArtistName"] = tag_c["artist"] or out.get("collectionArtistName", "")
        out["artworkUrl100"] = tag_c["cover"] or out.get("artworkUrl100", "")
        out["trackCount"] = tag_c["n"] or out.get("trackCount")
        if tag_c.get("track_pos"):
            out["comp_track"] = tag_c["track_pos"]
        else:
            out.pop("comp_track", None)
        if tag_c.get("track_id"):
            out["trackId"] = tag_c["track_id"]
        if tag_c.get("cid"):
            out["collectionId"] = tag_c["cid"]
        if tag_c.get("genre"):
            out["primaryGenreName"] = tag_c["genre"]
        if tag_c.get("label"):
            out["cat_label"] = tag_c["label"]
        out["from_ep_ident"] = 1
    _ns = [c.get("n") or 0 for c in dated]
    try: _ns.append(int(res.get("trackCount") or 0))
    except (TypeError, ValueError): pass
    _ns = [x for x in _ns if x]
    if _ns and max(_ns) > (out.get("trackCount") or 0):
        out["trackCount"] = max(_ns)
    # правка №18.6: маркер только если самый ранний релиз СТРОГО раньше
    # источника тегов (равные даты: теги от альбома — маркера нет)
    _tag_d = _cd(tag_c) if tag_c is not None else res_d
    out["first_type"] = (first_type if first_type in ("Single", "EP")
                         and _tag_d and first_d < _tag_d else "")
    if res_d and not _same_col and res_d < first_d:
        out["releaseDate"] = format_released(res_d.isoformat())
        out["first_type"] = derive_type(clean_album(res.get("collectionName") or ""), res.get("trackCount"), "", False)
    else:
        out["releaseDate"] = first_date
    last_d = all_dated[-1][0]
    if last_d > first_d:
        out["second_released"] = format_released(last_d.isoformat())
        out["single_confirmed"] = 1
    else:
        out["second_released"] = ""
        if out.get("single_confirmed"):
            out["single_confirmed"] = ""  # №30: пары нет — и флага подтверждения нет
    if tag_c is not None:
        tag_d2 = _cd(tag_c)
        print(f"  Скан каталога: трек на {len(dated)} релиз(ах) — теги от «{tag_c['album']}» [{tag_c['type']}] "
              f"({format_released(tag_d2.isoformat()) if tag_d2 else '?'}); первая дата — {out['first_type'] or 'релиз'} {first_date}")
    else:
        print(f"  Скан каталога: трек на {len(dated)} релиз(ах); теги остаются от текущего результата")
    # --- ПРАВКА 5.2: контракт «альбом в файле» — после обеих веток скана ---
    res_alb = clean_album(str(out.get("collectionName") or ""))
    if album_clean and res_alb and compare_release(res_alb, album_clean) is None:
        _rtype = derive_type(res_alb, out.get("trackCount"), "", False)
        if _rtype in ("Single", "EP"):
            print(f"  Правка №5: файл хочет «{album_clean}», а теги остались от {_rtype} «{res_alb}» — сигнал вызывающему")
            return out, "file_album_mismatch"
    return out, complete

def _ep_single_reverse(res, artist, title, album, n, file_dur=None):
    t_s = simplify_search_term(_strip_feat(title))
    a_s = simplify_search_term(artist)
    if not t_s:
        return res
    ep_date = ""
    ep_from_card = False  # №30: дата EP взята из карточки релиза, а не из выдачи
    if res.get("collectionId") and str(res.get("source") or "").startswith("iTunes"):
        l_data = _itunes_lookup_collection(res.get("collectionId"))
        ep_date = str((_album_collection(l_data).get("releaseDate") or "").strip() or "")
        if ep_date:
            ep_from_card = True
            print(f"  Дата EP: добрана из карточки релиза ({format_released(ep_date)})")
    if not ep_date:
        ep_date = str(_parse_date(res.get("releaseDate") or "") or "")
        if ep_date:
            print(f"  Дата EP: из выдачи поиска ({format_released(ep_date)})")
    if not ep_date:
        print("  EP/LP: дата релиза неизвестна — сравнить с синглом не могу, оставляю одну дату")
        return res
    print(f"  EP/LP '{album}': ищу более ранний одноимённый сингл")
    # Каталог-first: свои релизы из каталога артиста (офлайн) раньше сети
    ep_d0 = _parse_date(ep_date)
    cands0 = find_first_release_with_track(artist, title, file_dur)
    earlier0 = []
    for c in cands0:
        if _same_release_col(c, res):  # №30: та же коллекция — не «ранний релиз»
            continue
        cd = _parse_date(c["date"] or "")
        if cd and ep_d0 and cd < ep_d0:
            earlier0.append((cd, c))
    if earlier0:
        earlier0.sort(key=lambda x: x[0])
        cd, c = earlier0[0]
        out = dict(res)
        out["releaseDate"] = format_released(cd.isoformat())
        out["second_released"] = format_released(ep_date)
        out["single_confirmed"] = 1
        print(f"  Каталог: найден более ранний релиз с треком «{c['album']}» [{c['type']}] "
              f"({format_released(cd.isoformat())}, {c['source']}) — дата релиза первая, дата EP вторая")
        return out
    queries = []
    if a_s and t_s: queries.append(f"{a_s} {t_s}")
    parts_a = split_artists(artist)
    if parts_a:
        f_s = simplify_search_term(parts_a[0])
        if f_s and f_s != a_s and t_s:
            queries.append(f"{f_s} {t_s}")
    queries.append(t_s)
    best = None
    seen_q = set()
    for q in queries:
        if q in seen_q: continue
        seen_q.add(q)
        for country in ["US", "GB", "RU"]:
            params = {"term": q, "media": "music", "entity": "song", "limit": 200, "country": country}
            data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
            if not data: continue
            for tr in data.get("results") or []:
                try: tc = int(tr.get("trackCount") or 0)
                except (TypeError, ValueError): tc = 0
                if tc > 2: continue  # №30: карточка сингла — 1-2 трека, 4+ это EP
                if _same_release_col(tr, res): continue  # №30: фантом той же записи
                if file_dur:  # одноимённый сингл: сверяем длительность
                    tr_dur = result_duration(tr)
                    if tr_dur and abs(tr_dur - file_dur) > DUR_TOL: continue
                if compare_release(tr.get("trackName", ""), _strip_feat(title)) is None: continue
                col_artist = tr.get("collectionArtistName") or tr.get("artistName") or "" 
                if norm_rel(col_artist) == "various artists": continue
                if not same_artist(col_artist, artist): continue
                s_date = _parse_date(tr.get("releaseDate") or "")
                ep_d = _parse_date(ep_date)
                if not s_date or not ep_d or s_date >= ep_d: continue
                key = (ep_d - s_date).days
                if best is None or key < best[0]:
                    best = (key, tr)
        if best: break
    if not best:
        ep_d = _parse_date(ep_date)
        cands = find_first_release_with_track(artist, title, file_dur)
        earlier = []
        for c in cands:
            if _same_release_col(c, res):  # №30: та же коллекция — не «ранний релиз»
                continue
            cd = _parse_date(c["date"] or "")
            if cd and ep_d and cd < ep_d:
                earlier.append((cd, c))
        if earlier:
            earlier.sort(key=lambda x: x[0])
            cd, c = earlier[0]
            out = dict(res)
            out["releaseDate"] = format_released(cd.isoformat())
            out["second_released"] = format_released(ep_date)
            print(f"  EP/LP: найден более ранний релиз с треком «{c['album']}» [{c['type']}] "
                  f"({format_released(cd.isoformat())}, {c['source']}) — дата релиза первая, дата EP вторая")
            return out
        res_date = _parse_date(res.get("releaseDate") or "")
        if res_date and ep_d and res_date < ep_d:
            if ep_from_card:
                # №30: дата трековой записи РАНЬШЕ карточки релиза — фантом
                # преордера на уровне песни (кейс «IKR»: RU-стор датировал трек
                # 9 октября при карточке релиза 20 ноября; US-стор — 20 ноября).
                # Карточка релиза авторитетнее: дату возвращаем на релиз,
                # пару не пишем.
                out = dict(res)
                out["releaseDate"] = format_released(ep_d.isoformat())
                print(f"  EP/LP: дата трековой записи ({format_released(res_date.isoformat())}) раньше карточки релиза — фантом преордера, дата возвращается на релиз")
                return out
            out = dict(res)
            out["releaseDate"] = format_released(res_date.isoformat())
            out["second_released"] = format_released(ep_date)
            print(f"  Дата трека ({format_released(res_date.isoformat())}) раньше даты EP ({format_released(ep_date)}) — записываю обе даты")
            return out
        print("  EP/LP: более ранний одноимённый сингл не найден — остаётся одна дата")
        return res
    tr = best[1]
    out = dict(res)
    out["releaseDate"] = tr.get("releaseDate", "")
    out["second_released"] = format_released(ep_date)
    out["single_confirmed"] = 1
    print(f"  Сингл '{tr.get('trackName', '')}' ({format_released(tr.get('releaseDate', ''))}) вышел раньше EP — дата сингла первая, дата EP второй; теги от EP")
    return out

def artist_ep_override(res, artist, title, file_dur=None):
    if not res:
        return res, None
    try:
        n = int(res.get("trackCount") or 0)
    except (TypeError, ValueError):
        n = 0
    albumartist = res.get("collectionArtistName") or res.get("artistName") or ""
    if not artist or norm_rel(albumartist) == "various artists" \
            or not same_artist(albumartist, artist):
        # Чужой релиз (VA, annual, presents или чужой альбом) проверила
        # compilation_single_override — она вызвана раньше. Здесь лишь
        # помечаем релиз как проверенный, чтобы перепроверка не гоняла сеть по кругу.
        if artist:
            return res, True
        return res, "skipped"  # артист неизвестен — проверять нечем
    album = clean_album(str(res.get("collectionName") or ""))

    if n >= 3 or n == 0:
        return _ep_single_reverse(res, artist, title, album, n, file_dur), True
    if compare_release(album, _strip_feat(title)) is None:
        return res, None

    print(f"  Одноимённый сингл: '{album}' — ищу собственный EP/LP артиста с этим треком")
    a_s = simplify_search_term(artist)
    t_s = simplify_search_term(_strip_feat(title))
    queries = []
    if a_s and t_s: queries.append(f"{a_s} {t_s}")
    if t_s: queries.append(t_s)

    best = None
    seen_q = set()
    for q in queries:
        if q in seen_q: continue
        seen_q.add(q)
        for country in ["US", "GB", "RU"]:
            params = {"term": q, "media": "music", "entity": "song", "limit": 200, "country": country}
            data = get_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(params))
            if not data: continue
            for tr in data.get("results") or []:
                if compare_release(tr.get("trackName", ""), _strip_feat(title)) is None: continue
                if file_dur:  # кандидат — одноимённый сингл: сверяем длительность
                    tr_dur = result_duration(tr)
                    if tr_dur and abs(tr_dur - file_dur) > DUR_TOL: continue
                col_artist = tr.get("collectionArtistName") or tr.get("artistName") or ""
                if norm_rel(col_artist) == "various artists": continue
                if not same_artists_strict(col_artist, artist): continue
                col = clean_album(str(tr.get("collectionName") or ""))
                if norm_rel(col) == norm_rel(album): continue
                if looks_annual_compilation(col) or EP_EXCLUDE_RE.search(col): continue
                try: tc = int(tr.get("trackCount") or 0)
                except (TypeError, ValueError): tc = 0
                if tc < 2: continue
                r_date = str(_parse_date(tr.get("releaseDate") or "") or "")
                key = (tc, r_date)
                if best is None or key < best[0]:
                    best = (key, tr, tc)

    if not best:
        cands = find_first_release_with_track(artist, title, file_dur)
        # исключаем сам найденный сингл и одноимённые ему релизы
        res_cid = res.get("collectionId")
        cands = [c for c in cands
                 if not (res_cid and c["source"] == "iTunes" and c["cid"] == res_cid)
                 and compare_release(c["album"], album) is None]
        if not cands:
            print("  Одноимённый сингл: собственный EP/LP с треком не найден — оставляю сингл")
            return res, True
        first = cands[0]
        first_d = _parse_date(first["date"] or "")
        single_d = _parse_date(res.get("releaseDate") or "")
        if not first_d:
            print("  Одноимённый сингл: у найденного релиза нет даты — оставляю сингл")
            return res, True
        if first["type"] == "Single" and single_d and first_d >= single_d:
            print("  Каталог: более ранних релизов с треком нет — оставляю сингл")
            return res, True
        if first["type"] == "Single":
            out = dict(res)
            out["releaseDate"] = format_released(first_d.isoformat())
            if first.get("cid"): out["collectionId"] = first["cid"]
            print(f"  Каталог: найден более ранний сингл «{first['track_name']}» "
                  f"({format_released(first_d.isoformat())}, {first['source']}) — дата от него")
            return out, True
        if single_d and first_d >= single_d:
            # EP/LP/Album позже сингла (случай Lotus): дата сингла первая,
            # идентификация (имя релиза, обложка, номер трека) — от релиза
            out = dict(res)
            out["collectionName"] = first["album"] or out.get("collectionName", "")
            out["collectionArtistName"] = first["artist"] or out.get("collectionArtistName", "")
            out["artworkUrl100"] = first["cover"] or out.get("artworkUrl100", "")
            if first.get("track_pos"): out["comp_track"] = first["track_pos"]
            out["trackCount"] = first["n"]
            out["source"] = f"{first['source']} (каталог артиста)"
            out["from_ep_ident"] = 1
            out["second_released"] = format_released(first_d.isoformat())
            out["single_confirmed"] = 1
            print(f"  Каталог: найден {first['type']} «{first['album']}» "
                  f"({format_released(first_d.isoformat())}, {first['source']}) — "
                  f"теги от {first['type']}, дата сингла первая, {first['type']} в second_released")
            return out, True
        # Трек впервые вышел на EP/LP/Album раньше сингла — берём релиз
        merged = dict(res)
        merged["collectionName"] = first["album"] or merged.get("collectionName", "")
        merged["collectionArtistName"] = first["artist"] or merged.get("collectionArtistName", "")
        merged["artworkUrl100"] = first["cover"] or merged.get("artworkUrl100", "")
        if first.get("track_pos"): merged["comp_track"] = first["track_pos"]
        merged["trackCount"] = first["n"]
        merged["source"] = f"{first['source']} (каталог артиста)"
        merged["releaseDate"] = format_released(first_d.isoformat())
        merged["second_released"] = format_released(single_d.isoformat()) if single_d else ""
        merged["single_confirmed"] = 1
        merged["from_ep_ident"] = 1
        print(f"  Каталог: трек впервые вышел на {first['type']} «{first['album']}» "
              f"({format_released(first_d.isoformat())}, {first['source']}) — "
              f"дата релиза первая, сингл в second_released; теги от релиза")
        return merged, True

    tr, tc = best[1], best[2]
    merged = dict(res)
    merged["collectionName"] = tr.get("collectionName") or merged.get("collectionName", "")
    merged["collectionArtistName"] = tr.get("collectionArtistName") or merged.get("collectionArtistName", "")
    merged["artworkUrl100"] = tr.get("artworkUrl100") or merged.get("artworkUrl100", "")
    if tr.get("trackNumber"):
        merged["comp_track"] = f"{tr.get('trackNumber')}/{tc}"
    merged["trackCount"] = tc
    merged["source"] = "iTunes API (сингл + EP артиста)"
    merged["single_confirmed"] = 1
    merged["from_ep_ident"] = 1
    ep_date = ""
    if tr.get("collectionId"):
        l_data = _itunes_lookup_collection(tr.get("collectionId"))
        ep_date = str((_album_collection(l_data).get("releaseDate") or "").strip() or "")
        if ep_date:
            print(f"  Одноимённый сингл: дата EP — добрана из карточки релиза ({format_released(ep_date)})")
    if not ep_date:
        ep_date = str(_parse_date(tr.get("releaseDate") or "") or "")
    if ep_date:
        merged["second_released"] = format_released(ep_date)
    print(f"  Одноимённый сингл: EP/LP '{merged['collectionName']}' — альбом, исполнитель альбома, обложка, номер трека и тип из него; остальное — из сингла")
    return merged, True

# ---------------------------------------------------------------- жанры

COARSE_GENRES = {"", "dance", "electronic", "electro", "pop", "rap", "hip-hop", "hip-hop/rap",
                 "hip hop", "танцевальная", "электроника", "unknown"}

GENRE_PRETTY = {
    "drum and bass": "Drum & Bass", "drum n bass": "Drum & Bass", "dnb": "Drum & Bass",
    "drum & bass / jungle": "Drum & Bass", "hip hop": "Hip-Hop", "rnb": "R&B",
    "uk garage": "UK Garage", "uk funky": "UK Funky", "dubstep": "Dubstep",
    "neurofunk": "Neurofunk", "liquid dub": "Liquid", "future garage": "Future Garage",
    "deep house": "Deep House", "tech house": "Tech House", "melodic dubstep": "Melodic Dubstep",
    "bass house": "Bass House", "future bass": "Future Bass", "midtempo": "Midtempo",
    "downtempo": "Downtempo", "synthwave": "Synthwave", "halftime": "Halftime",
}

def prettify_genre(g):
    g = (g or "").strip()
    if not g: return ""
    low = g.lower()
    if low in GENRE_PRETTY: return GENRE_PRETTY[low]
    g = g.title()
    for a, b in (("Drum And Bass", "Drum & Bass"), ("Drum N Bass", "Drum & Bass"),
                 ("Hip Hop", "Hip-Hop"), ("Of", "of"), ("And", "&")):
        g = g.replace(a, b)
    return g


# ---------------------------------------------------------------- unified search

def find_track_metadata(artist, title, album, fallback_artist=None, file_dur=None):
    """Ищет трек по всем источникам. При известной длительности файла:
    берёт первого кандидата с совпавшей длительностью; кандидатов без
    длительности или с несовпадением запоминает как запасных и ищет дальше."""
    fallback_res = None  # первый валидный кандидат (если точного совпадения нет)

    def pick(tr, comp, source_name):
        nonlocal fallback_res
        if not _result_valid(tr):
            return False
        if file_dur is None:
            return True  # сверять не с чем — ведём себя как раньше
        d = result_duration(tr)
        if d is None:
            print(f"  {source_name}: трек «{tr.get('trackName')}» — длительность неизвестна, ищу совпадение точнее")
            if fallback_res is None:
                fallback_res = (tr, comp, source_name)
            return False
        if abs(d - file_dur) <= DUR_TOL:
            return True
        print(f"  {source_name}: трек «{tr.get('trackName')}» — {fmt_time(d)} против {fmt_time(file_dur)} у файла (допуск ±{DUR_TOL} с) — не совпало, ищу дальше")
        if fallback_res is None:
            fallback_res = (tr, comp, source_name)
        return False

    # --- Этап 1: точные запросы. iTunes первым — он отдаёт жанр ---
    tr, comp = itunes_api_search(artist, title, album, fallback_artist)
    if pick(tr, comp, "iTunes API"): return tr, comp, "iTunes API"

    # --- 403 от iTunes: пауза и повторный заход тем же запросом ---
    if itunes_blocked():
        # Ретраи идут, пока суммарный бюджет ожидания не исчерпан; если
        # блокировка Apple всё ещё активна после бюджета — файл откладывается,
        # а не хоронится (флаг _PROCESS_NOW читается в process_file).
        if fallback_res is None:
            spent = 0.0
            attempt = 0
            while True:
                wait = max(1.0, _ITUNES_BLOCK["until"] - time.time()) + ITUNES_RETRY_PAUSE
                if spent + wait > ITUNES_TOTAL_WAIT_MAX:
                    if itunes_blocked():
                        _PROCESS_NOW["ok"] = True
                        print(f"  iTunes: бюджет ожидания {ITUNES_TOTAL_WAIT_MAX} с исчерпан при активной блокировке — файл будет отложен")
                    break
                attempt += 1
                spent += wait
                print(f"  iTunes: снова 403 — пауза {int(wait)} с, затем повтор №{attempt}")
                _tracked_sleep(wait)
                _ITUNES_BLOCK["until"] = 0.0  # сбрасываем блок, чтобы запрос ушёл в сеть
                tr, comp = itunes_api_search(artist, title, album, fallback_artist)
                if pick(tr, comp, "iTunes API (повтор)"): return tr, comp, "iTunes API"
                if not itunes_blocked():
                    break  # iTunes ответил нормально (просто не нашёл) — дальше обычный конвейер
        # fallback_res заполнен — продолжаем обычный конвейер, кандидат вернём в конце

    # --- Этап 2: artist-hop (ловит треки, которых нет в обычной выдаче) ---
    for a in [artist, fallback_artist] + extract_feats(title):
        if not a: continue
        print(f"  → iTunes (Artist-hop: {a})...")
        tr, comp = itunes_artist_fallback(a, title)
        if pick(tr, comp, "iTunes Artist"): return tr, comp, "iTunes Artist"

    # --- Этап 4: yutipy — последний рубеж (те же каталоги, что выше) ---
    if HAS_YUTIPY:
        print("  → yutipy iTunes...")
        tr, comp = yutipy_itunes(artist, title)
        if pick(tr, comp, "iTunes"): return tr, comp, "iTunes"

    # --- Этап 5: запасной проход — расширенные версии часто живут отдельным треком ---
    if file_dur is not None:
        for suf in ("Extended", "Extended Mix"):
            print(f"  → Поиск с суффиксом «{suf}»...")
            tr, comp = itunes_api_search(artist, f"{title} {suf}", album, fallback_artist)
            if pick(tr, comp, f"Itunes API ({suf})"): return tr, comp, f"Itunes API ({suf})"

    # --- Этап 6: Bandcamp — самый последний резерв (тегер ничего не нашёл) ---
    print("  → Bandcamp...")
    tr, comp = bandcamp_search(artist, title, album)
    if pick(tr, comp, "Bandcamp"): return tr, comp, "Bandcamp"

    if fallback_res:
        return fallback_res
    return None, False, None

# ---------------------------------------------------------------- теги

def load_id3(path):
    try: return ID3(path)
    except: return ID3()

def is_flac(path):
    return str(path).lower().endswith(".flac")

def is_m4a(path):
    return str(path).lower().endswith((".m4a", ".m4b"))

_FF_LABEL = "----:com.apple.iTunes:LABEL"
_FF_PUBLISHER = "----:com.apple.iTunes:PUBLISHER"
_FF_CATALOG = "----:com.apple.iTunes:CATALOGNUMBER"
_FF_RELEASED = "----:com.apple.iTunes:RELEASEDATE"
_FF_TYPE = "----:com.apple.iTunes:RELEASETYPE"

def _ff_get(tags, *names):
    for n in names:
        vals = tags.get(n)
        if not vals: continue
        v = vals[0]
        if isinstance(v, (bytes, bytearray)):
            v = bytes(v).decode("utf-8", "replace")
        v = clean_str(v)
        if v: return v
    return ""

def _ff_set(tags, name, value):
    tags[name] = [MP4FreeForm(str(value).encode("utf-8"))]

def read_file_track(path):
    """Номер трека из тегов файла: TRCK (MP3) или tracknumber (FLAC).
    Возвращает строку вида «21» или «21/31», иначе пусто."""
    if not HAS_MUTAGEN: return ""
    try:
        if is_flac(path):
            v = FLAC(path).get("tracknumber")
            v = str(v[0]).strip() if v else ""
        elif is_m4a(path) and HAS_MP4:
            trkn = MP4(path).get("trkn") or []
            if trkn and isinstance(trkn[0], (tuple, list)):
                num, tot = trkn[0][0] or 0, trkn[0][1] or 0
                v = f"{num}/{tot}" if tot else str(num)
            else:
                v = ""
        else:
            fr = load_id3(path).getall("TRCK")
            v = str(fr[0].text[0]).strip() if fr and fr[0].text else ""
        v = re.sub(r"\s+", "", v)
        return v if re.fullmatch(r"\d{1,3}(?:/\d{1,3})?", v) else ""
    except Exception:
        return ""

def read_existing_genre(path):
    if not HAS_MUTAGEN: return ""
    try:
        if is_flac(path):
            vals = [str(v).strip() for v in (FLAC(path).get("genre") or []) if str(v).strip()]
            return vals[0] if vals else ""
        if is_m4a(path) and HAS_MP4:
            vals = [str(v).strip() for v in (MP4(path).get("©gen") or []) if str(v).strip()]
            return vals[0] if vals else ""
        fr = load_id3(path).getall("TCON")
        if not fr or not fr[0].text: return ""
        vals = [str(t).strip() for t in fr[0].text if str(t).strip()]
        return vals[0] if vals else ""
    except Exception:
        return ""

def read_album_tag(path):
    if not HAS_MUTAGEN: return ""
    if is_flac(path):
        try:
            tags = FLAC(path)
            vals = tags.get("album")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    if is_m4a(path) and HAS_MP4:
        try:
            tags = MP4(path)
            vals = tags.get("©alb")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    try:
        tags = load_id3(path)
        fr = tags.getall("TALB")
        if fr and fr[0].text: return clean_str(fr[0].text[0])
    except: pass
    return ""

def read_title_tag(path):
    if not HAS_MUTAGEN: return ""
    if is_flac(path):
        try:
            tags = FLAC(path)
            vals = tags.get("title")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    if is_m4a(path) and HAS_MP4:
        try:
            tags = MP4(path)
            vals = tags.get("\xa9nam")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    try:
        tags = load_id3(path)
        fr = tags.getall("TIT2")
        if fr and fr[0].text: return clean_str(fr[0].text[0])
    except: pass
    return ""

def read_artist_tag(path):
    if not HAS_MUTAGEN: return ""
    if is_flac(path):
        try:
            tags = FLAC(path)
            vals = tags.get("artist")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    if is_m4a(path) and HAS_MP4:
        try:
            tags = MP4(path)
            vals = tags.get("©ART")
            if vals: return clean_str(vals[0])
        except: pass
        return ""
    try:
        tags = load_id3(path)
        fr = tags.getall("TPE1")
        if fr and fr[0].text: return clean_str(fr[0].text[0])
    except: pass
    return ""

def read_cover_len(path):
    if not HAS_MUTAGEN: return 0
    if is_flac(path):
        try:
            return max((len(p.data) for p in FLAC(path).pictures), default=0)
        except: return 0
    if is_m4a(path) and HAS_MP4:
        try:
            covr = MP4(path).get("covr") or []
            return len(bytes(covr[0])) if covr else 0
        except: return 0
    try:
        tags = load_id3(path)
        apic = tags.getall("APIC")
        if apic and apic[0].data: return len(apic[0].data)
    except: pass
    return 0

def read_uslt_field(path, field):
    if not HAS_MUTAGEN: return ""
    prefix = field.lower() + ":"
    try:
        if is_flac(path):
            if not HAS_FLAC: return ""
            f = FLAC(path)
            texts = [str(v) for v in (f.get("lyrics") or f.get("unsyncedlyrics") or [])]
        elif is_m4a(path) and HAS_MP4:
            texts = [str(v) for v in (MP4(path).get("©lyr") or []) if str(v)]
        else:
            uslt = load_id3(path).getall("USLT")
            texts = [clean_str(u.text) for u in uslt if u.text]
        for t in texts:
            for line in t.splitlines():
                line = line.strip()
                if line.lower().startswith(prefix):
                    return line[len(prefix):].strip()
    except Exception:
        pass
    return ""

def read_catalog_number(path):
    """Ручной каталожник из отдельного поля: MP3 — TXXX с описанием
    CATALOGNUMBER, FLAC — vorbis-комментарий CATALOGNUMBER."""
    if not HAS_MUTAGEN: return ""
    try:
        if is_flac(path):
            if not HAS_FLAC: return ""
            f = FLAC(path)
            vals = f.get("CATALOGNUMBER") or f.get("catalognumber") or []
            return clean_str(vals[0]) if vals else ""
        if is_m4a(path) and HAS_MP4:
            return _ff_get(MP4(path), _FF_CATALOG)
        for fr in load_id3(path).getall("TXXX"):
            if str(getattr(fr, "desc", "")).strip().upper() == "CATALOGNUMBER":
                if getattr(fr, "text", None):
                    return clean_str(fr.text[0])
    except Exception:
        pass
    return ""

def read_comment_dt(path):
    """Старый комментарий файла (дата и время релиза) или пустая строка."""
    if not HAS_MUTAGEN: return ""
    try:
        if is_flac(path):
            if not HAS_FLAC: return ""
            vals = FLAC(path).get("comment") or []
            return clean_str(vals[0]) if vals else ""
        if is_m4a(path) and HAS_MP4:
            vals = MP4(path).get("©cmt") or []
            return clean_str(vals[0]) if vals else ""
        fr = load_id3(path).getall("COMM")
        if fr and fr[0].text: return clean_str(fr[0].text[0])
    except Exception:
        pass
    return ""

def clean_str(val):
    if val is None: return ""
    return str(val).replace("\x00", "").strip()

def build_block(info):
    released = info.get("released", "")
    second = info.get("second_released", "")
    confirmed = bool(info.get("single_confirmed"))
    ft = info.get("first_type") or ""
    ft_marker = f" ({ft})" if ft in ("Single", "EP") else ""
    single_marker = " (Single)" if confirmed else ""
    if second and second != released:
        d1, d2 = _parse_date(released), _parse_date(second)
        if d1 and d2 and d2 < d1:
            # вторая дата в файле раньше сохранённой — прежний порядок строк
            released_line = f"Released: {second}{single_marker} / {released}"
        else:
            released_line = (f"Released: {released}" + (ft_marker or single_marker)
                             + (f" / {second}" if released else ""))
    else:
        # одна дата: маркер нужен только если тип первого релиза отличается
        # от типа этого релиза — иначе «(Single)» дублирует строку Type
        shown_marker = ft_marker or single_marker
        # ПРАВКА №18: одна дата при LP/EP/Album — маркер первого релиза
        # избыточен: «(Single)» рядом с «Type: LP» читается как противоречие
        # (Sprouted: сингл и LP вышли в один день). При двух датах маркер
        # остаётся — там он несёт смысл (Kinetic Cinema).
        if info.get("type") in ("LP", "EP", "Album"):
            shown_marker = ""
        elif shown_marker == f" ({info.get('type') or ''})":
            shown_marker = ""
        released_line = f"Released: {released}" + shown_marker
    return "\n".join([
        f"Artist: {info.get('artist', '')}", f"Title: {info.get('album', '')}",
        f"Label: {info.get('label', '')}", f"Catalog: {info.get('catalog', '')}",
        released_line, f"Type: {info.get('type', '')}",
        f"Genre: {info.get('genre', '')}",
    ])


def comment_date_for(info):
    """Дата релиза из блока USLT (первая дата в строке Released) в формате дд.мм.гггг."""
    block = build_block(info)
    val = ""
    for line in block.splitlines():
        if line.lower().startswith("released:"):
            val = line[len("Released:"):].strip()
            break
    if not val:
        return ""
    for seg in re.split(r"/", val):
        seg = re.sub(r"\([^)]*\)", " ", seg).strip(" -,")
        d = _parse_date(seg)
        if d:
            return f"{d.day:02d}.{d.month:02d}.{d.year}"
        m = re.search(r"(\d{1,2}\s+\w+\s+\d{4})", seg)
        if m:
            d = _parse_date(m.group(1))
            if d:
                return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return ""

# ---------------------------------------------------------------- время релиза в комментарии

def load_time_slots():
    try:
        with open(TIME_SLOTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_time_slots(reg):
    try:
        with open(TIME_SLOTS_PATH, "w", encoding="utf-8") as f:
            json.dump(reg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"  Реестр времени: ошибка записи ({e})")

def _find_existing_record(day, rkey):
    """Ищем зарегистрированный релиз по всем блокам дня (включая легаси-блоки 0-3)."""
    for b_idx in (0, 1, 2, 3):
        blk = day.get(str(b_idx))
        if isinstance(blk, dict) and rkey in blk:
            return b_idx, blk[rkey]
    return None, None

_RKEY_TYPE_RE = re.compile(r'(?i)\s*[\-–—]?\s*\b(?:ep|lp|single|album|maxi single|mini album|compilation)\b\s*$')
_RKEY_PAREN_RE = re.compile(r'(?i)\((?:ep|lp|single)\)\s*$')

def release_rkey_legacy(info):
    """Именной ключ (легаси): 'artist||album' — как строился раньше."""
    _oa = info.get("orig_album") or ""
    _alb = norm_rel(_oa if _oa else info.get('album') or '')
    _alb = _RKEY_TYPE_RE.sub('', _alb).strip()
    _alb = _RKEY_PAREN_RE.sub('', _alb).strip()
    if _oa:
        _raw = info.get('albumartist') or info.get('orig_artist') or info.get('artist') or ''
    else:
        _raw = info.get('albumartist') or info.get('artist') or ''
    _na = norm_rel(_raw)
    _artist = norm_rel(ARTIST_MAP.get(_na, _na))
    return f"{_artist}||{_alb}"

def release_rkey(info):
    """Ключ брони: по collection_id, когда он есть и трек не привязан к своему
    синглу/EP через orig_album (у того своего cid в info нет)."""
    _cid = str(info.get("collectionId") or info.get("collection_id") or "").strip()
    if _cid and not (info.get("orig_album") or ""):
        return f"cid:{_cid}"
    return release_rkey_legacy(info)

def _slot_intervals(day):
    """Занятые интервалы дня в секундах от полуночи: [(start, end, rkey, block_idx)].
    Записи старой блочной схемы конвертируются: блок * BLOCK_LEN + смещение."""
    out = []
    for b_idx in (0, 1, 2, 3):
        blk = day.get(str(b_idx))
        if not isinstance(blk, dict):
            continue
        for rkey, rec in blk.items():
            if not isinstance(rec, dict):
                continue
            s = b_idx * BLOCK_LEN + int(rec.get("start", 0) or 0)
            n = max(int(rec.get("n", 1) or 1), 1)
            out.append((s, s + n * SLOT_STEP, rkey, b_idx))
    out.sort(key=lambda iv: iv[0])
    return out

def _find_free_slot(day, rkey, n, date_str):
    """Первый свободный слот: первый релиз дня с 01:00:00, следующий — на
    минуту позже старта предыдущего; если секунды заняты — шаг в минуту от
    конца занятого слота, и так пока не освободится. Возвращает сек от
    полуночи или None, если до полуночи места нет."""
    span = max(n, 1) * SLOT_STEP
    intervals = _slot_intervals(day)
    cand = DAY_START
    while cand + span <= DAY_LEN:
        clash = next((iv for iv in intervals if cand < iv[1] and iv[0] < cand + span), None)
        if clash is None:
            return cand
        cand = clash[1] + RELEASE_GAP
    return None

def comment_datetime_for(info, prev_comment=None):
    """Дата+время релиза (первая дата из строки Released в USLT) для комментария.
    Слот берётся из time_slots.json: повторные прогоны дают то же время.
    Если у файла уже есть комментарий с той же датой релиза — время сохраняется,
    реестр не пересчитывается: уточнение релиза (сингл оказался треком EP)
    время не двигает."""
    date_str = comment_date_for(info)
    if not date_str:
        return ""
    _fix = RELEASE_DATE_FIX.get(norm_rel(info.get("album") or ""))
    if _fix:
        _ds = _parse_date(_fix)
        if _ds:
            date_str = _ds.strftime("%d.%m.%Y")
    prev = (prev_comment or "").strip()
    pm = re.match(r"^(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2}:\d{2})$", prev)
    if pm and pm.group(1) == date_str:
        _pv = pm.group(2)
        _keep = True
        try:
            _mt = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", str(info.get("track") or ""))
            if _mt:
                _tn, _n = int(_mt.group(1)), int(_mt.group(2))
            else:
                _tn = 1
                try: _n = int(info.get("track_count") or 1)
                except (TypeError, ValueError): _n = 1
                _n = max(_n, 1)
            if _tn < 1: _tn = 1
            _reg2 = load_time_slots()
            _day2 = _reg2.get(date_str) or {}
            _blk2, _rec2 = None, None
            for _rk2 in (release_rkey(info), release_rkey_legacy(info)):
                _blk2, _rec2 = _find_existing_record(_day2, _rk2)
                if _rec2:
                    break
            if _rec2 and int(_rec2.get("n", 0) or 0) >= _n:
                _st2 = _blk2 * BLOCK_LEN + int(_rec2.get("start", 0) or 0)
                _off2 = None
                if info.get("single_confirmed") and info.get("orig_track"):
                    try:
                        _otn = int(str(info["orig_track"]).split("/")[0].strip())
                        _on2 = int(info.get("orig_track_count") or 0)
                        if _otn and _on2:
                            _off2 = ((max(_on2, _otn) - _otn) if TRACK_TIME_DESC else (_otn - 1)) * SLOT_STEP
                    except (TypeError, ValueError):
                        _off2 = None
                if _off2 is None:
                    _off2 = ((max(_n, _tn) - _tn) if TRACK_TIME_DESC else (_tn - 1)) * SLOT_STEP
                _t2 = _st2 + _off2
                _ex2 = f"{_t2 // 3600:02d}:{(_t2 % 3600) // 60:02d}:{_t2 % 60:02d}"
                if _pv == _ex2:
                    print(f"  Реестр времени: дата и время согласованы с реестром — сохранено ({_pv})")
                    return prev
                print(f"  Реестр времени: время комментария ({_pv}) не согласуется со слотом реестра ({_ex2}) — пересчитываю")
            else:
                print("  Реестр времени: брони для релиза в реестре нет — время пересчитывается")
            _keep = False
        except Exception as _e:
            print(f"  Реестр времени: проверка согласованности не удалась ({_e}) — время сохранено")
        if _keep:
            return prev
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", str(info.get("track") or ""))
    if m:
        tn = int(m.group(1))
        n = int(m.group(2))
    else:
        m2 = re.match(r"^\s*(\d+)\s*$", str(info.get("track") or ""))
        tn = int(m2.group(1)) if m2 else 1
        try: n = int(info.get("track_count") or 1)
        except (TypeError, ValueError): n = 1
        n = max(n, 1)
    if tn < 1: tn = 1
    n_full = n
    # Правка №6: урезаем бронь до 1 слота только когда «свой сингл»
    # подтверждён парой дат (second_released) или типом первого релиза
    # (first_type — ежегодники). Маркер из файла/кеша без пары дат — это
    # зеркало релиза (сингл с той же датой), бронь EP урезать нельзя.
    if (info.get("single_confirmed") and (info.get("second_released") or info.get("first_type"))
            and n > 2):
        print(f"  Реестр времени: у трека свой сингл — бронь на 1 слот вместо {n}")
        n = 1
    _oa = info.get("orig_album") or ""
    if _oa:
        _oa2 = norm_rel(_oa)
        _oa3 = re.sub(r'(?i)\s*[\-–—]?\s*\b(?:ep|lp|single|album|maxi single|mini album)\b\s*$', '', _oa2).strip()
        _oa3 = re.sub(r'(?i)\((?:ep|lp|single)\)\s*$', '', _oa3).strip()
        _oartist = norm_rel(info.get('albumartist') or info.get('orig_artist') or info.get('artist') or '')
        rkey = f"{_oartist}||{_oa3}"
        rtype = "EP"
        try: _otn3 = int(str(info.get("orig_track") or "").split("/")[0].strip())
        except (TypeError, ValueError): _otn3 = 0
        try: _on3 = int(info.get("orig_track_count") or 0)
        except (TypeError, ValueError): _on3 = 0
        if _otn3 and _on3:
            tn = _otn3
            n = _on3
            n_full = n
        _fix2 = RELEASE_DATE_FIX.get(_oa3) or RELEASE_DATE_FIX.get(_oa2)
        if _fix2:
            _ds2 = _parse_date(_fix2)
            if _ds2:
                date_str = _ds2.strftime("%d.%m.%Y")
        print(f"  Реестр времени: бронь от собственного релиза «{_oa}» — {rtype} {date_str}, блок на {n}")
    rtype = info.get("type") or "Single"
    if _oa: rtype = "EP"
    rkey = release_rkey(info)
    rkey_leg = release_rkey_legacy(info)

    span = max(n, 1) * SLOT_STEP
    if span > DAY_LEN - DAY_START:
        print(f"  Реестр времени: {n} треков не помещаются в свободную часть суток — оставляю без времени")
        return ""

    reg = load_time_slots()
    day = reg.setdefault(date_str, {})
    existing_block, rec = _find_existing_record(day, rkey)
    if rec is None and rkey_leg != rkey:
        # релиз мог быть забронирован раньше по имени — не создаём дубль слота
        existing_block, rec = _find_existing_record(day, rkey_leg)
        if rec is not None:
            rkey = rkey_leg
    start = 0
    changed = False

    if rec and int(rec.get("n", 0) or 0) >= n:
        start = existing_block * BLOCK_LEN + int(rec.get("start", 0) or 0)
        print(f"  Реестр времени: бронь {rtype} {date_str} «{rkey}» уже существует — переиспользую")
    else:
        _old_n = int(rec.get("n", 0) or 0) if rec else 0
        if existing_block is not None and _old_n and n > _old_n and n > 6 \
                and rtype in ("Single", "EP"):
            # Предохранитель: у Single/EP не бывает больше 6 треков. Такой
            # счётчик — чужой релиз (трек попал на микс-сборник); бронь не
            # расширяем, иначе сдвинутся слоты всего дня.
            print(f"  Реестр времени: не верю {n} трекам для {rtype} «{rkey}» — держу бронь на {_old_n}")
            start = existing_block * BLOCK_LEN + int(rec.get("start", 0) or 0)
            n = _old_n
            n_full = _old_n
            if tn > _old_n: tn = _old_n
        else:
            if existing_block is not None:
                for _dk in (rkey, rkey_leg):
                    try:
                        del day[str(existing_block)][_dk]
                    except Exception:
                        pass
                print(f"  Реестр времени: слот релиза перенесён (треков стало {n}, было {rec.get('n')})")
            new_start = _find_free_slot(day, rkey, n, date_str)
            if new_start is None:
                print(f"  Реестр времени: в сутках {date_str} нет места для {n} треков — оставляю без времени")
                return ""
            print(f"  Реестр времени: назначен слот {rtype} {date_str} "
                  f"({new_start // 3600:02d}:{(new_start % 3600) // 60:02d}:{new_start % 60:02d}), бронь на {n} трек(ов)")
            start = new_start
            _blk0 = day.setdefault("0", {})
            _blk0[rkey] = {"start": start, "n": n, "type": rtype}
            if rkey_leg != rkey:
                _blk0[rkey_leg] = {"start": start, "n": n, "type": rtype}
            changed = True

    if changed:
        save_time_slots(reg)

    if info.get("single_confirmed") and info.get("orig_track"):
        otn = None
        try: otn = int(str(info["orig_track"]).split("/")[0].strip())
        except (TypeError, ValueError): pass
        try: on = int(info.get("orig_track_count") or 0)
        except (TypeError, ValueError): on = 0
        if otn and on:
            print(f"  Реестр времени: смещение по исходному релизу ({otn}/{on})")
            if TRACK_TIME_DESC:
                off = (max(on, otn) - otn) * SLOT_STEP
            else:
                off = (otn - 1) * SLOT_STEP
        else:
            if TRACK_TIME_DESC:
                off = (max(n_full, tn) - tn) * SLOT_STEP
            else:
                off = (tn - 1) * SLOT_STEP
    else:
        if TRACK_TIME_DESC:
            off = (max(n_full, tn) - tn) * SLOT_STEP
        else:
            off = (tn - 1) * SLOT_STEP
    t = start + off
    hh, mm, ss = t // 3600, (t % 3600) // 60, t % 60
    return f"{date_str} {hh:02d}:{mm:02d}:{ss:02d}"

# ============================ КОНЕЦ ЧАСТИ 1 ============================
# Вторая часть (ЧАСТЬ 2) начинается с _COVER_MEM = {}
# и идёт до конца файла (run_once, _Tee, __main__).
_COVER_MEM = {}
_COVER_LAST_SRC = {"src": ""}  # откуда взялась последняя обложка: mem|cache|net
COVER_CACHE_DIR = os.path.join(CACHE_DIR, "cover_cache")

def _get_cover_bytes(url):
    if not url: return None
    if url in _COVER_MEM:
        data = _COVER_MEM[url]
        _COVER_LAST_SRC["src"] = "mem"
        return data if data else None
    h = hashlib.md5(url.encode("utf-8")).hexdigest()
    cache_path = os.path.join(COVER_CACHE_DIR, h + ".bin")
    try:
        if os.path.exists(cache_path) and os.path.getsize(cache_path) > 0:
            with open(cache_path, "rb") as f:
                data = f.read()
            _COVER_MEM[url] = data
            _COVER_LAST_SRC["src"] = "cache"
            return data
    except Exception:
        pass
    _COVER_LAST_SRC["src"] = "net"
    raw = http_get(url, timeout=20, extra_headers={"User-Agent": "Mozilla/5.0"})
    if raw is None and _SSL_FAIL["hit"]:
        _SSL_FAIL["hit"] = False
        print("  Обложка: SSL-сбой при скачивании — повторяю без проверки сертификата")
        raw = http_get(url, timeout=20, extra_headers={"User-Agent": "Mozilla/5.0"}, verify=False)
    if raw:
        _COVER_MEM[url] = raw
        try:
            os.makedirs(COVER_CACHE_DIR, exist_ok=True)
            with open(cache_path, "wb") as f:
                f.write(raw)
        except Exception:
            pass
        return raw
    return None

def detect_cover_mime(data):
    data = data or b""
    if data[:8] == b"\x89PNG\r\n\x1a\n": return "image/png"
    if data[:3] == b"\xff\xd8\xff": return "image/jpeg"
    if data[:4] == b"RIFF" and len(data) > 11 and data[8:12] == b"WEBP": return "image/webp"
    return "image/jpeg"

def write_tags_flac(path, info, cover_bytes, keep_cover=False, cover_mime="image/jpeg"):
    if not HAS_FLAC:
        print("  mutagen не установлен (FLAC)"); return
    try: tags = FLAC(path)
    except Exception:
        tags = FLAC()
    if not keep_cover:
        tags.clear_pictures()
    for k in ("composer", "publisher", "label", "lyrics", "unsyncedlyrics",
              "released", "type", "catalog", "ep_released"):
        if k in tags: del tags[k]
    if info.get("composer"): tags["composer"] = info["composer"]
    if info.get("label"):
        tags["publisher"] = info["label"]
        tags["label"] = info["label"]
    block = build_block(info)
    if block:
        tags["lyrics"] = block
        tags["unsyncedlyrics"] = block
    cdate = info.get("comment_dt") or comment_date_for(info)
    if cdate: tags["comment"] = cdate
    if info.get("title"): tags["title"] = info["title"]
    if info.get("artist"): tags["artist"] = info["artist"]
    if info.get("album_tag"): tags["album"] = info["album_tag"]
    if info.get("albumartist"): tags["albumartist"] = info["albumartist"]
    if info.get("year"): tags["date"] = info["year"]
    if info.get("genre"): tags["genre"] = info["genre"]
    if info.get("track"):
        tr = info["track"]
        if "/" in tr:
            a, b = tr.split("/", 1)
            tags["tracknumber"] = a.strip()
            tags["totaltracks"] = b.strip()
        else:
            tags["tracknumber"] = tr
    if info.get("released"): tags["released"] = info["released"]
    if info.get("second_released"): tags["ep_released"] = info["second_released"]
    if info.get("type"): tags["type"] = info["type"]
    if info.get("catalog"): tags["catalog"] = info["catalog"]
    if cover_bytes and not keep_cover:
        pic = FLAC_PICTURE()
        pic.type = 3
        pic.mime = cover_mime
        pic.desc = ""
        pic.data = cover_bytes
        tags.add_picture(pic)
    tags.save(path)

def write_tags_m4a(path, info, cover_bytes, keep_cover=False, cover_mime="image/jpeg"):
    if not HAS_MP4:
        print("  mutagen не установлен (MP4)"); return
    try: tags = MP4(path)
    except Exception as e:
        print(f"  MP4: не удалось открыть файл ({e})"); return
    if not keep_cover and "covr" in tags: del tags["covr"]
    for k in (_FF_LABEL, _FF_PUBLISHER, _FF_CATALOG, _FF_RELEASED, _FF_TYPE):
        if k in tags: del tags[k]
    if info.get("composer"): tags["\xa9wrt"] = [info["composer"]]
    if info.get("label"):
        _ff_set(tags, _FF_LABEL, info["label"])
        _ff_set(tags, _FF_PUBLISHER, info["label"])
    block = build_block(info)
    if block: tags["\xa9lyr"] = [block]
    cdate = info.get("comment_dt") or comment_date_for(info)
    if cdate: tags["\xa9cmt"] = [cdate]
    if info.get("title"): tags["\xa9nam"] = [info["title"]]
    if info.get("artist"): tags["\xa9ART"] = [info["artist"]]
    if info.get("album_tag"): tags["\xa9alb"] = [info["album_tag"]]
    if info.get("albumartist"): tags["aART"] = [info["albumartist"]]
    if info.get("year"): tags["\xa9day"] = [info["year"]]
    if info.get("genre"): tags["\xa9gen"] = [info["genre"]]
    if info.get("track"):
        tr = info["track"]
        if "/" in tr:
            a, b = tr.split("/", 1)
            try: num, tot = int(a.strip()), int(b.strip())
            except ValueError: num = tot = None
        else:
            try: num, tot = int(tr.strip()), 0
            except ValueError: num = tot = None
        if num: tags["trkn"] = [(num, tot or 0)]
    if info.get("released"): _ff_set(tags, _FF_RELEASED, info["released"])
    if info.get("type"): _ff_set(tags, _FF_TYPE, info["type"])
    if info.get("catalog"): _ff_set(tags, _FF_CATALOG, info["catalog"])
    if cover_bytes and not keep_cover:
        fmt = MP4Cover.FORMAT_PNG if cover_mime == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]
    tags.save(path)

def verify_tags_m4a(path, info, cover_len, expect_cover=True):
    try: tags = MP4(path)
    except Exception as e:
        return [f"  X Файл не читается: {e}"]
    def text_of(k):
        vals = tags.get(k)
        if not vals: return ""
        return clean_str(vals[0])
    covr = tags.get("covr") or []
    cover_size = len(bytes(covr[0])) if covr else 0
    trkn = tags.get("trkn")
    if trkn and isinstance(trkn[0], (tuple, list)):
        num, tot = trkn[0][0] or 0, trkn[0][1] or 0
        track_text = str(num) + (f"/{tot}" if tot else "")
    else:
        track_text = ""
    checks = [
        ("Название", info.get("title", ""), text_of("\xa9nam")),
        ("Исполнитель", info.get("artist", ""), text_of("\xa9ART")),
        ("Альбом", info.get("album_tag", ""), text_of("\xa9alb")),
        ("Исполнитель альбома", info.get("albumartist", ""), text_of("aART")),
        ("Дата", info.get("year", ""), text_of("\xa9day")),
        ("Жанр", info.get("genre", ""), text_of("\xa9gen")),
        ("Текст (USLT)", build_block(info), text_of("\xa9lyr")),
        ("Комментарий", info.get("comment_dt") or comment_date_for(info), text_of("\xa9cmt")),
        ("Обложка", cover_len, cover_size),
        ("Номер трека", info.get("track", ""), track_text),
        ("Композитор", info.get("composer", ""), text_of("\xa9wrt")),
        ("Издатель", info.get("label", ""), _ff_get(tags, _FF_LABEL, _FF_PUBLISHER)),
    ]
    return _verify_rows(checks, expect_cover)

def write_tags(path, info, cover_bytes, keep_cover=False, cover_mime="image/jpeg"):
    if is_m4a(path):
        write_tags_m4a(path, info, cover_bytes, keep_cover=keep_cover, cover_mime=cover_mime)
        return
    if is_flac(path):
        write_tags_flac(path, info, cover_bytes, keep_cover=keep_cover, cover_mime=cover_mime)
        return
    tags = load_id3(path)
    prefixes = ("USLT", "COMM") if keep_cover else ("USLT", "APIC", "COMM")
    for k in list(tags.keys()):
        if k.startswith(prefixes): del tags[k]
    tags.delall("TCOM")
    if info.get("composer"): tags.setall("TCOM", [TCOM(encoding=3, text=[info["composer"]])])
    tags.delall("TPUB")
    if info.get("label"): tags.setall("TPUB", [TPUB(encoding=3, text=[info["label"]])])
    year = info.get("year", "")
    block = build_block(info)
    if info.get("title"): tags.setall("TIT2", [TIT2(encoding=3, text=[info["title"]])])
    if info.get("artist"): tags.setall("TPE1", [TPE1(encoding=3, text=[info["artist"]])])
    if info.get("album_tag"): tags.setall("TALB", [TALB(encoding=3, text=[info["album_tag"]])])
    cdate = info.get("comment_dt") or comment_date_for(info)
    tags.delall("COMM")
    if cdate: tags.setall("COMM", [COMM(encoding=3, lang="rus", desc="", text=[cdate])])
    if info.get("albumartist"): tags.setall("TPE2", [TPE2(encoding=3, text=[info["albumartist"]])])
    tags.delall("TYER"); tags.delall("TDRC")
    if year: tags.setall("TYER", [TYER(encoding=3, text=[year])])
    if info.get("genre"): tags.setall("TCON", [TCON(encoding=3, text=[info["genre"]])])
    if info.get("track"): tags.setall("TRCK", [TRCK(encoding=3, text=[info["track"]])])
    if block: tags.setall("USLT", [USLT(encoding=3, lang="eng", desc="", text=block)])
    if cover_bytes and not keep_cover:
        tags.setall("APIC", [APIC(encoding=3, mime=cover_mime, type=3, desc="", data=cover_bytes)])
    tags.update_to_v23()
    tags.save(path, v2_version=3)

def _verify_rows(checks, expect_cover=True):
    rows = []
    for name, expected, got in checks:
        if name == "Обложка" and not expect_cover:
            rows.append(f"  OK Обложка: не трогали (в файле {got} байт)"); continue
        if name == "Жанр" and not expected:
            rows.append(f"  OK Жанр: не трогали (в файле {got!r})"); continue
        if name == "Номер трека" and not expected:
            rows.append(f"  OK Номер трека: не трогали (в файле {got!r})"); continue
        ok = (clean_str(expected) == clean_str(got)) if isinstance(expected, str) else (expected == got)
        if isinstance(expected, str) and name == "Дата" and expected and got:
            ok = expected == got.split("-")[0][:4]
        mark = "OK" if ok else "X"
        detail = "" if ok else f": ожидалось {expected!r}, прочитано {got!r}"
        rows.append(f"  {mark} {name}{detail}")
    return rows

def verify_tags(path, info, cover_len, expect_cover=True):
    if is_m4a(path) and HAS_MP4:
        return verify_tags_m4a(path, info, cover_len, expect_cover)
    if is_flac(path) and HAS_FLAC:
        return verify_tags_flac(path, info, cover_len, expect_cover)
    tags = load_id3(path)
    rows = []
    def text_of(fid):
        fr = tags.getall(fid)
        if not fr: return ""
        return clean_str(fr[0].text[0]) if fr[0].text else ""
    checks = [
        ("Название", info.get("title", ""), text_of("TIT2")),
        ("Исполнитель", info.get("artist", ""), text_of("TPE1")),
        ("Альбом", info.get("album_tag", ""), text_of("TALB")),
        ("Исполнитель альбома", info.get("albumartist", ""), text_of("TPE2")),
        ("Дата", info.get("year", ""), text_of("TDRC") or text_of("TYER")),
        ("Жанр", info.get("genre", ""), text_of("TCON")),
        ("Текст (USLT)", build_block(info), (clean_str(tags.getall("USLT")[0].text) if tags.getall("USLT") else "")),
        ("Комментарий", info.get("comment_dt") or comment_date_for(info), (clean_str(tags.getall("COMM")[0].text[0]) if tags.getall("COMM") and tags.getall("COMM")[0].text else "")),
        ("Обложка", cover_len, len(tags.getall("APIC")[0].data) if tags.getall("APIC") else 0),
        ("Номер трека", info.get("track", ""), text_of("TRCK")),
        ("Композитор", info.get("composer", ""), text_of("TCOM")),
        ("Издатель", info.get("label", ""), text_of("TPUB")),
    ]
    for name, expected, got in checks:
        if name == "Обложка" and not expect_cover:
            rows.append(f"  OK Обложка: не трогали (в файле {got} байт)"); continue
        if name == "Жанр" and not expected:
            rows.append(f"  OK Жанр: не трогали (в файле {got!r})"); continue
        if name == "Номер трека" and not expected:
            rows.append(f"  OK Номер трека: не трогали (в файле {got!r})"); continue
        ok = (clean_str(expected) == clean_str(got)) if isinstance(expected, str) else (expected == got)
        if isinstance(expected, str) and name == "Дата" and expected and got:
            ok = expected == got.split("-")[0][:4]
        mark = "OK" if ok else "X"
        detail = "" if ok else f": ожидалось {expected!r}, прочитано {got!r}"
        rows.append(f"  {mark} {name}{detail}")
    return rows

def verify_tags_flac(path, info, cover_len, expect_cover=True):
    try: tags = FLAC(path)
    except Exception as e:
        return [f"  X Файл не читается: {e}"]
    def text_of(k, *alts):
        for key in (k,) + alts:
            v = tags.get(key)
            if v and v[0]: return clean_str(v[0])
        return ""
    cover_size = max((len(p.data) for p in tags.pictures), default=0)
    tn = text_of("tracknumber", "track")
    tt = text_of("totaltracks")
    track_text = tn + (f"/{tt}" if tt else "")
    checks = [
        ("Название", info.get("title", ""), text_of("title")),
        ("Исполнитель", info.get("artist", ""), text_of("artist")),
        ("Альбом", info.get("album_tag", ""), text_of("album")),
        ("Исполнитель альбома", info.get("albumartist", ""), text_of("albumartist")),
        ("Дата", info.get("year", ""), text_of("date")),
        ("Жанр", info.get("genre", ""), text_of("genre")),
        ("Текст (LYRICS)", build_block(info), text_of("lyrics", "unsyncedlyrics")),
        ("Комментарий", info.get("comment_dt") or comment_date_for(info), text_of("comment")),
        ("Обложка", cover_len, cover_size),
        ("Номер трека", info.get("track", ""), track_text),
        ("Композитор", info.get("composer", ""), text_of("composer")),
        ("Издатель", info.get("label", ""), text_of("publisher", "label")),
    ]
    return _verify_rows(checks, expect_cover)

def cover_candidates(url):
    url = (url or "").strip()
    if not url: return []
    big = re.sub(r"\d+x\d+bb\.jpg", f"{COVER_SIZE}x{COVER_SIZE}bb.jpg", url)
    if big != url: return [(big, f"{COVER_SIZE}x{COVER_SIZE}"), (url, "исходный размер")]
    return [(url, "")]

def _migrate_cache(data):
    labels_fixed = dropped = 0
    for key in list(data.keys()):
        v = data.get(key)
        if not isinstance(v, dict): continue
        if not ((v.get("artist") or "").strip() and (v.get("title") or "").strip()):
            del data[key]; dropped += 1
            continue
        if v.get("label"):
            fixed = clean_label(v["label"])
            if fixed != v["label"]: v["label"] = fixed; labels_fixed += 1
        key_title = key.split("||", 1)[1] if "||" in key else key
        if has_remix_marker(key_title) and not has_remix_marker(v.get("title", "")):
            del data[key]; dropped += 1
            continue
        try: v_tc = int(v.get("track_count") or 0)
        except (TypeError, ValueError): v_tc = 0
        if v_tc >= 7 and (looks_annual_compilation(v.get("album") or "")
                          or norm_rel(v.get("albumartist") or "") in ("various artists", "various")):
            del data[key]; dropped += 1
            continue
        if v_tc and v_tc <= 2 and not v.get("ep_checked") \
                and norm_rel(clean_album(v.get("album") or "")) == norm_rel(v.get("title") or ""):
            del data[key]; dropped += 1
            continue
    if labels_fixed or dropped:
        print(f"Кэш: лейблов обновлено: {labels_fixed}, записей сброшено: {dropped}")
        try: save_json(CACHE_PATH, data)
        except Exception as e: print(f"  Кэш: ошибка миграции ({e})")
    return data

_CACHE_DATA = None
def cache_needs_heal(data):
    """Запись от старого слияния: теги остались у сингла, хотя известен EP.
    Признак: single_confirmed + ep_checked, маркера from_ep_ident нет,
    треков больше двух, а альбом в кэше совпадает с названием трека."""
    if not (data.get("single_confirmed") and data.get("ep_checked") and not data.get("from_ep_ident")):
        return False
    try: tc = int(data.get("track_count") or 0)
    except (TypeError, ValueError): tc = 0
    return tc > 2 and norm_rel(clean_album(data.get("album") or "")) == norm_rel(data.get("title") or "")


def load_cache():
    global _CACHE_DATA
    if _CACHE_DATA is None:
        _CACHE_DATA = _migrate_cache(load_json_repair(CACHE_PATH))
    return _CACHE_DATA

def move_file(src_path, dest):
    try:
        if os.path.exists(dest):
            os.remove(dest)
        shutil.move(src_path, dest)
        return True
    except Exception as e:
        print(f"  Не удалось переместить файл ({e})")
        return False

def process_file(path):
    name = os.path.basename(path)
    filename_artist, title = parse_filename(path)

    

    artist = filename_artist
    if not artist: artist = read_artist_tag(path)
    print(f"Ищу данные: {artist} - {title} ...")
    _PROCESS_NOW["ok"] = False
    file_title = title
    file_dur = get_file_duration(path)
    if file_dur:
        print(f"  Длительность файла: {fmt_time(file_dur)} (допуск ±{DUR_TOL} с)")

    album_from_file = read_album_tag(path)
    if album_from_file: print(f"  Альбом в файле: '{album_from_file}' — ищу именно этот релиз")
    album_clean = clean_album(album_from_file)
    _bp_hint = ""
    if album_clean:
        hint_var = _variant_content(album_clean)
        if (hint_var and hint_var != _variant_content(title)) \
                or (has_remix_marker(title) and not has_remix_marker(album_clean)
                    and _hint_shares_title(album_clean, title)):
            print(f"  Подсказка альбома: «{album_clean}» содержит вариант/ремикс — передаю Beatport-патчу под проверкой треклиста")
            _bp_hint = album_clean
            album_clean = ""

    key = norm_key(artist, title)
    cache = load_cache()
    data = dict(cache.get(key) or {})
    if data: print(f"  Кэш: добрал: {json.dumps(data, ensure_ascii=False)}")
    _aa = (data.get("albumartist") or data.get("artist") or "").strip()
    if data and album_from_file and _aa and "various" not in _aa.lower() and not same_artist(_aa, artist):
        print("  Кэш: артист релиза не совпал с артистом файла — запись отброшена, ищу заново")
        data = {}
    if data and data.get("collection_id") and data.get("album"):
        try:
            _cid = int(data["collection_id"])
        except (TypeError, ValueError):
            _cid = None
        if _cid is not None:
            _an = re.sub(r"[^a-z0-9]+", " ", data["album"].lower()).strip()
            for _k2, _d2 in cache.items():
                if _k2 == key or not isinstance(_d2, dict):
                    continue
                if not (_d2.get("album") or "").strip() or not _d2.get("collection_id"):
                    continue
                _an2 = re.sub(r"[^a-z0-9]+", " ", _d2["album"].lower()).strip()
                if _an2 != _an:
                    continue
                try:
                    _c2 = int(_d2["collection_id"])
                except (TypeError, ValueError):
                    continue
                if _c2 != _cid:
                    print("  Кэш: конфликт коллекций у альбома: %s != %s — запись отброшена, ищу заново" % (_cid, _c2))
                    data = {}
                    break

    if data and not ((data.get("artist") or "").strip() and (data.get("title") or "").strip()):
        print("  Кэш: запись пустая — отбрасываю и ищу в сети")
        data = {}

    if data and has_remix_marker(title) and not has_remix_marker(data.get("title", "")):
        print("  Кэш: в кэше оригинал, а в имени файла ремикс — ищу заново")
        data = {}

    if data.get("artist") and artist and not same_artist(data["artist"], artist) \
            and norm_rel(data["artist"]) != "various artists":
        print(f"  Кэш: артист '{data['artist']}' не совпадает с '{artist}' — сбрасываю запись и ищу заново")
        data = {}

    if data.get("title") and title and compare_release(data["title"], title) is None \
            and norm_rel(data["title"]) != norm_rel(title):
        print(f"  Кэш: название '{data['title']}' не совпадает с '{title}' — сбрасываю запись и ищу заново")
        data = {}

    if data.get("title") and _variant_penalty(data["title"], title):
        print(f"  Кэш: название «{data['title']}» содержит вариант, которого нет в имени файла — сбрасываю запись и ищу заново")
        data = {}

    if not artist and data.get("artist"): artist = data["artist"]
    if not artist: print("  Исполнитель неизвестен — ищу только по названию")

    if cache_needs_heal(data):
        print("  Кэш: запись от старого слияния (теги сингла при известном EP) — перепроверяю в сети")

    need_fields = ("artist", "title", "date", "genre", "cover", "track", "label")
    need_network = cache_needs_heal(data) or any(not data.get(f) for f in need_fields)

    # Подсказка альбома из файла приоритетнее кеша: если альбом в кеше не
    # совпал с альбомом из файла (обычный случай — в кеше сингл, в файле
    # сборник), идём сетевым путём: там поиск по альбому найдёт сборник,
    # а compilation_single_override запишет обе даты (сингл — первой).
    # Запись кеша не отбрасываем — она хранит дату сингла для second_released.
    if (data and album_clean and (data.get("album") or "").strip()
            and compare_release(data["album"], album_clean) is None):
        print(f"  Кэш: альбом в кеше «{data['album']}» не совпал с альбомом в файле «{album_clean}» — перепроверяю в сети")
        need_network = True

    # Перепроверка альбомов из старого кэша: до фикса маршрутизации LP/альбомы
    # проходили мимо сингл-проверки (if n > 2: return) без маркера. Один раз за
    # жизнь записи идём обычным сетевым путём, после чего ep_checked закрепляется
    # и файл снова идёт по быстрому кэш-маршруту. Сборники исключены: их проверяет
    # compilation_single_override в любых версиях.
    try: _rc_n = int(data.get("track_count") or 0)
    except (TypeError, ValueError): _rc_n = 0
    if (data.get("artist") and data.get("title")
            and not data.get("ep_checked") and not data.get("single_confirmed")
            and not data.get("ep_skipped") and _rc_n >= 3
            and not data.get("is_compilation")
            and norm_rel(data.get("albumartist") or "") not in ("various artists", "various")):
        print("  Кэш: запись старого прогона без сингл-проверки (EP/LP) — перепроверяю в сети")
        need_network = True

    # Досмотр кэша (later_checked): запись полная и раньше уже проверялась на
    # более поздний релиз. Если флага нет — один раз сканируем свежий каталог:
    # нашёлся более поздний релиз (сингл → EP → альбом) — теги переезжают и
    # обработка начинается заново; каталог недоступен — флаг не ставим, досмотр
    # повторится на следующем прогоне.
    if (not need_network and data.get("artist") and data.get("title") and file_dur
            and not data.get("later_checked") and not data.get("is_compilation")
            and norm_rel(data.get("albumartist") or "") != "various artists"):
        _changed, _complete = _later_rescan(data, artist, data["title"], file_dur)
        if _complete:
            data["later_checked"] = 1
            cache[key] = data
            try: save_json(CACHE_PATH, cache)
            except Exception as e: print(f"  Кэш: ошибка записи ({e})")
            if _changed:
                print("  Досмотр: нашёлся более поздний релиз — перезапускаю обработку")
                return process_file(path)
        else:
            print("  Досмотр: каталог недоступен — перезапуск не выполняю")

    # Правка №13: сверка каталога работает и на кеш-попадании. Резолв из
    # cache.json не делает сетевых запросов, и artistId трека иначе не
    # появляется вовсе; для кеш-записи он один раз берётся lookup'ом по
    # trackId и сохраняется в кэш — следующие прогоны сверяются без запроса.
    if data and not need_network:
        _aid_sync = _catalog_sync_artist(artist, {
            "artistId": data.get("artist_id"),
            "trackId": data.get("track_id") or data.get("trackId"),
            "collectionId": data.get("collection_id") or data.get("collectionId"),
            "source": data.get("source") or "Кэш",
        })
        if _aid_sync and not data.get("artist_id"):
            data["artist_id"] = _aid_sync
            cache[key] = data
            try: save_json(CACHE_PATH, cache)
            except Exception as e: print(f"  Кэш: ошибка записи ({e})")

    it_tr, it_comp = None, False
    source = data.get("source")  # правка №14: на кеш-попадании источник не теряется
    if need_network:
        fallback = filename_artist if filename_artist != artist else None
        if not fallback:
            feats = extract_feats(title)
            if feats:
                fallback = feats[0]
        res, comp, source = None, False, None
        cat_res, cat_comp = _catalog_first(artist, title, album_clean, file_dur)
        if cat_res:
            res, comp, source = cat_res, cat_comp, str(cat_res.get("source") or "Каталог артиста")
        else:
            res, comp, source = find_track_metadata(artist, title, album_clean, fallback, file_dur)
        if res and album_clean and compare_release(str(res.get("collectionName") or ""), album_clean) is None:
            # Альбом в файле не совпал с найденным релизом: каталог-first не
            # видит сборники (VA исключён по дизайну), а сеть могла вернуть
            # сингл. Ищу релиз из файла (обычно сборник); при успехе теги
            # переезжают на него, а compilation_single_override ниже запишет
            # обе даты (дата сингла — первой).
            print(f"  Подсказка альбома: найден «{clean_album(str(res.get('collectionName') or ''))}», но в файле — «{album_clean}» — пробую поиск по альбому")
            l_data2, cp2, tr2 = itunes_album_fallback(album_clean, artist, title)
            if l_data2 and tr2:
                coll2 = _album_collection(l_data2)
                res = {
                    "artistName": tr2.get("artistName", ""),
                    "trackName": tr2.get("trackName", ""),
                    "collectionName": tr2.get("collectionName", "") or coll2.get("collectionName", ""),
                    "releaseDate": tr2.get("releaseDate", "") or coll2.get("releaseDate", ""),
                    "artworkUrl100": tr2.get("artworkUrl100", "") or coll2.get("artworkUrl100", ""),
                    "trackNumber": tr2.get("trackNumber"),
                    "trackCount": tr2.get("trackCount"),
                    "copyright": tr2.get("copyright", "") or cp2,
                    "primaryGenreName": tr2.get("primaryGenreName", "") or coll2.get("primaryGenreName", ""),
                    "collectionArtistName": tr2.get("collectionArtistName", ""),
                    "source": "iTunes API (Album)",
                    "artistId": tr2.get("artistId"),
                    "trackId": tr2.get("trackId"),
                    "collectionId": tr2.get("collectionId"),
                    "trackTimeMillis": tr2.get("trackTimeMillis"),
                }
                comp = _album_is_compilation(coll2, _album_tracks(l_data2))
                source = "iTunes API (Album)"
        if res:
            _aid_sync = _catalog_sync_artist(artist, res)
            if _aid_sync and not data.get("artist_id"):
                data["artist_id"] = _aid_sync
        if res and not _result_valid(res):
            print("  Источник вернул пустой результат — считаю, что не нашёл")
            res = None
        if res:
            rd = result_duration(res)
            if file_dur and rd and abs(rd - file_dur) > DUR_TOL:
                print(f"  Длительность не совпала: файл {fmt_time(file_dur)}, трек «{res.get('trackName')}» {fmt_time(rd)} ({source}) — переношу в «Не найдено»")
                block = build_block({})
                print(block); print()
                os.makedirs(NOFOUND_DIR, exist_ok=True)
                dest = os.path.join(NOFOUND_DIR, name)
                if not move_file(path, dest): return
                try:
                    with open(REPORT_PATH, "a", encoding="utf-8") as f:
                        f.write(f"{time.strftime('%Y-%m-%d %H:%M')} | {name} | длительность не совпала: файл {fmt_time(file_dur)}, найден трек {fmt_time(rd)} ({source})\n")
                except: pass
                print(f"Помечено (длительность не совпала): {dest}")
                return
        if res and not cat_res:
            res, comp_over = compilation_single_override(res, artist, title, file_dur)
            if isinstance(comp_over, bool):
                comp = comp_over
            elif comp_over == "checked":
                data["ep_checked"] = 1
        if res and not cat_res:
            res, ep_checked = artist_ep_override(res, artist, title, file_dur)
            if ep_checked == "skipped":
                data["ep_skipped"] = 1
            elif ep_checked:
                data["ep_checked"] = 1
        if res:
            res, _fin_complete = finalize_release(res, artist, title, file_dur, album_clean)
            if _fin_complete == "file_album_mismatch":
                # ПРАВКА №5: повторный заход в фолбэк альбома — одна попытка.
                # Первый заход мог провалиться до наполнения альбом-кеша
                # (кейс Emz: файл шёл первым в прогоне, HOSPITAL30 в кеше
                # ещё не было) — здесь офлайн-пик треклиста получает второй шанс.
                print(f"  Правка №5: повторный заход в фолбэк альбома «{album_clean}»")
                _l2, _cp2, _tr2 = itunes_album_fallback(album_clean, artist, title)
                if _l2 and _tr2:
                    _coll2 = _album_collection(_l2)
                    _res2 = {
                        "artistName": _tr2.get("artistName", ""),
                        "trackName": _tr2.get("trackName", ""),
                        "collectionName": _tr2.get("collectionName", "") or _coll2.get("collectionName", ""),
                        "releaseDate": _tr2.get("releaseDate", "") or _coll2.get("releaseDate", ""),
                        "artworkUrl100": _tr2.get("artworkUrl100", "") or _coll2.get("artworkUrl100", ""),
                        "trackNumber": _tr2.get("trackNumber"),
                        "trackCount": _tr2.get("trackCount"),
                        "copyright": _tr2.get("copyright", "") or _cp2,
                        "primaryGenreName": _tr2.get("primaryGenreName", "") or _coll2.get("primaryGenreName", ""),
                        "collectionArtistName": _tr2.get("collectionArtistName", ""),
                        "source": "iTunes API (Album)",
                        "artistId": _tr2.get("artistId"),
                        "trackId": _tr2.get("trackId"),
                        "collectionId": _tr2.get("collectionId"),
                        "trackTimeMillis": _tr2.get("trackTimeMillis"),
                    }
                    if _result_valid(_res2):
                        _rd = result_duration(_res2)
                        if not (file_dur and _rd and abs(_rd - file_dur) > DUR_TOL):
                            res = _res2
                            comp = _album_is_compilation(_coll2, _album_tracks(_l2))
                            source = "iTunes API (Album)"
                            # ретрайный результат уже прошёл мимо compilation_single_override
                            # (он стоит выше по коду) — при сборнике отыгрываем его здесь,
                            # иначе обе даты не запишутся
                            if comp and not cat_res:
                                _comp_over = compilation_single_override(res, artist, title, file_dur)
                                if isinstance(_comp_over, bool):
                                    comp = _comp_over
                                elif _comp_over == "checked":
                                    data["ep_checked"] = 1
                            res, _fin_complete = finalize_release(res, artist, title, file_dur, album_clean)
                        else:
                            print(f"  Правка №5: найденный релиз не совпал по длительности — остаюсь на текущем результате")
                    else:
                        print(f"  Правка №5: повторный результат пуст — остаюсь на текущем результате")
                else:
                    print(f"  Правка №5: релиз «{album_clean}» из файла снова не найден — теги остаются от текущего результата")
            if cat_res and _fin_complete is True:
                data["ep_checked"] = 1
        if res:
            cat_title = str(res.get("trackName", "") or "")
            if cat_title and title and is_censored_pair(cat_title, title) and "*" not in title:
                print(f"  Название: в каталоге цензурировано «{cat_title}» — беру из имени файла: «{title}»")
                res["trackName"] = title
            it_tr, it_comp = res, comp
            it_tr = ensure_release_date(it_tr)
            snapshot = {
                "artist": it_tr.get("artistName", ""), "title": it_tr.get("trackName", ""),
                "album": clean_album(it_tr.get("collectionName", "")),
                "albumartist": it_tr.get("collectionArtistName") or it_tr.get("artistName", ""),
                "date": it_tr.get("releaseDate", ""),
                "released": format_released(it_tr.get("releaseDate", "")),
                "second_released": it_tr.get("second_released", ""),
                "genre": it_tr.get("primaryGenreName", ""),
                "cover": (it_tr.get("artworkUrl100") or ""),
                "track": it_tr.get("comp_track") or (f"{it_tr.get('trackNumber')}/{it_tr.get('trackCount')}" if it_tr.get("trackNumber") and it_tr.get("trackCount") else ""),
                "track_count": it_tr.get("trackCount"),
                "track_id": it_tr.get("trackId"), "collection_id": it_tr.get("collectionId"),
                "single_confirmed": it_tr.get("single_confirmed"),
                "first_type": it_tr.get("first_type", ""),
"orig_album": it_tr.get("orig_album", ""),
"orig_track": it_tr.get("orig_track", ""),
"orig_track_count": it_tr.get("orig_track_count") or 0,
            }
            if it_comp: snapshot["is_compilation"] = 1
            ep_ident = it_tr.get("from_ep_ident")
            # Предохранитель «чужого релиза»: тот же трек может найтись на
            # другом релизе (микс-сборник с десятками треков) — такой
            # trackCount не должен перетирать номер трека из кэша.
            def _denom(s):
                try: return int(str(s).split("/")[1])
                except (TypeError, ValueError, IndexError): return None
            _f_n, _c_n = _denom(snapshot.get("track")), _denom(data.get("track"))
            _f_cid, _c_cid = str(it_tr.get("collectionId") or ""), str(data.get("collection_id") or "")
            _keep_cached = False
            # Свежий релиз — сам альбом из файла (подсказка): его trackCount
            # не «чужой релиз», а настоящий номер трека на этом релизе.
            _fresh_alb = clean_album(str(it_tr.get("collectionName") or ""))
            _fresh_is_file_album = bool(_fresh_alb and album_clean
                                        and compare_release(_fresh_alb, album_clean) is not None)
            if _f_n and _c_n and _f_n != _c_n and not ep_ident and not _fresh_is_file_album:
                if _f_n > 6 >= _c_n and data.get("type") in ("Single", "EP"):
                    print(f"  Кэш: свежий trackCount {_f_n} похож на чужой релиз — номер трека оставляю из кэша ({_c_n})")
                    _keep_cached = True
                elif _c_n > 6 >= _f_n:
                    print(f"  Кэш: в кэше trackCount {_c_n} от большого релиза, свежий — {_f_n} — исправляю")
                elif _f_cid and _c_cid and _f_cid != _c_cid:
                    print(f"  Кэш: свежий trackCount {_f_n} с другого релиза — номер трека оставляю из кэша ({_c_n})")
                    _keep_cached = True
            if _keep_cached:
                snapshot["track"] = data.get("track") or snapshot["track"]
                snapshot["track_count"] = data.get("track_count") or snapshot["track_count"]
            for k, v in snapshot.items():
                # track_count и track всегда обновляем из свежего результата:
                # в кэше от прошлых запусков может остаться 1/1, а сейчас 1/4.
                # Если идентификация взята у EP/LP/Album (from_ep_ident), кэш не
                # должен держать имя релиза и обложку сингла — перезаписываем.
                # Если свежая выдача — сам релиз из имени файла (_fresh_is_file_album),
                # album/albumartist/cover тоже перезаписываем: кэш мог остаться
                # от сингла, а файл — со сборником (Levitate Your Mind VIP → HOSPITAL30).
                if v and (k in ("track_count", "track")
                          or (ep_ident and k in ("album", "albumartist", "cover"))
                          or (_fresh_is_file_album and k in ("album", "albumartist", "cover"))
                          or not data.get(k)):
                    data[k] = v
            print(f"  {source}: добрал: {json.dumps(snapshot, ensure_ascii=False)}")
            cp = (it_tr.get("copyright") or "").strip()
            if cp: print(f"  {source}: копирайт: {cp}")
        else:
            print("  Ни один источник не дал результата")

    # --- Beatport: добор каталожника/лейбла/жанра/даты (bp_patch) ---
    try:
        _bp_album = ""
        try:
            # ПРАВКА №11: album в этой точке ещё не определён (определяется ниже),
            # прежнее `album_clean or album` кидало NameError и глоталось except'ом —
            # фолбэк из кеша не доезжал. locals().get читает album, только если он есть.
            _bp_album = album_clean or (locals().get("album") or "") or data.get("album") or ""
        except Exception:
            pass
        _bp_alt = ""
        try:
            _bp_alt = read_title_tag(path)
        except Exception:
            pass
        bp_enrich_release(data, artist, _bp_album, title, title_alt=_bp_alt, hint_album=_bp_hint, file_dur=file_dur)
    except Exception as _bp_e:
        print(f"  Beatport: обогащение пропущено ({_bp_e})")
    has_data = any(data.get(f) for f in ("artist", "title", "date", "genre", "cover", "track"))
    if it_tr is None and not has_data:
        if _PROCESS_NOW["ok"] and _DEFERRED.get(name, 0) < DEFER_MAX_ATTEMPTS:
            _DEFERRED[name] = _DEFERRED.get(name, 0) + 1
            wake = max(time.time() + DEFER_COOLDOWN, _ITUNES_BLOCK["until"] + ITUNES_RETRY_PAUSE)
            _DEFER[name] = wake
            print(f"  Откладываю файл — блокировка iTunes была активна; вернусь к нему через {int(max(0.0, wake - time.time()))} с (отложка {_DEFERRED[name]}/{DEFER_MAX_ATTEMPTS})")
            return True
        print(f"  Помечаю как неопознанный — переношу в {NOFOUND_DIR}")
        block = build_block({})
        print(block); print()
        os.makedirs(NOFOUND_DIR, exist_ok=True)
        dest = os.path.join(NOFOUND_DIR, name)
        if not move_file(path, dest): return
        try:
            with open(REPORT_PATH, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M')} | {name} | распознано как: {artist} - {title}\n")
        except: pass
        print(f"Помечено (не найдено нигде): {dest}")
        return

    force_label = ((it_tr or {}).get("cat_label") or "").strip()
    if force_label and data.get("label") and norm_rel(data["label"]) != norm_rel(force_label) \
            and norm_rel(force_label) not in norm_rel(data["label"]) \
            and norm_rel(data["label"]) not in norm_rel(force_label):
        data["label"] = f"{data['label']} / {force_label}"
        print(f"  Лейбл: по каталогу (первый / альбомный) — {data['label']}")
    if not data.get("label"):
        label = ""
        if it_tr and (it_tr.get("copyright") or "").strip():
            label = parse_copyright(it_tr["copyright"])
        if not label and it_tr and str(source or "").startswith("iTunes"):
            track_id = it_tr.get("trackId")
            collection_id = it_tr.get("collectionId")
            if track_id or collection_id:
                lookup_copyright = itunes_lookup_copyright(track_id, collection_id)
                if lookup_copyright:
                    label = parse_copyright(lookup_copyright)
        if not label and force_label:
            label = force_label
        if label:
            data["label"] = label
            print(f"  Лейбл: {label}")

    # ПРАВКА №18.5: имя файла главнее сплющенной кеш-записи. Каталог для
    # альбомного релиза отдаёт артиста релиза («Ganja White Night»), и
    # коллаборация из имени файла («Ganja White Night & Peekaboo») выпадала
    # из тега artist и строки USLT. Запись кеша уже прошла сверку same_artist
    # выше — имена совместимы, поэтому оставляем полное имя из файла;
    # саму кеш-запись не трогаем.
    if not (artist or "").strip():
        artist = data.get("artist") or artist
    if data.get("title") and file_title and _variant_penalty(data["title"], file_title):
        print(f"  Название: найден вариант «{data['title']}» — оставляю из имени файла: «{file_title}»")
        title = file_title
    else:
        title = data.get("title") or title
    album_src = data.get("album") or album_clean or ""
    if _variant_penalty(album_src, file_title):
        cleaned = _strip_mix_suffix(album_src).strip()
        if cleaned and cleaned != album_src:
            print(f"  Альбом: «{album_src}» — отрезаю вариантный суффикс: «{cleaned}»")
            album_src = cleaned
        elif album_clean:
            print(f"  Альбом: «{album_src}» содержит вариант, которого нет в имени файла — оставляю «{album_clean}»")
            album_src = album_clean
    album = clean_album(album_src)
    albumartist = _norm_albumartist(data.get("albumartist")) or artist
    _aa_parts = split_artists(albumartist)
    if len(_aa_parts) >= 4 and norm_rel(albumartist) != "various artists":
        print(f"  Псевдо-сборник: {len(_aa_parts)} артистов в исполнителе альбома — считаю Various Artists")
        albumartist = "Various Artists"
        data["albumartist"] = albumartist
    date = data.get("date") or ""
    year = year_of(date)
    released = data.get("released") or format_released(date)
    genre = normalize_genre(data.get("genre") or "")
    if genre.lower() in COARSE_GENRES:
        bc_genre = bandcamp_genre(artist, title, album)
        if bc_genre:
            print(f"  Жанр: из Bandcamp — «{bc_genre}» (было: {genre or 'пусто'})")
            data["genre"] = bc_genre
            genre = bc_genre
    if not genre:
        existing_genre = read_existing_genre(path)
        if existing_genre:
            print(f"  Жанр: беру из файла — «{existing_genre}» (идёт в USLT)")
            genre = existing_genre
    track = data.get("track") or ""
    if not track:
        file_track = read_file_track(path)
        if file_track:
            print(f"  Номер трека: сеть не дала — беру из файла: {file_track}")
            track = file_track
    if track and "/" not in track:
        _tc_net = data.get("track_count")
        try: _tc_net = int(_tc_net)
        except (TypeError, ValueError): _tc_net = None
        if _tc_net:
            print(f"  Номер трека: дополняю количеством из сети — {track}/{_tc_net}")
            track = f"{track}/{_tc_net}"
    if not track:
        print("  Номер трека: не получен нигде (ни из сети, ни из файла) — переношу в «Не найдено»")
        block = build_block({})
        print(block); print()
        os.makedirs(NOFOUND_DIR, exist_ok=True)
        dest = os.path.join(NOFOUND_DIR, name)
        if not move_file(path, dest): return
        try:
            with open(REPORT_PATH, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M')} | {name} | номер трека не получен ни из сети, ни из тегов файла\n")
        except: pass
        print(f"Помечено (номер трека не получен): {dest}")
        return

    cover_url = data.get("cover") or ""
    cached_type = data.get("type") if data.get("type") in ("Single", "EP", "Album", "Compilation") else ""
    is_compilation = it_comp or bool(data.get("is_compilation")) \
        or norm_rel(data.get("albumartist") or "") in ("various artists", "various", "разные исполнители") \
        or bool(re.search(r"\b(?:compilation|various artists)\b|\bva\b", norm_rel(album)))

    track_count = data.get("track_count")
    if not track_count and track and "/" in track:
        try:
            track_count = int(track.split("/")[1])
        except:
            pass

    _type_cid = str(data.get("collection_id") or data.get("collectionId") or "").strip()
    _type_from_cache = bool(_type_cid) and _type_cid in _RELEASE_TYPE_CACHE
    if _type_from_cache:
        rel_type = _RELEASE_TYPE_CACHE[_type_cid]
    else:
        rel_type = derive_type(album_from_file or data.get("album") or album_clean,
                               track_count, cached_type, is_compilation)
        if _type_cid:
            _RELEASE_TYPE_CACHE[_type_cid] = rel_type
    type_display = "LP" if rel_type == "Album" else rel_type
    album_tag = album + type_suffix(rel_type)
    print(f"  Тип релиза: {type_display}" + (" (из кеша релиза)" if _type_from_cache else ""))

    # ПРАВКА №18.5: композитор собирается от полного набора имён. Если в
    # названии из кеша фита нет, а в имени файла он есть — для сборки
    # композитора берём имя файла; сам тег Title не меняем.
    _comp_title = title
    if not extract_feats(title) and extract_feats(file_title or ""):
        _comp_title = file_title
    composer, comp_note = build_composer(_comp_title, artist)
    if composer: print(f"  Композитор: {composer} ({comp_note})")
    else: print("  Композитор: не указан")
    if track: print(f"  Номер трека: {track} ({source or 'iTunes'})")

    cover_bytes, cover_mime = None, None
    for url, note in cover_candidates(cover_url):
        cover_bytes = _get_cover_bytes(url)
        if cover_bytes: break

    existing_cover_len = read_cover_len(path) if HAS_MUTAGEN else 0
    if cover_bytes:
        cover_mime = detect_cover_mime(cover_bytes)
        keep_cover = False; expected_cover_len = len(cover_bytes)
        _verb = {"cache": "из кэша", "mem": "из памяти (кэш)"}.get(_COVER_LAST_SRC.get("src"), "скачана")
        print(f"  Обложка: {_verb} ({len(cover_bytes)} байт) — заменяю")
    else:
        cover_bytes = None
        keep_cover = True; expected_cover_len = existing_cover_len
        if existing_cover_len: print(f"  Обложка: не скачалась — оставляю старую ({existing_cover_len} байт)")
        else: print("  Обложка: не скачалась, в файле нет")

    manual_catalog = read_catalog_number(path)
    if manual_catalog:
        if data.get("catalog") and norm_rel(data["catalog"]) != norm_rel(manual_catalog):
            print(f"  Каталожник: ручное значение старше кэша — {data['catalog']} → {manual_catalog}")
        elif not data.get("catalog"):
            print(f"  Каталожник: из поля CATALOGNUMBER (ручной) — {manual_catalog}")
        data["catalog"] = manual_catalog
    existing_catalog = ""
    if not data.get("catalog"):
        existing_catalog = _clean_uslt(read_uslt_field(path, "Catalog"))
        if existing_catalog: print(f"  Каталожник: из файла — {existing_catalog}")

    existing_second = ""
    if not data.get("second_released"):
        existing_second = _clean_uslt(read_uslt_field(path, "EP Released"))
        if not existing_second:
            rel_line = _clean_uslt(read_uslt_field(path, "Released") or "")
            m = re.match(r"^Released:\s*(.+?)\s*/\s*(.+?)\s*\((?:Single|EP)\)\s*$", rel_line)
            if m:
                existing_second = m.group(1).strip()
                released = m.group(2).strip()
            else:
                m = re.search(r"\((?:Single|EP)\)\s*/\s*(.+)$", rel_line)
                if not m:
                    m = re.search(r"/\s*(\d{1,2}\s+\w+\s+\d{4})\s*$", rel_line)
                if m:
                    existing_second = m.group(1).strip()
        if existing_second: print(f"  Вторая дата: из файла — {existing_second} (неподтверждено сетью)")

    # №20.4: файловая дата - только гипотеза старого прогона. Если сеть уже
    # подтвердила, что раннего релиза нет (pair_done без second_released в кеше) -
    # файловый маркер игнорируем: iTunes-истина главнее файла
    if data.get("pair_checked_no_early"):
        # №30: сеть подтвердила «раннего нет» — сносим и файловую вторую дату,
        # и поля пары в data: фантом трековой записи не доживает до USLT
        # (bp_apply их уже чистит; здесь страховка для офлайн-маршрутов)
        if existing_second:
            print(f"  Вторая дата: из файла {existing_second} — сеть подтвердила, что раннего релиза нет, не пишу")
        for _k in ("second_released", "single_confirmed", "first_type"):
            if data.get(_k):
                data.pop(_k, None)
        existing_second = ""

    # №21.1: дата ПОЗЖЕ первой без подтверждения сетью — гипотеза старого
    # прогона, а не факт (кейс «Spend It All»: 20 October 2023 — дата промо-поста
    # Dispatch в соцсети, релиза с этой датой не существует). Подтверждённые
    # пары всегда несут single_confirmed=1; если флага нет, а вторая дата позже
    # первой — сверяем офлайн со свежим каталогом артиста: релиза с этим треком
    # и этой датой нет — дату не пишем и не храним в кеше. Каталог недоступен
    # или не собран — дату не трогаем, как и раньше. Сопоставление по названию,
    # без фильтра длительности: у сингла и альбома версии могут расходиться.
    _pair_snd = data.get("second_released") or existing_second or ""
    if _pair_snd and not data.get("single_confirmed") and not is_compilation:
        _d1, _d2 = _parse_date(released), _parse_date(_pair_snd)
        if _d1 and _d2 and _d2 > _d1:
            try:
                _c21, _ok21 = _scan_track_releases(artist, title)
            except Exception:
                _c21, _ok21 = [], False
            if _ok21:
                _hit21 = any(_parse_date(c.get("date") or "") == _d2 for c in _c21)
                if not _hit21:
                    print(f"  Вторая дата: {_pair_snd} — в каталоге артиста нет релиза с этой датой, не пишу (№21.1)")
                    data["second_released"] = ""
                    existing_second = ""

    single_from_file = False
    if existing_second and not data.get("second_released"):
        _rl = _clean_uslt(read_uslt_field(path, "Released") or "")
        if re.search(r"\((?:Single|EP)\)", _rl):
            # Правка №6: зеркальный маркер. Если ВСЕ даты в строке Released
            # совпадают с датой текущего релиза — маркер остался от старого
            # прогона (сингл с той же датой), а не от собственного сингла.
            # Флаг не поднимаем — иначе реестр урежет бронь EP до 1 слота.
            _rel_d = _parse_date(released)
            _line_ds = [_parse_date(seg) for seg in re.split(r"/", _rl)]
            _line_ds = [d for d in _line_ds if d]
            if _rel_d and _line_ds and all(d == _rel_d for d in _line_ds):
                print("  Маркер (Single)/(EP) в файле: дата совпадает с релизом — зеркало, флаг не поднимаю")
            else:
                single_from_file = True

    _sec_date = data.get("second_released") or existing_second or ""
    _d1, _d2 = _parse_date(released), _parse_date(_sec_date)
    if _d2 and (not _d1 or _d2 < _d1):
        year = year_of(_sec_date)

    info = {
        "artist": artist, "title": title, "album": album, "album_tag": album_tag,
        "albumartist": albumartist, "year": year, "released": released,
        "second_released": data.get("second_released") or existing_second,
        "genre": genre, "type": type_display, "track": track, "track_count": track_count,
        "label": data.get("label", ""), "catalog": data.get("catalog") or existing_catalog,
        "composer": composer,
        "single_confirmed": bool(data.get("single_confirmed") or (it_tr or {}).get("single_confirmed") or single_from_file),
        "first_type": data.get("first_type") or (it_tr or {}).get("first_type") or "", "orig_album": data.get("orig_album") or (it_tr or {}).get("orig_album") or "", "orig_track": data.get("orig_track") or (it_tr or {}).get("orig_track") or "", "orig_track_count": data.get("orig_track_count") or (it_tr or {}).get("orig_track_count") or 0,
        "collection_id": str(data.get("collection_id") or (it_tr or {}).get("collectionId") or ""),
    }

    info["comment_dt"] = comment_datetime_for(info, prev_comment=read_comment_dt(path))
    if info["comment_dt"]: print(f"  Комментарий: дата и время релиза {info['comment_dt']}")

    block = build_block(info)
    print("\n--- USLT ---"); print(block); print()
    missing = [f for f, v in (("лейбл", info["label"]), ("каталожник", info["catalog"])) if not v]
    if missing: print(f"  Лейбл/каталожник: не найдены ({', '.join(missing)})")

    if not HAS_MUTAGEN:
        print("  mutagen не установлен"); return

    write_tags(path, info, cover_bytes, keep_cover=keep_cover, cover_mime=cover_mime or "image/jpeg")
    rows = verify_tags(path, info, expected_cover_len, expect_cover=not keep_cover)
    print("\n--- Проверка ---")
    for r in rows: print(r)
    bad = [r for r in rows if r.strip().startswith("X")]
    if bad:
        print(f"Внимание: {len(bad)} расхождений. Файл оставлен в Inbox: {path}")
        return

    if data.get("artist") and data.get("title"):
        cache[key] = {
            "artist": artist, "title": title, "album": album, "albumartist": albumartist,
            "date": year, "released": released, "genre": genre, "cover": cover_url,
            "track": track, "track_count": track_count, "type": rel_type,
            "label": info["label"], "catalog": info["catalog"],
            "second_released": info.get("second_released", ""),
            "single_confirmed": 1 if info.get("single_confirmed") else "",
            "from_ep_ident": 1 if ((it_tr or {}).get("from_ep_ident") or data.get("from_ep_ident")) else "",
            "ep_checked": data.get("ep_checked"),
            "ep_skipped": 1 if data.get("ep_skipped") else "",
            "track_id": (it_tr or {}).get("trackId") or data.get("track_id") or "",
            "collection_id": (it_tr or {}).get("collectionId") or data.get("collection_id") or "",
            "source": source,
            "first_type": info.get("first_type", ""),
            "later_checked": 1 if data.get("later_checked") else "",
            "file_dur": file_dur,
            "artist_id": data.get("artist_id") or "",
        }
        if is_compilation: cache[key]["is_compilation"] = 1
        try: save_json(CACHE_PATH, cache)
        except Exception as e: print(f"  Кэш: ошибка ({e})")

    os.makedirs(DONE_DIR, exist_ok=True)
    dest = os.path.join(DONE_DIR, name)
    move_file(path, dest)
    print(f"Перенесено: {dest}")

import datetime as _dt
LOG_DIR = os.path.join(BASE_DIR, "logs")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
except OSError:
    LOG_DIR = BASE_DIR
_LOG_TS = _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
LOG_PATH = os.path.join(LOG_DIR, f"log_{_LOG_TS}.txt")
IDLE_TIMEOUT = 60
SCAN_INTERVAL = 2
MAX_ATTEMPTS = 3

class _Tee:
    def __init__(self, log_path):
        self.log_path = log_path
        self._fh = None
    def _open(self):
        try:
            if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > 5 * 1024 * 1024:
                os.replace(self.log_path, self.log_path + ".old")
        except Exception:
            pass
        try:
            self._fh = open(self.log_path, "a", encoding="utf-8")
        except Exception:
            self._fh = None
    def write(self, s):
        try: sys.__stdout__.write(s)
        except Exception: pass
        if self._fh is None: self._open()
        if self._fh:
            try:
                self._fh.write(s)
                self._fh.flush()
            except Exception: pass
    def flush(self):
        try: sys.__stdout__.flush()
        except Exception: pass
        if self._fh:
            try: self._fh.flush()
            except Exception: pass

def _fmt_size(n):
    n = int(n)
    if n < 1024: return f"{n} Б"
    for unit in ("КБ", "МБ", "ГБ"):
        n /= 1024.0
        if n < 1024: return f"{n:.1f} {unit}"
    return f"{n:.1f} ГБ"

def _snapshot_dir(d):
    out = {}
    try:
        for f in os.listdir(d):
            p = os.path.join(d, f)
            if os.path.isfile(p):
                try: out[f] = (os.path.getmtime(p), os.path.getsize(p))
                except OSError: pass
    except Exception:
        pass
    return out

def run_once():
    print(f"Папка: {INBOX_DIR}")
    print(f"Обрабатываю файлы из Inbox; {IDLE_TIMEOUT} секунд без новых файлов — итог и завершение.\n")
    start = time.time()
    attempts, warned = {}, {}
    done_before = _snapshot_dir(DONE_DIR)
    nf_before = _snapshot_dir(NOFOUND_DIR)

    def inbox_files():
        try:
            return sorted(f for f in os.listdir(INBOX_DIR) if f.lower().endswith((".mp3", ".flac", ".m4a", ".m4b")))
        except Exception:
            return []

    _DEFER.clear()
    _DEFERRED.clear()
    last_active = time.time()
    while True:
        files = inbox_files()
        for f in list(_DEFER):
            if time.time() >= _DEFER[f]:
                _DEFER.pop(f)
        pending = [f for f in files
                   if attempts.get(f, 0) < MAX_ATTEMPTS and f not in _DEFER]
        if not pending:
            live = [f for f in files if attempts.get(f, 0) < MAX_ATTEMPTS]
            if _DEFER and live and all(f in _DEFER for f in live):
                # Все живые файлы отложены из-за блокировки — ждём кулдаун,
                # не считая это время простоем.
                wake = min(_DEFER.values())
                _tracked_sleep(min(30.0, max(1.0, wake - time.time())))
                continue
            if time.time() - last_active >= IDLE_TIMEOUT:
                break
            _tracked_sleep(SCAN_INTERVAL)
            continue
        last_active = time.time()
        for f in pending:
            p = os.path.join(INBOX_DIR, f)
            try: size1 = os.path.getsize(p)
            except OSError: continue
            _tracked_sleep(0.4)
            try: size2 = os.path.getsize(p)
            except OSError: continue
            if size2 != size1: continue
            attempts[f] = attempts.get(f, 0) + 1
            # №19: снапшот сети/пауз перед файлом — после обработки печатаем дельту
            _req0 = _REQ_TOTAL.get("itunes", 0) + _REQ_TOTAL.get("other", 0) + _bp_req_n()
            _p0 = _PAUSE_TOTAL["sec"]
            try:
                if process_file(p) is True:  # файл отложен — попытку не списываем
                    attempts[f] = max(0, attempts.get(f, 0) - 1)
            except Exception:
                print(f"Ошибка при обработке {f}:")
                traceback.print_exc(file=sys.stdout)
            _d_req = _REQ_TOTAL.get("itunes", 0) + _REQ_TOTAL.get("other", 0) + _bp_req_n() - _req0
            _d_pause = _PAUSE_TOTAL["sec"] - _p0
            if _d_req or _d_pause >= 1.0:
                print(f"    сеть: {_d_req} запр. / пауза {_d_pause:.0f} с")
            try:
                width = shutil.get_terminal_size().columns
            except Exception:
                width = 80
            print("=" * max(width, 60))
            print()
        _tracked_sleep(SCAN_INTERVAL)

    def new_entries(before, after):
        return {n: sz for n, (mt, sz) in after.items() if n not in before or mt >= start}
    new_done = new_entries(done_before, _snapshot_dir(DONE_DIR))
    new_nf = new_entries(nf_before, _snapshot_dir(NOFOUND_DIR))
    size_done = sum(new_done.values())
    size_nf = sum(new_nf.values())
    elapsed = int(time.time() - start)
    print("\n=== Итог ===")
    print(f"Перенесено в Done: {len(new_done)} ({_fmt_size(size_done)})")
    print(f"Перенесено в «Не найдено»: {len(new_nf)} ({_fmt_size(size_nf)})")
    print(f"Общий объём перенесённых файлов: {_fmt_size(size_done + size_nf)}")
    stuck = [f for f in inbox_files() if attempts.get(f, 0) >= MAX_ATTEMPTS]
    if stuck:
        print("Осталось в Inbox (не удалось обработать):")
        for f in stuck: print(f"  - {f}")
    if _DEFERRED:
        print(f"Отложено из-за блокировки iTunes: {len(_DEFERRED)} (останутся в Inbox, вернутся при следующем прогоне)")
        for f, n in _DEFERRED.items():
            print(f"  - {f} (отложок: {n}/{DEFER_MAX_ATTEMPTS})")
    print(f"Время работы: {elapsed // 60}:{elapsed % 60:02d}")
    print(f"    из них паузы: ~{_pause_fmt(_PAUSE_TOTAL['sec'])}")
    # №19: сколько запросов ушло и сколько не ушло благодаря алиасам
    _net_req = _REQ_TOTAL.get("itunes", 0) + _REQ_TOTAL.get("other", 0) + _bp_req_n()
    print(f"Сеть: {_net_req} запр. (iTunes {_REQ_TOTAL.get('itunes', 0)}, Beatport {_bp_req_n()}, прочее {_REQ_TOTAL.get('other', 0)})")
    if _REQ_SAVED["req"]:
        print(f"    Сэкономлено сетью (оценка): ~{_REQ_SAVED['req']} запр. — алиасов {_REQ_SAVED['alias']}, офлайн-пропусков {_REQ_SAVED['lazy']}")
    print("Все треки в Inbox проверены — скрипт завершает работу.")

if __name__ == "__main__":
    try:
        os.makedirs(DONE_DIR, exist_ok=True)
        os.makedirs(NOFOUND_DIR, exist_ok=True)
    except: pass
    sys.stdout = _Tee(LOG_PATH)
    try:
        run_once()
    except KeyboardInterrupt:
        print("\nОстановлено.")
    except Exception:
        print("\n=== СКРИПТ УПАЛ ===")
        traceback.print_exc(file=sys.stdout)
        try: input("\nНажмите Enter, чтобы закрыть окно...")
        except EOFError: pass
