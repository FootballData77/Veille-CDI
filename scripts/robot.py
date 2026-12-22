#!/usr/bin/env python3
"""Robot de recherche d'offres CDI (GitHub Actions).

Interroge directement plusieurs sites d'emploi, filtre les annonces selon les
règles de PROMPT.md (CDI, Île-de-France / Côte d'Azur, moins de 30 jours,
profil junior, pas de comptabilité) et écrit les résultats dans data/pistes.json.
Les pistes sont ensuite vérifiées par Claude, qui rédige les lettres.

Durée maximale : ROBOT_MINUTES (18 min par défaut, le workflow coupe à 20 min).
"""
import datetime as dt
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from urllib.parse import quote, urlencode

import requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
PISTES = os.path.join(DATA, "pistes.json")
OFFRES = os.path.join(DATA, "offres.json")

TZ = dt.timezone(dt.timedelta(hours=1))
START = time.time()
BUDGET = float(os.environ.get("ROBOT_MINUTES", "18")) * 60
PUSH = os.environ.get("ROBOT_PUSH", "1") == "1"
MAXAGE = 30
TODAY = dt.datetime.now(TZ).date()

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.6"})

# --------------------------------------------------------------------------
# Mots-clés par famille
# --------------------------------------------------------------------------
KEYWORDS = [
    # (requête, famille)
    ("trésorier", "Trésorerie / Cash management"),
    ("trésorerie", "Trésorerie / Cash management"),
    ("cash management", "Trésorerie / Cash management"),
    ("treasury analyst", "Trésorerie / Cash management"),
    ("contrôleur de gestion junior", "Finance d'entreprise / Analyse"),
    ("contrôleur de gestion", "Finance d'entreprise / Analyse"),
    ("FP&A", "Finance d'entreprise / Analyse"),
    ("analyste financier", "Finance d'entreprise / Analyse"),
    ("financial analyst", "Finance d'entreprise / Analyse"),
    ("consultant trésorerie", "Transformation / Systèmes / Conseil"),
    ("consultant finance junior", "Transformation / Systèmes / Conseil"),
    ("contrôleur financier", "Autres métiers de la finance"),
    ("financial controller", "Autres métiers de la finance"),
    ("business controller", "Autres métiers de la finance"),
    ("analyste crédit", "Autres métiers de la finance"),
    ("credit analyst", "Autres métiers de la finance"),
    ("middle office", "Autres métiers de la finance"),
    ("chargé de financement", "Autres métiers de la finance"),
    ("corporate finance", "Autres métiers de la finance"),
    ("audit interne", "Autres métiers de la finance"),
    ("asset management immobilier", "Autres métiers de la finance"),
]
# Requêtes réduites pour les sources lentes ou fragiles
KEYWORDS_SHORT = ["trésorerie", "contrôleur de gestion", "analyste financier", "contrôleur financier",
                  "financial controller", "FP&A", "analyste crédit", "middle office", "cash management",
                  "corporate finance", "audit interne"]

TITLE_OK = re.compile(
    r"tr[ée]sor|treasur|cash|contr[ôo]l(eur|euse|e) de gestion|controller|controll?ing|fp&a|fp & a|"
    r"financial (analyst|planning)|analyste (financ|cr[ée]dit|investissement|risque|pilotage|m&a|corporate|fp)|"
    r"credit (analyst|risk)|middle[- ]office|back[- ]office (tr[ée]sor|paiement)|financement|corporate finance|"
    r"m&a|transaction services|audit(eur|rice)? (interne|financier)|contr[ôo]le interne|"
    r"consultant.*(finance|tr[ée]sor|cfo|epm|kyriba|sap)|business analyst.*(finance|paiement|cash|tr[ée]sor)|"
    r"asset manag|investissement|liquidit|alm|moyens de paiement|paiements?|payment|"
    r"contr[ôo]le financier|performance financi|reporting financier|business partner finance|"
    r"charg[ée]e? d'affaires (entreprises|corporate|middle|financ)|corporate banking", re.I)
TITLE_BAD = re.compile(
    r"comptab|accountant|accounting|account payable|accounts receivable|credit control|recouvrement|"
    r"senior|s[ée]nior|\bsr\b|manager|responsable|directeur|directrice|director|head|chef|lead\b|principal|"
    r"confirm[ée]|exp[ée]riment[ée]|expert|vp\b|vice[- ]president|partner|associate director|"
    r"stage|stagiaire|intern\b|internship|alternan|apprenti|apprentissage|v\.?i\.?e\b|cdd|int[ée]rim|freelance|"
    r"assistant(e)? comptable|gestionnaire de paie|paie\b|commercial|vendeur|conseiller client|"
    r"développeur|developer|quant\b|it quant|data engineer|sales", re.I)

IDF_DEPTS = {"75", "77", "78", "91", "92", "93", "94", "95"}
IDF_WORDS = re.compile(
    r"paris|[îi]le[- ]de[- ]france|hauts[- ]de[- ]seine|seine[- ]saint[- ]denis|val[- ]de[- ]marne|val[- ]d'oise|"
    r"yvelines|essonne|seine[- ]et[- ]marne|la d[ée]fense|courbevoie|puteaux|nanterre|boulogne|issy|levallois|"
    r"neuilly|clichy|montrouge|malakoff|saint[- ]denis|saint[- ]ouen|rueil|suresnes|massy|[ée]vry|guyancourt|"
    r"v[ée]lizy|versailles|saint[- ]quentin[- ]en[- ]yvelines|cergy|cr[ée]teil|ivry|vincennes|montreuil|noisy|marne[- ]la[- ]vall|"
    r"rungis|orly|roissy|colombes|asni[èe]res|gennevilliers|meudon|s[èe]vres|chatillon|ch[âa]tillon|bagneux|"
    r"arcueil|gentilly|fontenay|nogent|charenton|pantin|aubervilliers|saclay|palaiseau|les ulis|plaisir|poissy|"
    r"saint[- ]germain[- ]en[- ]laye|chessy|bobigny|clamart|antony|"
    r"saint[- ]cloud|vanves|kremlin|villejuif|maisons[- ]alfort|chelles|melun|meaux|marne", re.I)
AZUR_DEPTS = {"06", "98"}
AZUR_WORDS = re.compile(
    r"monaco|monte[- ]carlo|nice\b|cannes|antibes|sophia|valbonne|biot|mougins|grasse|menton|cagnes|"
    r"saint[- ]laurent[- ]du[- ]var|carros|vallauris|le cannet|mandelieu|villeneuve[- ]loubet|beausoleil|"
    r"alpes[- ]maritimes|c[ôo]te d'azur|toulon|hy[èe]res|fr[ée]jus|saint[- ]rapha[ëe]l|sainte[- ]maxime|"
    r"saint[- ]tropez|la seyne|six[- ]fours|bandol|sanary|la garde\b", re.I)

