"""Werkt de data-bestanden bij vanaf brandpreventietechniek.nl (openbare pagina's).

Haalt rustig op (1 verzoek per ~2 seconden) en schrijft:
- data/paginas-nl.json            (pagina's uit menu en footer: titel, URL, samenvatting)
- data/prijzen-nl.json            (tarieven uit /prijzenlijst/)
- data/veelgestelde-vragen-nl.json (vragen en antwoorden uit /faq/)
data/bedrijf.json wordt niet automatisch gewijzigd.
Faalt een pagina, dan blijft het bestaande bestand ongewijzigd.
"""
import datetime
import html
import json
import re
import sys
import time
import urllib.request

BASE = "https://brandpreventietechniek.nl"
UA = "Mozilla/5.0 (compatible; BPT-bedrijfsgegevens-update; +https://github.com/brandpreventietechniek/brandpreventietechniek-bedrijfsgegevens)"
TODAY = datetime.date.today().isoformat()
SKIP = ("/wp-", "/feed", "/privacy", "/cookie", "/algemene-voorwaarden", "personeelspas")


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
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"geschreven: {path}")


def pages():
    home = fetch(BASE + "/")
    if not home:
        return None
    urls = set()
    i = home.find("<nav")
    if i >= 0:
        urls |= set(re.findall(r'href="(https://brandpreventietechniek\.nl/[^"#?]*)"', home[i:home.find("</nav>", i)]))
    f = home[home.find('id="footerwrap"'):] if 'id="footerwrap"' in home else ""
    if "Werkgebied" in f:
        f = f[: f.find("Werkgebied")]
    urls |= set(re.findall(r'href="(https://brandpreventietechniek\.nl/[^"#?]*)"', f))
    urls |= {BASE + u for u in re.findall(r'href="(/[a-z0-9-]+/?)"', f)}
    urls.add(BASE + "/")
    urls.add(BASE + "/michaelboon/")
    urls = sorted({u if u.endswith("/") else u + "/" for u in urls if not any(s in u for s in SKIP)})
    out = []
    for u in urls:
        h = fetch(u)
        if not h:
            continue
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S)
        md = re.search(r'<meta name="description" content="([^"]*)"', h)
        t = re.search(r"<title>(.*?)</title>", h, re.S)
        out.append({
            "pagina": text(h1.group(1)) if h1 else (text(t.group(1)) if t else u),
            "url": u,
            "samenvatting": html.unescape(md.group(1)) if md else None,
        })
    return {"bron": BASE, "opgehaald": TODAY, "paginas": out} if out else None


def prices():
    h = fetch(BASE + "/prijzenlijst/")
    if not h:
        return None
    items = []
    for a, b in re.findall(r'<tr([^>]*data-bpt-name="[^"]*"[^>]*)>(.*?)</tr>', h, re.S):
        at = dict(re.findall(r'data-bpt-([a-z]+)="([^"]*)"', a))
        cells = [text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", b, re.S)]
        prijs = next((c for c in cells if c.startswith("€")), None)
        if not prijs:
            continue
        norm = next((c for c in cells if re.match(r"(NEN|NTA|SCIOS)", c)), None)
        value = float(prijs.replace("€", "").strip().split()[0].replace(".", "").replace(",", "."))
        item = {
            "id": at.get("id"),
            "omschrijving": html.unescape(at.get("name", "")),
            "staffel": html.unescape(at.get("staffel", "")) or None,
            "norm": norm,
            "prijs_eur_excl_btw": value,
        }
        items.append({k: v for k, v in item.items() if v not in (None, "")})
    if not items:
        return None
    ver = re.search(r"Prijslijst · versie ([0-9-]+)", text(h))
    return {
        "bron": BASE + "/prijzenlijst/",
        "opgehaald": TODAY,
        "prijslijstversie": ver.group(1) if ver else None,
        "valuta": "EUR",
        "btw": "exclusief btw",
        "opmerking": "Prijzen zijn indicatief en exclusief btw; de offerte is leidend. Bij verschil geldt de prijzenlijst op de website.",
        "items": items,
    }


def faq():
    h = fetch(BASE + "/faq/")
    if not h:
        return None
    qa = []
    for d in re.findall(r"<details[^>]*>(.*?)</details>", h, re.S):
        m = re.search(r"<summary[^>]*>(.*?)</summary>(.*)", d, re.S)
        if m:
            q, a = text(m.group(1)), text(m.group(2))
            if q and a:
                qa.append({"vraag": q, "antwoord": a, "bron": BASE + "/faq/"})
    return {"bron": BASE + "/faq/", "opgehaald": TODAY, "vragen": qa} if qa else None


def main():
    for path, fn in (("data/prijzen-nl.json", prices), ("data/veelgestelde-vragen-nl.json", faq), ("data/paginas-nl.json", pages)):
        try:
            data = fn()
        except Exception as e:  # noqa: BLE001
            print(f"fout bij {path}: {e}", file=sys.stderr)
            data = None
        if data:
            save(path, data)
        else:
            print(f"overgeslagen (niets opgehaald): {path}")


if __name__ == "__main__":
    main()
