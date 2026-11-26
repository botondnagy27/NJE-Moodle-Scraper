# Moodle scraper

Python script, amely letölti a Moodle-ben elérhető tananyagaidat (jegyzetek, prezentációk, oldalak, mappák) offline használatra. Felhasználónévvel és jelszóval lép be, **egyetemi SSO (SimpleSAML) esetén is**, és a későbbi futtatásoknál csak az újonnan feltöltött vagy módosított fájlokat tölti le.

Az NJE e-learning rendszeréhez készült, de más, a Moodle mobilos webszolgáltatását (`moodle_mobile_app`) engedélyező Moodle-lel is működhet.

## Funkciók

- Automatikus belépés felhasználónévvel és jelszóval, SSO-val is
- Minden beiratkozott kurzus letöltése `kurzus / szekció / fájl` szerkezetben
- Inkrementális letöltés: csak az új, törölt vagy a tanár által módosított fájlokat tölti le
- Token mentése, így a következő futtatásnál nem kell újra végigmenni a belépésen
- Fájlnevek tisztítása Windowsra és Linuxra (tiltott karakterek, `.part` fájl a félbehagyott letöltésekhez)
- Ha az automatikus belépés nem sikerül, bekéri a böngészőből kimásolt tokent

## Követelmények

- Python 3.8 vagy újabb
- A `requests` csomag

```
pip install requests
```

## Telepítés és használat

1. Töltsd le a repót:
   ```
   git clone https://github.com/botondnagy27/NJE-Moodle-Scraper.git
   cd NJE-Moodle-Scraper
   ```
2. Töltsd ki a config fájlt:
   ```
   notepad config.py
   ```
3. Futtasd:
   ```
   python moodle-scraper.py
   ```

Az első futtatás minden tananyagot letölt a `moodle_downloads` mappába, a későbbiek már csak a változásokat.

## Konfiguráció (`config.py`)

| Beállítás | Leírás |
|---|---|
| `MOODLE_URL` | A Moodle oldal címe |
| `MOODLE_USERNAME` | Felhasználónév |
| `MOODLE_PASSWORD` | Jelszó |
| `MOODLE_TOKEN` | Opcionális. Ha megadod, ezt használja a belépés helyett |
| `DOWNLOAD_DIR` | Ide menti a fájlokat (alapértelmezés: `moodle_downloads`) |
| `STATE_FILE` | A letöltések nyilvántartása (alapértelmezés: `last_check.json`) |
| `TOKEN_FILE` | Az elmentett token helye (alapértelmezés: `token.txt`) |
| `DEBUG` | `True` esetén kiírja, melyik belépési lépésnél tart (jelszót nem ír ki) |

## Hogyan működik a belépés?

A Moodle `login/token.php` végpontja csak a Moodle saját jelszavával működik. Ha az egyetem SSO-t használ, ott nincs helyi jelszó, ezért a script a böngésző folyamatát utánozza:

1. Megnyitja az `admin/tool/mobile/launch.php` oldalt, amely átirányít a bejelentkező oldalra.
2. Beküldi a felhasználónevet és a jelszót, majd követi az SSO automatikus űrlapjait.
3. A végén elkapja a `moodlemobile://token=...` átirányítást, és kidekódolja belőle a tokent.
4. A tokent ellenőrzi, és elmenti a `token.txt` fájlba.

A token használatának sorrendje: `MOODLE_TOKEN` a configban → mentett `token.txt` → automatikus belépés → klasszikus `token.php` → kézi beillesztés.

## Mappaszerkezet

```
moodle_downloads/
└── Kurzus neve/
    └── Szekció neve/
        ├── jegyzet.pdf
        └── Oldal vagy mappa neve/
            └── index.html
```

A sima fájlok közvetlenül a szekció mappájába kerülnek. Az oldalak, könyvek és mappák saját almappát kapnak, hogy a több `index.html` ne írja felül egymást.

## Hibaelhárítás

**`Login error` / a belépés nem sikerül**
Állítsd be a `config.py`-ban a `DEBUG = True` értéket, és futtasd újra. A kimenetből látszik, hol akad el a folyamat.

**A belépési oldal újra megjelenik**
Valószínűleg hibás a felhasználónév vagy a jelszó.

**Kétlépcsős azonosítás vagy captcha van a belépésen**
Az automatikus belépés ezt nem tudja kezelni. Szerezd meg a tokent a böngészőből:
1. Jelentkezz be a Moodle-be.
2. Nyisd meg az F12 → Network fület, és pipáld be a *Preserve log* opciót.
3. Nyisd meg ezt a címet: `https://<moodle-cím>/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=12345&urlscheme=moodlemobile`
4. Az utolsó `launch.php` sor *Response Headers → Location* értéke `moodlemobile://token=...` alakú. Futtatáskor, ha az automatikus belépés nem sikerül, a script bekéri ezt a sort. Másold be, és ő kidekódolja és elmenti a tokent.

**`invalidtoken`**
A mentett token lejárt. A script ilyenkor magától új tokent kér a jelszavas belépéssel. Ha ez sem megy, töröld a `token.txt` fájlt.

## Biztonság

- A `config.py` a jelszavadat, a `token.txt` pedig egy tokent tartalmaz, **ami ugyanúgy hozzáférést ad a fiókodhoz, mint a jelszó**. Ezeket soha ne oszd meg senkivel. 

## Korlátok

- Csak a Moodle-ben fájlként tárolt tartalmat tölti le. A külső hivatkozásokat, fórumokat, feladatbeadásokat és kvízeket nem.
- Az oldalak HTML-je a Moodle szerkesztőjének nyers tartalma, további formázás lehet szükséges (JS,CSS).
- Nem hivatalos eszköz: a Moodle mobilos webszolgáltatását használja, amit az egyetem kikapcsolhat.

## Jogi megjegyzés

Személyes használatra készült, a saját kurzusaid anyagainak mentéséhez. Tartsd be az egyetem szabályzatát, és a letöltött tananyagot ne terjeszd, mert a szerzői jog az oktatóké és az egyetemé.

> [!NOTE]
> Based on: https://github.com/zedsalim/moodle-scraper (THX!)