ACCOUNTING_TEXT = re.compile(r"\bcomptable\b", re.I)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


SRC_END = [0.0]
SRC_SECONDS = {"LinkedIn": 170, "Welcome to the Jungle": 90}


def stop():
    """Temps écoulé pour la source en cours (ou pour tout le passage)."""
    return left() < 360 or time.time() > SRC_END[0]


def diag(src, r):
    """Note de diagnostic quand un site refuse le robot."""
    body = re.sub(r"\s+", " ", r.text[:400])
    who = "Cloudflare" if "cloudflare" in (r.headers.get("server", "") + body).lower() else \
          "DataDome" if "datadome" in (str(r.headers) + body).lower() else r.headers.get("server", "?")
    log(f"  [{src}] HTTP {r.status_code} ({who}) : {body[:200]}")
    return f"HTTP {r.status_code} – protection {who}"


def left():
    return BUDGET - (time.time() - START)


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def slug(*parts):
    return re.sub(r"\s+", "-", norm(" ".join(p for p in parts if p)))[:90].strip("-")


def clean_title(t):
    t = re.sub(r"\s*[-–(]?\s*\b(h/f|f/h|h-f|f-h|m/f|f/m|h/f/x|f/h/x|m/w|w/m)\b\)?", "", t or "", flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" -–")


def strip_html(s):
    if not s:
        return ""
    return re.sub(r"\s+", " ", BeautifulSoup(s, "html.parser").get_text(" ")).strip()


def get(url, **kw):
    kw.setdefault("timeout", 20)
    r = S.get(url, **kw)
    return r


def pause(a=0.6, b=1.4):
    time.sleep(random.uniform(a, b))


OTHER_REGIONS = re.compile(r"hauts[- ]de[- ]france|occitanie|bretagne|normandie|grand[- ]est|nouvelle[- ]aquitaine|"
                           r"auvergne|bourgogne|centre[- ]val|pays de la loire|corse|belgique|suisse|luxembourg", re.I)


def region_of(loc):
    loc = loc or ""
    if OTHER_REGIONS.search(loc):
        return None
    for m in re.findall(r"\b(\d{5})\b", loc):
        if m[:2] in IDF_DEPTS:
            return "Île-de-France"
        if m[:2] in AZUR_DEPTS or (m[:2] == "83" and AZUR_WORDS.search(loc)):
            return "Côte d'Azur"
    m = re.search(r"\((\d{2})\)|\b(\d{2})\s*-\s", loc)
    if m:
        d = m.group(1) or m.group(2)
        if d in IDF_DEPTS:
            return "Île-de-France"
        if d == "06":
            return "Côte d'Azur"
    if AZUR_WORDS.search(loc):
        return "Côte d'Azur"
    if IDF_WORDS.search(loc):
        return "Île-de-France"
    return None


def parse_date(s):
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    if s.isdigit() and len(s) >= 12:
        return dt.datetime.fromtimestamp(int(s) / 1000, TZ).date()
    return None


def rel_date(txt):
    """'il y a 3 jours', 'hier', 'aujourd'hui', '2 weeks ago'…"""
    t = (txt or "").lower()
    if not t:
        return None
    if "aujourd" in t or "today" in t or "heure" in t or "hour" in t or "minute" in t or "instant" in t:
        return TODAY
    if "hier" in t or "yesterday" in t:
        return TODAY - dt.timedelta(days=1)
    m = re.search(r"(\d+)\+?\s*(jour|day|j\b)", t)
    if m:
        return TODAY - dt.timedelta(days=int(m[1]))
    m = re.search(r"(\d+)\s*(semaine|week)", t)
    if m:
        return TODAY - dt.timedelta(days=7 * int(m[1]))
    m = re.search(r"(\d+)\s*(mois|month)", t)
    if m:
        return TODAY - dt.timedelta(days=30 * int(m[1]))
    if "plus de 30" in t or "30+" in t:
        return TODAY - dt.timedelta(days=31)
    return None


NUM = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "dix": 10}


def experience(text):
    """Renvoie (années minimales détectées ou None, alternance comptée?, libellé court)."""
    t = " " + (text or "").lower().replace("\xa0", " ") + " "
    t = re.sub(r"(\d+)[.,]0\b", r"\1", t)  # « 5.0 ans » -> « 5 ans »
    for w, n in NUM.items():
        t = re.sub(rf"\b{w}\s+(ans|années|years)", f"{n} \\1", t)
    mins = []
    pats = [
        r"exp\.?\s*(\d+)\s*(?:à|-|–)\s*\d+\s*ans",
        r"exp\.?\s*(\d+)\s*ans?\s*min",
        r"exp\.\s*(\d+)\s*ans?\b",
        r"(\d+)\s*(?:à|-|–|to)\s*\d+\s*(?:ans|années|years)",
        r"(?:minimum|au moins|plus de|at least|minimum of|min\.)\s*(?:de\s*)?(\d+)\s*(?:ans|années|years|an\b)",
        r"(\d+)\s*\+?\s*(?:ans|années|years|an)\s*(?:minimum|min\b|d.exp[ée]rience|of experience|or more|et plus|ou plus|d'expérience)",
        r"(\d+)\+\s*(?:years|ans)",
    ]
    for p in pats:
        for m in re.finditer(p, t):
            ctx = t[max(0, m.start() - 160): m.end() + 160]
            if re.search(r"exp[ée]rience|experience|exp\.|justifi|parcours|poste similaire", ctx):
                try:
                    n = int(m.group(1))
                except (TypeError, ValueError):
                    continue
                if 0 <= n <= 20:
                    mins.append(n)
    debutant = bool(re.search(r"d[ée]butant|jeune dipl[ôo]m|junior|premi[èe]re exp[ée]rience|first experience|entry level|graduate|0\s*(?:à|-)\s*[12]\s*an", t))
    alt = bool(re.search(r"alternance|apprentissage|stages? (?:inclus|compris|compt)|y compris (?:stages?|alternance)|"
                         r"(?:stages?|alternances?) (?:comprise?s?|inclus|appr[ée]ci)|including internships?", t))
    m = max(mins) if mins else None
    if m is None:
        lib = "Débutant accepté" if debutant else "Non précisée"
    else:
        lib = f"{m} an{'s' if m > 1 else ''} minimum détecté" + (" (alternance comptée)" if alt else "")
    return m, alt, lib


def exp_ok(m, alt):
    if m is None or m <= 1:
        return True
    if m == 2:
        return True  # règle élargie le 22/12/2026 : 2 ans acceptés même sans mention de l'alternance
    return False


CAT_RULES = [
    ("Trésorerie / Cash management", r"tr[ée]sor|treasur|cash|liquidit|alm\b|moyens de paiement"),
    ("Transformation / Systèmes / Conseil", r"consultant|conseil|advisory|transformation|kyriba|sap|epm|syst[èe]mes?"),
    ("Finance d'entreprise / Analyse", r"contr[ôo]l(eur|euse|e) de gestion|fp&a|fp & a|financial (analyst|planning)|analyste financ|pilotage|budget|performance"),
]


