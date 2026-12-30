# -*- coding: utf-8 -*-
"""
OK Service — авто-збирач ноутбуків із Telegram-каналу.

Пише у ДВА файли:
  index.html             — перші INDEX_CARDS (найновіші), між <!--LAPTOPS:START-->…<!--LAPTOPS:END-->
  noutbuky-bu/index.html — усі знайдені (стеля MAX_CARDS), між <!--LAPTOPS40:START-->…<!--LAPTOPS40:END-->

Фото зберігаються окремими файлами в теку img/ і підвантажуються ліниво
(loading="lazy") — сторінка відкривається швидко навіть на мобільному.

ВАЖЛИВО: чистка теки img/ видаляє ЛИШЕ файли виду 1234_0.jpg (фото ноутбуків).
Будь-які інші файли не чіпаються. Фото для сайту лежать окремо в теці foto/.

Крім карток, скрипт автоматично оновлює:
  • перелік брендів у текстах сторінки /noutbuky-bu/ (лише ті, що є в наявності);
  • розмітку товарів для Google між <!--PRODUCTS-LD:START-->…<!--PRODUCTS-LD:END-->;
  • дати змін головної й каталогу у sitemap.xml.
"""
import re, io, os, html, json, datetime, urllib.parse, requests
from bs4 import BeautifulSoup
from PIL import Image

CHANNEL = "ok_0683627070"
DM_LINK = "https://t.me/+380683627070"      # чат за номером — без передзаповнення
DM_USER = "OkServiceKhm"                    # ім'я користувача — лише воно дозволяє ?text=
INDEX = "index.html"
SHOP = "noutbuky-bu/index.html"

MAX_CARDS = 200         # стеля на сторінці /noutbuky-bu/ (беремо все, що є в каналі)
INDEX_CARDS = 3         # скільки найновіших показувати на головній
MAX_PAGES = 40          # скільки сторінок каналу гортати; вистачає до найпершого поста
MAX_PHOTOS_PER_CARD = 6
INDEX_PHOTOS_PER_CARD = 1   # на головній — по одному фото на картку
IMG_DIR = "img"
IMG_MAXSIDE = 1000
IMG_QUALITY = 74
SITE = "https://okservice.com.ua"
SITEMAP = "sitemap.xml"
# FULL_REFRESH=1 — заново завантажити всі фото (раз на день і при ручному запуску).
# В інших запусках уже збережені фото не качаємо повторно: так швидше й менше запитів до Telegram.
FULL_REFRESH = os.environ.get("FULL_REFRESH", "1") == "1"

# Бренди, які скрипт уміє впізнати в назві: ключ — перше слово назви, значення — як писати на сайті
BRANDS = {"hp": "HP", "dell": "Dell", "lenovo": "Lenovo", "thinkpad": "Lenovo", "acer": "Acer", "asus": "ASUS",
          "msi": "MSI", "xiaomi": "Xiaomi", "redmibook": "Xiaomi", "apple": "Apple", "macbook": "Apple",
          "fujitsu": "Fujitsu", "samsung": "Samsung", "toshiba": "Toshiba", "dynabook": "Dynabook",
          "huawei": "Huawei", "honor": "Honor", "microsoft": "Microsoft", "surface": "Microsoft",
          "razer": "Razer", "gigabyte": "Gigabyte", "lg": "LG", "sony": "Sony", "panasonic": "Panasonic",
          "medion": "Medion", "alienware": "Alienware"}

SKIP = ["продано", "prodano"]; RESERVED = ["резерв", "reserve"]

# У каналі трапляються не лише ноутбуки: МФУ, монітор, зарядна станція, ПК.
# Сторінка називається «Ноутбуки б/в», тому за замовчуванням вони не потрапляють
# у каталог. Щоб показувати геть усе, постав ONLY_LAPTOPS = False.
ONLY_LAPTOPS = True
NOT_LAPTOP = ("мфу", "принтер", "монітор", "зарядна станція", "powerbank",
              "power bank", "павербанк", "системний блок", "персональний комп")

# фото ноутбуків мають вигляд 5688_0.jpg — лише такі файли можна прибирати
PHOTO_NAME = re.compile(r"^\d+_\d+\.jpg$")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Referer": "https://t.me/"}

EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
 "\U00002190-\U000021FF\U00002B00-\U00002BFF\U0000FE00-\U0000FE0F\U0000200D"
 "\U000023E9-\U000023FA\U00002B50\U0000274C\U00002705\U0000203C\U00002049]+", flags=re.UNICODE)

LB_MODEL = ("Виробник", "Модель")
LB_SCREEN = ("Екран", "Дисплей", "Матриця")
LB_CPU = ("Процесор", "CPU")
LB_RAM = ("Оперативна пам", "ОЗП", "RAM", "Оперативка", "Память", "Пам'ять")
LB_STORAGE = ("Накопичувач", "Диск", "SSD", "HDD", "Накопич")
LB_GPU = ("Відео", "Відеокарта", "Графіка", "GPU")
LB_PRICE = ("Ціна", "Вартість")


def clean(t):
    t = EMOJI.sub("", t or "")
    t = t.replace("\u2019", "'").replace("`", "'").replace("\u00b4", "'")
    return re.sub(r"[ \t]{2,}", " ", t).strip(" \u00a0·•▪-—:!")


def esc(t):
    return html.escape(clean(t))


def field(text, labels):
    for line in text.splitlines():
        lc = clean(line); low = lc.lower()
        for lab in labels:
            if low.startswith(lab.lower()):
                return clean(lc.split(":", 1)[1] if ":" in lc else lc[len(lab):])
    return ""


def battery(text):
    line = next((l for l in text.splitlines() if re.search(r"акумулятор|батаре", l, re.I)), "")
    if not line:
        return ""
    val = line.split(":", 1)[1] if ":" in line else line
    out = []
    mp = re.search(r"(\d{1,3})\s*%", val)
    if mp:
        n = int(mp.group(1))
        out.append(f"стан {100-n}%" if re.search(r"знош|знос", line, re.I) else f"стан {n}%" if re.search(r"початков", line, re.I) else f"{n}%")
    cap = re.search(r"(\d+)\s*(?:вт·год|вт|ват|wh)", val, re.I)
    if cap:
        out.append(f"{cap.group(1)} Вт·год")
    return clean(" · ".join(out)) if out else clean(val)


def price(text):
    raw = field(text, LB_PRICE)
    d = re.sub(r"\D", "", raw.split("грн")[0])
    return (f"{int(d):,}".replace(",", " ") + " грн") if d else clean(raw)


def is_laptop(text):
    low = text.lower()
    if not any(w in low for w in ("ціна", "вартість")):
        return False
    if any(w in low for w in SKIP):
        return False
    if ONLY_LAPTOPS:
        # дивимось лише перші рядки — там назва товару, а не опис
        head = "\n".join(low.splitlines()[:3])
        if any(w in head for w in NOT_LAPTOP):
            return False
    return True


def fetch(url):
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return r.text


def parse(page):
    soup = BeautifulSoup(page, "html.parser"); msgs = []; ids = []
    for m in soup.select(".tgme_widget_message"):
        post = m.get("data-post")
        if not post or "/" not in post:
            continue
        pid = int(post.split("/")[1]); ids.append(pid)
        te = m.select_one(".tgme_widget_message_text")
        text = te.get_text("\n") if te else ""
        if not text.strip():
            continue
        photos = []
        for w in m.select(".tgme_widget_message_photo_wrap"):
            mm = re.search(r"background-image:url\('([^']+)'\)", w.get("style", ""))
            if mm:
                photos.append(mm.group(1))
        t = m.select_one(".tgme_widget_message_date time")
        date = t.get("datetime") if t and t.get("datetime") else ""
        msgs.append(dict(pid=pid, post=post, text=text, photos=photos, date=date))
    return msgs, (min(ids) if ids else None)


def collect():
    found = {}; url = f"https://t.me/s/{CHANNEL}"
    for _ in range(MAX_PAGES):
        msgs, min_id = parse(fetch(url))
        for it in msgs:
            found.setdefault(it["pid"], it)
        if len([i for i in found.values() if is_laptop(i["text"])]) >= MAX_CARDS or not min_id:
            break
        url = f"https://t.me/s/{CHANNEL}?before={min_id}"
    laptops = [i for i in found.values() if is_laptop(i["text"])]
    laptops.sort(key=lambda x: -x["pid"])
    return laptops[:MAX_CARDS]


