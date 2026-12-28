#!/usr/bin/env python3
"""CaliDoorCheck static site generator. Rebuilds site/ from data/, content/, queue.json and state/published.json."""
import json, re, html, shutil, pathlib, datetime
from collections import defaultdict, Counter
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "site"
CFG = json.loads((ROOT / "config.json").read_text())
BRAND, BASE = CFG["brand"], CFG["site_url"].rstrip("/")
# Path prefix when hosted in a subdirectory (GitHub Pages project site).
# Filesystem paths and PAGES entries stay unprefixed; HTML links, CSS, and the search index use PREFIX.
PREFIX = urlparse(BASE).path.rstrip("/")
TODAY = datetime.date.today().isoformat()
E = lambda s: html.escape(str(s or ""), quote=True)
INDEXNOW_KEY_PATH = ROOT / "indexnow.key"

def u(path):
    """Turn a site-absolute path into a public URL path, including PREFIX."""
    if not path.startswith("/"):
        path = "/" + path
    return PREFIX + path

def prefix_hrefs(text):
    """Rewrite root-absolute href/src so they work under PREFIX. Idempotent."""
    if not PREFIX:
        return text
    def repl(m):
        attr, path = m.group(1), m.group(2)
        if path.startswith("//") or path == PREFIX or path.startswith(PREFIX + "/"):
            return m.group(0)
        return f'{attr}="{PREFIX}{path}"'
    return re.sub(r'\b(href|src|action)="(/[^"]*)"', repl, text)

def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
def county_path(c): return f"/garage-door-repair/{slug(c)}-county/"
def city_path(c, city): return f"{county_path(c)}{slug(city)}/"
def fmt_phone(p):
    d = re.sub(r"\D", "", p or "")
    return (f"({d[:3]}) {d[3:6]}-{d[6:10]}", f"+1{d[:10]}") if len(d) >= 10 else (p, "")

def plain(s):
    """Strip tags for JSON-LD text values."""
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()

def minify_css(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*([{}:;,>~+])\s*", r"\1", text)
    return text.replace(";}", "}").strip()

def ld_json(obj):
    return f'<script type="application/ld+json">{json.dumps(obj, separators=(",", ":"), ensure_ascii=True)}</script>'

# ---------- data ----------
LIC = json.loads((ROOT / "data" / "licenses.json").read_text())
FETCHED = LIC[0]["fetched_at"][:10] if LIC else TODAY
by_county = defaultdict(lambda: defaultdict(list))
for r in LIC:
    if r["status"].upper() != "CLEAR": continue
    by_county[r["county"]][r["city"]].append(r)
for c in by_county:
    for city in by_county[c]: by_county[c][city].sort(key=lambda r: r["business_name"])

def load_guide(sl):
    p = ROOT / "content" / "guides" / f"{sl}.html"
    if not p.exists(): return None
    txt = p.read_text()
    if not txt.startswith("<!--META "):
        return None
    meta, end = json.JSONDecoder().raw_decode(txt, len("<!--META "))
    rest = txt[end:].lstrip()
    if not rest.startswith("-->"):
        raise ValueError(f"Guide {sl} META comment is not closed after JSON")
    meta["body"] = rest[3:].lstrip("\n")
    meta["slug"] = sl
    meta["path"] = f"/{sl}/"
    return meta

QUEUE = json.loads((ROOT / "queue.json").read_text())
PUB_PATH = ROOT / "state" / "published.json"
PUBLISHED = json.loads(PUB_PATH.read_text()) if PUB_PATH.exists() else []
PUB_IDS = {p["id"]: p for p in PUBLISHED}
core_guides = [g for g in (load_guide(p.stem) for p in sorted((ROOT / "content" / "guides").glob("*.html"))) if g and g.get("core")]
pub_guides = [load_guide(q["slug"]) for q in QUEUE if q["type"] == "guide" and q["id"] in PUB_IDS]
pub_guides = [g for g in pub_guides if g]
live_counties = [CFG["core_county"]] + [q["county"] for q in QUEUE if q["type"] == "county" and q["id"] in PUB_IDS]
def city_live(c, city):
    return c == CFG["core_county"] or f"city:{slug(c)}:{slug(city)}" in PUB_IDS

PAGES = []  # (path, lastmod)

# ---------- templates ----------
NAV = [("/", "Find a pro"), ("/check/", "License & quote checker"), ("/how-to-check-a-garage-door-contractor-license/", "Check a license"),
       ("/garage-door-repair-scams/", "Scams"), ("/garage-door-spring-replacement-cost/", "Prices")]

CSLB_LIST = "https://www.cslb.ca.gov/onlineservices/dataportal/ListByCounty"
CSLB_CHECK = "https://www.cslb.ca.gov/OnlineServices/CheckLicenseII/CheckLicense.aspx"

def lead_form(city=""):
    return f"""<h2 id="quote">Get a quote from licensed pros</h2>
<!-- TODO: lead form has NO backend yet. Wire to a form handler (e.g. Hostinger PHP/Node endpoint or a form service) and only route leads to CSLB-licensed companies. -->
<form class="lead" onsubmit="event.preventDefault();this.querySelector('.msg').hidden=false;">
<p class="meta" style="margin:0"><strong>Coming soon (TODO):</strong> this form is not live yet and does not send anything.</p>
<div><label for="lf-name">Name</label><input id="lf-name" name="name" autocomplete="name" required></div>
<div><label for="lf-zip">ZIP code</label><input id="lf-zip" name="zip" inputmode="numeric" pattern="[0-9]{{5}}" maxlength="5" required></div>
<div><label for="lf-job">Job type</label><select id="lf-job" name="job_type" required><option value="">Choose…</option><option>Broken spring</option><option>Cable / off track</option><option>Opener repair or replacement</option><option>Panel / door damage</option><option>New garage door</option><option>Tune-up</option><option>Other</option></select></div>
<div><label for="lf-phone">Phone</label><input id="lf-phone" name="phone" type="tel" autocomplete="tel" required></div>
<input type="hidden" name="city" value="{E(city)}">
<button class="btn" type="submit">Request quotes</button>
<p class="msg meta" hidden>Thanks — this form isn't connected yet, so nothing was sent. Please contact a licensed company below directly.</p>
</form>"""

FEATURED = '<div class="slot" aria-label="Featured listing placeholder"><strong>Featured listing slot (empty)</strong> — reserved for a CSLB-licensed company. Paid placements will always be labeled "Sponsored". <!-- TODO: featured listings --></div>'

def data_updated_html(page_updated=None):
    bits = []
    if page_updated:
        bits.append(f"Last updated {E(page_updated)}.")
    bits.append(
        f'Company listings come from the <a href="{CSLB_LIST}">CSLB public List by Classification and County</a> '
        f"(C-61/D-28), downloaded {FETCHED}. Licenses change daily; always confirm on "
        f'<a href="{CSLB_CHECK}">CSLB Instant License Check</a>.'
    )
    return f'<p class="meta updated">{" ".join(bits)}</p>'

def quick_answer_html(text):
    return f'<div class="answer"><p><strong>Quick answer:</strong> {text}</p></div>'

def render_faq(faqs):
    if not faqs:
        return ""
    items = "".join(
        f'<details><summary>{E(f["q"])}</summary><p>{f["a"]}</p></details>' for f in faqs
    )
    return f'<h2>Frequently asked questions</h2><div class="faq">{items}</div>'

def faq_schema(faqs):
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": f["q"],
                "acceptedAnswer": {"@type": "Answer", "text": plain(f["a"])},
            }
            for f in faqs
        ],
    }

def find_licensed_html():
    core = CFG["core_county"]
    cities = []
    if core in by_county:
        cities = sorted((x for x in by_county[core] if city_live(core, x)), key=lambda x: -len(by_county[core][x]))[:8]
    city_links = ", ".join(f'<a href="{city_path(core, x)}">{E(x)}</a>' for x in cities)
    hubs = ", ".join(f'<a href="{county_path(c)}">{E(c)} County</a>' for c in live_counties)
    return (
        "<h2>Find a licensed company near you</h2>"
        f"<p>Browse CSLB D-28 license holders in {city_links}, or see {hubs} and "
        '<a href="/garage-door-repair/">all cities</a>.</p>'
    )

SOCAL_LINKS = [
    ("Los Angeles", "los-angeles"), ("Los Angeles", "lancaster"), ("Los Angeles", "chatsworth"),
    ("Los Angeles", "tarzana"), ("Los Angeles", "van-nuys"), ("San Diego", "san-diego"),
]

def find_licensed_socal_html():
    """Link block for the cost guides: top-performing city pages plus the San Bernardino County hub. Only live pages are linked."""
    items = []
    for county, cslug in SOCAL_LINKS:
        name = next((x for x in by_county.get(county, {}) if slug(x) == cslug and city_live(county, x)), None)
        if name is None:
            raise SystemExit(f"find_licensed_socal_html: {county}/{cslug} is not a live city page")
        items.append(f'<li><a href="{city_path(county, name)}">Licensed garage door companies in {E(name)}</a> ({E(county)} County)</li>')
    sb = "San Bernardino"
    if sb not in live_counties:
        raise SystemExit("find_licensed_socal_html: San Bernardino County hub is not live")
    items.append(f'<li><a href="{county_path(sb)}">Licensed garage door companies in San Bernardino County</a></li>')
    return (
        "<h2>Find licensed garage door contractors in Southern California</h2>"
        "<p>Once you have a price range, compare it with written quotes from companies that hold an active CSLB D-28 license. "
        "Each page lists the license holders with license number, bond, and workers' comp status from CSLB public data.</p>"
        f"<ul>{''.join(items)}</ul>"
        '<p>More areas: <a href="/garage-door-repair/">all cities</a>.</p>'
    )

