# -*- coding: utf-8 -*-
"""bp_patch.py — Beatport-обогащение для auto_tagger.
v8.15: Правка №23 — дата добирается по id

v8.14: правка №22.2 - pair-чек добирает кандитатов поиском по треку, если в
альбомной выдаче нет более ранней даты

v8.12: правка №22.1 — при промахе pair-чека в лог печатается перечень
кандидатов выдачи с датами: молчаливого «раннего релиза нет» больше нет,
по списку видно, доходит ли поиск до нужного релиза и где отсеивается.

v8.11: правки №19.2/№19.4/№19.5. (1) №19.5 — проверка времени: тегер передаёт
file_dur в bp_enrich_release; _entry_from сверяет длительность совпавшего по
имени трека с файлом (±3 с) — фантомный «History» 2016 с треком другой длины
больше не проходит в пару дат. (2) №19.2 — кандидат раннего релиза в паре дат
обязан нести ВСЕХ артистов файла (_artist_matches_all): чужой одноимённый
сингл отсекается до треклиста. (3) №19.4 — диагностика: в строке «добрал»
видны имя/id/дата релиза-источника, при паре дат — имя и артисты раннего
релиза, отклонённые по артистам кандидаты печатаются в лог.

v8.10: правка №19 — счётчик запросов Beatport (_BP_REQ): каждый вызов _http
инкрементирует счётчик, автотегер читает его для пофайловой статистики
«сеть: N запр. / пауза M с» и итоговой строки «Сеть: X запр.» в итоге прогона.

v8.8: правка №17.2 и №18.2. (1) Полный треклист релиза со всеми страницами
API (_bp_tracklist): старый одиночный запрос api/v4/catalog/tracks/?release_id=
отдаёт первую пачку (10 треков), и треки дальше терялись — на альбоме Sprouted
SubCarbon «No Room (Original Mix)» стоит №15 из 17, матч не находил его,
и каталожник с жанром не писались. Теперь _entry_from и жанр-аудит добирают
все страницы (?page=N) с дедупом по id и потолком 20 страниц. (2) Хинт имени
релиза по метке типа: если в имени альбома файла стоит метка [EP] (например,
«Kinetic Cinema [EP]»), в _search_release_all идёт второй запрос
«артист + „Kinetic Cinema EP"», и кандидат с точным совпадением имени
с хинтом встаёт выше одноимённого сингла — каталожник берётся от EP (ANJ950BD),
а не от сингла (ANJ945BD). Метка [LP] хинт не строит: Beatport не пишет «LP»
в названиях релизов.

v8.7: \u043f\u0440\u0430\u0432\u043a\u0430 \u211615 \u2014 \u043f\u0430\u0442\u0447 \u0441\u0442\u0430\u0432\u0438\u0442 saved_at \u043f\u0440\u0438 \u043a\u0430\u0436\u0434\u043e\u043c \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u0438\u0438 \u0442\u043e\u043a\u0435\u043d\u0430: \u0440\u0430\u043d\u044c\u0448\u0435
_refresh \u043f\u0438\u0441\u0430\u043b \u043e\u0442\u0432\u0435\u0442 API \u0432 bp_token.json \u0431\u0435\u0437 \u043c\u0435\u0442\u043a\u0438 \u0432\u0440\u0435\u043c\u0435\u043d\u0438, \u0438\u0437-\u0437\u0430 \u0447\u0435\u0433\u043e
bp_token.py \u0441\u0447\u0438\u0442\u0430\u043b \u0436\u0438\u0432\u043e\u0439 \u0442\u043e\u043a\u0435\u043d \u043f\u0440\u043e\u0442\u0443\u0445\u0448\u0438\u043c (\u043c\u0438\u043d\u0443\u0441 \u043f\u043e\u0440\u044f\u0434\u043a\u0430 -1797933071 \u0441) \u0438
\u0434\u0435\u043b\u0430\u043b \u043b\u0438\u0448\u043d\u0438\u0439 \u043f\u043e\u043b\u043d\u044b\u0439 \u043f\u0435\u0440\u0435\u043b\u043e\u0433\u0438\u043d. \u041c\u0435\u0442\u043a\u0430 \u0441\u0442\u0430\u0432\u0438\u0442\u0441\u044f \u0432 \u0441\u0430\u043c\u043e\u043c _save_state \u2014 \u043b\u044e\u0431\u043e\u0439
\u043f\u0443\u0442\u044c \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u0438\u044f \u0442\u043e\u043a\u0435\u043d\u0430 \u0442\u0435\u043f\u0435\u0440\u044c \u043a\u043e\u0440\u0440\u0435\u043a\u0442\u0435\u043d.

v8.3: \u043f\u0440\u0430\u0432\u043a\u0430 \u211612 \u2014 \u0437\u0430\u043f\u0440\u043e\u0441\u044b \u043a api.beatport.com \u0438\u0434\u0443\u0442 \u0447\u0435\u0440\u0435\u0437 curl_cffi
(TLS-\u043e\u0442\u043f\u0435\u0447\u0430\u0442\u043e\u043a Chrome): Cloudflare \u0441 2026 \u0433\u043e\u0434\u0430 \u043e\u0442\u0441\u0435\u043a\u0430\u0435\u0442 \u0433\u043e\u043b\u044b\u0439 urllib.
\u0415\u0441\u043b\u0438 curl_cffi \u043d\u0435 \u0443\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d, \u043f\u0430\u0442\u0447 \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442 \u043f\u043e-\u0441\u0442\u0430\u0440\u043e\u043c\u0443 \u0447\u0435\u0440\u0435\u0437 urllib,
\u043d\u0438\u0447\u0435\u0433\u043e \u043d\u0435 \u043b\u043e\u043c\u0430\u044f. \u041f\u0430\u0443\u0437\u0430 GAP \u0438 \u043b\u043e\u0433\u0438\u043a\u0430 \u0442\u043e\u043a\u0435\u043d\u0430 \u043d\u0435 \u0438\u0437\u043c\u0435\u043d\u0438\u043b\u0438\u0441\u044c.

v8.6: \u043f\u0440\u0430\u0432\u043a\u0430 \u211614 \u2014 \u0430\u043b\u044c\u0431\u043e\u043c\u043d\u044b\u0439 \u0440\u0435\u0436\u0438\u043c \u0443\u0436\u0435\u0441\u0442\u043e\u0447\u0451\u043d. \u041a\u0430\u0436\u0434\u044b\u0439 \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442 \u043f\u043e\u0438\u0441\u043a\u0430
\u00ab\u0430\u0440\u0442\u0438\u0441\u0442 + \u0430\u043b\u044c\u0431\u043e\u043c\u00bb \u043e\u0431\u044f\u0437\u0430\u043d \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c \u0442\u0440\u0435\u043a \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u043e\u043c (\u0434\u043e \u0442\u0440\u0451\u0445 \u043f\u0440\u043e\u0432\u0435\u0440\u043e\u043a
\u0437\u0430 \u0444\u0430\u0439\u043b), \u0438\u043d\u0430\u0447\u0435 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a/\u0436\u0430\u043d\u0440 \u043d\u0435 \u043f\u0438\u0448\u0443\u0442\u0441\u044f \u0438 \u0441\u0442\u0430\u0432\u0438\u0442\u0441\u044f \u043e\u0442\u0440\u0438\u0446\u0430\u0442\u0435\u043b\u044c\u043d\u044b\u0439
\u043a\u0435\u0448 \u043d\u0430 7 \u0434\u043d\u0435\u0439. \u0418\u0437 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043d\u043d\u044b\u0445 \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u043e\u0432 \u0441\u043e\u0431\u0438\u0440\u0430\u0435\u0442\u0441\u044f \u043f\u0430\u0440\u0430 \u0434\u0430\u0442:
\u0431\u043e\u043b\u0435\u0435 \u0440\u0430\u043d\u043d\u0438\u0439 \u0440\u0435\u043b\u0438\u0437 \u0441 \u0442\u0435\u043c \u0436\u0435 \u0442\u0440\u0435\u043a\u043e\u043c \u0434\u0430\u0451\u0442 \u043f\u0435\u0440\u0432\u0443\u044e \u0434\u0430\u0442\u0443 \u0438 \u0442\u0438\u043f (Single/EP),
\u0440\u0435\u043b\u0438\u0437 \u0438\u0437 \u0444\u0430\u0439\u043b\u0430 \u2014 \u0432\u0442\u043e\u0440\u0443\u044e; \u043f\u0430\u0440\u0430 \u043f\u0438\u0448\u0435\u0442\u0441\u044f \u0432 data \u0438 \u0432 \u043a\u0435\u0448, \u0442\u0435\u0433\u0435\u0440 \u043f\u043e\u0434\u0445\u0432\u0430\u0442\u044b\u0432\u0430\u0435\u0442
\u0435\u0451 \u043d\u0430\u043f\u0440\u044f\u043c\u0443\u044e. \u0415\u0441\u043b\u0438 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u043f\u043e\u043b\u0443\u0447\u0438\u0442\u044c \u043d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c, \u0430 \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0430 \u0440\u0435\u043b\u0438\u0437\u0430 \u0435\u0441\u0442\u044c \u2014
\u0440\u0435\u043b\u0438\u0437 \u043f\u0440\u0438\u043d\u0438\u043c\u0430\u0435\u0442\u0441\u044f \u0441 \u043f\u0440\u0435\u0434\u0443\u043f\u0440\u0435\u0436\u0434\u0435\u043d\u0438\u0435\u043c, \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0442\u0440\u0435\u043a\u0430 \u043f\u0440\u043e\u043f\u0443\u0441\u043a\u0430\u0435\u0442\u0441\u044f.
\u041f\u0430\u0440\u0430 \u0438\u0449\u0435\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e \u0441\u0440\u0435\u0434\u0438 \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u043e\u0432 \u0442\u043e\u0433\u043e \u0436\u0435 \u043f\u043e\u0438\u0441\u043a\u0430: \u0435\u0441\u043b\u0438 \u0440\u0430\u043d\u043d\u0438\u0439 \u0441\u0438\u043d\u0433\u043b
\u043d\u0430\u0437\u0432\u0430\u043d \u0438\u043d\u0430\u0447\u0435, \u0447\u0435\u043c \u0430\u043b\u044c\u0431\u043e\u043c, \u043f\u0430\u0440\u0443 \u0434\u043e\u0431\u0438\u0440\u0430\u0435\u0442 \u043a\u0430\u0442\u0430\u043b\u043e\u0433 \u0430\u0440\u0442\u0438\u0441\u0442\u0430 \u0432 \u0442\u0435\u0433\u0435\u0440\u0435.

bp_enrich_release(data, artist, album, title) \u0434\u043e\u0431\u0438\u0440\u0430\u0435\u0442 \u0432 data \u0442\u043e, \u0447\u0435\u0433\u043e
\u043d\u0435 \u0445\u0432\u0430\u0442\u0430\u0435\u0442: \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a, \u043b\u0435\u0439\u0431\u043b, \u0434\u0430\u0442\u0443 \u0440\u0435\u043b\u0438\u0437\u0430 \u0438 \u0436\u0430\u043d\u0440 \u0438\u0437 Beatport API (v4).

\u041f\u0440\u0438\u043e\u0440\u0438\u0442\u0435\u0442\u044b:
  - \u0436\u0430\u043d\u0440: Beatport \u043f\u0435\u0440\u0435\u0431\u0438\u0432\u0430\u0435\u0442 \u041b\u042e\u0411\u041e\u0419 \u0436\u0430\u043d\u0440 \u0432 \u0444\u0430\u0439\u043b\u0435, \u0435\u0441\u043b\u0438 \u0440\u0435\u043b\u0438\u0437 \u043d\u0430\u0439\u0434\u0435\u043d
    (iTunes \u043b\u044e\u0431\u0438\u0442 \u0432\u043f\u0438\u0441\u044b\u0432\u0430\u0442\u044c \u00abElectronic\u00bb/\u00abDance\u00bb \u2014 \u0438 \u043d\u0435 \u0442\u043e\u043b\u044c\u043a\u043e \u0438\u0445);
  - \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a, \u043b\u0435\u0439\u0431\u043b, \u0434\u0430\u0442\u0430: \u0437\u0430\u043f\u043e\u043b\u043d\u044f\u044e\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438 \u043f\u043e\u043b\u0435 \u043f\u0443\u0441\u0442\u043e\u0435.

v8.1: \u043f\u0440\u0430\u0432\u043a\u0430 \u211611 \u2014 \u0436\u0430\u043d\u0440-\u0430\u0443\u0434\u0438\u0442. \u0410\u043b\u044c\u0431\u043e\u043c\u043d\u044b\u0439 \u0440\u0435\u0436\u0438\u043c \u0441\u043e \u0441\u0432\u0435\u0436\u0435\u0439 \u0437\u0430\u043f\u0438\u0441\u044c\u044e \u043a\u0435\u0448\u0430
\u0431\u043e\u043b\u044c\u0448\u0435 \u043d\u0435 \u043c\u043e\u043b\u0447\u0438\u0442 \u0441 \u0447\u0443\u0436\u0438\u043c \u0436\u0430\u043d\u0440\u043e\u043c: \u043f\u0440\u0438 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u0435 (\u0438\u043b\u0438 rid) \u0432 \u043a\u0435\u0448-\u0437\u0430\u043f\u0438\u0441\u0438
\u043f\u0430\u0442\u0447 \u043e\u0434\u0438\u043d \u0440\u0430\u0437 \u0437\u0430 AUDIT_TTL (30 \u0434\u043d\u0435\u0439) \u0437\u0430\u0431\u0438\u0440\u0430\u0435\u0442 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u0440\u0435\u043b\u0438\u0437\u0430 \u0438\u0437 API
(\u0438\u043b\u0438 \u0436\u0430\u043d\u0440\u044b \u0438\u0437 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0445 \u0441\u0442\u0440\u0430\u043d\u0438\u0446 track*.html, \u0435\u0441\u043b\u0438 \u0442\u043e\u043a\u0435\u043d\u0430 \u043d\u0435\u0442) \u0438
\u0441\u0432\u0435\u0440\u044f\u0435\u0442 \u0436\u0430\u043d\u0440 \u0444\u0430\u0439\u043b\u0430 \u0441 \u0436\u0430\u043d\u0440\u043e\u043c \u043a\u043e\u043d\u043a\u0440\u0435\u0442\u043d\u043e\u0433\u043e \u0442\u0440\u0435\u043a\u0430 \u2014 \u043f\u043e \u043a\u0430\u043d\u043e\u043d\u0443 \u0438\u043c\u0435\u043d\u0438, \u0441
\u0443\u0447\u0451\u0442\u043e\u043c \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u0430. \u0420\u0430\u0441\u0445\u043e\u0436\u0434\u0435\u043d\u0438\u0435 \u2014 \u00abBeatport: \u0436\u0430\u043d\u0440 \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u0435\u043d \u043f\u043e \u0442\u0440\u0435\u043a\u0443:
X \u2192 Y\u00bb, \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u0435\u043d\u0438\u0435 \u043f\u0438\u0448\u0435\u0442\u0441\u044f \u0438 \u0432 data, \u0438 \u0432 \u0437\u0430\u043f\u0438\u0441\u044c \u0430\u043b\u044c\u0431\u043e\u043c\u043d\u043e\u0433\u043e \u043a\u0435\u0448\u0430.
\u0421\u043e\u0432\u043f\u0430\u043b\u043e \u2014 \u0442\u0438\u0448\u0438\u043d\u0430. \u0422\u0430\u043a iTunes-\u0436\u0430\u043d\u0440 \u00abDrum & Bass\u00bb \u0443 \u0442\u0440\u0435\u043a\u043e\u0432 1 \u0438 4
\u00abRogue Status / Shadow People\u00bb \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u043d\u0430 Dubstep \u0434\u0430\u0436\u0435 \u0431\u0435\u0437
\u043f\u0435\u0440\u0435\u0433\u043e\u043d\u043a\u0438 \u043a\u0435\u0448\u0430.

v8.0: \u043f\u0440\u0430\u0432\u043a\u0430 \u211610 \u2014 API v4 \u0441 \u0442\u043e\u043a\u0435\u043d\u043e\u043c \u0441\u0442\u0430\u043b \u043f\u0435\u0440\u0432\u044b\u043c \u0438\u0441\u0442\u043e\u0447\u043d\u0438\u043a\u043e\u043c. \u0416\u0438\u0432\u043e\u0439 \u043f\u0440\u043e\u0433\u043e\u043d
bp_test.py \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u043b: \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u0440\u0435\u043b\u0438\u0437\u0430 (api/v4/catalog/tracks/?release_id=)
\u043e\u0442\u0434\u0430\u0451\u0442 \u0434\u043b\u044f \u043a\u0430\u0436\u0434\u043e\u0433\u043e \u0442\u0440\u0435\u043a\u0430 name + mix_name, genre, catalog_number, remixers
\u0438 length \u2014 \u0440\u0435\u043c\u0438\u043a\u0441\u044b \u0441\u043c\u044d\u0442\u0447\u0438\u0432\u0430\u044e\u0442\u0441\u044f \u043f\u0440\u044f\u043c\u043e \u043f\u043e \u0441\u0435\u0442\u0438, \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b \u0431\u043e\u043b\u044c\u0448\u0435
\u043d\u0435 \u043d\u0443\u0436\u043d\u044b \u0432 \u0448\u0442\u0430\u0442\u043d\u043e\u043c \u0440\u0435\u0436\u0438\u043c\u0435. \u0416\u0430\u043d\u0440 \u0431\u0435\u0440\u0451\u0442\u0441\u044f \u043f\u043e-\u0442\u0440\u0435\u043a\u043e\u0432\u043e, \u043a\u0430\u043a \u043d\u0430 \u0441\u0430\u0439\u0442\u0435
(\u0443 \u00abRogue Status / Shadow People\u00bb \u0442\u0440\u0438 \u0442\u0440\u0435\u043a\u0430 Dubstep \u0438 \u043e\u0434\u0438\u043d Drum & Bass \u2014
iTunes \u0432\u0435\u0448\u0430\u043b\u0430 \u0432\u0441\u0435\u043c Dubstep, \u0430 \u0443 xKore-\u0440\u0435\u043c\u0438\u043a\u0441\u0430 \u043d\u0430 \u0441\u0430\u043c\u043e\u043c \u0434\u0435\u043b\u0435 Drum & Bass).
\u041f\u043e\u0440\u044f\u0434\u043e\u043a \u0438\u0441\u0442\u043e\u0447\u043d\u0438\u043a\u043e\u0432: \u0441\u0435\u0442\u044c (API) \u2192 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b track*.html /
release.html (\u0444\u043e\u043b\u0431\u044d\u043a, \u043a\u043e\u0433\u0434\u0430 \u0442\u043e\u043a\u0435\u043d\u0430 \u043d\u0435\u0442 \u0438\u043b\u0438 \u0441\u0435\u0442\u044c \u043d\u0435 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u043b\u0430 \u0442\u0440\u0435\u043a) \u2192 \u043a\u0435\u0448.
\u0422\u043e\u043a\u0435\u043d \u0438\u0449\u0435\u0442\u0441\u044f \u0440\u044f\u0434\u043e\u043c \u0441\u043e \u0441\u043a\u0440\u0438\u043f\u0442\u043e\u043c (bp_token.json \u0432 \u043f\u0430\u043f\u043a\u0435 \u043f\u0430\u0442\u0447\u0430), \u0437\u0430\u0442\u0435\u043c \u0432
cache/ \u0438 \u043f\u043e \u0441\u0442\u0430\u0440\u043e\u043c\u0443 \u043f\u0443\u0442\u0438 E:\beatport. \u041f\u0440\u043e\u0442\u0443\u0445\u0448\u0438\u0439 \u0442\u043e\u043a\u0435\u043d \u043f\u0430\u0442\u0447 \u043e\u0431\u043d\u043e\u0432\u043b\u044f\u0435\u0442 \u0441\u0430\u043c;
\u0435\u0441\u043b\u0438 \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435 \u043d\u0435 \u043f\u0440\u043e\u0448\u043b\u043e \u2014 \u043f\u0440\u043e\u0433\u043e\u043d\u0438 bp_token.py \u0440\u044f\u0434\u043e\u043c \u0441\u043e \u0441\u043a\u0440\u0438\u043f\u0442\u043e\u043c.
\u041a\u043b\u044e\u0447 \u0442\u0440\u0435\u043a-\u043a\u0435\u0448\u0430 \u043f\u043e\u0434\u043d\u044f\u0442 \u0434\u043e @track5: \u2014 \u0437\u0430\u043f\u0438\u0441\u0438 @track4 \u0441 \u0436\u0430\u043d\u0440\u043e\u043c, \u0432\u0437\u044f\u0442\u044b\u043c \u0438\u0437
iTunes-\u043a\u0435\u0448\u0430 (Drum & Bass \u0443 \u0442\u0440\u0435\u043a\u043e\u0432 1 \u0438 4 \u00abRogue Status / Shadow People\u00bb),
\u0431\u043e\u043b\u044c\u0448\u0435 \u043d\u0435 \u043e\u0442\u0434\u0430\u044e\u0442\u0441\u044f \u043a\u0430\u043a \u0443\u0441\u043f\u0435\u0445: \u0436\u0430\u043d\u0440 \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0440\u0430\u0448\u0438\u0432\u0430\u0435\u0442\u0441\u044f \u0438 \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u044f\u0435\u0442\u0441\u044f.

\u0418\u0441\u0442\u043e\u0440\u0438\u044f \u043f\u0440\u0435\u0436\u043d\u0438\u0445 \u043f\u0440\u0430\u0432\u043e\u043a:
v7.1 (\u21169) \u2014 \u0437\u0430\u043f\u0438\u0441\u0438 \u043a\u0435\u0448\u0430 \u0441 \u043f\u0443\u0441\u0442\u044b\u043c \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u043e\u043c \u043f\u0440\u0438 \u043d\u0443\u0436\u043d\u043e\u043c \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u0435
  \u0441\u0447\u0438\u0442\u0430\u044e\u0442\u0441\u044f \u043d\u0435\u0437\u0430\u0432\u0435\u0440\u0448\u0451\u043d\u043d\u044b\u043c\u0438 \u0438 \u0434\u043e\u0431\u0438\u0440\u0430\u044e\u0442\u0441\u044f \u043f\u043e\u0432\u0442\u043e\u0440\u043d\u043e; \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u044b\u0439 \u0444\u043e\u043b\u0431\u044d\u043a \u043d\u0430
  \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b \u0442\u0440\u0435\u043a\u0430/\u0440\u0435\u043b\u0438\u0437\u0430, \u043a\u043e\u0433\u0434\u0430 \u0441\u0435\u0442\u044c \u043d\u0435 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u043b\u0430 \u0442\u0440\u0435\u043a.
v6.8 (\u21168) \u2014 \u043a\u0430\u043d\u043e\u043d \u043c\u0430\u0442\u0447\u0438\u043d\u0433\u0430 \u0440\u0435\u043c\u0438\u043a\u0441-\u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0439: \u0444\u0438\u0442 \u0432\u044b\u043a\u0438\u0434\u044b\u0432\u0430\u0435\u0442\u0441\u044f \u0433\u0434\u0435 \u0431\u044b \u043e\u043d
  \u043d\u0438 \u0441\u0442\u043e\u044f\u043b, \u0441\u043a\u043e\u0431\u043a\u0438 \u0440\u0435\u043c\u0438\u043a\u0441\u0430 \u043f\u0440\u0438\u0432\u043e\u0434\u044f\u0442\u0441\u044f \u043a \u043e\u0434\u043d\u043e\u043c\u0443 \u0432\u0438\u0434\u0443, \u0440\u0435\u0433\u0438\u0441\u0442\u0440 \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u0430
  \u043d\u0435 \u0432\u0430\u0436\u0435\u043d; \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440 \u043e\u0431\u044f\u0437\u0430\u043d \u0441\u043e\u0432\u043f\u0430\u0441\u0442\u044c \u0442\u043e\u0447\u043d\u043e. hint_album \u043f\u0440\u043e\u0432\u0435\u0440\u044f\u0435\u0442\u0441\u044f
  \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u043e\u043c \u0440\u0435\u043b\u0438\u0437\u0430; title_alt \u2014 \u0437\u0430\u043f\u0430\u0441\u043d\u043e\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0438\u0437 \u0442\u0435\u0433\u0430 \u0444\u0430\u0439\u043b\u0430.
v6.7 (\u21167) \u2014 \u0444\u043e\u043b\u0431\u044d\u043a \u043f\u043e \u0442\u0440\u0435\u043a\u0443, \u043a\u043e\u0433\u0434\u0430 \u0430\u043b\u044c\u0431\u043e\u043c \u043f\u0443\u0441\u0442: \u0441\u043d\u0430\u0447\u0430\u043b\u0430 \u0440\u0435\u043b\u0438\u0437\u044b \u043f\u043e
  \u00ab\u0430\u0440\u0442\u0438\u0441\u0442 + \u0442\u0440\u0435\u043a\u00bb, \u0437\u0430\u0442\u0435\u043c \u0442\u0440\u0435\u043a\u0438 \u0438\u0437 \u043f\u043e\u0438\u0441\u043a\u043e\u0432\u043e\u0439 \u0432\u044b\u0434\u0430\u0447\u0438; \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043f\u0438\u0448\u0435\u0442\u0441\u044f
  \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438 \u0442\u0440\u0435\u043a \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u043b\u0441\u044f \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435.

\u0421\u0431\u043e\u0440\u043d\u0438\u043a\u0438 (strict): \u0435\u0441\u043b\u0438 \u043f\u0430\u0440\u0430 \u00ab\u0430\u0440\u0442\u0438\u0441\u0442 + \u0430\u043b\u044c\u0431\u043e\u043c\u00bb \u043d\u0435 \u043d\u0430\u0448\u043b\u0430\u0441\u044c, \u0438\u0434\u0451\u0442 \u0432\u0442\u043e\u0440\u043e\u0439
\u0437\u0430\u043f\u0440\u043e\u0441 \u043f\u043e \u043e\u0434\u043d\u043e\u043c\u0443 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044e \u0430\u043b\u044c\u0431\u043e\u043c\u0430; \u0440\u0435\u043b\u0438\u0437 \u0431\u0435\u0440\u0451\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e \u043f\u0440\u0438 \u0442\u043e\u0447\u043d\u043e\u043c
\u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0438 \u0438\u043c\u0435\u043d\u0438 (\u043f\u0440\u0438\u043e\u0440\u0438\u0442\u0435\u0442 \u0443 Various Artists, \u0437\u0430\u0442\u0435\u043c \u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0435 \u0434\u0430\u0442\u044b),
\u0430 \u0436\u0430\u043d\u0440 \u2014 \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438 \u0442\u0432\u043e\u0439 \u0442\u0440\u0435\u043a \u043d\u0430\u0448\u0451\u043b\u0441\u044f \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435 \u043f\u043e \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044e. \u0415\u0441\u043b\u0438
\u0442\u0440\u0435\u043a \u043d\u0435 \u043d\u0430\u0448\u0451\u043b\u0441\u044f, \u043d\u043e \u0412\u0421\u0415 \u0442\u0440\u0435\u043a\u0438 \u0441\u0431\u043e\u0440\u043d\u0438\u043a\u0430 \u043d\u0435\u0441\u0443\u0442 \u043e\u0434\u0438\u043d \u0438 \u0442\u043e\u0442 \u0436\u0435 \u0436\u0430\u043d\u0440 \u2014
\u043f\u0438\u0448\u0435\u0442\u0441\u044f \u043e\u043d. \u0418\u043d\u0430\u0447\u0435 \u0436\u0430\u043d\u0440 \u043e\u0441\u0442\u0430\u0451\u0442\u0441\u044f \u043a\u0430\u043a \u0431\u044b\u043b, \u0430 \u0432 \u043b\u043e\u0433\u0435 \u043f\u0435\u0447\u0430\u0442\u0430\u0435\u0442\u0441\u044f \u043f\u0440\u0438\u0447\u0438\u043d\u0430:
\u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u043d\u0435 \u043f\u043e\u043b\u0443\u0447\u0435\u043d / \u0442\u0440\u0435\u043a \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d (\u0441 \u0431\u043b\u0438\u0436\u0430\u0439\u0448\u0438\u043c \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u043e\u043c) / \u0443 \u0442\u0440\u0435\u043a\u0430
\u043d\u0435\u0442 \u0436\u0430\u043d\u0440\u0430. \u0417\u0430\u043f\u0438\u0441\u044c \u043a\u0435\u0448\u0430 \u0431\u0435\u0437 \u0436\u0430\u043d\u0440\u0430 \u043d\u0435 \u0431\u043b\u043e\u043a\u0438\u0440\u0443\u0435\u0442 \u043f\u043e\u0432\u0442\u043e\u0440\u044b: \u0436\u0430\u043d\u0440 \u043f\u0440\u043e\u0431\u0443\u0435\u0442\u0441\u044f
\u0441\u043d\u043e\u0432\u0430 \u043d\u0435 \u0447\u0430\u0449\u0435 \u0440\u0430\u0437\u0430 \u0432 6 \u0447\u0430\u0441\u043e\u0432.

\u041d\u0435\u0442 \u0442\u043e\u043a\u0435\u043d\u0430 \u2014 \u0432 \u0430\u043b\u044c\u0431\u043e\u043c\u043d\u043e\u043c \u0440\u0435\u0436\u0438\u043c\u0435 \u043c\u043e\u0434\u0443\u043b\u044c \u043c\u043e\u043b\u0447\u0430 \u043f\u0440\u043e\u043f\u0443\u0441\u043a\u0430\u0435\u0442 \u0444\u0430\u0439\u043b\u044b (\u043e\u0434\u043d\u0430
\u0441\u0442\u0440\u043e\u0447\u043a\u0430 \u0437\u0430 \u043f\u0440\u043e\u0433\u043e\u043d), \u0432 \u0442\u0440\u0435\u043a-\u0440\u0435\u0436\u0438\u043c\u0435 \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442 \u043f\u043e \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u043c \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430\u043c.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from html import unescape as _unescape

# --- v8.3: transport s TLS-otpechatkom brauzera -----------------------------
try:
    from curl_cffi import requests as _cc
    _SESS = _cc.Session(impersonate="chrome")
    print("  Beatport: curl_cffi \u0430\u043a\u0442\u0438\u0432\u0435\u043d (TLS-\u043e\u0442\u043f\u0435\u0447\u0430\u0442\u043e\u043a Chrome)")
except Exception:
    _SESS = None   # curl_cffi ne ustanovlen - rabotaem po-staromu cherez urllib

# --- v8.10: счётчик запросов для статистики автотегера (правка №19) ---------
_BP_REQ = {"n": 0}


def _http(url, method="GET", data=None, headers=None, timeout=15):
    _BP_REQ["n"] += 1  # v8.10: каждый сетевой вызов — в счётчик статистики №19
    """GET/POST \u0441 TLS-\u043e\u0442\u043f\u0435\u0447\u0430\u0442\u043a\u043e\u043c \u0431\u0440\u0430\u0443\u0437\u0435\u0440\u0430, \u0435\u0441\u043b\u0438 \u0435\u0441\u0442\u044c curl_cffi, \u0438\u043d\u0430\u0447\u0435 urllib.

    \u0412\u043e\u0437\u0432\u0440\u0430\u0449\u0430\u0435\u0442 (\u043a\u043e\u0434_\u043e\u0442\u0432\u0435\u0442\u0430_\u0438\u043b\u0438_None, \u0442\u0435\u043a\u0441\u0442_\u043e\u0442\u0432\u0435\u0442\u0430)."""
    headers = dict(headers) if headers else {"User-Agent": UA}
    if _SESS is not None:
        try:
            r = (_SESS.post if method == "POST" else _SESS.get)(
                url, data=data, headers=headers, timeout=timeout)
            return r.status_code, r.text
        except Exception:
            return None, ""
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return getattr(resp, "status", 200), resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return None, ""
# --------------------------------------------------------------------------

_BASE = os.path.dirname(os.path.abspath(__file__))
_CACHE_DIR = os.path.join(_BASE, "cache")
try:
    os.makedirs(_CACHE_DIR, exist_ok=True)
except OSError:
    _CACHE_DIR = _BASE

TOKEN_CANDIDATES = [
    os.path.join(_BASE, "bp_token.json"),      # v8.0: token zhivet ryadom s patchem
    os.path.join(_CACHE_DIR, "bp_token.json"),
    r"E:\beatport\bp_token.json",             # staroe raspolozhenie - na vsyakiy sluchay
]
CACHE_PATH = os.path.join(_CACHE_DIR, "bp_cache2.json")   # v2: staryy bp_cache.json ignoriruetsya
CACHE_TTL = 30 * 24 * 3600   # naydennyy reliz keshiruetsya na 30 dney
MISS_TTL = 7 * 24 * 3600     # "reliz ne nayden" - na 7 dney
GENRE_RETRY = 6 * 3600       # zapis bez zhanra: probuem snova ne chasche raza v 6 chasov
AUDIT_TTL = 30 * 24 * 3600   # v8.1: zhanr-audit - treklist reliza perechityvaetsya raz v 30 dney
AUDIT_PATH = os.path.join(_CACHE_DIR, "bp_audit.json")
_AUDIT_GENRE = {"g": ""}     # v8.1: zhanr, ispravlennyy auditom v tekuschem vyzove
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
GAP = 1.5                    # minimalnaya pauza mezhdu zaprosami k Beatport, s

_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]

_STATE = None
_TOKEN_PATH = None
_LAST_REQ = {"t": 0.0}
_NO_TOKEN_SAY = {"ts": 0.0}


def _load_state():
    global _STATE, _TOKEN_PATH
    if _STATE is not None:
        return _STATE
    for path in TOKEN_CANDIDATES:
        if path and os.path.exists(path):
            try:
                st = json.load(open(path, encoding="utf-8"))
            except Exception:
                continue
            if isinstance(st, dict) and st.get("access_token"):
                _STATE, _TOKEN_PATH = st, path
                return st
    now = time.time()
    if now - _NO_TOKEN_SAY["ts"] > 3600:
        _NO_TOKEN_SAY["ts"] = now
        print("  Beatport: bp_token.json \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d \u2014 \u043e\u0431\u043e\u0433\u0430\u0449\u0435\u043d\u0438\u0435 \u043f\u0440\u043e\u043f\u0443\u0441\u043a\u0430\u0435\u0442\u0441\u044f")
    return None


def _save_state():
    try:
        if isinstance(_STATE, dict):
            _STATE["saved_at"] = int(time.time())   # v8.7: metka vremeni pri kazhdom sohranenii
        json.dump(_STATE, open(_TOKEN_PATH, "w", encoding="utf-8"), indent=2)
    except OSError:
        pass


def _wait():
    d = time.time() - _LAST_REQ["t"]
    if 0 <= d < GAP:
        time.sleep(GAP - d)
    _LAST_REQ["t"] = time.time()


def _refresh(st):
    global _STATE
    print("  Beatport: \u0442\u043e\u043a\u0435\u043d \u043f\u0440\u043e\u0442\u0443\u0445 \u2014 \u043e\u0431\u043d\u043e\u0432\u043b\u044f\u044e...")
    body = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": st.get("refresh_token") or "",
        "client_id": st.get("client_id") or ""}).encode()
    code, raw = _http(
        "https://api.beatport.com/v4/auth/o/token/", "POST", body,
        headers={"User-Agent": UA,
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        fresh = json.loads(raw) if raw else {}
    except Exception:
        fresh = {}
    if not isinstance(fresh, dict) or not fresh.get("access_token"):
        why = f"({code}) " if code not in (200, None) else ""
        print(f"  Beatport: \u043e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u0438\u0435 \u0442\u043e\u043a\u0435\u043d\u0430 \u043d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c {why}\u2014 \u043f\u0440\u043e\u0433\u043e\u043d\u0438 bp_token.py")
        return False
    fresh["client_id"] = st.get("client_id", "")
    _STATE = fresh
    _save_state()
    return True


def _call(url):
    st = _load_state()
    if not st:
        return None
    for attempt in (0, 1):
        _wait()
        code, raw = _http(url, headers={
            "User-Agent": UA, "Accept": "application/json",
            "Authorization": "Bearer " + st["access_token"]})
        if code == 401 and attempt == 0 and st.get("refresh_token") and st.get("client_id"):
            if not _refresh(st):
                return None
            st = _STATE
            continue
        if code != 200:
            return None
        try:
            parsed = json.loads(raw)
        except Exception:
            return None
        # pri limitah i sboyah API mozhet vernut stroku ili chislo - eto ne dannye
        if not isinstance(parsed, (dict, list)):
            return None
        return parsed
    return None


# -------------------------------------------------- normalizaciya i matching

def _norm(s):
    if not isinstance(s, str):
        s = str(s) if s else ""
    s = s.lower().replace("_", " ")
    s = re.sub(r"[^\w\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_album(a):
    if not isinstance(a, str):
        a = str(a) if a else ""
    a = a.strip()
    a = re.sub(r"\s*[\(\[]\s*(?:single|ep|lp|album|compilation)\s*[\)\]]\s*$", "", a, flags=re.I)
    return a.strip()


def _artist_parts(s):
    if not isinstance(s, str):
        s = str(s) if s else ""
    s = re.sub(r"\s*(?:feat\.?|ft\.?|featuring|vs\.?|w/|with)\s+", " ; ", s, flags=re.I)
    return [p.strip(" ;,/&-") for p in re.split(r"\s*[;&/,]\s*", s) if p.strip(" ;,/&-")]


def _match_rel(name, album):
    a, b = _norm(name), _norm(album)
    if not a or not b:
        return None
    if a == b:
        return 1
    if (a in b or b in a) and min(len(a), len(b)) >= 3:
        return 2
    if SequenceMatcher(None, a, b).ratio() >= 0.88:
        return 3
    return None


FEAT_BRACKET_RE = re.compile(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring)\b[^\)\]]*[\)\]]", re.I)
FEAT_INLINE_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\b.*$", re.I)
REMIX_BRACKET_RE = re.compile(
    r"[\(\[]\s*([^()\[\]]*?\b(?:remix(?:es)?|remixed|rework(?:ed)?|flip|bootleg|vip|dub)\b[^()\[\]]*?)\s*[\)\]]", re.I)
_REMIX_WORD_RE = re.compile(
    r"\b(?:original|extended|club|album|instrumental|main|short|radio|mix|mixes|"
    r"remix(?:es)?|remixed|rework(?:ed)?|flip|bootleg|vip|dub|edit|edits|version|versions)\b", re.I)


def _canon_track(s):
    """\u041a\u0430\u043d\u043e\u043d \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044f \u0442\u0440\u0435\u043a\u0430: (\u0431\u0430\u0437\u0430, \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440, \u0440\u0435\u043c\u0438\u043a\u0441-\u0444\u043b\u0430\u0433). \u0424\u0438\u0442 \u0432\u044b\u043a\u0438\u0434\u044b\u0432\u0430\u0435\u0442\u0441\u044f,
    \u0433\u0434\u0435 \u0431\u044b \u043e\u043d \u043d\u0438 \u0441\u0442\u043e\u044f\u043b; \u0440\u0435\u043c\u0438\u043a\u0441-\u0441\u043a\u043e\u0431\u043a\u0430 \u0432\u044b\u043d\u043e\u0441\u0438\u0442\u0441\u044f \u0432 \u00ab\u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u00bb; \u0441\u043a\u043e\u0431\u043a\u0438 \u0438 \u0440\u0435\u0433\u0438\u0441\u0442\u0440
    \u043d\u0435 \u0438\u043c\u0435\u044e\u0442 \u0437\u043d\u0430\u0447\u0435\u043d\u0438\u044f: \u00abX (feat. A) [Bar9 Remix]\u00bb \u2261 \u00abX Ft. A (BAR9 Remix)\u00bb."""
    if not isinstance(s, str):
        s = str(s) if s else ""
    remixer, remixed = "", False
    m = REMIX_BRACKET_RE.search(s)
    if m:
        remixed = True
        remixer = _norm(_REMIX_WORD_RE.sub(" ", m.group(1)))
        remixer = re.sub(r"\s+", " ", remixer).strip()
        s = s[:m.start()] + " " + s[m.end():]
    s = FEAT_BRACKET_RE.sub(" ", s)
    s = FEAT_INLINE_RE.sub(" ", s)
    return _norm(s), remixer, remixed


def _track_full_parts(tr):
    """\u041f\u043e\u043b\u043d\u043e\u0435 \u0438\u043c\u044f \u0442\u0440\u0435\u043a\u0430 \u0438\u0437 \u043b\u044e\u0431\u043e\u0439 \u0441\u0442\u0440\u0443\u043a\u0442\u0443\u0440\u044b: API (name/mixName) \u0438\u043b\u0438 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430
    (track_name/mix_name). \u041c\u0438\u043a\u0441 \u0434\u043e\u0431\u0430\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u0441\u043a\u043e\u0431\u043a\u043e\u0439, \u043a\u0440\u043e\u043c\u0435 \u00abOriginal Mix\u00bb
    \u0438 \u043f\u0443\u0441\u0442\u043e\u0433\u043e. \u0415\u0441\u043b\u0438 \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u0430 \u043d\u0435\u0442 \u0432 \u0438\u043c\u0435\u043d\u0438, \u043d\u043e \u043e\u043d \u0435\u0441\u0442\u044c \u0432 artists (type=Remixer),
    \u043f\u043e\u0434\u0441\u0442\u0430\u0432\u043b\u044f\u0435\u043c \u0438 \u0435\u0433\u043e \u2014 \u0447\u0442\u043e\u0431\u044b \u043c\u0430\u0442\u0447 \u043d\u0435 \u0442\u0435\u0440\u044f\u043b \u0440\u0435\u043c\u0438\u043a\u0441-\u0447\u0430\u0441\u0442\u044c."""
    if not isinstance(tr, dict):
        return ""
    base = str(tr.get("name") or tr.get("track_name") or "").strip()
    mix = str(tr.get("mixName") or tr.get("mix_name") or "").strip()
    full = base
    if mix and not re.match(
            r"^(?:original(?:\s+mix)?|mix(?:es)?|mix\s?cut|main|master|extended|"
            r"club\s+mix|radio\s+edit|instrumental)$", mix, re.I):
        full = f"{base} ({mix})" if base else mix
    for a in (tr.get("artists") or []):
        if not isinstance(a, dict):
            continue
        if str(a.get("type") or "").lower() != "remixer":
            continue
        rm = str(a.get("name") or "").strip()
        if rm and full and rm.lower() not in full.lower() \
                and not REMIX_BRACKET_RE.search(full):
            full = f"{full} ({rm} Remix)"
    return full

def _track_name_match(name, title):
    """\u041c\u0430\u0442\u0447\u0438\u043d\u0433 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0439 \u0442\u0440\u0435\u043a\u0430 \u0447\u0435\u0440\u0435\u0437 \u043a\u0430\u043d\u043e\u043d. \u0420\u0435\u043c\u0438\u043a\u0441\u0435\u0440 \u043e\u0431\u044f\u0437\u0430\u043d \u0441\u043e\u0432\u043f\u0430\u0441\u0442\u044c \u0442\u043e\u0447\u043d\u043e:
    \u0440\u0435\u043c\u0438\u043a\u0441 \u043d\u0435 \u043f\u0440\u0438\u043c\u0430\u0442\u044b\u0432\u0430\u0435\u0442\u0441\u044f \u043a \u043e\u0440\u0438\u0433\u0438\u043d\u0430\u043b\u0443, \u0440\u0430\u0437\u043d\u044b\u0435 \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u044b \u043d\u0435 \u0441\u043b\u0438\u0432\u0430\u044e\u0442\u0441\u044f,
    \u043d\u043e \u0444\u0438\u0442-\u0441\u0435\u0433\u043c\u0435\u043d\u0442 \u0438 \u0432\u0438\u0434 \u0441\u043a\u043e\u0431\u043e\u043a \u043d\u0430 \u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0435 \u043d\u0435 \u0432\u043b\u0438\u044f\u044e\u0442."""
    b1, r1, m1 = _canon_track(name)
    b2, r2, m2 = _canon_track(title)
    if not b1 or not b2:
        return None
    if m1 != m2:
        return None          # remiks protiv originala - ne odno i to zhe
    if m1 and m2 and r1 != r2:
        return None          # raznye remiksery
    if b1 == b2:
        return 1
    if SequenceMatcher(None, b1, b2).ratio() >= 0.88:
        return 2
    if (b1 in b2 or b2 in b1) and min(len(b1), len(b2)) >= 3:
        return 3
    return None


def _canon_rel_name_match(rel_name, title):
    """\u041c\u0430\u0442\u0447\u0438\u043d\u0433 \u0438\u043c\u0435\u043d\u0438 \u0440\u0435\u043b\u0438\u0437\u0430-\u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u0430 \u0432 \u043f\u043e\u0438\u0441\u043a\u0435 \u043f\u043e \u0442\u0440\u0435\u043a\u0443. \u0421\u0440\u0430\u0432\u043d\u0438\u0432\u0430\u044e\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e
    \u0431\u0430\u0437\u044b \u043a\u0430\u043d\u043e\u043d\u0430: \u0440\u0435\u043c\u0438\u043a\u0441\u044b \u0436\u0438\u0432\u0443\u0442 \u0438 \u043d\u0430 EP \u0431\u0435\u0437 \u0441\u043b\u043e\u0432\u0430 \u00abremix\u00bb \u0432 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0438, \u043f\u043e\u044d\u0442\u043e\u043c\u0443
    \u0440\u0435\u043c\u0438\u043a\u0441-\u0444\u043b\u0430\u0433 \u0440\u0435\u043b\u0438\u0437\u0430 \u043d\u0435 \u043f\u0440\u043e\u0432\u0435\u0440\u044f\u0435\u043c \u2014 \u0444\u0438\u043d\u0430\u043b\u044c\u043d\u0443\u044e \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0443 \u0434\u0435\u043b\u0430\u0435\u0442 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442.
    \u0420\u0430\u0437\u043d\u044b\u0435 \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u044b \u0432 \u0438\u043c\u0435\u043d\u0438 \u0440\u0435\u043b\u0438\u0437\u0430 \u0438 \u0442\u0440\u0435\u043a\u0430 \u043f\u043e-\u043f\u0440\u0435\u0436\u043d\u0435\u043c\u0443 \u043e\u0442\u0431\u0440\u0430\u043a\u043e\u0432\u044b\u0432\u0430\u044e\u0442\u0441\u044f."""
    b1, r1, m1 = _canon_track(rel_name)
    b2, r2, m2 = _canon_track(title)
    if not b1 or not b2:
        return None
    if r1 and r2 and r1 != r2:
        return None
    if b1 == b2:
        return 1
    if SequenceMatcher(None, b1, b2).ratio() >= 0.88:
        return 2
    if (b1 in b2 or b2 in b1) and min(len(b1), len(b2)) >= 3:
        return 3
    return None


def _same_artist(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    if ta and (ta <= tb or tb <= ta):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.9


def _artist_matches(rel_artists, artist):
    names = []
    for a in rel_artists or []:
        n = (a.get("name") or "").strip() if isinstance(a, dict) else (str(a) if a else "")
        if n:
            names.append(n)
    for part in _artist_parts(artist):
        for n in names:
            if _same_artist(n, part):
                return True
    return False


def _artist_matches_all(rel_artists, artist):
    """№19.2: ВСЕ части имени файла (разрез коллаба + фиты) должны найтись
    среди артистов релиза. _artist_matches требует лишь одного совпадения —
    для кандидата пары дат этого мало: чужой одноимённый релиз другого
    артиста проходил (кейс History — фантомный сингл 2016 съедал дату и
    каталожник)."""
    parts = _artist_parts(artist)
    if not parts:
        return True
    names = []
    for a in rel_artists or []:
        n = (a.get("name") or "").strip() if isinstance(a, dict) else (str(a) if a else "")
        if n:
            names.append(n)
    for part in parts:
        if not any(_same_artist(n, part) for n in names):
            return False
    return True


def _dur_seconds(v):
    """№19.5: длительность трека Beatport в секундах (None, если не распознана)."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if 0 < v < 10800 else None
    s = str(v).strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}))?", s)
    if m:
        if m.group(3) is not None:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        return int(m.group(1)) * 60 + int(m.group(2))
    if re.fullmatch(r"\d+", s):
        return float(s)
    return None