def save_photo(url, pid, idx):
    """Завантажує фото, стискає й зберігає у теку img/. Повертає шлях і розміри."""
    fn = f"{IMG_DIR}/{pid}_{idx}.jpg"
    try:
        r = requests.get(url, headers=UA, timeout=40)
        if r.status_code != 200 or len(r.content) < 1000:
            return None
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        w, h = im.size
        k = min(1.0, IMG_MAXSIDE / max(w, h))
        if k < 1.0:
            im = im.resize((int(w * k), int(h * k)), Image.LANCZOS)
        os.makedirs(IMG_DIR, exist_ok=True)
        im.save(fn, "JPEG", quality=IMG_QUALITY, optimize=True, progressive=True)
        return {"src": fn, "w": im.size[0], "h": im.size[1]}
    except Exception:
        return None


def saved_photo(pid, idx):
    """Уже збережене фото з теки img/ — або None, якщо його немає чи файл пошкоджений."""
    fn = f"{IMG_DIR}/{pid}_{idx}.jpg"
    try:
        with Image.open(fn) as im:
            return {"src": fn, "w": im.size[0], "h": im.size[1]}
    except Exception:
        return None


def title_of(text):
    # старий вигляд допису: «Виробник: …»; новий: окремий рядок, що починається з бренду («HP ProBook 450 G7»)
    branded = next((clean(l)[:70] for l in text.splitlines() if ":" not in l and brand_of(clean(l))), "")
    return field(text, LB_MODEL) or branded or next((clean(l)[:70] for l in text.splitlines() if clean(l) and ":" not in clean(l)[:24] and not clean(l).lower().startswith(("ціна", "вартість", "стан", "гарантія"))), "Товар")


def is_reserved(text):
    return any(w in text.lower()[:60] for w in RESERVED)


def brand_of(title):
    m = re.match(r"[A-Za-z]+", title.strip())
    return BRANDS.get(m.group(0).lower(), "") if m else ""


def brands_in_stock(items):
    """Бренди з наявних ноутбуків: спершу ті, яких найбільше."""
    cnt = {}
    for it in items:
        b = brand_of(title_of(it["text"]))
        if b:
            cnt[b] = cnt.get(b, 0) + 1
    return [b for b, _ in sorted(cnt.items(), key=lambda x: (-x[1], x[0]))]


def update_brands(src, brands):
    """Підставляє наявні бренди у вступ і в описи сторінки каталогу."""
    if not brands:
        return src
    src = re.sub(r'(<span id="brand-list">)[^<]*(</span>)',
                 lambda m: m.group(1) + ", ".join(brands) + m.group(2), src)
    # в описах для пошуку й соцмереж місця мало — перші п'ять
    return re.sub(r'(content="Вживані ноутбуки зі США та Європи у Хмельницькому: )[^."]*(\.)',
                  lambda m: m.group(1) + ", ".join(brands[:5]) + m.group(2), src)


def products_ld(items):
    """Розмітка schema.org: товар, ціна, стан «вживаний», наявність."""
    out = []
    for it in items:
        text, title = it["text"], title_of(it["text"])
        amount = re.sub(r"\D", "", price(text))
        if not amount:
            continue
        specs = [field(text, l) for l in (LB_SCREEN, LB_CPU, LB_RAM, LB_STORAGE, LB_GPU)]
        bat = battery(text)
        p = {"@type": "Product", "name": title, "sku": str(it["pid"]),
             "url": f"{SITE}/noutbuky-bu/#lap-{it['pid']}",
             "description": "Вживаний ноутбук. " + "; ".join(x for x in specs if x)
                            + (f"; акумулятор: {bat}" if bat else "") + ".",
             "offers": {"@type": "Offer", "price": amount, "priceCurrency": "UAH",
                        "itemCondition": "https://schema.org/UsedCondition",
                        "availability": "https://schema.org/" + ("OutOfStock" if is_reserved(text) else "InStock"),
                        "url": f"{SITE}/noutbuky-bu/#lap-{it['pid']}",
                        "seller": {"@type": "Organization", "name": "OK Service"}}}
        if brand_of(title):
            p["brand"] = {"@type": "Brand", "name": brand_of(title)}
        pics = [f"{SITE}/{x['src']}" for x in it.get("photos_local", [])]
        if pics:
            p["image"] = pics
        out.append({"@type": "ListItem", "position": len(out) + 1, "item": p})
    if not out:
        return ""
    data = {"@context": "https://schema.org", "@type": "ItemList", "name": "Б/в ноутбуки в наявності",
            "numberOfItems": len(out), "itemListElement": out}
    # «</» екрануємо, щоб текст з Telegram не міг закрити тег <script>
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{body}</script>'


