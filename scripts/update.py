"""Werkt de data-bestanden bij vanaf brandpreventietechniek.nl en brandpreventietechniek.be.

Haalt rustig op (1 verzoek per ~2 seconden) en schrijft per land:
- data/paginas-{nl,be}.json              pagina's uit menu en footer: titel, URL, samenvatting
- data/prijzen-{nl,be}.json              tarieven uit /prijzenlijst/
- data/veelgestelde-vragen-{nl,be}.json  vragen en antwoorden uit /faq/
- data/kennisbank-{nl,be}.json + kennisbank-{nl,be}.md
                                          alle artikelen uit /kennisbank/: titel, URL, samenvatting,
                                          kort antwoord, onderwerpen en veelgestelde vragen (met link)
- data/diensten-{nl,be}.jsonld           de schema.org-Service-gegevens die op de dienstpagina's zelf staan
- data/normen-{nl,be}.json + normen-{nl,be}.md
                                          normen en regelgeving die op de site genoemd worden, met de pagina's
                                          waar ze staan en een letterlijke zin van de site als toelichting
- data/werkgebied-{nl,be}.json + werkgebied-{nl,be}.md
                                          plaatsen met een eigen pagina per dienst (alleen geïndexeerde pagina's)
data/bedrijf.json wordt niet automatisch gewijzigd.
Faalt een onderdeel, dan blijft het bestaande bestand ongewijzigd.
"""
import collections
import datetime
import html
import json
import re
import sys
import time
import unicodedata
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


CACHE = {}


def fetch(url, tries=4, headers=False):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read().decode("utf-8", "ignore")
                hdr = dict(r.headers)
            time.sleep(2)
            if headers:
                return body, hdr
            if "<html" in body[:3000].lower():
                CACHE[url] = body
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


def site_cache(cc):
    base = SITES[cc]
    return {u: h for u, h in CACHE.items() if u.startswith(base + "/")}


def diensten(cc):
    """Service-gegevens zoals de site ze zelf in schema.org publiceert."""
    seen, graph = set(), []
    for u, h in sorted(site_cache(cc).items()):
        for d in ld_items(h):
            for o in walk(d):
                if o.get("@type") == "Service" and o.get("name") and "/word-klant" not in (o.get("url") or u):
                    key = o.get("url") or u
                    if key in seen:
                        continue
                    seen.add(key)
                    o = dict(o)
                    o.pop("@context", None)
                    o.setdefault("url", u)
                    graph.append(o)
    if not graph:
        return None
    return {"@context": "https://schema.org", "@graph": graph}


NORM = re.compile(
    r"\b(NEN(?:-EN)?(?:[- ]ISO)?(?:[- ]IEC)?[ -]?\d{3,5}(?:-\d{1,3})*"
    r"|NBN(?: EN| S| C| B)? ?\d{1,5}(?:[-. ]\d{3})?(?:-\d{1,3})*"
    r"|NTA[ -]?\d{3,4}|BRL[ -]?\d{3,5}|(?:SCIOS[- ])?Scope (?:8|10|12)\b|EN \d{2,5}(?:-\d{1,3})*"
    r"|AREI|Bbl\b|Besluit bouwwerken leefomgeving)")


def norm_name(n):
    n = re.sub(r"\s+", " ", n).strip()
    if n.startswith("Scope"):
        n = "SCIOS " + n
    n = n.replace("SCIOS-Scope", "SCIOS Scope")
    n = re.sub(r"^NBN S(\d)", r"NBN S \1", n)
    if n == "Besluit bouwwerken leefomgeving":
        n = "Bbl"
    return n