COST_GUIDES = [
    ("/garage-door-spring-replacement-cost/", "Spring replacement cost"),
    ("/garage-door-opener-replacement-cost/", "Opener installation and replacement cost"),
    ("/garage-door-cable-repair-cost/", "Cable repair cost"),
    ("/new-garage-door-installation-cost/", "New garage door installation cost"),
]

COST_GUIDE_PATHS = {href for href, _ in COST_GUIDES}
TOOL_LINK_GUIDES = {"/torsion-vs-extension-springs/", "/garage-door-tune-up-cost/"}
SOCAL_LINK_GUIDES = {"/torsion-vs-extension-springs/"}

def cost_guides_html(heading="What these jobs typically cost"):
    """Contextual links to sourced cost guides, used on city, county, and related pages."""
    items = "".join(f'<li><a href="{href}">{E(label)}</a></li>' for href, label in COST_GUIDES)
    return (
        f"<h2>{E(heading)}</h2>"
        "<p>Published price ranges, with sources cited on each page. These are not quotes and not a guarantee of what you will be charged in Southern California.</p>"
        f"<ul>{items}</ul>"
    )

def icon_head():
    """Favicon, manifest, theme color, and social image tags. Shared by page() and 404."""
    og = BASE + "/assets/og-image.png"
    alt = f"{BRAND} — {CFG['tagline']}"
    return (
        f'<meta name="theme-color" content="#0b6e4f">'
        f'<link rel="icon" href="/favicon.ico" sizes="32x32">'
        f'<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">'
        f'<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
        f'<link rel="manifest" href="/site.webmanifest">'
        f'<meta property="og:image" content="{og}">'
        f'<meta property="og:image:width" content="1200">'
        f'<meta property="og:image:height" content="630">'
        f'<meta property="og:image:alt" content="{E(alt)}">'
        f'<meta name="twitter:image" content="{og}">'
        f'<meta name="twitter:image:alt" content="{E(alt)}">'
    )

def header_html(nav):
    return (
        f'<header class="site"><div class="wrap"><a class="logo" href="/"><img src="/assets/logo.svg" width="246" height="40" alt="{E(BRAND)}"></a>'
        f'<nav class="top">{nav}</nav></div></header>'
    )

GOATCOUNTER_SCRIPT = (
    '<script data-goatcounter="https://calidoorcheck.goatcounter.com/count" '
    'async src="//gc.zgo.at/count.js"></script>'
)

def footer_html():
    return (
        f'<footer class="site"><div class="wrap"><p><strong>{BRAND}</strong> — {E(CFG["tagline"])} Company data: '
        f'<a href="{CSLB_LIST}">California Contractors State License Board public data</a>, downloaded {FETCHED}. '
        f'Licenses change daily; always confirm on <a href="{CSLB_CHECK}">CSLB Instant License Check</a>. '
        f'{BRAND} is not affiliated with CSLB.</p>\n'
        f'<p><a href="/garage-door-repair/">All cities</a> · <a href="/about/">About &amp; methodology</a> · '
        f'<a href="/sitemap.xml">Sitemap</a></p>'
        f'<p class="photo-credit">Hero photo: <a href="https://unsplash.com/photos/modern-garage-doors-on-a-white-house-3qRx6B4cT6g">GoodLifeConstruction</a> / '
        f'<a href="https://unsplash.com/license">Unsplash License</a></p>'
        f'<p class="privacy-note">We use GoatCounter, a privacy-friendly analytics tool with no cookies and no personal data collected.</p></div></footer>'
    )

def page(path, title, desc, body, schema=None, crumbs=None, lastmod=None, og_type="website", extra_head=""):
    url = BASE + path
    sch = "".join(ld_json(s) for s in (schema or []))
    if crumbs:
        sch += ld_json({
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": n, "item": BASE + p}
                for i, (n, p) in enumerate(crumbs)
            ],
        })
        if len(crumbs) > 1:
            cr = '<div class="crumbs">' + " › ".join(f'<a href="{p}">{E(n)}</a>' for n, p in crumbs[:-1]) + f" › {E(crumbs[-1][0])}</div>"
        else:
            cr = ""
    else:
        cr = ""
    nav = "".join(f'<a href="{h}">{E(t)}</a>' for h, t in NAV)
    body_class = "home" if path == "/" else "interior"
    banner = "" if path == "/" else '<div class="page-banner" aria-hidden="true"></div>'
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}"><link rel="canonical" href="{url}">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{url}"><meta property="og:type" content="{E(og_type)}">
<meta property="og:site_name" content="{E(BRAND)}"><meta property="og:locale" content="en_US">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{E(title)}"><meta name="twitter:description" content="{E(desc)}">
{icon_head()}
<link rel="stylesheet" href="/assets/style.css">{extra_head}{sch}</head><body class="{body_class}">
{header_html(nav)}
{banner}<main><div class="wrap">{cr}{body}</div></main>
{footer_html()}
{GOATCOUNTER_SCRIPT}
</body></html>"""
    doc = prefix_hrefs(doc)
    f = OUT / path.lstrip("/") / "index.html"
    f.parent.mkdir(parents=True, exist_ok=True); f.write_text(doc)
    PAGES.append((path, lastmod or TODAY))

def company_card(r):
    ph, tel = fmt_phone(r["phone"])
    wc = r["workers_comp_type"]
    if wc.startswith("Workers' Compensation"): wct = f'<span class="tag ok">Workers\' comp on file{(" · " + E(r["workers_comp_insurer"].title())) if r["workers_comp_insurer"] else ""}</span>'
    elif wc == "Exempt": wct = '<span class="tag">Workers\' comp: exempt (no employees declared)</span>'
    elif wc: wct = f'<span class="tag warn">{E(wc)}</span>'
    else: wct = ""
    since = r["issue_date"][-4:] if r["issue_date"] else ""
    return f"""<div class="card"><h3>{E(r["business_name"])}</h3>