def touch_sitemap(paths):
    """Ставить сьогоднішню дату сторінкам, які справді змінилися."""
    if not paths or not os.path.isfile(SITEMAP):
        return
    src = open(SITEMAP, encoding="utf-8").read()
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    new = src
    for p in paths:
        new = re.sub(r"(<loc>" + re.escape(SITE + p) + r"</loc>\s*<lastmod>)[^<]*(</lastmod>)",
                     lambda m: m.group(1) + today + m.group(2), new)
    if new != src:
        open(SITEMAP, "w", encoding="utf-8").write(new)
        print("  sitemap: дати оновлено")


def fmt_date(dt):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", dt or "")
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else ""


def card(it, shop=False):
    """shop=True — картка для сторінки /noutbuky-bu/ (кнопка «Замовити» з копіюванням тексту)."""
    text = it["text"]
    title = title_of(text)
    pr = price(text)
    rows = [("Екран", field(text, LB_SCREEN)),
            ("Процесор", field(text, LB_CPU)),
            ("Оперативна пам'ять", field(text, LB_RAM)),
            ("Накопичувач", field(text, LB_STORAGE)),
            ("Відео", field(text, LB_GPU)),
            ("Акумулятор", battery(text))]
    # підпис (k) — наш власний текст, екранувати не треба; значення (v) — з Telegram, екрануємо
    specs = "".join(f'<li><span class="k">{k}</span><span class="v">{esc(v)}</span></li>'
                    for k, v in rows if v)
    imgs = "".join(
        f'<img src="/{p["src"]}" alt="{esc(title)}" width="{p["w"]}" height="{p["h"]}" '
        f'loading="lazy" decoding="async">'
        for p in (it.get("photos_local", []) if shop else it.get("photos_local", [])[:INDEX_PHOTOS_PER_CARD])
    ) or '<img alt="Фото у Telegram">'
    date = fmt_date(it["date"])
    resv = is_reserved(text); date_html = ('<div class="lap-date" style="color:#C0392B;font-weight:700">● В резерві</div>' if resv else (f'<div class="lap-date">Додано {date}</div>' if date else ""))
    post_url = f"https://t.me/{it['post']}"

    raw = (f"Добрий день! Цікавить {clean(title)} — {clean(pr)}. Бачу, що він у резерві — напишіть, будь ласка, якщо звільниться." if resv else f"Добрий день! Цікавить {clean(title)} — {clean(pr)}")
    if shop:
        href = f"https://t.me/{DM_USER}?text={urllib.parse.quote(raw)}"
        cta = (f'<a class="btn btn-tg lap-order" href="{href}" target="_blank" rel="noopener" '
               f'data-msg="{html.escape(raw, quote=True)}">{"Написати, якщо звільниться" if resv else "Замовити"}</a>' f'<a class="btn btn-wa lap-order" href="https://wa.me/380683627070?text={urllib.parse.quote(raw)}" target="_blank" rel="noopener" data-msg="{html.escape(raw, quote=True)}">WhatsApp</a>')
    else:
        cta = f'<a class="btn btn-tg lap-order" href="https://t.me/{DM_USER}?text={urllib.parse.quote(raw)}" target="_blank" rel="noopener" data-msg="{html.escape(raw, quote=True)}">Забронювати</a>'

    # якір #lap-1234 — щоб на конкретний ноутбук можна було дати посилання (лише в каталозі)
    anchor = f' id="lap-{it["pid"]}"' if shop else ""
    return f'''      <article class="lap"{anchor}>
        <div class="lap-gallery">{imgs}</div>
        <div class="lap-body">
          {date_html}
          <h3>{esc(title)}</h3>
          <ul class="lap-specs">{specs}</ul>
          <div class="lap-price">{esc(pr)}</div>
          <div class="lap-cta">
            {cta}
            <a class="lap-more" href="{post_url}" target="_blank" rel="noopener">деталі →</a>
          </div>
        </div>
      </article>'''