BP_DUR_TOL = 3  # №19.5: допуск сверки длительности, с (как у тегера)


def _fmt_date(iso):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    if not m:
        return ""
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return ""
    return f"{d} {_MONTHS[mo - 1]} {y}"


def _expect_date(data):
    """\u041e\u0436\u0438\u0434\u0430\u0435\u043c\u0430\u044f \u0434\u0430\u0442\u0430 \u0440\u0435\u043b\u0438\u0437\u0430 \u0432 \u0444\u043e\u0440\u043c\u0430\u0442\u0435 YYYY-MM-DD \u2014 \u0438\u0437 data, \u0434\u043b\u044f \u043e\u0442\u0431\u043e\u0440\u0430
    \u043e\u0434\u043d\u043e\u0438\u043c\u0451\u043d\u043d\u044b\u0445 \u0440\u0435\u043b\u0438\u0437\u043e\u0432 \u0432 \u0441\u0431\u043e\u0440\u043d\u0438\u043a-\u043f\u043e\u0438\u0441\u043a\u0435."""
    for v in (data.get("date"), data.get("released")):
        if not isinstance(v, str) or not v:
            continue
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", v)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return m.group(0)
            continue
        m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", v)
        if m and m.group(2).title() in _MONTHS:
            return f"{m.group(3)}-{_MONTHS.index(m.group(2).title()) + 1:02d}-{int(m.group(1)):02d}"
    return ""