STRONG = re.compile(
    r"tr[ée]sor|treasur|cash|contr[ôo]l(eur|euse|e) de gestion|controller|controll?ing|fp&a|fp & a|"
    r"analyste financ|financial analyst|cr[ée]dit|credit|middle[- ]office|financement|corporate finance|m&a|"
    r"audit|contr[ôo]le interne|asset manag|liquidit|moyens de paiement|paiements?|payment|"
    r"consultant.*(financ|tr[ée]sor|cfo)|contr[ôo]le financier|performance financi|fusions", re.I)
NOT_CDI_TEXT = re.compile(r"\ben int[ée]rim\b|mission d.int[ée]rim|\bcdd\b|contrat [àa] dur[ée]e d[ée]termin|"
                          r"pour une dur[ée]e de \d+ mois|mission de \d+ mois|\bfreelance\b|\bportage\b", re.I)
SENIOR_TEXT = re.compile(r"confirm[ée]|s[ée]nior|exp[ée]riment[ée]|exp[ée]rience significative|solide exp[ée]rience|"
                         r"exp[ée]rience r[ée]ussie|exp[ée]rience reconnue", re.I)
VAGUE_LIEU = re.compile(r"^\s*(france|[îi]le[- ]de[- ]france|ile de france|alpes[- ]maritimes|provence.*|var|monaco|paris)?\s*$", re.I)


def a_confirmer(p, exp_min=None):
    """Critères que le robot n'a pas pu confirmer (servent à classer les pistes)."""
    ex = p.get("extrait") or ""
    out = []
    if exp_min is None and not re.search(r"D[ée]butant|minimum", p.get("experience") or ""):
        out.append("experience")
    if p.get("contrat") != "CDI" or NOT_CDI_TEXT.search(ex):
        out.append("contrat")
    if SENIOR_TEXT.search(ex):
        out.append("niveau")
    if not p.get("date_publication") or p.get("date_approx"):
        out.append("date")
    ville = re.sub(r"\d+", "", p.get("ville") or "").strip(" ,-")
    if VAGUE_LIEU.match(ville):
        out.append("lieu")
    if not STRONG.search(p.get("intitule") or ""):
        out.append("poste")
    if len(re.findall(r"comptab", ex, re.I)) >= 2:
        out.append("comptable")
    if len(ex) < 300 or ex.rstrip().endswith(("...", "…")):
        out.append("annonce")
    return out


def categorie(title, default):
    for c, p in CAT_RULES:
        if re.search(p, title or "", re.I):
            return c
    return default or "Autres métiers de la finance"


# --------------------------------------------------------------------------
# Sources : chaque fonction renvoie une liste de dicts « brut »
#   {source, titre, entreprise, lieu, date (date|None), lien, id_src, famille,
#    texte (desc si connue), contrat (str|None)}
# et peut fournir detail(job) pour compléter texte/date/contrat.
# --------------------------------------------------------------------------
STATS = {}


def stat(src, **kw):
    d = STATS.setdefault(src, {"requetes": 0, "annonces": 0, "erreurs": 0, "note": ""})
    for k, v in kw.items():
        if k == "note":
            d["note"] = v
        else:
            d[k] = d.get(k, 0) + v


# ---------------- LinkedIn (API invité) ----------------
LI_LOCS = [("Île-de-France, France", "Île-de-France"),
           ("Alpes-Maritimes, Provence-Alpes-Côte d'Azur, France", "Côte d'Azur"),
           ("Monaco", "Côte d'Azur")]


def src_linkedin():
    out = []
    for kw, fam in KEYWORDS:
        if kw not in KEYWORDS_SHORT:
            continue
        for loc, _ in LI_LOCS:
            if stop():
                return out
            if loc == "Monaco" and kw not in KEYWORDS_SHORT:
                continue
            params = {"keywords": kw, "location": loc, "f_TPR": "r2592000", "f_E": "1,2,3", "f_JT": "F", "start": 0}
            url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + urlencode(params)
            try:
                r = get(url)
                stat("LinkedIn", requetes=1)
                if r.status_code == 429:
                    stat("LinkedIn", erreurs=1, note="limité (429)")
                    time.sleep(20)
                    continue
                if r.status_code != 200:
                    stat("LinkedIn", erreurs=1, note=f"HTTP {r.status_code}")
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                for card in soup.select("div.base-card, li"):
                    urn = card.get("data-entity-urn") or ""
                    a = card.select_one("a.base-card__full-link")
                    h3 = card.select_one(".base-search-card__title")
                    if not (a and h3):
                        continue
                    jid = re.sub(r"\D", "", urn) or re.sub(r".*-(\d+)\?.*", r"\1", a.get("href", ""))
                    co = card.select_one(".base-search-card__subtitle")
                    lo = card.select_one(".job-search-card__location")
                    tm = card.select_one("time")
                    out.append({
                        "source": "LinkedIn", "titre": h3.get_text(strip=True),
                        "entreprise": co.get_text(strip=True) if co else "",
                        "lieu": lo.get_text(strip=True) if lo else "",
                        "date": parse_date(tm.get("datetime")) if tm else None,
                        "lien": f"https://www.linkedin.com/jobs/view/{jid}" if jid else a.get("href", "").split("?")[0],
                        "id_src": jid, "famille": fam, "texte": "", "contrat": None,
                    })
                    stat("LinkedIn", annonces=1)
            except Exception as e:  # noqa
                stat("LinkedIn", erreurs=1, note=str(e)[:80])
            pause(3.0, 5.0)
    return out


def det_linkedin(j):
    if not j.get("id_src"):
        return
    r = get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{j['id_src']}")
    if r.status_code != 200:
        return
    soup = BeautifulSoup(r.text, "html.parser")
    d = soup.select_one(".show-more-less-html__markup, .description__text")
    j["texte"] = d.get_text(" ", strip=True) if d else ""
    crit = {}
    for li in soup.select(".description__job-criteria-item"):
        h = li.select_one("h3")
        v = li.select_one("span")
        if h and v:
            crit[h.get_text(strip=True).lower()] = v.get_text(strip=True)
    for k, v in crit.items():
        if "emploi" in k or "employment" in k:
            j["contrat_brut"] = v
            if re.search(r"stage|intern|cdd|temporaire|temporary|contract|contrat|freelance|bénévol", v, re.I):
                j["contrat"] = "non CDI"
        if "hiérarch" in k or "seniority" in k:
            j["niveau"] = v
    if not j.get("contrat"):
        j["contrat"] = "CDI" if re.search(r"\bcdi\b|permanent|contrat à durée indéterminée", j["texte"], re.I) else "Temps plein (CDI à confirmer)"
    if re.search(r"\b(cdd|stage|alternance|intérim|freelance)\b", j["titre"], re.I):
        j["contrat"] = "non CDI"