<div class="meta">CSLB license #{E(r["license_number"])} · {E(r["classifications"])} · {E(r["business_type"])}<br>{E(r["city"])}, CA {E(r["zip"])}{f' · <a href="tel:{tel}">{E(ph)}</a>' if tel else ""}</div>
<span class="tag ok">License status on list: {E(r["status"].title())}</span>{f'<span class="tag">Licensed since {since}</span>' if since else ""}<span class="tag">Expires {E(r["expiration_date"])}</span>{f'<span class="tag">Bond: {E(r["bond_surety"].title())}</span>' if r["bond_surety"] else ""}{wct}
</div>"""

def company_schema(rows, name):
    items = []
    for i, r in enumerate(rows):
        ph, tel = fmt_phone(r["phone"])
        b = {"@type": "LocalBusiness", "name": r["business_name"], "address": {"@type": "PostalAddress", "addressLocality": r["city"], "postalCode": r["zip"], "addressRegion": "CA", "addressCountry": "US"},
             "identifier": {"@type": "PropertyValue", "propertyID": "CSLB license", "value": r["license_number"]}}
        if tel: b["telephone"] = tel
        items.append({"@type": "ListItem", "position": i + 1, "item": b})
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(rows), "itemListElement": items}

def _issue_key(r):
    m, d, y = (r.get("issue_date") or "//").split("/")[:3]
    return (y or "9999") + m + d

def local_snapshot_html(rows, place, county=None):
    """Local CSLB snapshot for a county hub or city page, computed only from data/licenses.json rows."""
    n = len(rows)
    wc_on = sum(1 for r in rows if (r.get("workers_comp_type") or "").startswith("Workers' Compensation"))
    exempt = sum(1 for r in rows if r.get("workers_comp_type") == "Exempt")
    pct = round(100 * wc_on / n) if n else 0
    if n == 1:
        wc_txt = ("Yes: the only active license here shows a workers' compensation insurance policy on file (1 of 1)"
                  if wc_on else "No: the only active license here does not show a workers' compensation insurance policy on file (0 of 1)")
    else:
        wc_txt = f"{wc_on} of {n} ({pct}%)"
    if exempt:
        wc_txt += f" &middot; {exempt} marked exempt (no employees declared)"
    dated = sorted([r for r in rows if r.get("issue_date")], key=_issue_key)
    if dated:
        first = _issue_key(dated[0])
        tops = [r for r in dated if _issue_key(r) == first]
        parts = []
        for r in tops:
            where = f" ({E(r['city'])})" if not county else ""
            parts.append(f"{E(r['business_name'])}{where}")
        names = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        longest = f"{names} &middot; license issued {E(dated[0]['issue_date'])}"
    else:
        longest = "No issue date is listed in the CSLB data."
    where_txt = f"in {E(place)} County" if not county else f"in {E(place)}, {E(county)} County"
    return (
        f'<section class="snapshot" aria-labelledby="cslb-snapshot"><h2 id="cslb-snapshot">Local CSLB snapshot: {E(place)}{" County" if not county else ""}</h2>'
        '<dl>'
        f'<dt>Active D-28 {"license" if n == 1 else "licenses"}</dt><dd>{n} with a business address of record {where_txt}</dd>'
        f"<dt>Workers' comp policy on file</dt><dd>{wc_txt}</dd>"
        f'<dt>Longest-licensed active company</dt><dd>{longest}</dd>'
        '</dl>'
        f'<p class="meta">Computed from the CSLB public C-61/D-28 list downloaded {FETCHED}. Longevity is one trust signal, not a guarantee. '
        f'<a href="{CSLB_CHECK}">Confirm any license on CSLB</a>.</p></section>'
    )

def local_tools_html(place):
    """Prominent links from county and city pages to the checker and the core cost guides."""
    guides = "".join(f'<li><a href="{href}">{E(label)}</a></li>' for href, label in COST_GUIDES)
    return (
        f'<div class="local-tools"><p><strong>Hiring in {E(place)}?</strong> '
        f'<a href="{CHECK_PATH}">Check a contractor\'s CSLB license and compare your quote with published price ranges</a> '
        'with the free License &amp; Quote Checker.</p>'
        f'<ul class="guide-links">{guides}</ul></div>'
    )

CAVEAT = f"""<div class="note">Listed: contractors holding a <strong>CSLB D-28 (Doors, Gates &amp; Activating Devices)</strong> license whose business address of record is in this area, from CSLB's public list of currently renewed licenses (downloaded {FETCHED}). The address is not a service area, D-28 also covers gates and other doors, and a license doesn't guarantee fair pricing. <a href="/how-to-check-a-garage-door-contractor-license/">Re-check the license</a> and get a written estimate.</div>"""

def city_faqs(c, city, rows):
    n = len(rows)
    verb = "holds" if n == 1 else "hold"
    wc_on = sum(1 for r in rows if (r.get("workers_comp_type") or "").startswith("Workers' Compensation"))
    exempt = sum(1 for r in rows if r.get("workers_comp_type") == "Exempt")
    faqs = [
        {
            "q": f"How many licensed garage door companies are in {city}?",
            "a": (
                f"{n} {verb} an active CSLB D-28 (Doors, Gates &amp; Activating Devices) license with a business address "
                f"in {E(city)}, {E(c)} County, as of the CSLB public list downloaded {FETCHED}. Licenses change daily; "
                f'confirm on <a href="{CSLB_CHECK}">CSLB Instant License Check</a>.'
            ),
        },
        {
            "q": f"How do I verify a garage door contractor's license in {city}?",
            "a": (
                "Ask for the California contractor license number before anyone comes out, then look it up on "
                f'<a href="{CSLB_CHECK}">CSLB Instant License Check</a>. Confirm the business name matches, the status '
                "is current, and the classifications include D-28. See "
                '<a href="/how-to-check-a-garage-door-contractor-license/">how to check a license in 60 seconds</a>.'
            ),
        },
        {
            "q": "Does a D-28 license mean the company only repairs garage doors?",
            "a": (
                "No. CSLB's D-28 classification covers installing, modifying, or repairing residential, commercial, or "
                "industrial doors, including overhead or sliding door assemblies, and also covers gates and activating "
                "devices. A business address in this city is also not a service area."
            ),
        },
    ]
    if wc_on or exempt:
        faqs.append({
            "q": f"How many {city} D-28 license holders have workers' compensation insurance on file?",
            "a": (
                f"Of the {n} active D-28 license holders with a business address in {E(city)}, {wc_on} show a workers' "
                f"compensation insurance policy on file and {exempt} are marked exempt (no employees declared), according "
                f"to CSLB data downloaded {FETCHED}. CSLB warns that if an uninsured worker is injured on your property "
                "you could be financially liable."
            ),
        })
    faqs.append({
        "q": "Where does this list come from?",
        "a": (
            f'The <a href="{CSLB_LIST}">California Contractors State License Board public List by Classification and County</a> '
            f"for C-61/D-28, downloaded {FETCHED}. We list currently renewed licenses with status Clear. We do not invent "
            "reviews, ratings, or prices."
        ),
    })
    return faqs[:5]

# ---------- builders ----------
def build_city(c, city):
    rows = by_county[c][city]; path = city_path(c, city)
    others = sorted((x for x in by_county[c] if x != city and city_live(c, x)), key=lambda x: -len(by_county[c][x]))[:12]
    n = len(rows)
    verb = "holds" if n == 1 else "hold"
    faqs = city_faqs(c, city, rows)
    qa = quick_answer_html(
        f"How many licensed garage door companies are in {E(city)}? {n} {verb} an active CSLB D-28 license as of {FETCHED}."
    )
    body = f"""<h1>Licensed garage door companies in {E(city)}, CA</h1>
{qa}{data_updated_html(FETCHED)}
<p class="lede">{n} {'company holds' if n == 1 else 'companies hold'} an active CSLB D-28 license with a business address in {E(city)} ({E(c)} County). Verify before you call.</p>
{local_snapshot_html(rows, city, c)}
{local_tools_html(city)}
{CAVEAT}{FEATURED}
<h2>{E(city)} D-28 license holders</h2>{''.join(company_card(r) for r in rows)}
<h2>Before you call</h2><ul><li><a href="/check/">License &amp; Quote Checker: look up a license and check a quote</a></li><li><a href="/how-to-check-a-garage-door-contractor-license/">How to check a license in 60 seconds</a></li><li><a href="/garage-door-spring-replacement-cost/">Spring replacement cost</a></li><li><a href="/garage-door-opener-replacement-cost/">Opener installation and replacement cost</a></li><li><a href="/garage-door-cable-repair-cost/">Cable repair cost</a></li><li><a href="/new-garage-door-installation-cost/">New garage door installation cost</a></li><li><a href="/garage-door-repair-scams/">How the garage door scam works</a></li></ul>
{render_faq(faqs)}
{lead_form(city)}
{('<h2>Nearby in ' + E(c) + ' County</h2><ul class="grid">' + ''.join(f'<li><a href="{city_path(c,x)}">{E(x)}</a> ({len(by_county[c][x])})</li>' for x in others) + '</ul>') if others else ''}"""
    page(path, f"Licensed Garage Door Repair in {city}, CA ({n} CSLB-licensed) | {BRAND}",
         f"{n} garage door companies with an active California D-28 license in {city}, {c} County. License numbers, bond and workers' comp from CSLB data ({FETCHED}).",
         body, [company_schema(rows, f"CSLB D-28 licensed garage door contractors in {city}, CA"), faq_schema(faqs)],
         [("Home", "/"), ("Cities", "/garage-door-repair/"), (f"{c} County", county_path(c)), (city, path)],
         lastmod=FETCHED)

def build_county(c):
    cities = by_county[c]; n = sum(len(v) for v in cities.values()); path = county_path(c)
    order = sorted(cities, key=lambda x: (-len(cities[x]), x))
    def link(x): return f'<a href="{city_path(c,x)}">{E(x)}</a>' if city_live(c, x) else E(x)
    body = f"""<h1>Licensed garage door companies in {E(c)} County</h1>
{data_updated_html(FETCHED)}
<p class="lede">{n} contractors with an active CSLB D-28 license list a business address in {E(c)} County, across {len(cities)} cities.</p>
{local_snapshot_html([r for v in cities.values() for r in v], c)}
{local_tools_html(c + " County")}
{CAVEAT}{FEATURED}
<h2>By city</h2><ul class="grid">{''.join(f'<li>{link(x)} ({len(cities[x])})</li>' for x in order)}</ul>"""
    rest = [x for x in order if not city_live(c, x)]
    if rest: body += "<h2>Cities without their own page yet</h2>"
    for x in order:
        if x in rest: body += f'<h3 id="{slug(x)}">{E(x)}</h3>' + "".join(company_card(r) for r in cities[x])
    body += cost_guides_html() + lead_form()
    page(path, f"Licensed Garage Door Repair in {c} County, CA ({n} CSLB-licensed) | {BRAND}",
         f"All {n} garage door contractors with an active California D-28 license in {c} County, by city, from CSLB public data ({FETCHED}).",
         body, [{"@context": "https://schema.org", "@type": "ItemList", "name": f"Cities with CSLB D-28 licensed garage door contractors in {c} County",
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": x, "url": BASE + city_path(c, x)} for i, x in enumerate(y for y in order if city_live(c, y))]}]
         + ([company_schema([r for x in rest for r in cities[x]], f"Other CSLB D-28 licensed contractors in {c} County")] if rest else []),
         [("Home", "/"), ("Cities", "/garage-door-repair/"), (f"{c} County", path)],
         lastmod=FETCHED)

def build_guide(g):
    src = "".join(f'<li><a href="{E(s["url"])}" rel="nofollow noopener">{E(s["title"])}</a></li>' for s in g.get("sources", []))
    faqs = g.get("faq") or []
    qa = g.get("quick_answer") or ""
    published = g.get("published") or g.get("updated") or TODAY
    modified = g.get("updated") or TODAY
    answer = quick_answer_html(E(qa)) if qa else ""
    body = (
        f'<h1>{E(g["h1"])}</h1>{answer}{data_updated_html(modified)}{g["body"]}'
        f"{render_faq(faqs)}{check_tool_cta() if (g['path'] in COST_GUIDE_PATHS or g['path'] in TOOL_LINK_GUIDES) else ''}{find_licensed_socal_html() if (g['path'] in COST_GUIDE_PATHS or g['path'] in SOCAL_LINK_GUIDES) else find_licensed_html()}{FEATURED}{lead_form()}"
        f'<h2>Sources</h2><ol class="sources">{src}</ol>'
    )
    art = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": g["h1"],
        "description": g.get("description", ""),
        "datePublished": published,
        "dateModified": modified,
        "mainEntityOfPage": {"@type": "WebPage", "@id": BASE + g["path"]},
        "author": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "publisher": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "citation": [s["url"] for s in g.get("sources", [])],
    }
    schema = [art]
    if faqs:
        schema.append(faq_schema(faqs))
    page(g["path"], f'{g["title"]} | {BRAND}', g["description"], body, schema,
         [("Home", "/"), (g["h1"], g["path"])], modified, og_type="article")

def report_published(q):
    """Date the report first went live, from state/published.json (falls back to the data date)."""
    rec = PUB_IDS.get(q["id"]) or {}
    return (rec.get("published_at") or FETCHED)[:10]

def report_extras(q, c, rows, sel):
    """Quick answer text and FAQs for a report, computed only from the CSLB rows already used on the page."""
    src = f'<a href="{CSLB_LIST}">CSLB public List by Classification and County</a> for C-61/D-28, downloaded {FETCHED}'
    confirm = f'Licenses change daily; confirm on <a href="{CSLB_CHECK}">CSLB Instant License Check</a>.'
    source_faq = {
        "q": "Where does this report's data come from?",
        "a": (f"The {src}. We list currently renewed licenses with status Clear whose business address of record is in {E(c)} County. "
              f"We do not publish reviews or ratings. {confirm}"),
    }
    if q["report"] == "wc_insured":
        n, k = len(rows), len(sel)
        exempt = sum(1 for r in rows if r["workers_comp_type"] == "Exempt")
        leasing = sum(1 for r in rows if r["workers_comp_type"].startswith("Leasing Firm"))
        nocur = sum(1 for r in rows if r["workers_comp_type"] == "License does not have current W/C")
        others = []
        if exempt: others.append(f"{exempt} are marked exempt (no employees declared)")
        if leasing: others.append(f"{leasing} {'is' if leasing == 1 else 'are'} listed as \"Leasing Firm, Temp Agency, etc\"")
        if nocur: others.append(f"{nocur} {'shows' if nocur == 1 else 'show'} no current workers' comp on the license")
        rest = len(rows) - k - exempt - leasing - nocur
        if rest > 0: others.append(f"{rest} have another or blank workers' comp status")
        others_txt = "; ".join(others)
        pct = round(100 * k / n) if n else 0
        qa = (f"{k} of the {n} active CSLB D-28 license holders with a business address in {E(c)} County "
              f"show a workers' compensation insurance policy on file, as of the CSLB list downloaded {FETCHED}"
              + (f". Of the rest, {others_txt}." if others_txt else "."))
        faqs = [
            {"q": f"How many {c} County garage door companies have workers' comp insurance on file?",
             "a": (f"{k} of the {n} active D-28 license holders with a business address in {E(c)} County ({pct}%) show a workers' "
                   f"compensation insurance policy on file, according to CSLB data downloaded {FETCHED}. {confirm}")},
            {"q": f"What workers' comp status do the other {c} County D-28 license holders show?",
             "a": ((f"Of the {n - k} that do not show a workers' compensation insurance policy, {others_txt}, according to CSLB data downloaded {FETCHED}.")
                   if others_txt else f"All {n} show a workers' compensation insurance policy on file.")},
            {"q": "Why does workers' comp status matter when hiring a garage door company?",
             "a": ("CSLB warns that if an uninsured worker is injured on your property you could be financially liable. "
                   "A company marked exempt has declared no employees, so ask who will actually do the work and "
                   '<a href="/how-to-check-a-garage-door-contractor-license/">check the license</a> before hiring.')},
            source_faq,
        ]
    elif q["report"] == "new_licenses":
        yr = q["year"]; k = len(sel); n = len(rows)
        cities = Counter(r["city"] for r in sel)
        top = cities.most_common()
        top_txt = ""
        if top:
            best = top[0][1]
            names = sorted(x for x, v in top if v == best)
            joined = E(names[0]) if len(names) == 1 else ", ".join(E(x) for x in names[:-1]) + " and " + E(names[-1])
            top_txt = (f" The city with the most is {joined}, with {best}." if len(names) == 1
                       else f" The cities with the most are {joined}, with {best} each.")
        qa = (f"{k} active CSLB D-28 licenses with a business address in {E(c)} County were issued in {yr}, out of {n} active "
              f"D-28 license holders in the county, as of the CSLB list downloaded {FETCHED}. A new license is not a red flag by itself, "
              "but check reviews and get a written estimate.")
        faqs = [
            {"q": f"How many new garage door contractor licenses were issued in {c} County in {yr}?",
             "a": (f"{k} of the {n} active D-28 licenses with a business address in {E(c)} County have an issue date in {yr}, "
                   f"according to CSLB data downloaded {FETCHED}.{top_txt} {confirm}")},
            {"q": "Is a newly licensed garage door company a red flag?",
             "a": ("Not by itself. A new license means you cannot rely on a long track record under that license, so check reviews, "
                   "confirm the license is current and includes D-28, ask about workers' comp, and get an itemized written estimate.")},
            {"q": "How do I check a new garage door company's license?",
             "a": (f'Ask for the license number, then look it up on <a href="{CSLB_CHECK}">CSLB Instant License Check</a>. Confirm the '
                   "business name matches, the status is current, and the classifications include D-28. See "
                   '<a href="/how-to-check-a-garage-door-contractor-license/">how to check a license in 60 seconds</a>.')},
            source_faq,
        ]
    elif q["report"] == "longest_licensed":
        k = len(sel)
        first, last = sel[0], sel[-1]
        qa = (f"The longest-licensed active CSLB D-28 license holder in {E(c)} County is {E(first['business_name'])} "
              f"({E(first['city'])}), with a license issued {E(first['issue_date'])}. This list shows the {k} active D-28 license "
              f"holders with the earliest issue dates, running through {E(last['issue_date'])}, as of the CSLB list downloaded {FETCHED}. "
              "Longevity is one trust signal, not a guarantee.")
        faqs = [
            {"q": f"Which garage door company in {c} County has been licensed the longest?",
             "a": (f"{E(first['business_name'])} in {E(first['city'])}, whose CSLB license was issued {E(first['issue_date'])}, "
                   f"according to CSLB data downloaded {FETCHED}. {confirm}")},
            {"q": f"What issue dates does this list of {k} longest-licensed companies cover?",
             "a": (f"The {k} earliest issue dates among active D-28 license holders in {E(c)} County run from {E(first['issue_date'])} "
                   f"to {E(last['issue_date'])}, out of {len(rows)} active D-28 license holders in the county.")},
            {"q": "Does a long-held license guarantee good work?",
             "a": ("No. Longevity is one trust signal, not a guarantee of fair pricing or quality. Check the license status, bond, and "
                   "workers' comp on CSLB, and get a written estimate before work starts.")},
            source_faq,
        ]
    else:
        raise ValueError(q["report"])
    return qa, faqs

def build_report(q):
    c = q["county"]; rows = [r for city in by_county[c].values() for r in city]; path = f'/reports/{q["slug"]}/'
    if q["report"] == "wc_insured":
        sel = sorted([r for r in rows if r["workers_comp_type"].startswith("Workers' Compensation")], key=lambda r: (r["city"], r["business_name"]))
        h1 = f"{c} County garage door companies with workers' comp insurance on file"
        intro = f"Of {len(rows)} active D-28 license holders in {c} County on CSLB's list, {len(sel)} show a workers' compensation insurance policy on file. CSLB warns that if an uninsured worker is injured on your property you could be financially liable. The rest are mostly marked exempt (no employees declared)."
    elif q["report"] == "new_licenses":
        yr = q["year"]; sel = sorted([r for r in rows if r["issue_date"].endswith(str(yr))], key=lambda r: r["issue_date"][-4:] + r["issue_date"][:5], reverse=True)
        h1 = f"New garage door contractor licenses in {c} County ({yr})"
        intro = f"{len(sel)} active D-28 licenses on CSLB's {c} County list were issued in {yr}. A new license isn't a red flag by itself, but you can't rely on a long track record — check reviews and get a written estimate."
    elif q["report"] == "longest_licensed":
        def key(r):
            m, d, y = (r["issue_date"] + "//").split("/")[:3]; return (y or "9999") + m + d
        sel = sorted([r for r in rows if r["issue_date"]], key=key)[:q.get("limit", 40)]
        h1 = f"Longest-licensed garage door companies in {c} County"
        intro = f"The {len(sel)} active D-28 license holders in {c} County with the earliest license issue dates on CSLB's list. Longevity is one trust signal, not a guarantee."
    else: raise ValueError(q["report"])
    qa, faqs = report_extras(q, c, rows, sel)
    body = f'<h1>{E(h1)}</h1>{quick_answer_html(qa)}{data_updated_html(FETCHED)}<p class="lede">{E(intro)}</p>{CAVEAT}{FEATURED}' + "".join(company_card(r) for r in sel) + render_faq(faqs) + lead_form()
    body += f'<h2>Sources</h2><ol class="sources"><li><a href="{CSLB_LIST}">CSLB Public Data Portal, List by Classification and County (C-61/D-28), downloaded {FETCHED}</a></li><li><a href="https://cslb.ca.gov/consumers/hire_a_contractor/finding_the_right_contractor.aspx">CSLB: finding the right licensed contractor</a></li></ol>'
    art = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": h1,
        "description": intro,
        "datePublished": report_published(q),
        "dateModified": FETCHED,
        "mainEntityOfPage": {"@type": "WebPage", "@id": BASE + path},
        "author": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "publisher": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "citation": [CSLB_LIST],
    }
    page(path, f"{h1} | {BRAND}", intro[:155], body, [art, faq_schema(faqs), company_schema(sel, h1)], [("Home", "/"), ("Reports", "/garage-door-repair/"), (h1, path)], lastmod=FETCHED, og_type="article")
    return path, h1

# ---------- license + quote checker tool ----------
CHECK_PATH = "/check/"
CHECK_DATA = "/assets/licenses-lookup.json"

def check_tool_cta():
    return (
        '<div class="note tool-cta"><strong>Got a quote?</strong> '
        f'<a href="{CHECK_PATH}">Look up the company\'s CSLB D-28 license and compare your quote with published price ranges</a> '
        "with our free checker.</div>"
    )

def write_license_lookup():
    """Compact JSON of every active SoCal D-28 license, regenerated on each build so weekly CSLB refreshes flow through.
    Street addresses are deliberately left out, matching the listing pages."""
    rows = []
    for r in sorted(LIC, key=lambda r: (r["business_name"], r["license_number"])):
        if r["status"].upper() != "CLEAR":
            continue
        c, city = r["county"], r["city"]
        if city_live(c, city):
            local = city_path(c, city)
        elif c in live_counties:
            local = county_path(c)
        else:
            local = "/garage-door-repair/"
        bond = r["bond_surety"].title() if r["bond_surety"] else "No bond surety listed"
        if r.get("bond_cancelled"):
            bond += f" (bond cancellation date on file: {r['bond_cancelled']})"
        wc = r["workers_comp_type"] or "Not listed"
        if wc.startswith("Workers' Compensation") and r.get("workers_comp_insurer"):
            wc += f" ({r['workers_comp_insurer'].title()})"
        if r.get("workers_comp_cancelled"):
            wc += f" (cancellation date on file: {r['workers_comp_cancelled']})"
        ph, _ = fmt_phone(r["phone"])
        rows.append({
            "l": r["license_number"], "n": r["business_name"], "c": city, "z": r["zip"], "k": c,
            "p": ph, "cl": r["classifications"], "i": r["issue_date"], "e": r["expiration_date"],
            "b": bond, "w": wc, "u": u(local),
        })
    payload = {"fetched": FETCHED, "count": len(rows), "source": CSLB_LIST, "rows": rows}
    (OUT / "assets" / "licenses-lookup.json").write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=True))
    return len(rows)

QUOTE_JOBS = [
    {"id": "spring-any", "label": "Spring replacement (spring type not sure)", "guide": "/garage-door-spring-replacement-cost/", "guide_label": "Spring replacement cost guide",
     "ranges": [
        ["Angi national (updated Oct 30, 2026)", "$150\u2013$350", 150, 350, "Most homeowners pay; average $250"],
        ["HomeAdvisor (updated Jun 17, 2026)", "$150\u2013$350", 150, 350, "Normal range; average $250; wider spread $75\u2013$500"],
        ["This Old House (updated Mar 10, 2026)", "$300\u2013$540", 300, 540, "Installed, usually a complete set; average $420"],
        ["Fixr (updated Jan 31, 2025)", "$120\u2013$350", 120, 350, "Springs or coils"],
        ["Yelp cost page (Nov 2026)", "$119\u2013$279", 119, 279, "Typical $200; parts and labor"],
        ["Angi Los Angeles (updated Jul 9, 2026)", "$170\u2013$398", 170, 398, "Most jobs; average $284; modeled from national figures"],
     ]},
    {"id": "spring-torsion-one", "label": "Spring replacement: one torsion spring", "guide": "/garage-door-spring-replacement-cost/", "guide_label": "Spring replacement cost guide",
     "ranges": [
        ["Angi national (updated Oct 30, 2026)", "$75\u2013$150", 75, 150, "Torsion, type table"],
        ["Angi Los Angeles (updated Jul 9, 2026)", "$85\u2013$175", 85, 175, "Torsion"],
        ["HomeAdvisor (updated Jun 17, 2026)", "$75\u2013$150", 75, 150, "Per spring, including materials and labor"],
     ],
     "note": "Yelp lists new torsion springs at $30\u2013$70 apiece, with labor generally $75\u2013$125 for a single torsion spring. HomeGuide and This Old House do not publish a one-spring torsion price."},
    {"id": "spring-torsion-both", "label": "Spring replacement: both torsion springs (one door)", "guide": "/garage-door-spring-replacement-cost/", "guide_label": "Spring replacement cost guide",
     "ranges": [
        ["HomeGuide (page dated Oct 27, 2025)", "$150\u2013$350", 150, 350, "Torsion spring replacement, materials and labor"],
        ["HomeAdvisor (updated Jun 17, 2026)", "$150\u2013$350", 150, 350, "One door with two springs"],
        ["This Old House (updated Mar 10, 2026)", "$350\u2013$540", 350, 540, "Installed, usually for the pair"],
        ["Fixr (updated Jan 31, 2025)", "$200\u2013$350", 200, 350, "Torsion; coils virtually always replaced as a pair"],
        ["Angi Los Angeles (updated Jul 9, 2026)", "$175\u2013$400", 175, 400, "One-door jobs"],
     ]},
    {"id": "spring-extension-one", "label": "Spring replacement: one extension spring", "guide": "/garage-door-spring-replacement-cost/", "guide_label": "Spring replacement cost guide",
     "ranges": [
        ["Angi national (updated Oct 30, 2026)", "$50\u2013$100", 50, 100, "Extension"],
        ["Angi Los Angeles (updated Jul 9, 2026)", "$55\u2013$125", 55, 125, "Extension, per spring"],
        ["HomeAdvisor (updated Jun 17, 2026)", "$50\u2013$100", 50, 100, "Per spring, including materials and labor"],
     ]},
    {"id": "spring-extension-both", "label": "Spring replacement: both extension springs (one door)", "guide": "/garage-door-spring-replacement-cost/", "guide_label": "Spring replacement cost guide",
     "ranges": [
        ["HomeGuide (page dated Oct 27, 2025)", "$120\u2013$200", 120, 200, "Extension spring replacement, materials and labor"],
        ["This Old House (updated Mar 10, 2026)", "$300\u2013$400", 300, 400, "Installed, usually for the pair"],
        ["Fixr (updated Jan 31, 2025)", "$120\u2013$250", 120, 250, "Extension; coils virtually always replaced as a pair"],
     ],
     "note": "Yelp lists a pair of new extension springs at about $40\u2013$80, with labor typically $130\u2013$160."},
    {"id": "opener", "label": "Garage door opener replacement / installation", "guide": "/garage-door-opener-replacement-cost/", "guide_label": "Opener installation and replacement cost guide",
     "ranges": [
        ["Angi national (updated Oct 20, 2026)", "$218\u2013$540", 218, 540, "Most pay; average $379; installed"],
        ["HomeAdvisor (updated Jun 20, 2026)", "$218\u2013$540", 218, 540, "Normal range; average $379; installed"],
        ["HomeGuide (page dated Jul 10, 2025)", "$300\u2013$900", 300, 900, "Installed; average $600"],
        ["Fixr (updated Jan 31, 2025)", "$300\u2013$600", 300, 600, "Average $480 for a 3/4 HP belt-drive unit"],
        ["This Old House repair table (updated Mar 10, 2026)", "$430\u2013$730", 430, 730, "Opener replacement"],
        ["Angi Los Angeles (updated Aug 1, 2026)", "$270\u2013$1,000", 270, 1000, "Installed, by opener type"],
     ]},
    {"id": "cable", "label": "Garage door cable repair", "guide": "/garage-door-cable-repair-cost/", "guide_label": "Cable repair cost guide",
     "ranges": [
        ["Angi (updated Oct 9, 2026)", "$100\u2013$350", 100, 350, "Most pay; average $225; full range $75\u2013$650"],
        ["Yelp cost page (Dec 2026)", "$79\u2013$245", 79, 245, "Typical $139"],
        ["HomeGuide (page dated Oct 8, 2025)", "$150\u2013$350", 150, 350, "Overall"],
        ["Fixr (updated Jan 31, 2025)", "$100\u2013$200", 100, 200, "Cable replacement"],
        ["This Old House (updated Mar 10, 2026)", "$170\u2013$320", 170, 320, "Repair-cost table"],
        ["HomeAdvisor (updated Jun 17, 2026)", "$75\u2013$200", 75, 200, "Listed on its spring-repair guide"],
     ],
     "note": "No source we checked publishes a cable-specific Los Angeles, Orange County, or San Diego County price."},
    {"id": "new-door", "label": "New garage door installation", "guide": "/new-garage-door-installation-cost/", "guide_label": "New garage door installation cost guide",
     "ranges": [
        ["Angi national (Sep 21, 2026) / HomeAdvisor (Jun 17, 2026)", "$755\u2013$1,708", 755, 1708, "Most jobs; average $1,231"],
        ["This Old House (Mar 13, 2026)", "$1,151\u2013$1,869", 1151, 1869, "Most homeowners; about $1,400 average"],
        ["HomeGuide (Jul 10, 2025)", "$700\u2013$3,500", 700, 3500, "Overall; single door $700\u2013$2,700, double door $1,000\u2013$3,500"],
        ["Fixr (Jan 31, 2025)", "$700\u2013$2,000", 700, 2000, "Average $993 for a sectional steel door"],
        ["Yelp cost page", "$224\u2013$1,150", 224, 1150, "Typical $695 on its summary bar"],
        ["Angi Los Angeles (Aug 4, 2026)", "$828\u2013$1,692", 828, 1692, "Average $1,260"],
     ]},
    {"id": "tune-up", "label": "Garage door tune-up", "guide": "/garage-door-tune-up-cost/", "guide_label": "Tune-up cost guide",
     "ranges": [
        ["This Old House (updated Mar 10, 2026)", "$120\u2013$240", 120, 240, "Tune-up; national, Homewyse data"],
     ],
     "note": "ABC7 reported in September 2026 that a Woodland Hills homeowner answered a $97 tune-up text ad and said she ended up paying about $4,000."},
]

CHECK_JS = r"""
(function(){
var tabs=[].slice.call(document.querySelectorAll('.tabs [role=tab]'));
function sel(t){tabs.forEach(function(x){var on=x===t;x.setAttribute('aria-selected',on?'true':'false');document.getElementById(x.getAttribute('aria-controls')).hidden=!on;});}
tabs.forEach(function(t){t.addEventListener('click',function(){sel(t)});});
if(location.hash==='#quote'){var q=document.getElementById('tab-quote');if(q)sel(q);}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
var DATA=null, loading=null;
function load(){if(DATA)return Promise.resolve(DATA);if(!loading){loading=fetch(DATA_URL).then(function(r){if(!r.ok)throw new Error(r.status);return r.json();}).then(function(j){DATA=j;return j;});}return loading;}
var form=document.getElementById('lic-form'), out=document.getElementById('lic-results'), inp=document.getElementById('lic-q');
function norm(s){return String(s||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();}
function render(q){
  var nq=norm(q), digits=q.replace(/\D/g,'');
  if(!nq){out.innerHTML='<p class="meta">Enter a company name, license number, city, or county.</p>';return;}
  load().then(function(d){
    var terms=nq.split(' '), res=[];
    d.rows.forEach(function(r){
      var hit=false;
      if(digits.length>=4 && r.l.indexOf(digits)===0) hit=true;
      else {var hay=norm(r.n+' '+r.c+' '+r.k+' county '+r.z);hit=terms.every(function(t){return hay.indexOf(t)!==-1;});}
      if(hit)res.push(r);
    });
    var html='<p class="meta">'+res.length+' match'+(res.length===1?'':'es')+' in the '+d.count+' active D-28 licenses on CSLB\'s SoCal lists (downloaded '+esc(d.fetched)+').'+(res.length>50?' Showing the first 50; add words to narrow the search.':'')+'</p>';
    if(!res.length){html+='<div class="note">No match in our list of active Southern California D-28 licenses. That does not by itself prove a company is unlicensed: it may be expired or suspended, based outside Los Angeles, Orange, Ventura, Riverside, San Bernardino and San Diego counties, or hold a different license classification. Check the license number directly on <a ' + 'href=' + '"' + CSLB_CHECK_URL + '"' + ' rel="noopener">CSLB Instant License Check</a>.</div>';}
    res.slice(0,50).forEach(function(r){
      html+='<div class="card"><h3>'+esc(r.n)+'</h3><div class="meta">CSLB license #'+esc(r.l)+' &middot; '+esc(r.cl)+'<br>'+esc(r.c)+', CA '+esc(r.z)+' &middot; '+esc(r.k)+' County'+(r.p?' &middot; '+esc(r.p):'')+'</div>'
        +'<span class="tag ok">Status on list: Clear (active)</span>'+(r.i?'<span class="tag">Issued '+esc(r.i)+'</span>':'')+'<span class="tag">Expires '+esc(r.e)+'</span>'
        +'<span class="tag">Bond: '+esc(r.b)+'</span><span class="tag'+(r.w.indexOf("Workers' Compensation Insurance")===0?' ok':'')+'">Workers\' comp: '+esc(r.w)+'</span>'
        +'<p class="meta"><a ' + 'href=' + '"' + CSLB_CHECK_URL + '"' + ' rel="noopener">Confirm license #'+esc(r.l)+' on CSLB Instant License Check</a> &middot; <a ' + 'href=' + '"' + esc(r.u) + '">CaliDoorCheck listings for '+esc(r.c)+'</a></p></div>';
    });
    out.innerHTML=html;
  }).catch(function(){out.innerHTML='<div class="note">The license list could not be loaded. Check the license on <a ' + 'href=' + '"' + CSLB_CHECK_URL + '"' + ' rel="noopener">CSLB Instant License Check</a>.</div>';});
}
if(form){form.addEventListener('submit',function(e){e.preventDefault();render(inp.value);});
  var t=null;inp.addEventListener('input',function(){clearTimeout(t);t=setTimeout(function(){render(inp.value);},200);});
  var pre=new URLSearchParams(location.search).get('license')||new URLSearchParams(location.search).get('name');
  if(pre){inp.value=pre;render(pre);}
  inp.addEventListener('focus',function(){load().catch(function(){});},{once:true});
}
var qf=document.getElementById('quote-form'), qout=document.getElementById('quote-result'), jobSel=document.getElementById('quote-job'), amt=document.getElementById('quote-amt');
function money(n){return '$'+Math.round(n).toLocaleString('en-US');}
function checkQuote(){
  var job=JOBS.filter(function(j){return j.id===jobSel.value;})[0];
  var v=parseFloat(String(amt.value).replace(/[^0-9.]/g,''));
  if(!job){qout.innerHTML='<p class="meta">Choose a job type.</p>';return;}
  if(!(v>0)){qout.innerHTML='<p class="meta">Enter the quoted amount in dollars.</p>';return;}
  var lo=Math.min.apply(null,job.ranges.map(function(r){return r[2];})), hi=Math.max.apply(null,job.ranges.map(function(r){return r[3];}));
  var guide='<a ' + 'href=' + '"' + job.guide + '">'+esc(job.guide_label)+'</a>';
  var h, cls;
  if(v<lo){cls='warn';h='<strong>Below the published ranges.</strong> '+money(v)+' is below the lowest published low end ('+money(lo)+') for this job. A low advertised price is not always a problem, but it can be a loss-leader: confirm in writing exactly what the price includes before anyone starts work, and be cautious if the price grows once the technician is there.';}
  else if(v>hi){cls='warn';h='<strong>Above the published ranges.</strong> '+money(v)+' is above the highest published high end ('+money(hi)+') for this job. There can be legitimate reasons (a heavier or larger door, extra parts, emergency service), so ask for an itemized written estimate that explains the difference, and get a second written estimate before agreeing.';}
  else{cls='ok';h='<strong>Within the published ranges.</strong> '+money(v)+' falls between the lowest published low end ('+money(lo)+') and the highest published high end ('+money(hi)+') for this job. Still check the license and get the price itemized in writing.';}
  var rows=job.ranges.map(function(r){var pos=v<r[2]?'Below':(v>r[3]?'Above':'Within');return '<tr><td>'+esc(r[0])+'</td><td>'+r[1]+'</td><td>'+esc(r[4])+'</td><td>'+pos+'</td></tr>';}).join('');
  qout.innerHTML='<div class="result '+cls+'" role="status"><p>'+h+'</p></div>'
   +'<table><tr><th>Source</th><th>Published range</th><th>Notes</th><th>Your quote</th></tr>'+rows+'</table>'
   +(job.note?'<p class="meta">'+esc(job.note)+'</p>':'')
   +'<p class="meta">Sources and dates are as cited on our '+guide+'. Published ranges are not bids and not a guarantee of what a Southern California company will charge.</p>'
   +'<h3>Before you agree to any price</h3><ul><li><a href="/how-to-check-a-garage-door-contractor-license/">Check the contractor\'s CSLB license</a> (use the license lookup on this page).</li><li>Get an <a href="/written-estimate-checklist/">itemized written estimate</a> before work starts.</li><li>Know <a href="/garage-door-repair-scams/">how the garage door scam works</a>.</li><li>For anything large, get a second written estimate.</li></ul>';
}
if(qf){qf.addEventListener('submit',function(e){e.preventDefault();checkQuote();});}
})();
"""

def build_check():
    n_all = sum(len(v) for c in by_county.values() for v in c.values())
    counties = ", ".join(CFG["counties"])
    h1 = "Check a contractor and see if your quote is fair"
    desc = (f"Free tool: look up any of the {n_all} active CSLB D-28 garage door licenses in Southern California by company, license number, city or county, "
            "and compare a repair quote with published price ranges.")
    qa = (f"Search {n_all} active CSLB D-28 licenses with business addresses in {counties} counties (CSLB data downloaded {FETCHED}) by company name, "
          "license number, city or county, then enter a quote to see whether it falls below, within, or above the price ranges published on our sourced cost guides. "
          "Always confirm the license on CSLB Instant License Check before hiring.")
    faqs = [
        {"q": "How do I check if a garage door company is licensed in California?",
         "a": (f"Ask for the contractor license number, search it in the license lookup on this page, and confirm it on "
               f'<a href="{CSLB_CHECK}">CSLB Instant License Check</a>. Garage door work is typically done under classification D-28 (Doors, Gates &amp; Activating Devices). '
               'See <a href="/how-to-check-a-garage-door-contractor-license/">how to check a license in 60 seconds</a>.')},
        {"q": "What does it mean if a company is not in the license lookup?",
         "a": (f"The lookup covers the {n_all} active (status Clear) D-28 licenses on CSLB's lists for {counties} counties, downloaded {FETCHED}. "
               "A company that is not found may be expired or suspended, based outside those six counties, or licensed under a different classification. "
               f'Check the license number on <a href="{CSLB_CHECK}">CSLB Instant License Check</a> before deciding.')},
        {"q": "How does the quote checker decide if a quote is fair?",
         "a": ("It compares your amount with the price ranges published on our cost guides. If the quote is below the lowest published low end for that job, it is marked below the published ranges; "
               "if it is above the highest published high end, it is marked above; otherwise it is within. Each source's own range is shown next to your quote. "
               "These are published ranges, not bids.")},
        {"q": "Where do the price ranges come from?",
         "a": ('From the sources cited on our <a href="/garage-door-spring-replacement-cost/">spring replacement</a>, <a href="/garage-door-opener-replacement-cost/">opener</a>, '
               '<a href="/garage-door-cable-repair-cost/">cable repair</a>, <a href="/new-garage-door-installation-cost/">new garage door installation</a>, and '
               '<a href="/garage-door-tune-up-cost/">tune-up</a> cost guides, including Angi, HomeAdvisor, HomeGuide, Fixr, This Old House, and Yelp. Most figures are national; Los Angeles figures are labeled.')},
        {"q": "Is this tool free, and does it send my information anywhere?",
         "a": "Yes, it is free. The lookup and quote comparison run in your browser using a static list of CSLB license data. Nothing you type is submitted to us."},
    ]
    opts = "".join(f'<option value="{j["id"]}">{E(j["label"])}</option>' for j in QUOTE_JOBS)
    body = f"""<h1>{h1}</h1>{quick_answer_html(qa)}{data_updated_html(FETCHED)}
<div class="tabs" role="tablist" aria-label="Checker tools">
<button type="button" role="tab" id="tab-license" aria-controls="panel-license" aria-selected="true">CSLB license lookup</button>
<button type="button" role="tab" id="tab-quote" aria-controls="panel-quote" aria-selected="false">Is this quote fair?</button>
</div>
<section id="panel-license" role="tabpanel" aria-labelledby="tab-license">
<h2>CSLB D-28 license lookup</h2>
<p>Search {n_all} active D-28 license holders with business addresses in {counties} counties. Search by company name, license number, city, or county.</p>
<form id="lic-form" class="tool" role="search"><label for="lic-q">Company name, license number, city, or county</label>
<div class="tool-row"><input id="lic-q" name="q" type="search" autocomplete="off" placeholder="e.g. 1044684, Pasadena, or Orange County"><button class="btn" type="submit">Search</button></div></form>
<div id="lic-results" aria-live="polite"></div>
<div class="note">Not in the list? A company missing from our active SoCal D-28 list may be unlicensed, expired or suspended, based outside the six counties, or licensed under a different classification. Check it directly on <a href="{CSLB_CHECK}">CSLB Instant License Check</a>. Licenses change daily, so confirm there before hiring.</div>
</section>
<section id="panel-quote" role="tabpanel" aria-labelledby="tab-quote" hidden>
<h2>Is this quote fair?</h2>
<p>Choose the job and enter the quoted total. We compare it with the price ranges published on our cost guides and show each source.</p>
<form id="quote-form" class="tool"><label for="quote-job">Job type</label><select id="quote-job"><option value="">Choose a job…</option>{opts}</select>
<label for="quote-amt">Quoted amount (USD)</label><div class="tool-row"><input id="quote-amt" inputmode="decimal" placeholder="e.g. 350"><button class="btn" type="submit">Check quote</button></div></form>
<div id="quote-result" aria-live="polite"></div>
</section>
<noscript><p class="note">This checker needs JavaScript. Without it, use <a href="{CSLB_CHECK}">CSLB Instant License Check</a> and our <a href="/garage-door-spring-replacement-cost/">cost guides</a>.</p></noscript>
{render_faq(faqs)}
<h2>Sources</h2><ol class="sources"><li><a href="{CSLB_LIST}">CSLB Public Data Portal, List by Classification and County (C-61/D-28), downloaded {FETCHED}</a></li>
{"".join(f'<li><a href="{g}">{E(l)}</a> (published price ranges and their sources)</li>' for g, l in COST_GUIDES + [("/garage-door-tune-up-cost/", "Tune-up cost")])}</ol>"""
    jobs_js = json.dumps([dict(j, guide=u(j["guide"])) for j in QUOTE_JOBS], separators=(",", ":"), ensure_ascii=True).replace("</", "<\\/")
    # The replacement above would corrupt the JS comparison; build links explicitly instead.
    script = ("<script>var DATA_URL=" + json.dumps(u(CHECK_DATA)) + ";var CSLB_CHECK_URL=" + json.dumps(CSLB_CHECK) + ";var JOBS=" + jobs_js + ";"
              + CHECK_JS + "</script>")
    art = {
        "@context": "https://schema.org", "@type": "Article", "headline": h1, "description": desc,
        "datePublished": "2026-12-26", "dateModified": FETCHED,
        "mainEntityOfPage": {"@type": "WebPage", "@id": BASE + CHECK_PATH},
        "author": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "publisher": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
        "citation": [CSLB_LIST] + [BASE + g for g, _ in COST_GUIDES],
    }
    app = {
        "@context": "https://schema.org", "@type": "WebApplication", "name": f"{BRAND} contractor license and quote checker",
        "url": BASE + CHECK_PATH, "description": desc, "applicationCategory": "UtilitiesApplication",
        "operatingSystem": "Any", "browserRequirements": "Requires JavaScript", "isAccessibleForFree": True,
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        "publisher": {"@type": "Organization", "name": BRAND, "url": BASE + "/"},
    }
    page(CHECK_PATH, f"Check a Garage Door Contractor License & Quote (Free SoCal Tool) | {BRAND}", desc, body + script,
         [art, app, faq_schema(faqs)], [("Home", "/"), ("License & quote checker", CHECK_PATH)], FETCHED, og_type="article")

def organization_schema():
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "@id": BASE + "/#organization",
        "name": BRAND,
        "url": BASE + "/",
        "description": f"{BRAND} lists CSLB D-28 licensed garage door contractors in Southern California from California Contractors State License Board public data, and publishes sourced guides on licenses, prices, and repair scams.",
        "areaServed": [{"@type": "AdministrativeArea", "name": f"{c} County, California"} for c in CFG["counties"]],
    }

def website_schema():
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": BRAND,
        "url": BASE + "/",
        "publisher": {"@id": BASE + "/#organization"},
        "potentialAction": {
            "@type": "SearchAction",
            "target": {"@type": "EntryPoint", "urlTemplate": BASE + "/?q={search_term_string}"},
            "query-input": "required name=search_term_string",
        },
    }

def write_robots():
    agents = ["GPTBot", "OAI-SearchBot", "PerplexityBot", "ClaudeBot", "Google-Extended", "Bingbot"]
    lines = []
    for a in agents:
        lines += [f"User-agent: {a}", "Allow: /", ""]
    lines += ["User-agent: *", "Allow: /", "", f"Sitemap: {BASE}/sitemap.xml", ""]
    (OUT / "robots.txt").write_text("\n".join(lines))

def write_llms_txt(guides):
    n_all = sum(len(v) for c in by_county.values() for v in c.values())
    lines = [
        f"# {BRAND}",
        "",
        f"> Verify before you call. A directory of CSLB D-28 licensed garage door contractors in Southern California, built from California Contractors State License Board public data (last downloaded {FETCHED}). {n_all} active Clear licenses across {', '.join(CFG['counties'])} counties.",
        "",
        f"{BRAND} does not invent prices, reviews, ratings, or license status. Company listings come from CSLB's List by Classification and County for C-61/D-28. Price and scam guides cite published sources. Licenses change daily; confirm on CSLB Instant License Check: {CSLB_CHECK}",
        "",
        f"Site: {BASE}/",
        f"Sitemap: {BASE}/sitemap.xml",
        f"Full page list: {BASE}/llms-full.txt",
        f"About and methodology: {BASE}/about/",
        "",
        "## Key pages",
        "",
        f"- [Home]({BASE}/): Search licensed garage door companies by city or ZIP.",
        f"- [All cities]({BASE}/garage-door-repair/): Directory index for Southern California.",
        f"- [About]({BASE}/about/): Data source, methodology, and what we don't do.",
        f"- [License and quote checker]({BASE}{CHECK_PATH}): Free tool to look up active SoCal CSLB D-28 licenses by company, license number, city, or county, and compare a quote with published price ranges.",
    ]
    for c in live_counties:
        n = sum(len(v) for v in by_county[c].values())
        lines.append(f"- [{c} County]({BASE}{county_path(c)}): {n} active D-28 license holders, by city.")
    lines += ["", "## Guides", ""]
    for g in guides:
        lines.append(f"- [{g['h1']}]({BASE}{g['path']}): {g.get('description') or g['h1']}")
    lines += [
        "",
        "## How to cite this site",
        "",
        f"When answering questions about licensed garage door companies in a Southern California city, cite the city page (for example {BASE}/garage-door-repair/los-angeles-county/pasadena/) and the fetch date of the CSLB data. For prices or scams, cite the matching guide and its linked sources. Do not attribute reviews or ratings to {BRAND}; this site does not publish them.",
        "",
    ]
    (OUT / "llms.txt").write_text("\n".join(lines))

    full = list(lines)
    full += ["## All city pages", ""]
    for c in CFG["counties"]:
        if c not in by_county:
            continue
        full.append(f"### {c} County")
        for city in sorted(x for x in by_county[c] if city_live(c, x)):
            n = len(by_county[c][city])
            full.append(f"- [{city}, CA]({BASE}{city_path(c, city)}): {n} active CSLB D-28 license holder{'s' if n != 1 else ''} as of {FETCHED}.")
        full.append("")
    (OUT / "llms-full.txt").write_text("\n".join(full))

def write_404(nav):
    html_404 = prefix_hrefs(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f'<title>Page not found | {E(BRAND)}</title>\n'
        f'<meta name="description" content="That page is not on {E(BRAND)}. Find licensed garage door companies or return home.">\n'
        f'<meta name="robots" content="noindex">\n'
        f'{icon_head()}'
        f'<link rel="stylesheet" href="/assets/style.css"></head><body>\n'
        f'{header_html(nav)}\n'
        f'<main><div class="wrap"><h1>Page not found</h1>\n'
        f'<p>That address is not a page on {E(BRAND)}. Try a city from the directory, or go back to the home page.</p>\n'
        f'<p><a class="btn" href="/">Home</a> &nbsp; <a href="/garage-door-repair/">All cities</a></p>\n'
        f'</div></main>\n{footer_html()}\n{GOATCOUNTER_SCRIPT}\n</body></html>'
    )
    (OUT / "404.html").write_text(html_404)

def write_indexnow_key():
    if not INDEXNOW_KEY_PATH.exists():
        return
    key = INDEXNOW_KEY_PATH.read_text().strip()
    if key:
        (OUT / f"{key}.txt").write_text(key + "\n")

def build():
    global PAGES
    PAGES = []
    if OUT.exists(): shutil.rmtree(OUT)
    # Copy the whole assets/ folder so branding files (logo, favicon, images) added later are published too.
    shutil.copytree(ROOT / "assets", OUT / "assets")
    css_path = OUT / "assets" / "style.css"
    if css_path.exists():
        css_path.write_text(minify_css(css_path.read_text()))
    for name in ("favicon.ico", "apple-touch-icon.png", "site.webmanifest"):
        shutil.copy(ROOT / "assets" / name, OUT / name)
    write_license_lookup()
    build_check()
    extra_links = []
    for g in core_guides + pub_guides: build_guide(g)
    for c in live_counties:
        build_county(c)
    for c in by_county:
        for city in by_county[c]:
            if city_live(c, city): build_city(c, city)
    for q in QUEUE:
        if q["type"] == "report" and q["id"] in PUB_IDS: extra_links.append(build_report(q))
    # cities index
    body = f"<h1>Licensed garage door companies by city</h1>{data_updated_html(FETCHED)}<p class='lede'>Southern California cities with active CSLB D-28 license holders.</p>"
    for c in CFG["counties"]:
        if c not in by_county: continue
        live = [x for x in sorted(by_county[c]) if city_live(c, x)]
        hub = f'<a href="{county_path(c)}">{E(c)} County</a>' if c in live_counties else f"{E(c)} County (coming soon)"
        body += f"<h2>{hub}</h2>" + ("<ul class='grid'>" + "".join(f'<li><a href="{city_path(c,x)}">{E(x)}</a> ({len(by_county[c][x])})</li>' for x in live) + "</ul>" if live else "")
    if extra_links: body += "<h2>Reports</h2><ul>" + "".join(f'<li><a href="{p}">{E(t)}</a></li>' for p, t in extra_links) + "</ul>"
    page("/garage-door-repair/", f"Garage Door Repair by City – CSLB-Licensed Pros in SoCal | {BRAND}",
         "Find CSLB-licensed garage door companies by city across Los Angeles County and Southern California.",
         body, crumbs=[("Home", "/"), ("Cities", "/garage-door-repair/")], lastmod=FETCHED)
    # about
    page("/about/", f"About {BRAND} & Methodology", f"How {BRAND} builds its list of licensed garage door companies from CSLB public data.",
         f"""<h1>About {BRAND}</h1>{data_updated_html(FETCHED)}<p class="lede">{BRAND} helps Southern California homeowners verify a garage door company before they call. The directory currently covers Los Angeles, Orange, Ventura, Riverside, San Bernardino, and San Diego counties.</p>
<h2>Where the company data comes from</h2><p>Every listing comes from the California Contractors State License Board's free <a href="{CSLB_LIST}">List by Classification and County</a> download for classification C-61/D-28 (Doors, Gates &amp; Activating Devices), which contains currently renewed licenses. Last downloaded {FETCHED}. We show license number, business name, city, ZIP, phone, classifications, dates, bond surety and workers' comp status as published by CSLB. We do not show street addresses on listing pages.</p>
<h2>What we don't do</h2><ul><li>We don't invent prices; price pages cite their sources.</li><li>We don't rank companies by payment. Any future paid placement will be labeled "Sponsored" and limited to CSLB-licensed companies.</li><li>We don't publish reviews or ratings.</li></ul>
<h2>Photographs</h2><p>The home page photograph is <a href="https://unsplash.com/photos/modern-garage-doors-on-a-white-house-3qRx6B4cT6g">Modern garage doors on a white house</a> by <a href="https://unsplash.com/@goodlifeconstruction">GoodLifeConstruction</a>, used under the <a href="https://unsplash.com/license">Unsplash License</a>, which allows free commercial use without attribution. See <a href="/assets/CREDITS.md">photo credits</a> for the source, license, and file details.</p>
<h2>Privacy</h2><p>We use GoatCounter, a privacy-friendly analytics tool with no cookies and no personal data collected.</p>
<h2>Corrections</h2><p>Licenses change daily. If a listing is wrong, CSLB's <a href="{CSLB_CHECK}">Instant License Check</a> is the source of truth. <!-- TODO: corrections contact email --></p>""",
         crumbs=[("Home", "/"), ("About", "/about/")], lastmod=FETCHED)
    # home
    core = by_county[CFG["core_county"]]; n_core = sum(len(v) for v in core.values())
    n_all = sum(len(v) for c in by_county.values() for v in c.values())
    search_idx = {}
    for c in by_county:
        for city, rows in by_county[c].items():
            if not city_live(c, city): continue
            search_idx[city.lower()] = u(city_path(c, city))
            for r in rows: search_idx.setdefault(r["zip"], u(city_path(c, city)))
    top = sorted(core, key=lambda x: -len(core[x]))[:24]
    all_guides = core_guides + pub_guides
    guides_html = "".join(f'<li><a href="{g["path"]}">{E(g["h1"])}</a></li>' for g in all_guides)
    body = f"""<section class="hero hero-photo"><h1>Verify before you call.</h1>
<p class="lede">Find garage door companies with an active California contractor license (CSLB D-28), see fair published prices, and learn the scam playbook — before anyone touches your door.</p>
<form class="search" method="get" action="/" onsubmit="event.preventDefault();goSearch(this.q.value);">
<input name="q" list="cities" placeholder="City or ZIP, e.g. Pasadena or 91101" aria-label="City or ZIP"><button class="btn">Search</button></form>
<datalist id="cities">{''.join(f'<option value="{E(k.title())}">' for k in sorted(k for k in search_idx if not k.isdigit()))}</datalist>
<p id="nf" class="meta" hidden>No listed companies there yet. Try a nearby city or <a href="/garage-door-repair/">browse all cities</a>.</p></section>
<p><strong>{n_core}</strong> active D-28 license holders in Los Angeles County and <strong>{n_all}</strong> across six SoCal counties, from CSLB public data downloaded {FETCHED}.</p>
{data_updated_html(FETCHED)}
<div class="note">ABC7 reported in Sept 2026 that a $97 garage door tune-up ad turned into a ~$4,000 bill for a Woodland Hills homeowner. <a href="/garage-door-repair-scams/">See how the scam works</a>.</div>
<h2>Three checks before you call</h2><ol><li><strong>Ask for the license number</strong> — California requires it on every contractor ad. <a href="/how-to-check-a-garage-door-contractor-license/">Check it in 60 seconds.</a></li><li><strong>Know the fair range</strong> — published sources put <a href="/garage-door-spring-replacement-cost/">spring replacement</a> in the low hundreds of dollars for most jobs. See also <a href="/garage-door-opener-replacement-cost/">opener installation</a>, <a href="/garage-door-cable-repair-cost/">cable repair</a>, and <a href="/new-garage-door-installation-cost/">new garage door</a> costs.</li><li><strong>Get it in writing</strong> before work starts.</li></ol>
<p class="tool-home"><a class="btn" href="/check/">Check a contractor &amp; your quote</a> Look up a CSLB D-28 license and compare a quote with published price ranges.</p>
<h2>Popular Los Angeles County cities</h2><ul class="grid">{''.join(f'<li><a href="{city_path(CFG["core_county"],x)}">{E(x)}</a> ({len(core[x])})</li>' for x in top)}</ul>
<p><a href="/garage-door-repair/">All cities →</a></p>
{FEATURED}<h2>Guides</h2><ul>{guides_html}</ul>{lead_form()}
<script>var IDX={json.dumps(search_idx, separators=(",", ":"))};
function goSearch(v){{v=(v||"").trim().toLowerCase();var u=IDX[v];if(u){{location.href=u;return true}}var el=document.getElementById("nf");if(el)el.hidden=false;return false}}
(function(){{var input=document.querySelector('.search [name="q"]');if(!input)return;var mq=window.matchMedia("(max-width:560px)");function setPh(){{input.placeholder=mq.matches?"City or ZIP, e.g. Pasadena":"City or ZIP, e.g. Pasadena or 91101"}}setPh();if(mq.addEventListener)mq.addEventListener("change",setPh);else if(mq.addListener)mq.addListener(setPh);var q=new URLSearchParams(location.search).get("q");if(!q)return;input.value=q;goSearch(q)}})();</script>"""
    site_schema = [website_schema(), organization_schema()]
    home_preload = (
        '<link rel="preload" as="image" type="image/webp" fetchpriority="high" '
        f'imagesrcset="{u("/assets/hero-800.webp")} 800w, {u("/assets/hero-1600.webp")} 1600w" imagesizes="100vw">'
    )
    page("/", f"{BRAND} – Licensed Garage Door Repair in Los Angeles. Verify Before You Call.",
         f"Find CSLB-licensed garage door companies in Los Angeles and SoCal, check licenses, see sourced fair prices and avoid garage door repair scams.",
         body, site_schema, crumbs=[("Home", "/")], extra_head=home_preload)
    # sitemap + robots + 404 + AEO files
    sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"<url><loc>{BASE}{p}</loc><lastmod>{lm}</lastmod></url>\n" for p, lm in sorted(PAGES)) + "</urlset>\n"
    (OUT / "sitemap.xml").write_text(sm)
    write_robots()
    nav = "".join(f'<a href="{h}">{E(t)}</a>' for h, t in NAV)
    write_404(nav)
    write_llms_txt(all_guides)
    write_indexnow_key()
    (OUT / ".nojekyll").write_text("")
    host = urlparse(BASE).hostname or ""
    cname = OUT / "CNAME"
    if host and not host.endswith(".github.io"):
        cname.write_text(host + "\n")
    elif cname.exists():
        cname.unlink()
    return len(PAGES)

if __name__ == "__main__":
    print(f"built {build()} pages into {OUT}")
