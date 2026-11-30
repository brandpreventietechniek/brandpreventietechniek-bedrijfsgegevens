"""Werkt de data-bestanden bij vanaf brandpreventietechniek.nl en brandpreventietechniek.be.

Haalt rustig op (1 verzoek per ~2 seconden) en schrijft per land:
- data/paginas-{nl,be}.json              pagina's uit menu en footer: titel, URL, samenvatting
- data/prijzen-{nl,be}.json              tarieven uit /prijzenlijst/
- data/veelgestelde-vragen-{nl,be}.json  vragen en antwoorden uit /faq/
- data/kennisbank-{nl,be}.json + kennisbank-{nl,be}.md
                                          alle artikelen uit /kennisbank/: titel, URL, samenvatting,
                                          kort antwoord, onderwerpen en veelgestelde vragen (met link)
data/bedrijf.json wordt niet automatisch gewijzigd.
Faalt een onderdeel, dan blijft het bestaande bestand ongewijzigd.
"""
import datetime
import html
import json
import re
import sys
import time
import urllib.request

SITES = {
    "nl": "https://brandpreventietechniek.nl",
    "be": "https://brandpreventietechniek.be",
}
UA = "Mozilla/5.0 (compatible; BPT-bedrijfsgegevens-update; +https://github.com/brandpreventietechniek/brandpreventietechniek-bedrijfsgegevens)"
TODAY = datetime.date.today().isoformat()
SKIP = ("/wp-", "/feed", "/privacy", "/cookie", "/algemene-voorwaarden", "personeelspas", "/offerte", "/contact")
TAIL = re.compile(r"^(ook in uw gemeente|lees ook|onze diensten|bronnen en regelgeving|uitgelegd door onze specialisten|"
                  r"wij regelen het voor u|ook relevant voor u|meer binnen|direct contact|veelgestelde vragen|verder lezen|advies op maat)", re.I)