# ---------------- Welcome to the Jungle (Algolia) ----------------
WTTJ_FALLBACK = ("CSEKHVMS53", "4bd8f6215d0cc52b26430765769e65a0")


def wttj_keys():
    try:
        r = get("https://www.welcometothejungle.com/fr/jobs")
        txt = r.text
        app = re.search(r"ALGOLIA_APPLICATION_ID[\"']?\s*[:=]\s*[\"']([A-Z0-9]{8,12})", txt)
        key = re.search(r"ALGOLIA_API_KEY(?:_CLIENT)?[\"']?\s*[:=]\s*[\"']([a-f0-9]{32})", txt)
        if app and key:
            return app.group(1), key.group(1)
    except Exception:
        pass
    return WTTJ_FALLBACK


def src_wttj():
    out = []
    app, key = wttj_keys()
    url = f"https://{app.lower()}-dsn.algolia.net/1/indexes/*/queries"
    hdr = {"X-Algolia-Application-Id": app, "X-Algolia-API-Key": key,
           "Referer": "https://www.welcometothejungle.com/", "Origin": "https://www.welcometothejungle.com",
           "Content-Type": "application/json"}
    since = int((dt.datetime.now(TZ) - dt.timedelta(days=MAXAGE)).timestamp())
    for kw, fam in KEYWORDS:
        if stop():
            break
        reqs = []
        for idx in ("wttj_jobs_production_fr", "wttj_jobs_production_fr_published_at_desc"):
            reqs.append({"indexName": idx, "params": urlencode({
                "query": kw, "hitsPerPage": 60,
                "filters": f'contract_type:"full_time" AND published_at_timestamp >= {since}',
                "facetFilters": json.dumps([["offices.country_code:FR", "offices.country_code:MC"]]),
            })})
            break
        try:
            r = S.post(url, headers=hdr, data=json.dumps({"requests": reqs}), timeout=20)
            stat("Welcome to the Jungle", requetes=1)
            if r.status_code != 200:
                # nouvelle tentative sans filtre de date (attribut éventuellement différent)
                reqs[0]["params"] = urlencode({"query": kw, "hitsPerPage": 60,
                                               "facetFilters": json.dumps([["offices.country_code:FR", "offices.country_code:MC"], ["contract_type:full_time"]])})
                r = S.post(url, headers=hdr, data=json.dumps({"requests": reqs}), timeout=20)
                if r.status_code != 200:
                    stat("Welcome to the Jungle", erreurs=1, note=f"HTTP {r.status_code}: {r.text[:60]}")
                    continue
            for res in r.json().get("results", []):
                for h in res.get("hits", []):
                    org = h.get("organization") or {}
                    offices = h.get("offices") or []
                    lieu = " / ".join(f"{o.get('city','')} {o.get('zip_code','') or ''} {o.get('state','') or ''}".strip() for o in offices)
                    pub = h.get("published_at") or h.get("published_at_date")
                    lien = f"https://www.welcometothejungle.com/fr/companies/{org.get('slug','')}/jobs/{h.get('slug','')}"
                    texte = " ".join(str(h.get(k) or "") for k in ("summary", "key_missions", "profile", "description"))
                    if isinstance(h.get("key_missions"), list):
                        texte += " " + " ".join(h["key_missions"])
                    emin = h.get("experience_level_minimum")
                    if emin is not None:
                        texte += f" Expérience minimum {emin} ans d'expérience"
                    out.append({
                        "source": "Welcome to the Jungle", "titre": h.get("name", ""), "entreprise": org.get("name", ""),
                        "lieu": lieu, "date": parse_date(pub), "lien": lien, "id_src": h.get("reference") or h.get("objectID"),
                        "famille": fam, "texte": strip_html(texte),
                        "contrat": "CDI" if h.get("contract_type") == "full_time" else "non CDI",
                        "salaire": salary_wttj(h),
                    })
                    stat("Welcome to the Jungle", annonces=1)
        except Exception as e:  # noqa
            stat("Welcome to the Jungle", erreurs=1, note=str(e)[:80])
        pause(0.3, 0.8)
    return out


def salary_wttj(h):
    a, b, cur, per = h.get("salary_minimum"), h.get("salary_maximum"), h.get("salary_currency") or "€", h.get("salary_period")
    if a and b:
        return f"{a:,} – {b:,} {cur}".replace(",", " ") + (" / an" if per in (None, "yearly") else "")
    return None


def det_wttj(j):
    if len(j.get("texte", "")) > 400:
        return
    try:
        r = get(j["lien"])
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for s in soup.select('script[type="application/ld+json"]'):
                try:
                    d = json.loads(s.string or "{}")
                except Exception:
                    continue
                if isinstance(d, dict) and d.get("@type") == "JobPosting":
                    j["texte"] = strip_html(d.get("description", "")) + " " + strip_html(str(d.get("experienceRequirements", "")))
                    j["date"] = j.get("date") or parse_date(d.get("datePosted"))
                    return
            j["texte"] = soup.get_text(" ", strip=True)[:6000]
    except Exception:
        pass


# ---------------- Apec ----------------
APEC_LIEUX = [("711", "Île-de-France"), ("06", "Côte d'Azur"), ("83", "Côte d'Azur")]


def src_apec():
    out = []
    url = "https://www.apec.fr/cms/webservices/rechercheOffre"
    try:
        get("https://www.apec.fr/candidat/recherche-emploi.html/emploi")
    except Exception:
        pass
    S.headers.update({"Accept": "application/json, text/plain, */*", "Origin": "https://www.apec.fr"})
    for kw, fam in KEYWORDS:
        if stop():
            break
        for lieu, _ in APEC_LIEUX:
            if lieu != "711" and kw not in KEYWORDS_SHORT:
                continue
            body = {"lieux": [lieu], "fonctions": [], "statutPoste": [], "typesContrat": ["101888"],
                    "typesConvention": [], "niveauxExperience": [], "idsEtablissement": [], "secteursActivite": [],
                    "typesTeletravail": [], "idNomZonesDeplacement": [], "positionNumbersExcluded": [],
                    "typeClient": "CADRE", "sorts": [{"type": "DATE", "direction": "DESCENDING"}],
                    "pagination": {"range": 50, "startIndex": 0}, "activeFiltre": True,
                    "pointGeolocDeReference": {"distance": 0}, "motsCles": kw}
            try:
                r = S.post(url, json=body, timeout=20, headers={"Referer": "https://www.apec.fr/candidat/recherche-emploi.html/emploi"})
                stat("Apec", requetes=1)
                if r.status_code != 200:
                    stat("Apec", erreurs=1, note=diag("Apec", r))
                    if r.status_code in (401, 403) and STATS["Apec"]["requetes"] >= 3:
                        S.headers.pop("Origin", None)
                        return out
                    continue
                for o in r.json().get("resultats", []):
                    num = o.get("numeroOffre")
                    out.append({
                        "source": "Apec", "titre": o.get("intitule", ""), "entreprise": o.get("nomCommercial", ""),
                        "lieu": o.get("lieuTexte", ""), "date": parse_date(o.get("datePublication")),
                        "lien": f"https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/{num}",
                        "id_src": num, "famille": fam, "texte": strip_html(o.get("texteOffre", "")),
                        "contrat": "CDI", "salaire": o.get("salaireTexte"),
                    })
                    stat("Apec", annonces=1)
            except Exception as e:  # noqa
                stat("Apec", erreurs=1, note=str(e)[:80])
            pause(0.4, 0.9)
    return out