def sentences(h):
    """Volzinnen uit alinea's en opsommingen van de pagina (geen kruimelpad of koppen)."""
    out = []
    for blok in re.findall(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>", main_part(h), re.S):
        for x in re.split(r"(?<=[.!])\s+(?=[A-Z0-9])", text(blok)):
            x = x.strip()
            if 40 <= len(x) <= 400 and x[-1] in ".!" and x[0].isupper():
                out.append(x)
    return out


def normen(cc, titles):
    found = {}
    for u, h in sorted(site_cache(cc).items()):
        t = text(main_part(h))
        for m in NORM.finditer(t):
            n = norm_name(m.group(1))
            found.setdefault(n, {}).setdefault(u, 0)
            found[n][u] += 1
    if not found:
        return None
    out = []
    for n, pages_ in sorted(found.items()):
        ranked = sorted(pages_.items(), key=lambda kv: (n.lower() not in (titles.get(kv[0]) or "").lower(), -kv[1]))
        citaat, bron = None, None
        for u, _ in ranked:
            for zin in sentences(CACHE[u]):
                if any(norm_name(m.group(1)) == n for m in NORM.finditer(zin)):
                    citaat, bron = zin, u
                    break
            if citaat:
                break
        out.append({"norm": n, "toelichting_van_de_site": citaat, "bron": bron,
                    "paginas": [{"titel": titles.get(u) or u, "url": u} for u, _ in ranked]})
    out.sort(key=lambda r: -len(r["paginas"]))
    return {"bron": SITES[cc], "opgehaald": TODAY,
            "opmerking": "Normen en regelgeving zoals genoemd op de website; de toelichting is een letterlijke zin van de site.",
            "normen": out}


def normen_md(cc, nd):
    land = "Nederland" if cc == "nl" else "België"
    lines = [f"# Normen en regelgeving – Brandpreventie Techniek {land}", "",
             f"Bron: {nd['bron']} · opgehaald {nd['opgehaald']}. Welke normen wij toepassen en waar u er meer over leest. "
             "De toelichting is een letterlijke zin van onze website.", "",
             "| Norm | Toelichting (van de website) | Meer lezen |", "|---|---|---|"]
    for r in nd["normen"]:
        links = " · ".join(f"[{p['titel']}]({p['url']})" for p in r["paginas"][:3])
        toel = (r["toelichting_van_de_site"] or "").replace("|", "/")
        lines.append(f"| {r['norm']} | {toel} | {links} |")
    return "\n".join(lines) + "\n"


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def rest_pages(base):
    out, p, total = [], 1, 1
    while p <= total:
        r = fetch(f"{base}/wp-json/wp/v2/pages?per_page=100&page={p}&_fields=link,title", headers=True)
        if not r:
            return None
        body, hdr = r
        hdr = {k.lower(): v for k, v in hdr.items()}
        total = int(hdr.get("x-wp-totalpages", 1))
        out += [{"t": html.unescape(x["title"]["rendered"]), "u": x["link"]} for x in json.loads(body)]
        p += 1
    return out


def sitemap_urls(base):
    idx = fetch(base + "/sitemap_index.xml", headers=True)
    if not idx:
        return None
    urls = set()
    for sm in re.findall(r"<loc>([^<]*page-sitemap[^<]*)</loc>", idx[0]):
        r = fetch(sm, headers=True)
        if r:
            urls |= set(re.findall(r"<loc>([^<]*)</loc>", r[0]))
    return urls


def werkgebied(cc):
    base = SITES[cc]
    allp, sm = rest_pages(base), sitemap_urls(base)
    if not allp or not sm:
        return None
    rows = []
    for p in allp:
        if p["u"] not in sm:
            continue  # alleen pagina's die in de sitemap staan (geïndexeerd)
        s = p["u"].replace(base, "").strip("/")
        if s and "/" not in s:
            rows.append((s, p["t"], p["u"]))
    cnt = collections.Counter()
    for s, _, _ in rows:
        parts = s.split("-")
        for i in range(1, len(parts)):
            cnt["-".join(parts[:i])] += 1
    hits = []
    for s, t, u in rows:
        parts = s.split("-")
        pref = next((i for i in range(len(parts) - 1, 0, -1) if cnt["-".join(parts[:i])] >= 8), None)
        if not pref:
            continue
        cslug, words = "-".join(parts[pref:]), t.split()
        for k in range(1, min(6, len(words))):
            if slugify(" ".join(words[-k:])) == cslug:
                dienst = re.sub(r"\s+(in|à|a)$", "", " ".join(words[:-k])).strip(" -–,")
                hits.append((" ".join(words[-k:]), dienst, u))
                break
    per_dienst = collections.Counter(d for _, d, _ in hits)
    plaatsen = collections.defaultdict(list)
    for plaats, dienst, u in hits:
        if per_dienst[dienst] >= 15:  # alleen echte dienst-reeksen, geen losse artikelen
            plaatsen[plaats].append({"dienst": dienst, "url": u})
    if not plaatsen:
        return None
    res = {"bron": base, "opgehaald": TODAY,
           "opmerking": "Plaatsen met een eigen pagina per dienst op de website. Wij werken in heel "
                        + ("Nederland en België" if cc == "nl" else "België") + "; ook buiten deze plaatsen.",
           "plaatsen": [{"plaats": k, "diensten": sorted(v, key=lambda x: x["dienst"])}
                        for k, v in sorted(plaatsen.items(), key=lambda kv: slugify(kv[0]))]}
    if cc == "be":
        res["provincies"] = [{"naam": p["t"], "url": p["u"]} for p in sorted(allp, key=lambda x: x["u"])
                             if "/werkgebied-" in p["u"] and p["u"] in sm]
    return res


def werkgebied_md(cc, wg):
    land = "Nederland" if cc == "nl" else "België"
    lines = [f"# Werkgebied Brandpreventie Techniek – {land}", "",
             f"Bron: {wg['bron']} · opgehaald {wg['opgehaald']}. {wg['opmerking']}", ""]
    if wg.get("provincies"):
        lines += ["## Provincies", ""] + [f"- [{p['naam']}]({p['url']})" for p in wg["provincies"]] + [""]
    lines += ["## Plaatsen", ""]
    for p in wg["plaatsen"]:
        lines.append(f"- **{p['plaats']}**: " + " · ".join(f"[{d['dienst']}]({d['url']})" for d in p["diensten"]))
    return "\n".join(lines) + "\n"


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
        titles = {p["url"]: p["pagina"] for p in (pg["paginas"] if pg else [])}
        titles.update({a["url"]: a["pagina"] for a in (kb["artikelen"] if kb else [])})
        run(f"data/diensten-{cc}.jsonld", diensten, cc)
        nd = run(f"data/normen-{cc}.json", normen, cc, titles)
        if nd:
            save(f"normen-{cc}.md", normen_md(cc, nd))
        wg = run(f"data/werkgebied-{cc}.json", werkgebied, cc)
        if wg:
            save(f"werkgebied-{cc}.md", werkgebied_md(cc, wg))


if __name__ == "__main__":
    main()