def fetch(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read().decode("utf-8", "ignore")
            time.sleep(2)
            return body
        except Exception as e:  # noqa: BLE001
            print(f"  poging {i + 1} mislukt voor {url}: {e}", file=sys.stderr)
            time.sleep(6 * (i + 1))
    return None


def text(s):
    s = re.sub(r"(?s)<(svg|style|script|template|noscript)\b.*?</\1>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(f"geschreven: {path}")


def main_part(h):
    s = h.find("<main")
    s = s if s >= 0 else 0
    e = h.find('id="footerwrap"')
    return h[s:e] if e > s else h[s:]


def norm(base, u):
    if u.startswith("/"):
        u = base + u
    return u if u.endswith("/") else u + "/"


def site_pages(base):
    home = fetch(base + "/")
    if not home:
        return None
    dom = re.escape(base.split("//")[1])
    urls = set()
    i = home.find("<nav")
    if i >= 0:
        urls |= set(re.findall(r'href="(https://' + dom + r'/[^"#?]*)"', home[i:home.find("</nav>", i)]))
    f = home[home.find('id="footerwrap"'):] if 'id="footerwrap"' in home else ""
    if "Werkgebied" in f:
        f = f[: f.find("Werkgebied")]
    urls |= set(re.findall(r'href="(https://' + dom + r'/[^"#?]*)"', f))
    urls |= set(re.findall(r'href="(/[a-z0-9-]+/?)"', f))
    urls = {norm(base, u) for u in urls} | {base + "/"}
    if base.endswith(".nl"):
        urls.add(base + "/michaelboon/")
    return sorted(u for u in urls if not any(s in u for s in SKIP))


def page_info(u, h):
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
    md = re.search(r'<meta name="description" content="([^"]*)"', h)
    t = re.search(r"<title>(.*?)</title>", h, re.S)
    return {
        "pagina": text(h1.group(1)) if h1 else (text(t.group(1)) if t else u),
        "url": u,
        "samenvatting": html.unescape(md.group(1)) if md else None,
    }


def pages(cc):
    base = SITES[cc]
    urls = site_pages(base)
    if not urls:
        return None
    out = []
    for u in urls:
        h = fetch(u)
        if h:
            out.append(page_info(u, h))
    return {"bron": base, "opgehaald": TODAY, "paginas": out} if out else None


def price_value(s):
    return float(s.replace("€", "").strip().split()[0].replace(".", "").replace(",", "."))


def prices_nl(h, base):
    items = []
    for a, b in re.findall(r'<tr([^>]*data-bpt-name="[^"]*"[^>]*)>(.*?)</tr>', h, re.S):
        at = dict(re.findall(r'data-bpt-([a-z]+)="([^"]*)"', a))
        cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", b, re.S)]
        prijs = next((c for c in cells if c.startswith("€")), None)
        if not prijs:
            continue
        nrm = next((c for c in cells if re.match(r"(NEN|NTA|SCIOS)", c)), None)
        item = {"id": at.get("id"), "omschrijving": html.unescape(at.get("name", "")),
                "staffel": html.unescape(at.get("staffel", "")) or None, "norm": nrm,
                "prijs_eur_excl_btw": price_value(prijs)}
        items.append({k: v for k, v in item.items() if v not in (None, "")})
    return items


def prices_be(h, base):
    items = []
    for m in re.finditer(r"<table[^>]*bpt-svc-price-table[^>]*>(.*?)</table>", h, re.S):
        heads = re.findall(r"<h[23][^>]*>(.*?)</h[23]>", h[: m.start()], re.S)
        cat = text(heads[-1]) if heads else None
        for r in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1), re.S):
            cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            prijs = next((c for c in cells if c.startswith("€")), None)
            if not prijs or len(cells) < 2:
                continue
            item = {"categorie": cat, "artikelcode": cells[0] if re.match(r"^\d+$", cells[0]) else None,
                    "omschrijving": cells[1] if re.match(r"^\d+$", cells[0]) else cells[0],
                    "prijs_eur_excl_btw": price_value(prijs)}
            items.append({k: v for k, v in item.items() if v not in (None, "")})
    return items


def prices(cc):
    base = SITES[cc]
    h = fetch(base + "/prijzenlijst/")
    if not h:
        return None
    items = prices_nl(h, base) if cc == "nl" else prices_be(h, base)
    if not items:
        return None
    ver = re.search(r"Prijslijst · versie ([0-9-]+)", text(h))
    return {
        "bron": base + "/prijzenlijst/", "opgehaald": TODAY,
        "prijslijstversie": ver.group(1) if ver else None,
        "valuta": "EUR", "btw": "exclusief btw",
        "opmerking": "Prijzen zijn indicatief en exclusief btw; de offerte is leidend. Bij verschil geldt de prijzenlijst op de website.",
        "items": items,
    }


def faq(cc):
    base = SITES[cc]
    h = fetch(base + "/faq/")
    if not h:
        return None
    qa = []
    for d in re.findall(r"<details[^>]*>(.*?)</details>", h, re.S):
        m = re.search(r"<summary[^>]*>(.*?)</summary>(.*)", d, re.S)
        if m:
            q, a = text(m.group(1)), text(m.group(2))
            if q and a:
                qa.append({"vraag": q, "antwoord": a, "bron": base + "/faq/"})
    return {"bron": base + "/faq/", "opgehaald": TODAY, "vragen": qa} if qa else None