# -------------------------------------------------- kesh

def _load_cache():
    try:
        data = json.load(open(CACHE_PATH, encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(c):
    tmp = CACHE_PATH + ".tmp"
    try:
        json.dump(c, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, CACHE_PATH)
    except OSError:
        pass


def _load_audit():
    try:
        data = json.load(open(AUDIT_PATH, encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_audit(a):
    tmp = AUDIT_PATH + ".tmp"
    try:
        json.dump(a, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        os.replace(tmp, AUDIT_PATH)
    except OSError:
        pass


def _genre_of(t):
    """\u0416\u0430\u043d\u0440 \u0438\u0437 \u0442\u0440\u0435\u043a\u0430 \u043b\u044e\u0431\u043e\u0439 \u0441\u0442\u0440\u0443\u043a\u0442\u0443\u0440\u044b: API (genre-\u043e\u0431\u044a\u0435\u043a\u0442) \u0438\u043b\u0438 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430."""
    if not isinstance(t, dict):
        return ""
    g = t.get("genre")
    if isinstance(g, dict):
        return str(g.get("name") or "").strip()
    if isinstance(g, str):
        return g.strip()
    return ""


# -------------------------------------------------- poisk reliza

def _search_release_all(artist, album, expect="", hint=""):
    """v8.6: все кандидаты поиска «артист + альбом», отсортированные:
    точное совпадение имени -> совпадение ожидаемой даты (или более
    поздняя дата, если ожидаемой нет) -> длина имени. Даты кандидатов
    берутся прямо из поисковой выдачи — дополнительных запросов нет.
    v8.8 (правка №17.2): необязательный hint — имя релиза с типом
    (например, «Kinetic Cinema EP»). Если задан и отличается от альбома,
    идёт второй запрос «артист + hint»; кандидат с точным совпадением
    имени с хинтом встаёт выше всех прочих (в т. ч. выше одноимённого
    сингла, который иначе уводил каталожник себе)."""
    queries = [album]
    if hint and _norm(hint) != _norm(album):
        queries.append(hint)
    cand, seen = [], set()
    for q_album in queries:
        q = f"{artist} {q_album}".strip()
        res = _call("https://api.beatport.com/v4/catalog/search/?q=" + urllib.parse.quote(q))
        rels = (res.get("releases") if isinstance(res, dict) else None) or []
        for rel in rels[:10]:
            if not isinstance(rel, dict) or not rel.get("id"):
                continue
            r = _match_rel(rel.get("name") or "", album)
            if r is None:
                continue
            if q_album != album and _match_rel(rel.get("name") or "", q_album) is None:
                continue      # кандидат с запроса-хинта обязан совпасть и с хинтом
            if rel["id"] in seen:
                continue
            seen.add(rel["id"])
            rd = (str(rel.get("publish_date") or "") or "")[:10]
            di = int(rd.replace("-", "")) if re.match(r"^\d{4}-\d{2}-\d{2}$", rd) else 0
            dr = (0 if rd == expect else 1) if expect else 0
            he = 0 if (hint and _norm(rel.get("name") or "") == _norm(hint)) else 1
            cand.append(((he, r, dr, -di, -len(_norm(rel.get("name") or ""))), rel))
    cand.sort(key=lambda x: x[0])
    return [rel for _, rel in cand]


def _search_release(artist, album, expect="", hint=""):
    c = _search_release_all(artist, album, expect, hint=hint)
    return c[0] if c else None


def _search_va(album, expect=""):
    """\u0412\u0442\u043e\u0440\u043e\u0439 \u0437\u0430\u0445\u043e\u0434 \u0434\u043b\u044f \u0441\u0431\u043e\u0440\u043d\u0438\u043a\u043e\u0432: \u0440\u0435\u043b\u0438\u0437 \u043f\u043e \u043e\u0434\u043d\u043e\u043c\u0443 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044e \u0430\u043b\u044c\u0431\u043e\u043c\u0430.
    \u0422\u043e\u043b\u044c\u043a\u043e \u0442\u043e\u0447\u043d\u043e\u0435 \u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0435 \u0438\u043c\u0435\u043d\u0438; \u043f\u0440\u0438\u043e\u0440\u0438\u0442\u0435\u0442: Various Artists, \u0437\u0430\u0442\u0435\u043c
    \u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0435 \u0434\u0430\u0442\u044b (\u0435\u0441\u043b\u0438 \u043e\u043d\u0430 \u0438\u0437\u0432\u0435\u0441\u0442\u043d\u0430), \u0437\u0430\u0442\u0435\u043c \u0441\u0430\u043c\u043e\u0435 \u0434\u043b\u0438\u043d\u043d\u043e\u0435 \u0438\u043c\u044f."""
    res = _call("https://api.beatport.com/v4/catalog/search/?q=" + urllib.parse.quote(album))
    rels = (res.get("releases") if isinstance(res, dict) else None) or []
    cand = []
    for rel in rels[:10]:
        if not isinstance(rel, dict):
            continue
        if _match_rel(rel.get("name") or "", album) != 1:
            continue                      # tolko tochnoe sovpadenie imeni
        is_va = False
        for a in rel.get("artists") or []:
            n = (a.get("name") if isinstance(a, dict) else (str(a) if a else "")) or ""
            if "various" in _norm(n):
                is_va = True
                break
        rd = (str(rel.get("publish_date") or "") or "")[:10]
        dt = 0 if (expect and rd == expect) else 1
        cand.append(((0 if is_va else 1, dt, -len(_norm(rel.get("name") or ""))), rel))
    if not cand:
        return None
    cand.sort(key=lambda x: x[0])
    return cand[0][1]


def _search_by_track(artist, title):
    """\u0424\u043e\u043b\u0431\u044d\u043a, \u043a\u043e\u0433\u0434\u0430 \u0430\u043b\u044c\u0431\u043e\u043c\u0430 \u0432 \u0444\u0430\u0439\u043b\u0435 \u043d\u0435\u0442 (\u0440\u0435\u043c\u0438\u043a\u0441-\u0432\u0435\u0442\u043a\u0430 \u043e\u0442\u0431\u0440\u043e\u0441\u0438\u043b\u0430 \u043f\u043e\u0434\u0441\u043a\u0430\u0437\u043a\u0443).
    \u0418\u0449\u0435\u043c \u0440\u0435\u043b\u0438\u0437\u044b \u043f\u043e \u00ab\u0430\u0440\u0442\u0438\u0441\u0442 + \u0442\u0440\u0435\u043a\u00bb: \u0441\u043d\u0430\u0447\u0430\u043b\u0430 \u0440\u0435\u043b\u0438\u0437\u044b, \u0447\u044c\u0451 \u0438\u043c\u044f \u0441\u043e\u0432\u043f\u0430\u0434\u0430\u0435\u0442 \u0441
    \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435\u043c \u0442\u0440\u0435\u043a\u0430, \u0437\u0430\u0442\u0435\u043c \u0442\u0440\u0435\u043a\u0438 \u0438\u0437 \u043f\u043e\u0438\u0441\u043a\u043e\u0432\u043e\u0439 \u0432\u044b\u0434\u0430\u0447\u0438 \u2014 \u0443 \u043d\u0430\u0439\u0434\u0435\u043d\u043d\u043e\u0433\u043e \u0442\u0440\u0435\u043a\u0430
    \u0431\u0435\u0440\u0451\u043c \u0435\u0433\u043e \u0440\u0435\u043b\u0438\u0437. \u0412\u043e\u0437\u0432\u0440\u0430\u0449\u0430\u0435\u0442 \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u043e\u0432 \u043f\u043e \u0443\u0431\u044b\u0432\u0430\u043d\u0438\u044e \u043f\u0440\u0430\u0432\u0434\u043e\u043f\u043e\u0434\u043e\u0431\u0438\u044f;
    \u043a\u0430\u0436\u0434\u044b\u0439 \u0434\u043e\u043f\u043e\u043b\u043d\u0438\u0442\u0435\u043b\u044c\u043d\u043e \u043f\u0440\u043e\u0432\u0435\u0440\u044f\u0435\u0442\u0441\u044f \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u043e\u043c \u0432 _entry_from(require_track=True),
    \u0430 bp_enrich_release \u043f\u0435\u0440\u0435\u0431\u0438\u0440\u0430\u0435\u0442 \u0438\u0445, \u043f\u043e\u043a\u0430 \u043e\u0434\u0438\u043d \u043d\u0435 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0441\u044f: \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a
    \u043f\u0438\u0448\u0435\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438 \u0442\u0432\u043e\u0439 \u0442\u0440\u0435\u043a \u0440\u0435\u0430\u043b\u044c\u043d\u043e \u0435\u0441\u0442\u044c \u043d\u0430 \u044d\u0442\u043e\u043c \u0440\u0435\u043b\u0438\u0437\u0435."""
    q_title = FEAT_INLINE_RE.sub(" ", FEAT_BRACKET_RE.sub(" ", title or "")).strip()
    q = f"{artist} {q_title or title}".strip()
    res = _call("https://api.beatport.com/v4/catalog/search/?q=" + urllib.parse.quote(q))
    if not isinstance(res, dict):
        return None
    cands = []
    # 1) relizy s podhodyaschim imenem (remiks-relizy chasto nazyvayutsya kak trek)
    for rel in (res.get("releases") or [])[:10]:
        if not isinstance(rel, dict) or not rel.get("id"):
            continue
        r = _canon_rel_name_match(rel.get("name") or "", title)
        if r is None:
            continue
        if not _artist_matches(rel.get("artists") or [], artist):
            continue
        cands.append(((0, r, -len(_norm(rel.get("name") or ""))), rel))
    # 2) treki iz poiska - berem reliz, k kotoromu privyazan trek
    for tr in (res.get("tracks") or [])[:10]:
        if not isinstance(tr, dict):
            continue
        r = _track_name_match(_track_full_parts(tr), title)
        if r is None:
            continue
        if not _artist_matches(tr.get("artists") or [], artist):
            continue
        rel = tr.get("release")
        if not isinstance(rel, dict) or not rel.get("id"):
            continue
        rn = _match_rel(rel.get("name") or "", title)
        cands.append(((1, rn if rn is not None else 9, -len(_norm(rel.get("name") or ""))), rel))
    if not cands:
        return []
    cands.sort(key=lambda x: x[0])
    return [rel for _, rel in cands]


def _bp_tracklist(rid):
    """v8.8 (правка №18.2): полный треклист релиза со всеми страницами API.
    Одиночный запрос отдаёт первую пачку (10 треков), и треки дальше терялись.
    Запросы ?release_id={rid}&page=N, дедуп по id, стоп по пустой странице
    или странице без новых треков, потолок 20 страниц."""
    out, seen = [], set()
    for page in range(1, 21):
        tr = _call(f"https://api.beatport.com/v4/catalog/tracks/?release_id={rid}&page={page}")
        tr = tr if isinstance(tr, dict) else {}
        batch = tr.get("results") or tr.get("data") or []
        if not isinstance(batch, list):
            break
        fresh = 0
        for t in batch:
            if not isinstance(t, dict):
                continue
            tid = t.get("id")
            if tid is not None and tid in seen:
                continue
            if tid is not None:
                seen.add(tid)
            out.append(t)
            fresh += 1
        if not fresh:
            break
    return out


def _entry_from(rel, data, title, strict, require_track=False, strict_name="\u0441\u0431\u043e\u0440\u043d\u0438\u043a", title_alt="", file_dur=None):
    """\u0421\u043e\u0431\u0438\u0440\u0430\u0435\u0442 \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0443 \u0440\u0435\u043b\u0438\u0437\u0430 \u0432 \u043a\u0435\u0448-\u0437\u0430\u043f\u0438\u0441\u044c. strict=True \u2014 \u0436\u0430\u043d\u0440 \u0442\u043e\u043b\u044c\u043a\u043e \u043f\u043e
    \u0442\u0440\u0435\u043a\u0443 \u0438\u0437 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0430, \u043b\u0438\u0431\u043e \u043f\u043e \u0435\u0434\u0438\u043d\u043e\u043c\u0443 \u0436\u0430\u043d\u0440\u0443 \u0432\u0441\u0435\u0445 \u0442\u0440\u0435\u043a\u043e\u0432. require_track=True \u2014
    \u0442\u0440\u0435\u043a \u043e\u0431\u044f\u0437\u0430\u043d \u043d\u0430\u0439\u0442\u0438\u0441\u044c \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435, \u0438\u043d\u0430\u0447\u0435 \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0430 \u043d\u0435 \u043e\u0442\u0434\u0430\u0451\u0442\u0441\u044f \u0432\u043e\u0432\u0441\u0435
    (\u0437\u0430\u0449\u0438\u0442\u0430 \u043e\u0442 \u0447\u0443\u0436\u043e\u0433\u043e \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u0430)."""
    rid = rel.get("id")
    if not rid:
        return None
    card = _call(f"https://api.beatport.com/v4/catalog/releases/{rid}/")
    card = card if isinstance(card, dict) else {}
    label = ((card.get("label") or {}).get("name") if isinstance(card.get("label"), dict) else "") or ""
    label = str(label).strip()
    cat = str(card.get("catalog_number") or "").strip()
    bdate = (str(card.get("publish_date") or card.get("new_release_date") or "").strip())[:10]
    tracks = card.get("tracks") or []
    if not isinstance(tracks, list):
        tracks = []

    def _genre_bearing(lst):
        return any(isinstance(t, dict) and isinstance(t.get("genre"), dict) for t in lst)

    # u kartochki reliza treki byvayut "hudymi" (bez zhanra) - togda tyanem
    # polnyy treklist so vsemi stranicami (v8.8)
    if not tracks or not _genre_bearing(tracks):
        full = _bp_tracklist(rid)
        if full and _genre_bearing(full):
            tracks = full

    titles = []
    for _t in (title, title_alt,
               data.get("title") if isinstance(data.get("title"), str) else ""):
        _t = (_t or "").strip()
        if _t and _t not in titles:
            titles.append(_t)
    tgt = titles[0] if titles else ""
    _tgt_norm = _norm(titles[0]) if titles else ""

    def _pick(tracks):
        picked = None
        near_name, near_r = "", 0.0
        dur_rej = []   # №19.5: совпадения по имени, отброшенные сверкой времени
        for t in tracks:
            if not isinstance(t, dict):
                continue
            for _tt in titles:
                if _track_name_match(_track_full_parts(t), _tt) is not None:
                    # №19.5: трек обязан совпасть и по длительности (±3 с)
                    if file_dur:
                        tl = _dur_seconds(t.get("length"))
                        if tl and abs(tl - float(file_dur)) > BP_DUR_TOL:
                            dur_rej.append((_track_full_parts(t), tl))
                            continue
                    picked = t
                    break
            if picked is not None:
                break
            if strict and _tgt_norm:
                _fp = _track_full_parts(t)
                ratio = SequenceMatcher(None, _norm(_fp), _tgt_norm).ratio()
                if ratio > near_r:
                    near_r, near_name = ratio, _fp
        return picked, near_name, near_r, dur_rej

    picked, near_name, near_r, dur_rej = _pick(tracks)
    # v8.8: трек может жить за первой страницей треклиста (API отдаёт по 10).
    # Если трек обязателен, а в первой пачке его нет — добираем полный список
    # и матчим заново, прежде чем отклонять релиз.
    if picked is None and require_track and tracks:
        full = _bp_tracklist(rid)
        if isinstance(full, list) and len(full) > len(tracks):
            print(f"  Beatport: {strict_name}: трека в первой пачке ({len(tracks)} тр.) нет — добираю полный треклист ({len(full)} тр.)")
            tracks = full
            picked, near_name, near_r, dur_rej = _pick(tracks)

    matched_name = ""
    genre = ""
    if isinstance(picked, dict):
        matched_name = str(picked.get("name") or "").strip()
        genre = _genre_of(picked)

    if picked is None and require_track:
        # v8.6: trek obyazan naytis v trekliste - inache katalozhnik takomu
        # relizu ne pishem, chtoby ne pripisat fayl k chuzhomu relizu.
        # Isklyuchenie: treklist ne poluchen (kartochka est, trekov net) -
        # set morgnula, prinimaem reliz s preduprezhdeniem.
        # №19.5: если совпадения по имени были отброшены сверкой времени —
        # это видно в логе (фантом другого трека не пройдёт молча).
        if dur_rej:
            _dr = "; ".join(f"«{n}» ({tl:.0f} с)" for n, tl in dur_rej[:3])
            print(f"  Beatport: {strict_name}: «{rel.get('name')}» — совпадения по имени отброшены сверкой времени (файл {float(file_dur):.0f} с): {_dr} — каталожник не пишу")
        if tracks:
            near = f" (\u0431\u043b\u0438\u0436\u0430\u0439\u0448\u0435\u0435: \u00ab{near_name}\u00bb)" if near_name else ""
            print(f"  Beatport: {strict_name}: «{rel.get('name')}»: \u0442\u0440\u0435\u043a \u00ab{tgt}\u00bb \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435 ({len(tracks)} \u0442\u0440.) \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d{near} \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043d\u0435 \u043f\u0438\u0448\u0443")
            return None
        if card:
            print(f"  Beatport: {strict_name}: \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u043d\u0435 \u043f\u043e\u043b\u0443\u0447\u0435\u043d \u2014 \u043f\u0440\u0438\u043d\u0438\u043c\u0430\u044e \u0440\u0435\u043b\u0438\u0437 \u00ab{rel.get('name')}\u00bb \u0431\u0435\u0437 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u0442\u0440\u0435\u043a\u0430")
        else:
            print(f"  Beatport: {strict_name}: \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0430 \u0440\u0435\u043b\u0438\u0437\u0430 \u043d\u0435 \u043f\u043e\u043b\u0443\u0447\u0435\u043d\u0430 \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043d\u0435 \u043f\u0438\u0448\u0443")
            return None
    if strict:
        if genre:
            pass
        elif not tracks:
            print(f"  Beatport: {strict_name}: \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u043d\u0435 \u043f\u043e\u043b\u0443\u0447\u0435\u043d \u2014 \u0436\u0430\u043d\u0440 \u043d\u0435 \u043e\u043f\u0440\u0435\u0434\u0435\u043b\u044f\u044e")
        elif not _genre_bearing(tracks):
            print(f"  Beatport: {strict_name}: \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435 API \u043d\u0435\u0442 \u0436\u0430\u043d\u0440\u043e\u0432 \u2014 \u0436\u0430\u043d\u0440 \u043d\u0435 \u043e\u043f\u0440\u0435\u0434\u0435\u043b\u044f\u044e")
        elif picked is None:
            near = f" (\u0431\u043b\u0438\u0436\u0430\u0439\u0448\u0435\u0435: \u00ab{near_name}\u00bb)" if near_name else ""
            if tgt:
                print(f"  Beatport: {strict_name}: \u0442\u0440\u0435\u043a \u00ab{tgt}\u00bb \u0432 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435 ({len(tracks)} \u0442\u0440.) \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d{near}")
            else:
                print(f"  Beatport: {strict_name}: \u043d\u0435\u0442 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u044f \u0442\u0440\u0435\u043a\u0430 \u0434\u043b\u044f \u043c\u0430\u0442\u0447\u0438\u043d\u0433\u0430")
            names = {_genre_of(t) for t in tracks if isinstance(t, dict)}
            names.discard("")
            if len(names) == 1:
                genre = next(iter(names))
                print(f"  Beatport: \u0436\u0430\u043d\u0440 {genre} (\u0435\u0434\u0438\u043d\u044b\u0439 \u0434\u043b\u044f \u0432\u0441\u0435\u0433\u043e \u0441\u0431\u043e\u0440\u043d\u0438\u043a\u0430)")
            elif names:
                print(f"  Beatport: {strict_name} \u0440\u0430\u0437\u043d\u043e\u0436\u0430\u043d\u0440\u043e\u0432\u044b\u0439 ({', '.join(sorted(names))}) \u2014 \u0436\u0430\u043d\u0440 \u043d\u0435 \u043f\u0438\u0448\u0443")
        else:
            print(f"  Beatport: \u0443 \u0442\u0440\u0435\u043a\u0430 \u00ab{matched_name}\u00bb \u0436\u0430\u043d\u0440 \u0432 API \u043d\u0435 \u0443\u043a\u0430\u0437\u0430\u043d \u2014 \u0436\u0430\u043d\u0440 \u043d\u0435 \u043f\u0438\u0448\u0443")
    else:
        if not genre:      # ne sbornik - berem zhanr pervogo treka reliza
            for t in tracks:
                if isinstance(t, dict):
                    g = _genre_of(t)
                    if g:
                        genre = g
                        break
            if not genre:
                print("  Beatport: \u0436\u0430\u043d\u0440 \u0440\u0435\u043b\u0438\u0437\u0430 \u0432 API \u043d\u0435 \u0443\u043a\u0430\u0437\u0430\u043d \u2014 \u043e\u0441\u0442\u0430\u0432\u043b\u044f\u044e \u0442\u0435\u043a\u0443\u0449\u0438\u0439")
    return {"ts": time.time(), "rid": rid, "name": rel.get("name") or "",
            "catalog": cat, "label": label, "date": bdate, "genre": genre}


# -------------------------------------------------- sohranennye stranicy

NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
RELEASE_PAGE_CANDIDATES = [os.path.join(_BASE, "release.html"),
                           os.path.join(_CACHE_DIR, "release.html")]


def _track_page_paths():
    """\u0412\u0441\u0435 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b \u0442\u0440\u0435\u043a\u043e\u0432 \u0440\u044f\u0434\u043e\u043c \u0441\u043e \u0441\u043a\u0440\u0438\u043f\u0442\u043e\u043c: track.html,
    track1.html, track4.html \u0438 \u0442.\u0434. \u2014 \u043a\u0430\u0436\u0434\u0430\u044f \u043c\u0430\u0442\u0447\u0438\u0442\u0441\u044f \u0441\u043e \u0441\u0432\u043e\u0438\u043c \u0442\u0440\u0435\u043a\u043e\u043c."""
    pths = []
    for d in (_BASE, _CACHE_DIR):
        try:
            for fn in os.listdir(d):
                if re.fullmatch(r"track\d*\.html", fn):
                    pths.append(os.path.join(d, fn))
        except OSError:
            pass
    return pths


def _walk_json(obj):
    """\u0420\u0435\u043a\u0443\u0440\u0441\u0438\u0432\u043d\u043e \u043e\u0442\u0434\u0430\u0451\u0442 \u0432\u0441\u0435 \u0441\u043b\u043e\u0432\u0430\u0440\u0438 \u0432\u043b\u043e\u0436\u0435\u043d\u043d\u043e\u0439 \u0441\u0442\u0440\u0443\u043a\u0442\u0443\u0440\u044b."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            for d in _walk_json(v):
                yield d
    elif isinstance(obj, list):
        for v in obj:
            for d in _walk_json(v):
                yield d


def _next_data_from_html(text):
    if not text:
        return None
    m = NEXT_DATA_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(_unescape(m.group(1)))
    except Exception:
        return None


def _read_page(paths):
    for p in paths:
        try:
            if p and os.path.exists(p):
                return open(p, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
    return ""


def _parse_trackno(v):
    if not isinstance(v, str):
        return None, None
    m = re.match(r"\s*(\d+)\s*/\s*(\d+)\s*$", v)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def _local_track_entry(data, title, title_alt=""):
    """\u0424\u043e\u043b\u0431\u044d\u043a \u043d\u0430 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0435 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b \u0442\u0440\u0435\u043a\u043e\u0432 (track*.html). \u0412 \u0438\u0445 __NEXT_DATA__
    \u0435\u0441\u0442\u044c track_name + mix_name, \u0436\u0430\u043d\u0440 \u0442\u0440\u0435\u043a\u0430 \u0438 \u0440\u0435\u043b\u0438\u0437 \u0441 catalog_number \u2014
    \u044d\u0442\u043e\u0433\u043e \u0434\u043e\u0441\u0442\u0430\u0442\u043e\u0447\u043d\u043e, \u0447\u0442\u043e\u0431\u044b \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c \u0442\u0440\u0435\u043a \u0438 \u0432\u0437\u044f\u0442\u044c \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u0431\u0435\u0437 \u0441\u0435\u0442\u0438."""
    tracks = []
    for p in _track_page_paths():
        nd = _next_data_from_html(_read_page([p]))
        if nd is not None:
            tracks += [d for d in _walk_json(nd)
                       if isinstance(d, dict) and ("track_name" in d or "mix_name" in d)]
    if not tracks:
        print("  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u044b track*.html \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u044b \u0438\u043b\u0438 \u0431\u0435\u0437 __NEXT_DATA__")
        return None
    tgt = [t for t in (title, title_alt) if t]
    picked, near_name, near_r = None, "", 0.0
    for t in tracks:
        full = _track_full_parts(t)
        for tt in tgt:
            if _track_name_match(full, tt) is not None:
                picked = t
                break
        if picked is not None:
            break
        if full and tgt:
            r = SequenceMatcher(None, _norm(full), _norm(tgt[0])).ratio()
            if r > near_r:
                near_r, near_name = r, full
    if picked is None:
        near = f" (\u0431\u043b\u0438\u0436\u0430\u0439\u0448\u0435\u0435: \u00ab{near_name}\u00bb)" if near_name else ""
        print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0442\u0440\u0435\u043a \u0432 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0445 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430\u0445 \u043d\u0435 \u0441\u043c\u044d\u0442\u0447\u0435\u043d{near} \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043d\u0435 \u043f\u0438\u0448\u0443")
        return None
    full = _track_full_parts(picked)
    rel = picked.get("release") if isinstance(picked.get("release"), dict) else {}
    cat = str(rel.get("catalog_number") or "").strip()
    rid = rel.get("id")
    rname = rel.get("name") or ""
    if not cat:
        for d in _walk_json(_next_data_from_html(_read_page(RELEASE_PAGE_CANDIDATES)) or {}):
            if isinstance(d, dict) and d.get("catalog_number") and \
                    (not rid or d.get("id") == rid):
                cat = str(d["catalog_number"]).strip()
                if not rname:
                    rname = d.get("name") or ""
                break
    genre = _genre_of(picked)
    label = ""
    lb = rel.get("label")
    if isinstance(lb, dict):
        label = str(lb.get("name") or "").strip()
    elif isinstance(lb, str):
        label = lb.strip()
    bdate = (str(rel.get("release_date") or rel.get("publish_date") or "").strip())[:10]
    if not cat:
        print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0442\u0440\u0435\u043a \u00ab{full}\u00bb \u043d\u0430\u0439\u0434\u0435\u043d, \u043d\u043e \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u0430 \u0432 \u0434\u0430\u043d\u043d\u044b\u0445 \u043d\u0435\u0442")
        return None
    print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0442\u0440\u0435\u043a \u00ab{full}\u00bb \u043d\u0430 \u0440\u0435\u043b\u0438\u0437\u0435 \u00ab{rname}\u00bb \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a {cat}" +
          (f", \u0436\u0430\u043d\u0440 {genre}" if genre else ""))
    return {"ts": time.time(), "rid": rid, "name": rname, "catalog": cat,
            "label": label, "date": bdate, "genre": genre}


def _local_release_entry(data, hint, artist):
    """\u0424\u043e\u043b\u0431\u044d\u043a \u043d\u0430 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u0443\u044e \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0443 \u0440\u0435\u043b\u0438\u0437\u0430 (release.html). \u0422\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0430 \u0443 \u043d\u0435\u0451
    \u0432 \u0434\u0430\u043d\u043d\u044b\u0445 \u043d\u0435\u0442, \u043f\u043e\u044d\u0442\u043e\u043c\u0443 \u0442\u0440\u0435\u043a \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0430\u0435\u0442\u0441\u044f \u0438\u043d\u0430\u0447\u0435: \u0438\u043c\u044f \u0440\u0435\u043b\u0438\u0437\u0430, \u0430\u0440\u0442\u0438\u0441\u0442\u044b \u0438
    \u043d\u043e\u043c\u0435\u0440 \u0442\u0440\u0435\u043a\u0430 \u0438\u0437 iTunes (track 3/4 \u043e\u0431\u044f\u0437\u0430\u043d \u0432\u043b\u0435\u0437\u0430\u0442\u044c \u0432 track_count \u0440\u0435\u043b\u0438\u0437\u0430).
    \u0416\u0430\u043d\u0440 \u043e\u043d\u0430 \u043d\u0435 \u043e\u0442\u0434\u0430\u0451\u0442 \u2014 \u0436\u0430\u043d\u0440 \u043e\u0441\u0442\u0430\u0451\u0442\u0441\u044f \u043a\u0430\u043a \u0431\u044b\u043b."""
    nd = _next_data_from_html(_read_page(RELEASE_PAGE_CANDIDATES))
    if nd is None:
        print("  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): release.html \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d \u0438\u043b\u0438 \u0431\u0435\u0437 __NEXT_DATA__")
        return None
    rels = [d for d in _walk_json(nd)
            if isinstance(d, dict) and d.get("catalog_number") and d.get("name")]
    if not rels:
        print("  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0432 release.html \u043d\u0435\u0442 \u043e\u0431\u044a\u0435\u043a\u0442\u0430 \u0440\u0435\u043b\u0438\u0437\u0430")
        return None
    picked, near = None, ""
    for d in rels:
        if _match_rel(d.get("name") or "", hint) is not None:
            picked = d
            break
        if not near:
            near = d.get("name") or ""
    if picked is None:
        nears = f" (\u0431\u043b\u0438\u0436\u0430\u0439\u0448\u0435\u0435: \u00ab{near}\u00bb)" if near else ""
        print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0440\u0435\u043b\u0438\u0437 \u00ab{hint}\u00bb \u0432 release.html \u043d\u0435 \u0441\u043c\u044d\u0442\u0447\u0435\u043d{nears}")
        return None
    if not _artist_matches(picked.get("artists") or [], artist):
        print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0443 \u0440\u0435\u043b\u0438\u0437\u0430 \u00ab{picked.get('name')}\u00bb \u0434\u0440\u0443\u0433\u043e\u0439 \u0430\u0440\u0442\u0438\u0441\u0442 \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043d\u0435 \u043f\u0438\u0448\u0443")
        return None
    num, cnt = _parse_trackno(str(data.get("track") or ""))
    tc = picked.get("track_count") or 0
    if num and tc and num > tc:
        print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0442\u0440\u0435\u043a \u2116{num} \u043d\u0435 \u0432\u043b\u0435\u0437\u0430\u0435\u0442 \u0432 {tc} \u0442\u0440\u0435\u043a\u043e\u0432 \u0440\u0435\u043b\u0438\u0437\u0430 \u00ab{picked.get('name')}\u00bb \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043d\u0435 \u043f\u0438\u0448\u0443")
        return None
    cat = str(picked.get("catalog_number") or "").strip()
    label = ""
    lb = picked.get("label")
    if isinstance(lb, dict):
        label = str(lb.get("name") or "").strip()
    elif isinstance(lb, str):
        label = lb.strip()
    bdate = (str(picked.get("publish_date") or picked.get("release_date") or "").strip())[:10]
    tail = f" (\u0442\u0440\u0435\u043a \u2116{num} \u0438\u0437 {tc})" if num else " (\u043d\u043e\u043c\u0435\u0440 \u0442\u0440\u0435\u043a\u0430 \u0432 \u0444\u0430\u0439\u043b\u0435 \u043d\u0435 \u0443\u043a\u0430\u0437\u0430\u043d \u2014 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u043f\u043e \u043d\u043e\u043c\u0435\u0440\u0443 \u043f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u0430)"
    print(f"  Beatport (\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e): \u0440\u0435\u043b\u0438\u0437 \u00ab{picked.get('name')}\u00bb \u2014 \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a {cat}{tail}")
    return {"ts": time.time(), "rid": picked.get("id"), "name": picked.get("name") or "",
            "catalog": cat, "label": label, "date": bdate, "genre": ""}


# -------------------------------------------------- zhanr-audit (v8.1)

def _genre_audit(data, artist, album, title, title_alt, cache, key):
    """\u0421\u0432\u0435\u0440\u043a\u0430 \u0436\u0430\u043d\u0440\u0430 \u043f\u043e-\u0442\u0440\u0435\u043a\u043e\u0432\u043e \u0434\u0430\u0436\u0435 \u043f\u0440\u0438 \u043f\u043e\u043b\u043d\u043e\u0439 \u0437\u0430\u043f\u0438\u0441\u0438 \u043a\u0435\u0448\u0430. \u0422\u0440\u0435\u043a\u043b\u0438\u0441\u0442 \u0440\u0435\u043b\u0438\u0437\u0430
    (\u0438\u043b\u0438 \u0436\u0430\u043d\u0440\u044b \u0438\u0437 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0445 \u0441\u0442\u0440\u0430\u043d\u0438\u0446 track*.html) \u043f\u0435\u0440\u0435\u0447\u0438\u0442\u044b\u0432\u0430\u0435\u0442\u0441\u044f \u043e\u0434\u0438\u043d \u0440\u0430\u0437
    \u0437\u0430 AUDIT_TTL \u043d\u0430 \u0440\u0435\u043b\u0438\u0437; \u0440\u0435\u0437\u0443\u043b\u044c\u0442\u0430\u0442 \u0445\u0440\u0430\u043d\u0438\u0442\u0441\u044f \u0432 bp_audit.json \u043f\u043e \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a\u0443
    (\u0438\u043b\u0438 rid). \u0422\u0440\u0435\u043a \u043c\u0430\u0442\u0447\u0438\u0442\u0441\u044f \u043a\u0430\u043d\u043e\u043d\u043e\u043c \u0438\u043c\u0435\u043d\u0438 \u0441 \u0443\u0447\u0451\u0442\u043e\u043c \u0440\u0435\u043c\u0438\u043a\u0441\u0435\u0440\u0430; \u0440\u0430\u0441\u0445\u043e\u0436\u0434\u0435\u043d\u0438\u0435
    \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u044f\u0435\u0442\u0441\u044f \u0438 \u0432 data, \u0438 \u0432 \u0437\u0430\u043f\u0438\u0441\u0438 \u0430\u043b\u044c\u0431\u043e\u043c\u043d\u043e\u0433\u043e \u043a\u0435\u0448\u0430."""
    cur = data.get("genre") if isinstance(data.get("genre"), str) else ""
    cur = (cur or "").strip()
    if not cur:
        return                       # nechego sveryat - zhanr doberet shtatnyy put
    ent = cache.get(key) if isinstance(cache.get(key), dict) else {}
    scope = str(data.get("catalog") or "").strip() or str(ent.get("rid") or "")
    if not scope:
        return
    audit = _load_audit()
    a = audit.get(scope)
    if not (isinstance(a, dict) and a.get("ts") and time.time() - a["ts"] < AUDIT_TTL):
        genres = {}
        # 1) oflayn-istochnik: sohranennye stranicy trekov
        for p in _track_page_paths():
            nd = _next_data_from_html(_read_page([p]))
            if nd is None:
                continue
            for d in _walk_json(nd):
                if isinstance(d, dict) and ("track_name" in d or "mix_name" in d):
                    full = _track_full_parts(d)
                    g = _genre_of(d)
                    if full and g:
                        genres[full] = g
        # 2) API: treklist reliza (token nuzhen tolko zdes)
        if _load_state() is not None:
            rid = ent.get("rid")
            if not rid:
                rel = _search_release(artist, album)
                if isinstance(rel, dict) and rel.get("id"):
                    rid = rel["id"]
            if rid:
                # v8.8: polnyy treklist so vsemi stranicami
                for t in _bp_tracklist(rid):
                    full = _track_full_parts(t)
                    g = _genre_of(t)
                    if full and g:
                        genres[full] = g
        if not genres:
            return                   # opredelit nechego - zhanr ne trogaem, retray pozzhe
        audit[scope] = {"ts": time.time(), "genres": genres}
        _save_audit(audit)
        a = audit[scope]
    gmap = a.get("genres") or {}
    new = ""
    for tt in (t for t in (title, title_alt) if t):
        for k in gmap:
            if _track_name_match(k, tt) is not None:
                new = gmap[k]
                break
        if new:
            break
    if not new:
        return                       # trek v trekliste ne opoznan - zhanr ne trogaem
    if _norm(new) == _norm(cur):
        return                       # sovpalo - tishina
    data["genre"] = new
    _AUDIT_GENRE["g"] = new
    print(f"  Beatport: \u0436\u0430\u043d\u0440 \u0438\u0441\u043f\u0440\u0430\u0432\u043b\u0435\u043d \u043f\u043e \u0442\u0440\u0435\u043a\u0443: {cur} \u2192 {new}")
    if isinstance(cache.get(key), dict):
        cache[key]["genre"] = new
        _save_cache(cache)


# -------------------------------------------------- zapolnenie

def _apply(data, ent, need, from_cache=False):
    got = []
    if need["catalog"] and ent.get("catalog"):
        data["catalog"] = ent["catalog"]
        got.append(f"\u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a {ent['catalog']}")
    if ent.get("label"):
        # pravka #13: leybl Beatport glavnee kopirayta iTunes - perezapisyvaem
        # dazhe nepustoe pole; pustoy leybl v Bitporte pole ne trogaet
        _old_lbl = (data.get("label") or "").strip()
        _new_lbl = str(ent["label"]).strip()
        data["label"] = _new_lbl
        if _new_lbl != _old_lbl:
            got.append(f"\u043b\u0435\u0439\u0431\u043b {_new_lbl}" + (f" (\u0431\u044b\u043b\u043e: {_old_lbl})" if _old_lbl else ""))
    aud = _AUDIT_GENRE.get("g") or ""
    if aud:
        # v8.1: zhanr uzhe ispravlen auditom - shtatnaya zapis kesha ego ne perebivaet
        old = data.get("genre") if isinstance(data.get("genre"), str) else ""
        old = (old or "").strip()
        if _norm(old) != _norm(aud):
            data["genre"] = aud
            got.append(f"\u0436\u0430\u043d\u0440 {aud} (\u0431\u044b\u043b\u043e: {old})" if old else f"\u0436\u0430\u043d\u0440 {aud}")
    elif ent.get("genre"):
        old = data.get("genre") if isinstance(data.get("genre"), str) else ""
        old = (old or "").strip()
        if _norm(old) != _norm(ent["genre"]):
            data["genre"] = ent["genre"]
            got.append(f"\u0436\u0430\u043d\u0440 {ent['genre']} (\u0431\u044b\u043b\u043e: {old})" if old else f"\u0436\u0430\u043d\u0440 {ent['genre']}")
    if need["date"] and ent.get("date"):
        data["date"] = ent["date"]
        data["released"] = _fmt_date(ent["date"])
        got.append(f"\u0434\u0430\u0442\u0430 {ent['date']}")
    # v8.6: para dat - kontrakt tegera: released = pervaya data,
    # second_released = reliz iz fayla; teger pechataet "X (Single) / Y"
    sr = ent.get("second_released")
    if sr and not (data.get("single_confirmed") and data.get("second_released")):
        ff = _fmt_date(ent.get("released_first") or "")
        if ff:
            data["date"] = ff
            data["released"] = ff
        data["second_released"] = sr
        if ent.get("first_type"):
            data["first_type"] = ent["first_type"]
        if ent.get("single_confirmed"):
            data["single_confirmed"] = 1
        got.append(f"\u043f\u0430\u0440\u0430 \u0434\u0430\u0442 \u2014 {ent.get('first_type') or 'Single'} {ff or '?'} \u0432\u044b\u0448\u0435\u043b \u0440\u0430\u043d\u044c\u0448\u0435, {sr} \u2014 \u0432\u0442\u043e\u0440\u044b\u043c")
    if got:
        src = "Beatport (из кеша)" if from_cache else "Beatport"
        # №19.4: источник решения — имя, id и дата релиза
        _si = f" — источник: «{ent.get('name')}» (id {ent.get('rid')}, {ent.get('date') or 'дата ?'})" if ent.get("name") else ""
        print(f"  {src}: добрал: {', '.join(got)}{_si}")


def bp_enrich_release(data, artist, album, title="", title_alt="", hint_album="", file_dur=None):
    """\u0414\u043e\u0431\u0438\u0440\u0430\u0435\u0442 \u043f\u043e\u043b\u044f \u0432 data \u0438\u0437 Beatport. \u0416\u0430\u043d\u0440 \u043f\u0435\u0440\u0435\u0431\u0438\u0432\u0430\u0435\u0442 \u0432\u0441\u0435\u0433\u0434\u0430 (\u0435\u0441\u043b\u0438 \u0440\u0435\u043b\u0438\u0437
    \u043d\u0430\u0439\u0434\u0435\u043d \u0438 \u0436\u0430\u043d\u0440 \u0432 Beatport \u0437\u0430\u043f\u043e\u043b\u043d\u0435\u043d), \u043e\u0441\u0442\u0430\u043b\u044c\u043d\u043e\u0435 \u2014 \u0442\u043e\u043b\u044c\u043a\u043e \u043f\u0443\u0441\u0442\u044b\u0435 \u043f\u043e\u043b\u044f.
    \u0415\u0441\u043b\u0438 \u0430\u043b\u044c\u0431\u043e\u043c \u043f\u0443\u0441\u0442, \u0441\u043d\u0430\u0447\u0430\u043b\u0430 \u043f\u0440\u043e\u0432\u0435\u0440\u044f\u0435\u0442\u0441\u044f \u043f\u043e\u0434\u0441\u043a\u0430\u0437\u043a\u0430 \u0430\u043b\u044c\u0431\u043e\u043c\u0430 \u0442\u0435\u0433\u0435\u0440\u0430
    (hint_album): \u0440\u0435\u043b\u0438\u0437 \u0438\u0449\u0435\u0442\u0441\u044f \u043f\u043e \u043d\u0435\u0439, \u043d\u043e \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043f\u0438\u0448\u0435\u0442\u0441\u044f \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438
    \u0442\u0440\u0435\u043a \u043d\u0430\u0448\u0451\u043b\u0441\u044f \u0432 \u0435\u0433\u043e \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435; \u0437\u0430\u0442\u0435\u043c \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442 \u0444\u043e\u043b\u0431\u044d\u043a \u043f\u043e \u0442\u0440\u0435\u043a\u0443
    (\u0441\u043c. _search_by_track). title_alt \u2014 \u0437\u0430\u043f\u0430\u0441\u043d\u043e\u0435 \u043d\u0430\u0437\u0432\u0430\u043d\u0438\u0435 \u0438\u0437 \u0442\u0435\u0433\u0430 \u0444\u0430\u0439\u043b\u0430."""
    if not isinstance(data, dict):
        return
    artist = artist.strip() if isinstance(artist, str) else ""
    title = title.strip() if isinstance(title, str) else ""
    raw_album = album if isinstance(album, str) else ""
    album = _clean_album(album)
    # v8.8 (правка №17.2): метка типа в имени альбома файла — подсказка для
    # поиска релиза, чтобы одноимённый сингл не уводил каталожник у EP
    m_type = re.search(r"\s*[\(\[]\s*(single|ep|lp|album)\s*[\)\]]\s*$", raw_album, flags=re.I)
    type_hint = m_type.group(1).upper() if m_type else ""
    if not artist:
        return
    if not album and not title:
        return
    va_only = "various" in _norm(artist)     # artist-zaglushka - ischem tolko po albomu
    if not va_only and "various" in _norm(album):
        return
    need = {
        "catalog": not data.get("catalog"),
        "label": not data.get("label"),
        "date": not (data.get("date") or data.get("released")),
    }
    track_mode = not album
    if track_mode:
        # otdelnoe prostranstvo klyuchey, chtoby ne peresekatsya s albomnym keshem
        # (@track5: - podnyat dlya v8.0: zapisi @track4 nesut zhanr iz kesha
        # iTunes, naprimer Drum & Bass u trekov 1 i 4 "Rogue Status /
        # Shadow People", - takie zapisi bolshe ne otdayutsya kak uspeh)
        key = f"{_norm(artist)}||@track5:{_norm(title)}"
        print(f"  Beatport: \u0430\u043b\u044c\u0431\u043e\u043c \u0432 \u0444\u0430\u0439\u043b\u0435 \u043f\u0443\u0441\u0442 \u2014 \u0438\u0449\u0443 \u0440\u0435\u043b\u0438\u0437 \u043f\u043e \u0442\u0440\u0435\u043a\u0443 \u00ab{title}\u00bb")
    else:
        key = f"{_norm(artist)}||{_norm(album)}"
    cache = _load_cache()
    _AUDIT_GENRE["g"] = ""
    # v8.1: zhanr-audit - sverka po-trekovo, dazhe kogda albomnaya zapis kesha polna
    if not track_mode and not va_only:
        _genre_audit(data, artist, album, title, title_alt, cache, key)
    ent = cache.get(key)
    if isinstance(ent, dict) and ent.get("ts"):
        age = time.time() - ent["ts"]
        if ent.get("none"):
            # v8.9 (№18.3): пустой каталожник/лейбл/дата — незавершённый поиск.
            # Раньше none-запись на 7 дней (MISS_TTL) закрывала повторные
            # попытки, и релиз с недокачанным треклистом (Sprouted, 17 треков)
            # навсегда оставался без каталожника C126 и жанра. Если что-то ещё
            # нужно — ретраим, как в v7.1 для неполных найденных записей.
            if age < MISS_TTL and not (need.get("catalog") or need.get("label") or need.get("date")):
                return
        elif age < CACHE_TTL:
            # zhanr ne dobyli v proshlyy raz - probuem snova (ne chasche raza v 6 chasov)
            # v7.1: pustoy katalozhnik pri nuzhnom katalozhnike - tozhe nezavershennaya
            # zapis: dobiraem povtorno, a ne otdaem kak uspeh
            missing = (need and not ent.get("genre")) or \
                      (need.get("catalog") and not ent.get("catalog"))
            if missing and age >= GENRE_RETRY:
                pass
            else:
                _apply(data, ent, need, from_cache=True)
                # №20.1: если pair-чек уже выполнен и пары нет - скажем тегеру,
                # что файловая "вторая дата" не переживает сетевую проверку
                if ent.get("pair_done") and not ent.get("second_released"):
                    data["pair_checked_no_early"] = 1
                return
    if _load_state() is None:
        if not track_mode:
            return
        print("  Beatport: \u0442\u043e\u043a\u0435\u043d\u0430 \u043d\u0435\u0442 \u2014 \u0440\u0430\u0431\u043e\u0442\u0430\u044e \u043f\u043e \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u043c \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430\u043c \u0442\u0440\u0435\u043a\u0430/\u0440\u0435\u043b\u0438\u0437\u0430")
        ent = _local_track_entry(data, title, title_alt)
        if not ent and hint_album:
            ent = _local_release_entry(data, _clean_album(hint_album), artist)
        if ent:
            cache[key] = ent
            _save_cache(cache)
            _apply(data, ent, need)
        return
    have_net = _load_state() is not None
    print("  \u2192 Beatport (\u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a/\u043b\u0435\u0439\u0431\u043b/\u0436\u0430\u043d\u0440)...")
    strict = False
    require_track = False
    strict_name = "\u0441\u0431\u043e\u0440\u043d\u0438\u043a"
    ent = None
    if track_mode:
        ent = None
        if have_net:
            hint = _clean_album(hint_album or "")
            if hint:
                print(f"  Beatport: \u043f\u043e\u0434\u0441\u043a\u0430\u0437\u043a\u0430 \u0430\u043b\u044c\u0431\u043e\u043c\u0430 \u00ab{hint}\u00bb \u043f\u043e\u0434 \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u043e\u0439: \u043a\u0430\u0442\u0430\u043b\u043e\u0436\u043d\u0438\u043a \u043f\u0438\u0448\u0443, \u0442\u043e\u043b\u044c\u043a\u043e \u0435\u0441\u043b\u0438 \u0442\u0440\u0435\u043a \u043d\u0430\u0439\u0434\u0451\u0442\u0441\u044f \u0432 \u0435\u0451 \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u0435")
                rel = _search_release(artist, hint)
                if isinstance(rel, dict) and rel.get("id"):
                    ent = _entry_from(rel, data, title, True,
                                      require_track=True, strict_name="\u043f\u043e\u0434\u0441\u043a\u0430\u0437\u043a\u0430 \u0430\u043b\u044c\u0431\u043e\u043c\u0430",
                                      title_alt=title_alt, file_dur=file_dur)
            if not ent:
                cands = _search_by_track(artist, title) or []
                for rel in cands:
                    ent = _entry_from(rel, data, title, True,
                                      require_track=True, strict_name="\u043f\u043e\u0438\u0441\u043a \u043f\u043e \u0442\u0440\u0435\u043a\u0443",
                                      title_alt=title_alt, file_dur=file_dur)
                    if ent:
                        break      # pervyy kandidat, u kotorogo trek podtverdilsya treklistom
        if not ent:
            # set ne podtverdila trek (reliz ne nayden ili match ne proshel) -
            # folbek na sohranennye stranicy treka/reliza
            ent = _local_track_entry(data, title, title_alt)
            if not ent and hint_album:
                ent = _local_release_entry(data, _clean_album(hint_album), artist)
    else:
        # v8.6: pravka #14 - albomnyy rezhim s proverkoy treklista i paroy dat
        if not va_only:
            expect = _expect_date(data)
            # v8.8 (правка №17.2): для EP ищем и по имени релиза с типом
            hint_rel = f"{album} EP" if type_hint == "EP" else ""
            if hint_rel:
                print(f"  Beatport: метка [EP] в имени альбома — второй запрос по релизу «{hint_rel}»")
            cands = _search_release_all(artist, album, expect, hint=hint_rel)
            rq = bool((title or title_alt or
                       (data.get("title") if isinstance(data.get("title"), str) else "")).strip())
            ent, chosen_rel, checked = None, None, 0
            for rel in cands:
                if checked >= 3:
                    print("  Beatport: \u043f\u0440\u043e\u0432\u0435\u0440\u0435\u043d\u043e 3 \u043a\u0430\u043d\u0434\u0438\u0434\u0430\u0442\u0430 \u0431\u0435\u0437 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0438\u044f \u0442\u0440\u0435\u043a\u0430 \u2014 \u0441\u0442\u043e\u043f")
                    break
                e = _entry_from(rel, data, title, False, require_track=rq,
                                strict_name="\u0430\u043b\u044c\u0431\u043e\u043c", title_alt=title_alt, file_dur=file_dur)
                checked += 1
                if e:
                    chosen_rel, ent = rel, e
                    break
            if ent is not None:
                # para dat: bolee ranniy reliz s tem zhe trekom
                cd = (ent.get("date") or (str(chosen_rel.get("publish_date") or "")[:10]) or "")[:10]
                if cd and rq and not (data.get("single_confirmed") and data.get("second_released")):
                    # №22: альбомный запрос мог не достать ранний релиз (сэмплер) —
                    # добираем кандидатов поиском по треку, их проверит тот же цикл
                    _cand_early = any(
                        r.get("id") != chosen_rel.get("id")
                        and (str(r.get("publish_date") or "") or "")[:10]
                        and (str(r.get("publish_date") or "") or "")[:10] < cd
                        for r in cands)
                    if not _cand_early:
                        _tc = _search_by_track(artist, title) or []
                        _seen = {r.get("id") for r in cands if isinstance(r, dict)}
                        _tc = [r for r in _tc
                               if isinstance(r, dict) and r.get("id") and r.get("id") not in _seen]
                        if _tc:
                            print(f"  Beatport: пара дат: в альбомной выдаче раннего нет — добираю {len(_tc)} канд. поиском по треку «{title}»")
                            cands = cands + _tc
                    pchecked = 0
                    for rel in cands:
                        if pchecked >= 3:
                            break
                        if rel.get("id") == chosen_rel.get("id"):
                            continue
                        rd = (str(rel.get("publish_date") or rel.get("release_date") or "") or "")[:10]
                        # №23/№24: у кандидата из поиска по треку нет ни даты, ни артистов —
                        # добираем карточку релиза по id (как в ветке каталожника, строка ~710)
                        if (not rd or not (rel.get("artists") or [])) and rel.get("id"):
                            _card = _call(f"https://api.beatport.com/v4/catalog/releases/{rel['id']}/")
                            if isinstance(_card, dict):
                                if not rd:
                                    rd = (str(_card.get("publish_date") or _card.get("new_release_date") or "").strip())[:10]
                                    if rd:
                                        rel["publish_date"] = rd
                                        print(f"  Beatport: пара дат: «{rel.get('name')}» — дата добрана по id: {rd}")
                                if not (rel.get("artists") or []):
                                    _arts = _card.get("artists")
                                    if isinstance(_arts, list) and _arts:
                                        rel["artists"] = _arts
                                        _pa = ", ".join((a.get("name") or "") if isinstance(a, dict) else str(a) for a in _arts) or "?"
                                        print(f"  Beatport: пара дат: «{rel.get('name')}» — артисты добраны по id: {_pa}")
                        if not rd or rd >= cd:
                            continue
                        # №19.2: ранний релиз обязан нести всех артистов файла —
                        # чужой одноимённый сингл пары дат не получает
                        if not _artist_matches_all(rel.get("artists") or [], artist):
                            _pa = ", ".join((a.get("name") or "") if isinstance(a, dict) else str(a) for a in (rel.get("artists") or [])) or "?"
                            print(f"  Beatport: пара дат: кандидат «{rel.get('name')}» ({rd}, {_pa}) отклонён — артисты не совпали с файлом")
                            continue
                        pchecked += 1
                        e2 = _entry_from(rel, data, title, False, require_track=True,
                                         strict_name="\u0440\u0430\u043d\u043d\u0438\u0439 \u0440\u0435\u043b\u0438\u0437 (\u043f\u0430\u0440\u0430)", title_alt=title_alt, file_dur=file_dur)
                        if e2:
                            nm = _canon_rel_name_match(rel.get("name") or "", title or "") if title else None
                            ftype = "Single" if nm is not None else "EP"
                            ent["released_first"] = rd
                            ent["second_released"] = _fmt_date(cd)
                            ent["first_type"] = ftype
                            ent["single_confirmed"] = 1
                            # №19.4: кто именно найден ранним релизом — имя и артисты
                            _pa = ", ".join((a.get("name") or "") if isinstance(a, dict) else str(a) for a in (rel.get("artists") or [])) or "?"
                            print(f"  Beatport: \u043f\u0430\u0440\u0430 \u0434\u0430\u0442 \u2014 {ftype} {_fmt_date(rd)} «{rel.get('name')}» ({_pa}) \u0432\u044b\u0448\u043b\u0430 \u0440\u0430\u043d\u044c\u0448\u0435, {_fmt_date(cd)} \u2014 \u0432\u0442\u043e\u0440\u044b\u043c")
                            break
                    # №20.1: pair-чек на этом релизе выполнен (нашла пара или нет) -
                    # кеш-маршрут больше не будет пропускать проверку раннего релиза
                    # №22.1: тишина при промахе недопустима — вердикт pair-чека в лог
                    if not ent.get("released_first"):
                        _pv = "; ".join(
                            f"«{r.get('name') or '?'}» ({(str(r.get('publish_date') or '')[:10]) or '?'})"
                            for r in cands if r.get("id") != chosen_rel.get("id")
                        ) or "кандидатов с более ранней датой нет"
                        print(f"  Beatport: пара дат: ранний релиз не найден — кандидаты: {_pv}")
                    ent["pair_done"] = 1
            else:
                cache[key] = {"ts": time.time(), "none": 1}
                _save_cache(cache)
                print("  Beatport: \u0440\u0435\u043b\u0438\u0437 \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d \u0438\u043b\u0438 \u0442\u0440\u0435\u043a \u043d\u0435 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043d \u0442\u0440\u0435\u043a\u043b\u0438\u0441\u0442\u043e\u043c")
                return
        else:
            rel = _search_va(album, expect=_expect_date(data))
            strict = rel is not None
            if not isinstance(rel, dict) or not rel.get("id"):
                cache[key] = {"ts": time.time(), "none": 1}
                _save_cache(cache)
                print("  Beatport: \u0440\u0435\u043b\u0438\u0437 \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d")
                return
            ent = _entry_from(rel, data, title, strict,
                              require_track=require_track, strict_name=strict_name,
                              title_alt=title_alt, file_dur=file_dur)
    if not ent:
        if track_mode:
            # vse kandidaty otbrosheny proverkoy treklista - ne keshiruem "naydeno"
            cache[key] = {"ts": time.time(), "none": 1}
            _save_cache(cache)
        return
    if not any([ent.get("catalog"), ent.get("label"), ent.get("date"), ent.get("genre")]):
        # kartochka pustaya - ne keshiruem kak "naydeno", chtoby ne blokirovat retrai
        cache[key] = {"ts": time.time(), "none": 1}
        _save_cache(cache)
        print("  Beatport: \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0430 \u0440\u0435\u043b\u0438\u0437\u0430 \u043f\u0443\u0441\u0442\u0430 \u2014 \u043f\u0440\u043e\u043f\u0443\u0441\u043a\u0430\u044e")
        return
    cache[key] = ent
    _save_cache(cache)
    _apply(data, ent, need)