def det_apec(j):
    try:
        r = get(f"https://www.apec.fr/cms/webservices/offre/public?numeroOffre={j['id_src']}")
        if r.status_code == 200:
            d = r.json()
            parts = []
            for k in ("texteHtml", "texteHtmlProfil", "texteHtmlEntreprise", "texteOffre", "experienceLibelle", "niveauExperienceLibelle"):
                if d.get(k):
                    parts.append(strip_html(str(d[k])))
            if not parts:
                parts = [strip_html(json.dumps(d, ensure_ascii=False))]
            j["texte"] = " ".join(parts)
            for k in ("niveauExperience", "experience", "libelleExperience"):
                v = d.get(k)
                if isinstance(v, dict):
                    v = v.get("libelle")
                if v:
                    j["texte"] += f" Expérience : {v}"
            j["date"] = j.get("date") or parse_date(d.get("datePublication"))
            j["entreprise"] = j.get("entreprise") or d.get("nomCompteEtablissement", "")
    except Exception:
        pass


# ---------------- Hellowork ----------------
HW_LOCS = [("Île-de-France", "Île-de-France"), ("Alpes-Maritimes", "Côte d'Azur"), ("Monaco", "Côte d'Azur")]


def src_hellowork():
    out = []
    for kw in KEYWORDS_SHORT:
        fam = dict(KEYWORDS).get(kw, "")
        for loc, _ in HW_LOCS:
            if stop():
                return out
            url = "https://www.hellowork.com/fr-fr/emploi/recherche.html?" + urlencode({"k": kw, "l": loc, "c": "CDI", "d": "m"})
            try:
                r = get(url)
                stat("Hellowork", requetes=1)
                if r.status_code != 200:
                    stat("Hellowork", erreurs=1, note=f"HTTP {r.status_code}")
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                seen = set()
                for a in soup.select('a[href*="/fr-fr/emplois/"]'):
                    href = a.get("href", "")
                    m = re.search(r"/fr-fr/emplois/(\d+)\.html", href)
                    if not m or m[1] in seen:
                        continue
                    seen.add(m[1])
                    titre = a.get("title") or a.get_text(" ", strip=True)
                    out.append({"source": "Hellowork", "titre": titre, "entreprise": "", "lieu": loc, "date": None,
                                "lien": f"https://www.hellowork.com/fr-fr/emplois/{m[1]}.html", "id_src": m[1],
                                "famille": fam, "texte": "", "contrat": None, "_lieu_requete": True})
                    stat("Hellowork", annonces=1)
            except Exception as e:  # noqa
                stat("Hellowork", erreurs=1, note=str(e)[:80])
            pause(0.6, 1.2)
    return out


def det_jsonld(j):
    r = get(j["lien"])
    if r.status_code != 200:
        return
    soup = BeautifulSoup(r.text, "html.parser")
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            d = json.loads(s.string or "{}")
        except Exception:
            continue
        items = d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []
        for it in items:
            if isinstance(it, dict) and it.get("@type") == "JobPosting":
                j["titre"] = it.get("title") or j["titre"]
                org = it.get("hiringOrganization") or {}
                j["entreprise"] = (org.get("name") if isinstance(org, dict) else "") or j.get("entreprise", "")
                locs = it.get("jobLocation") or []
                locs = locs if isinstance(locs, list) else [locs]
                ls = []
                for l in locs:
                    ad = (l or {}).get("address") or {}
                    ls.append(f"{ad.get('addressLocality','')} {ad.get('postalCode','')}".strip())
                if any(ls):
                    j["lieu"] = " / ".join(ls)
                    j.pop("_lieu_requete", None)
                j["date"] = parse_date(it.get("datePosted")) or j.get("date")
                et = it.get("employmentType")
                et = " ".join(et) if isinstance(et, list) else str(et or "")
                j["contrat_brut"] = et
                j["texte"] = strip_html(it.get("description", "")) + " " + strip_html(str(it.get("experienceRequirements", "")))
                bs = it.get("baseSalary") or {}
                if isinstance(bs, dict) and isinstance(bs.get("value"), dict):
                    v = bs["value"]
                    if v.get("minValue"):
                        j["salaire"] = f"{v.get('minValue')} – {v.get('maxValue')} € ({v.get('unitText','')})"
                break
    page = soup.get_text(" ", strip=True)
    m = re.search(r"Exp\.\s*[^|•]{1,30}?(?:ans?|min\.?|acceptés\))", page)
    if m:
        j["texte"] = f"{m.group(0)} . " + j.get("texte", "")
    if re.search(r"\bCDI\b", (j.get("contrat_brut") or "") + " " + page[:3000]):
        j["contrat"] = "CDI"
    if re.search(r"FULL_TIME", j.get("contrat_brut") or "") and not j.get("contrat"):
        j["contrat"] = "CDI"
    if re.search(r"\b(CDD|Intérim|Stage|Alternance|Freelance)\b", (j.get("contrat_brut") or ""), re.I) or \
            re.search(r"TEMPORARY|INTERN|CONTRACTOR", j.get("contrat_brut") or ""):
        j["contrat"] = "non CDI"
    if not j.get("texte"):
        j["texte"] = page[:6000]