def ld_items(h):
    for s in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', h, re.S):
        try:
            yield json.loads(s)
        except Exception:  # noqa: BLE001
            continue


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def article(u, h):
    info = page_info(u, h)
    body = main_part(h)
    ka = re.search(r'class="[^"]*\bbpt-(?:ka|kort)\b[^"]*"[^>]*>(.*?)</(?:div|p|aside)>', body, re.S)
    kort = text(ka.group(1)) if ka else None
    if kort:
        kort = re.sub(r"^Kort antwoord:\s*", "", kort)
    heads = [text(x) for x in re.findall(r"<h2[^>]*>(.*?)</h2>", body, re.S)]
    heads = [x for x in heads if x and not TAIL.match(x)]
    vragen, gewijzigd = [], None
    seen = set()
    for d in ld_items(h):
        for o in walk(d):
            if o.get("@type") == "FAQPage":
                for q in o.get("mainEntity", []) or []:
                    name = text(str(q.get("name", "")))
                    ans = q.get("acceptedAnswer") or {}
                    ans = text(str(ans.get("text", ""))) if isinstance(ans, dict) else ""
                    if name and ans and name not in seen:
                        seen.add(name)
                        vragen.append({"vraag": name, "antwoord": ans})
            if not gewijzigd and o.get("dateModified") and o.get("@type") in ("WebPage", "Article", "BlogPosting"):
                gewijzigd = str(o["dateModified"])[:10]
    rec = dict(info)
    rec["bijgewerkt"] = gewijzigd
    rec["kort_antwoord"] = kort
    rec["onderwerpen"] = heads
    rec["vragen"] = vragen
    return {k: v for k, v in rec.items() if v not in (None, "", [])}


def kennisbank(cc, page_urls):
    base = SITES[cc]
    h = fetch(base + "/kennisbank/")
    if not h:
        return None
    dom = re.escape(base.split("//")[1])
    seg = main_part(h)
    links = set(re.findall(r'href="((?:https://' + dom + r')?/[a-z0-9-]+/)"', seg))
    links = {norm(base, u) for u in links}
    exclude = set(page_urls or []) | {base + "/kennisbank/"}
    links = sorted(u for u in links if u not in exclude and not any(s in u for s in SKIP))
    arts = []
    for u in links:
        ah = fetch(u)
        if ah:
            arts.append(article(u, ah))
    if not arts:
        return None
    return {"bron": base + "/kennisbank/", "opgehaald": TODAY,
            "opmerking": "Samenvatting per artikel; de volledige tekst staat op de website (zie url).",
            "artikelen": arts}


def kennisbank_md(cc, kb):
    land = "Nederland" if cc == "nl" else "België"
    lines = [f"# Kennisbank Brandpreventie Techniek – {land}", "",
             f"Bron: {kb['bron']} · opgehaald {kb['opgehaald']}. "
             "Per artikel de kern; de volledige uitleg staat op de website.", ""]
    for a in kb["artikelen"]:
        lines += [f"## {a['pagina']}", "", f"Bron: {a['url']}", ""]
        if a.get("kort_antwoord"):
            lines += [f"**Kort antwoord:** {a['kort_antwoord']}", ""]
        elif a.get("samenvatting"):
            lines += [a["samenvatting"], ""]
        if a.get("onderwerpen"):
            lines += ["Onderwerpen: " + " · ".join(a["onderwerpen"]), ""]
        for q in a.get("vragen", []):
            lines += [f"- **{q['vraag']}** {q['antwoord']}"]
        if a.get("vragen"):
            lines += [""]
    return "\n".join(lines).rstrip() + "\n"


def run(path, fn, *args):
    try:
        data = fn(*args)
    except Exception as e:  # noqa: BLE001
        print(f"fout bij {path}: {e}", file=sys.stderr)
        data = None
    if data:
        save(path, data)
    else:
        print(f"overgeslagen (niets opgehaald): {path}")
    return data


def main():
    for cc in ("nl", "be"):
        run(f"data/prijzen-{cc}.json", prices, cc)
        run(f"data/veelgestelde-vragen-{cc}.json", faq, cc)
        pg = run(f"data/paginas-{cc}.json", pages, cc)
        page_urls = [p["url"] for p in pg["paginas"]] if pg else []
        kb = run(f"data/kennisbank-{cc}.json", kennisbank, cc, page_urls)
        if kb:
            save(f"kennisbank-{cc}.md", kennisbank_md(cc, kb))


if __name__ == "__main__":
    main()