def write_block(path, start, end, grid, label):
    """Обережний запис: якщо файлу чи міток немає — просто попереджаємо й нічого не ламаємо."""
    if not os.path.isfile(path):
        print(f"! {label}: файлу {path} немає — пропускаю.")
        return False
    src = open(path, encoding="utf-8").read()
    if start not in src or end not in src:
        print(f"! {label}: у {path} немає міток {start}/{end} — пропускаю.")
        return False
    i, j = src.index(start), src.index(end)
    if j < i:
        print(f"! {label}: мітки у {path} стоять у неправильному порядку — пропускаю.")
        return False
    new = src[:i] + start + "\n      " + grid + "\n      " + src[j:]
    if new != src:
        open(path, "w", encoding="utf-8").write(new)
        print(f"  {label}: оновлено ({path})")
    else:
        print(f"  {label}: без змін ({path})")
    return True


def main():
    before = {p: open(p, encoding="utf-8").read() for p in (INDEX, SHOP) if os.path.isfile(p)}
    items = collect()
    if not items:
        print("Не знайдено ноутбуків — сторінки не змінюю.")
        return

    used, total = set(), 0
    for it in items:
        local = []
        for idx, u in enumerate(it["photos"][:MAX_PHOTOS_PER_CARD]):
            old = saved_photo(it["pid"], idx)
            # якщо Telegram не віддав фото — лишаємо попереднє, а не порожню картку
            p = old if (old and not FULL_REFRESH) else (save_photo(u, it["pid"], idx) or old)
            if p:
                local.append(p)
                used.add(p["src"])
        it["photos_local"] = local
        total += len(local)

    # прибрати знімки, яких уже немає серед актуальних (лише файли виду 1234_0.jpg)
    if os.path.isdir(IMG_DIR):
        for f in os.listdir(IMG_DIR):
            if not PHOTO_NAME.match(f):
                continue
            p = f"{IMG_DIR}/{f}"
            if p not in used:
                try:
                    os.remove(p)
                except OSError:
                    pass

    # 1) головна — перші INDEX_CARDS
    top = items[:INDEX_CARDS]
    grid_index = ('<div class="lap-grid">\n'
                  + "\n".join(card(i, shop=False) for i in top)
                  + "\n      </div>")
    ok_index = write_block(INDEX, "<!--LAPTOPS:START-->", "<!--LAPTOPS:END-->",
                           grid_index, f"головна ({len(top)} шт.)")

    # 2) сторінка магазину — усі
    grid_shop = ('<div class="lap-grid">\n'
                 + "\n".join(card(i, shop=True) for i in items)
                 + "\n      </div>")
    write_block(SHOP, "<!--LAPTOPS40:START-->", "<!--LAPTOPS40:END-->",
                grid_shop, f"магазин ({len(items)} шт.)")

    # 3) бренди в текстах і розмітка товарів для Google
    write_block(SHOP, "<!--PRODUCTS-LD:START-->", "<!--PRODUCTS-LD:END-->",
                products_ld(items), "розмітка товарів")
    if os.path.isfile(SHOP):
        src = open(SHOP, encoding="utf-8").read()
        new = update_brands(src, brands_in_stock(items))
        if new != src:
            open(SHOP, "w", encoding="utf-8").write(new)
            print("  бренди в текстах: оновлено")

    # 4) дати у sitemap — лише для сторінок, що змінилися
    urls = {INDEX: "/", SHOP: "/noutbuky-bu/"}
    touch_sitemap([urls[p] for p, old in before.items()
                   if open(p, encoding="utf-8").read() != old])

    if not ok_index:
        print("! УВАГА: головну не оновлено. Перевір мітки LAPTOPS:START / LAPTOPS:END.")

    print(f"Готово: {len(items)} ноутбуків, фото збережено: {total}.")


if __name__ == "__main__":
    main()