# ---------------- Indeed ----------------
def src_indeed():
    out = []
    for kw in KEYWORDS_SHORT:
        fam = dict(KEYWORDS).get(kw, "")
        for loc in ("Île-de-France", "Alpes-Maritimes"):
            if stop():
                return out
            url = "https://fr.indeed.com/jobs?" + urlencode({"q": kw, "l": loc, "fromage": "30", "sc": "0kf:jt(permanent);", "sort": "date"})
            try:
                r = get(url)
                stat("Indeed", requetes=1)
                if r.status_code != 200 or "mosaic-provider-jobcards" not in r.text:
                    stat("Indeed", erreurs=1, note=diag("Indeed", r))
                    if r.status_code in (403, 429):
                        return out  # inutile d'insister
                    continue
                m = re.search(r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*\n', r.text, re.S)
                if not m:
                    continue
                d = json.loads(m.group(1))
                res = d.get("metaData", {}).get("mosaicProviderJobCardsModel", {}).get("results", [])
                for it in res:
                    jk = it.get("jobkey")
                    out.append({"source": "Indeed", "titre": it.get("title", ""), "entreprise": it.get("company", ""),
                                "lieu": it.get("formattedLocation", ""), "date": parse_date(str(it.get("pubDate", ""))),
                                "lien": f"https://fr.indeed.com/viewjob?jk={jk}", "id_src": jk, "famille": fam,
                                "texte": strip_html(it.get("snippet", "")), "contrat": "CDI"})
                    stat("Indeed", annonces=1)
            except Exception as e:  # noqa
                stat("Indeed", erreurs=1, note=str(e)[:80])
            pause(1.5, 3)
    return out


def det_generic(j):
    try:
        r = get(j["lien"])
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for s in soup(["script", "style", "noscript"]):
                if s.get("type") != "application/ld+json":
                    s.decompose()
            j["texte"] = (j.get("texte", "") + " " + soup.get_text(" ", strip=True))[:8000]
    except Exception:
        pass


# ---------------- JobTeaser ----------------
def walk(o, found):
    if isinstance(o, dict):
        t = o.get("title") or o.get("name")
        if t and (o.get("companyName") or o.get("company") or o.get("organization")) and (o.get("slug") or o.get("url") or o.get("id")):
            found.append(o)
        for v in o.values():
            walk(v, found)
    elif isinstance(o, list):
        for v in o:
            walk(v, found)


def src_jobteaser():
    out = []
    for kw in KEYWORDS_SHORT:
        fam = dict(KEYWORDS).get(kw, "")
        if stop():
            break
        url = "https://www.jobteaser.com/fr/job-offers?" + urlencode({"q": kw, "contract": "cdi", "position_category_uuid": "", "locale": "fr"})
        try:
            r = get(url)
            stat("JobTeaser", requetes=1)
            if r.status_code != 200:
                stat("JobTeaser", erreurs=1, note=diag("JobTeaser", r))
                if r.status_code in (403, 429):
                    return out
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            nd = soup.select_one("script#__NEXT_DATA__")
            items = []
            if nd and nd.string:
                walk(json.loads(nd.string), items)
            if items:
                for it in items:
                    c = it.get("company")
                    comp = it.get("companyName") or (c.get("name") if isinstance(c, dict) else c) or ""
                    loc = it.get("location") or it.get("locations") or it.get("city") or ""
                    if isinstance(loc, (list, dict)):
                        loc = json.dumps(loc, ensure_ascii=False)
                    u = it.get("url") or f"https://www.jobteaser.com/fr/job-offers/{it.get('slug') or it.get('id')}"
                    if u.startswith("/"):
                        u = "https://www.jobteaser.com" + u
                    ct = json.dumps(it.get("contract") or it.get("contractType") or "", ensure_ascii=False)
                    out.append({"source": "JobTeaser", "titre": it.get("title") or it.get("name"), "entreprise": str(comp),
                                "lieu": str(loc), "date": parse_date(it.get("publishedAt") or it.get("published_at") or it.get("createdAt")),
                                "lien": u, "id_src": str(it.get("id") or u), "famille": fam, "texte": "",
                                "contrat": "non CDI" if re.search(r"intern|stage|altern|apprent|cdd|vie", ct, re.I) else None})
                    stat("JobTeaser", annonces=1)
            else:
                for a in soup.select('a[href*="/job-offers/"]'):
                    href = a.get("href", "")
                    if not re.search(r"/job-offers/[0-9a-f-]{20,}", href):
                        continue
                    u = href if href.startswith("http") else "https://www.jobteaser.com" + href
                    out.append({"source": "JobTeaser", "titre": a.get_text(" ", strip=True)[:140], "entreprise": "",
                                "lieu": "", "date": None, "lien": u.split("?")[0], "id_src": u, "famille": fam, "texte": "", "contrat": None})
                    stat("JobTeaser", annonces=1)
        except Exception as e:  # noqa
            stat("JobTeaser", erreurs=1, note=str(e)[:80])
        pause(0.8, 1.6)
    return out


# ---------------- France Travail ----------------
FT_LIEUX = [("11R", "Île-de-France"), ("06D", "Côte d'Azur"), ("99138", "Côte d'Azur")]


def src_francetravail():
    out = []
    for kw in KEYWORDS_SHORT:
        fam = dict(KEYWORDS).get(kw, "")
        for lieu, _ in FT_LIEUX:
            if stop():
                return out
            url = "https://candidat.francetravail.fr/offres/recherche?" + urlencode(
                {"motsCles": kw, "lieux": lieu, "typeContrat": "CDI", "offresPartenaires": "true", "tri": "1", "emission": "31"})
            try:
                r = get(url)
                stat("France Travail", requetes=1)
                if r.status_code != 200:
                    stat("France Travail", erreurs=1, note=f"HTTP {r.status_code}")
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                for li in soup.select("li.result"):
                    oid = li.get("data-id-offre") or ""
                    t = li.select_one(".media-heading-title")
                    sub = li.select_one(".subtext")
                    dte = li.select_one(".date")
                    subt = sub.get_text(" ", strip=True) if sub else ""
                    comp, _, loc = subt.partition(" - ")
                    if not loc:
                        loc, comp = comp, ""
                    comp = re.sub(r"\s*-\s*\d{2,3}\s*$", "", comp.split("\n")[0]).strip()
                    loc = re.sub(r"^\d{2,3}\s*-\s*", "", loc).strip()
                    out.append({"source": "France Travail", "titre": t.get_text(strip=True) if t else "",
                                "entreprise": comp.strip(), "lieu": loc.strip(), "date": rel_date(dte.get_text(" ", strip=True) if dte else ""), "date_approx": True,
                                "lien": f"https://candidat.francetravail.fr/offres/recherche/detail/{oid}", "id_src": oid,
                                "famille": fam, "texte": "", "contrat": "CDI"})
                    stat("France Travail", annonces=1)
            except Exception as e:  # noqa
                stat("France Travail", erreurs=1, note=str(e)[:80])
            pause(0.6, 1.2)
    return out


FTDIAG = []


def det_francetravail(j):
    try:
        r = get(j["lien"])
        if r.status_code != 200:
            return
        soup = BeautifulSoup(r.text, "html.parser")
        desc = (soup.select_one('[itemprop="description"]') or soup.select_one(".description-offre")
                or soup.select_one("div.description") or soup.select_one(".description"))
        if not FTDIAG:
            FTDIAG.append(1)
            log("  [France Travail] classes trouvées :", sorted({c for t in soup.find_all(True) for c in (t.get("class") or []) if "desc" in c or "exp" in c})[:30])
        exp = soup.select_one('[itemprop="experienceRequirements"]')
        dp = soup.select_one('[itemprop="datePosted"]')
        j["texte"] = (desc.get_text(" ", strip=True) if desc else "") + (" Expérience : " + exp.get_text(" ", strip=True) if exp else "")
        if dp and parse_date(dp.get("content") or dp.get_text(strip=True)):
            j["date"] = parse_date(dp.get("content") or dp.get_text(strip=True))
            j["date_approx"] = False
        org = soup.select_one('[itemprop="hiringOrganization"] [itemprop="name"]')
        if org and not j.get("entreprise"):
            j["entreprise"] = org.get_text(strip=True)
        if not j["texte"].strip():
            j["texte"] = soup.get_text(" ", strip=True)[:6000]
    except Exception:
        pass


# ---------------- Sites « génériques » : page de résultats + annonce (JSON-LD) ----------------
GEN_LOCS = [("Île-de-France", "Île-de-France"), ("Alpes-Maritimes", "Côte d'Azur")]
GENERIC = {
    "Cadremploi": ("https://www.cadremploi.fr/emploi/liste_offres?" + "motscles={kw}&localisation={loc}",
                   r"(/emploi/detail_offre\?offreId=\d+)", "https://www.cadremploi.fr"),
    "Meteojob": ("https://www.meteojob.com/jobsearch/offers?what={kw}&where={loc}&contract=CDI",
                 r"(/jobs/\d+)", "https://www.meteojob.com"),
    "Jobijoba": ("https://www.jobijoba.com/fr/query/?what={kw}&where={loc}&where_type=region",
                 r"(/fr/annonce/\d+/[0-9a-f]{16,})", "https://www.jobijoba.com"),
    "Michael Page": ("https://www.michaelpage.fr/jobs/{kwslug}?locations={loc}",
                     r"(/job-detail/[^\"'?#]+/ref/jn-\d+-\d+)", "https://www.michaelpage.fr"),
}


def make_generic(name):
    tpl, link_re, base = GENERIC[name]

    def fn():
        out = []
        for kw in KEYWORDS_SHORT:
            fam = dict(KEYWORDS).get(kw, "")
            for loc, _ in GEN_LOCS:
                if stop():
                    return out
                url = tpl.format(kw=quote(kw), loc=quote(loc), kwslug=quote(norm(kw).replace(" ", "-")))
                try:
                    r = get(url)
                    stat(name, requetes=1)
                    if r.status_code != 200:
                        stat(name, erreurs=1, note=diag(name, r))
                        if r.status_code in (403, 429) and STATS[name]["requetes"] >= 2:
                            return out
                        continue
                    seen = set()
                    soup = BeautifulSoup(r.text, "html.parser")
                    for a in soup.find_all("a", href=True):
                        m = re.search(link_re, a["href"])
                        if not m or m.group(1) in seen:
                            continue
                        seen.add(m.group(1))
                        out.append({"source": name, "titre": a.get("title") or a.get_text(" ", strip=True)[:160],
                                    "entreprise": "", "lieu": loc, "date": None, "lien": base + m.group(1),
                                    "id_src": m.group(1), "famille": fam, "texte": "", "contrat": None, "_lieu_requete": True})
                        stat(name, annonces=1)
                    if not seen and not STATS[name]["annonces"]:
                        stat(name, note="page lue mais aucune annonce reconnue")
                    elif seen:
                        stat(name, note="")
                except Exception as e:  # noqa
                    stat(name, erreurs=1, note=str(e)[:80])
                pause(0.8, 1.5)
        return out
    return fn


def det_generic_jsonld(j):
    det_jsonld(j)
    if not j.get("entreprise") or len(j.get("titre", "")) < 4:
        try:
            soup = BeautifulSoup(get(j["lien"]).text, "html.parser")
            h1 = soup.find("h1")
            if h1:
                j["titre"] = clean_title(h1.get_text(" ", strip=True))
        except Exception:
            pass


SOURCES = [
    ("LinkedIn", src_linkedin, det_linkedin),
    ("Welcome to the Jungle", src_wttj, det_wttj),
    ("Apec", src_apec, det_apec),
    ("Indeed", src_indeed, det_generic),
    ("JobTeaser", src_jobteaser, det_generic),
    ("France Travail", src_francetravail, det_francetravail),
    ("Cadremploi", make_generic("Cadremploi"), det_generic_jsonld),
    ("Meteojob", make_generic("Meteojob"), det_generic_jsonld),
    ("Jobijoba", make_generic("Jobijoba"), det_generic_jsonld),
    ("Michael Page", make_generic("Michael Page"), det_generic_jsonld),
    ("Hellowork", src_hellowork, det_jsonld),
]
DETAIL = {name: d for name, _, d in SOURCES}


# --------------------------------------------------------------------------
# Écriture du statut / des pistes et git
# --------------------------------------------------------------------------
def now_iso():
    return dt.datetime.now(TZ).replace(microsecond=0).isoformat()


def load(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")


def git_push(msg):
    if not PUSH:
        return
    for _ in range(4):
        subprocess.run(["git", "add", "data/pistes.json"], cwd=ROOT)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
            return
        subprocess.run(["git", "commit", "-qm", msg], cwd=ROOT)
        if subprocess.run(["git", "pull", "-q", "--rebase", "-X", "theirs", "origin", "main"], cwd=ROOT).returncode != 0:
            subprocess.run(["git", "rebase", "--abort"], cwd=ROOT)
        if subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT).returncode == 0:
            return
        time.sleep(3)


def main():
    old = load(PISTES, {})
    offres = load(OFFRES, {"offres": []})
    known_keys = set()
    for o in offres.get("offres", []):
        known_keys.add(norm(o.get("entreprise", "").split("(")[0])[:25] + "|" + norm(clean_title(o.get("intitule", "")))[:40])
        known_keys.add(o.get("id"))
    ecartees = old.get("ecartees", {})  # pistes écartées après vérification (id -> raison) : ne jamais les reproposer
    known_keys.update(ecartees.keys())
    pkey = lambda p: norm((p.get("entreprise") or "").split("(")[0])[:25] + "|" + norm(clean_title(p.get("intitule", "")))[:40]
    prev = [p for p in old.get("pistes", []) if p.get("id") not in known_keys and pkey(p) not in known_keys]

    etat = {
        "en_cours": True, "debut": now_iso(), "maj": now_iso(), "fin": None,
        "declencheur": os.environ.get("GITHUB_EVENT_NAME", "manuel"),
        "etape": "Démarrage du robot", "etapes_faites": 0, "etapes_total": len(SOURCES) + 2,
        "sources": {}, "nouvelles": [], "pistes": prev, "ecartees": ecartees,
    }
    save(PISTES, etat)
    git_push("Robot : recherche lancée")

    raw = []
    for i, (name, fn, _) in enumerate(SOURCES):
        if left() < 420:
            STATS.setdefault(name, {"requetes": 0, "annonces": 0, "erreurs": 0, "note": "non interrogée (temps écoulé)"})
            continue
        log("Source", name)
        SRC_END[0] = time.time() + SRC_SECONDS.get(name, 55)
        etat["etape"] = f"Interrogation de {name}"
        try:
            got = fn()
        except Exception as e:  # noqa
            got = []
            stat(name, erreurs=1, note=str(e)[:80])
        raw += got
        STATS.setdefault(name, {"requetes": 0, "annonces": 0, "erreurs": 0, "note": ""})
        log(f"  {len(got)} annonces brutes", STATS[name])
        etat.update(etapes_faites=i + 1, maj=now_iso(), sources=STATS)
        save(PISTES, etat)
        if i % 2 == 1:
            git_push(f"Robot : {name} interrogé")

    # ---- Pré-filtre (titre, lieu, doublons) ----
    etat["etape"] = "Filtrage et lecture des annonces"
    seen, cands = set(), []
    for j in raw:
        j["titre"] = clean_title(html.unescape(j.get("titre") or ""))
        t = j["titre"]
        if not t or not TITLE_OK.search(t) or TITLE_BAD.search(t):
            continue
        if j.get("contrat") == "non CDI":
            continue
        reg = region_of(j.get("lieu"))
        if not reg and not j.get("_lieu_requete"):
            continue
        if j.get("date") and (TODAY - j["date"]).days > MAXAGE:
            continue
        key = norm(j.get("entreprise", ""))[:25] + "|" + norm(t)[:40]
        k2 = j["source"] + "|" + str(j.get("id_src"))
        if k2 in seen or (j.get("entreprise") and key in seen):
            continue
        seen.add(k2)
        if j.get("entreprise"):
            seen.add(key)
        cands.append(j)
    # répartir le temps de lecture entre les sources (pas plus de 40 % pour une seule)
    random.shuffle(cands)
    cands.sort(key=lambda j: (j.get("date") is None, -(j["date"].toordinal() if j.get("date") else 0)))
    log(f"{len(cands)} candidats après pré-filtre sur {len(raw)} annonces")

    kept, rejected = [], {"experience": 0, "contrat": 0, "date": 0, "lieu": 0, "comptable": 0, "doublon": 0}
    per_src = {}
    cap = max(25, int(0.3 * len(cands)))
    for n, j in enumerate(cands):
        if left() < 90:
            break
        if per_src.get(j["source"], 0) >= cap:
            continue
        per_src[j["source"]] = per_src.get(j["source"], 0) + 1
        try:
            DETAIL[j["source"]](j)
        except Exception:
            pass
        pause(0.3, 0.8)
        reg = region_of(j.get("lieu"))
        if j.get("_lieu_requete") and j["source"] in GENERIC:
            reg = None  # lieu non confirmé par l'annonce elle-même : piste écartée
        if not reg:
            rejected["lieu"] += 1
            continue
        if j.get("date") and (TODAY - j["date"]).days > MAXAGE:
            rejected["date"] += 1
            continue
        if j.get("contrat") == "non CDI":
            rejected["contrat"] += 1
            continue
        txt = j.get("texte", "")
        if TITLE_BAD.search(j["titre"]):
            continue
        acc = len(ACCOUNTING_TEXT.findall(txt))
        if acc >= 4 and not re.search(r"tr[ée]sor|contr[ôo]l|financ", j["titre"], re.I):
            rejected["comptable"] += 1
            continue
        m, alt, lib = experience(txt)
        if not exp_ok(m, alt):
            rejected["experience"] += 1
            continue
        key = norm(j.get("entreprise", "").split("(")[0])[:25] + "|" + norm(j["titre"])[:40]
        pid = slug(j.get("entreprise", "") or j["source"], j["titre"], re.sub(r"\d+", "", j.get("lieu", "").split("/")[0]))
        if key in known_keys or pid in known_keys:
            rejected["doublon"] += 1
            continue
        known_keys.add(key)
        extrait = re.sub(r"\s+", " ", txt).strip()
        kept.append({
            "id": pid, "intitule": j["titre"], "entreprise": j.get("entreprise", "") or "Non précisée",
            "ville": (j.get("lieu") or "").split("/")[0].strip()[:60], "region": reg,
            "categorie": categorie(j["titre"], j.get("famille")),
            "date_publication": j["date"].isoformat() if j.get("date") else None,
            "contrat": j.get("contrat") or "CDI à confirmer", "salaire": j.get("salaire"),
            "experience": lib, "source": j["source"], "lien": j["lien"],
            "extrait": extrait[:2500], "premiere_detection": TODAY.isoformat(), "statut": "a_verifier",
            "date_approx": bool(j.get("date_approx")),
        })
        kept[-1]["a_confirmer"] = a_confirmer(kept[-1], m)
        if len(kept) % 10 == 0:
            etat.update(maj=now_iso(), etape=f"Lecture des annonces : {len(kept)} pistes retenues", sources=STATS)
            save(PISTES, etat)

    # ---- Fusion avec les pistes précédentes ----
    prev2 = []
    for p in prev:
        m_, alt_, lib_ = experience(p.get("extrait", ""))
        if not exp_ok(m_, alt_) or TITLE_BAD.search(p.get("intitule", "")):
            continue
        p["experience"] = lib_ if m_ is not None or "D" in lib_ else p.get("experience")
        p["entreprise"] = re.sub(r"\s*-\s*\d{2,3}\s*$", "", (p.get("entreprise") or "").split("\n")[0]).strip() or "Non précisée"
        p["a_confirmer"] = a_confirmer(p, m_)
        prev2.append(p)
    prev = prev2
    old_ids = {p["id"] for p in prev}
    nouvelles = [p for p in kept if p["id"] not in old_ids]
    merged = nouvelles + prev
    merged = [p for p in merged if not p.get("date_publication") or (TODAY - parse_date(p["date_publication"])).days <= MAXAGE]
    duree = int(time.time() - START)
    etat.update({
        "en_cours": False, "maj": now_iso(), "fin": now_iso(), "duree_s": duree,
        "etapes_faites": etat["etapes_total"],
        "etape": f"Terminé en {duree // 60} min : {len(nouvelles)} nouvelles pistes ({len(raw)} annonces lues, {len(cands)} candidates)",
        "sources": STATS, "rejets": rejected, "nouvelles": [p["id"] for p in nouvelles], "pistes": merged,
    })
    save(PISTES, etat)
    git_push(f"Robot : {len(nouvelles)} nouvelles pistes")
    log(etat["etape"], rejected)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # garantit que le site ne reste pas bloqué « en cours »
        d = load(PISTES, {})
        d.update(en_cours=False, maj=now_iso(), etape=f"Erreur du robot : {str(e)[:120]}")
        save(PISTES, d)
        git_push("Robot : erreur")
        raise
