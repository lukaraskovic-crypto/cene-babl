"""One category tree for every shop (the shops each use their own names: 2,000+ for ~300k articles).

classify(name, cat) -> "group/sub" id. The product name decides first (rules in order: accessories before the devices
they belong to, so "maska za iPhone" is not a phone); when no rule matches the name, the shop's category decides; then a
few broad shop categories give at least the group ("bela tehnika" -> Bela tehnika / ostalo). Unknown -> "ost/ost".
LABELS gives the names shown on the site. to_sql() turns the same rules into a SQL expression for coverage checks.
"""
import re, unicodedata

GROUPS = {
    "tv": ("TV, audio i foto", "TV, audio & photo"),
    "pc": ("Računari i oprema", "Computers"),
    "tel": ("Telefoni i satovi", "Phones & watches"),
    "game": ("Gejming", "Gaming"),
    "bt": ("Bela tehnika", "Large appliances"),
    "mka": ("Mali kućni aparati", "Small appliances"),
    "klima": ("Klima i grejanje", "Heating & cooling"),
    "dod": ("Dodaci, kablovi i potrošni materijal", "Accessories & supplies"),
    "ost": ("Ostalo", "Other"),
}
# (id, Serbian, English, words in product names, extra stems for shop categories) – order matters.
# A name matches a whole word (or phrase, regex allowed); a shop category matches any word that STARTS with one of the
# stems ("periferij" → periferije, racunarske periferije).
W = lambda s: [w.strip() for w in s.split("|") if w.strip()]
RULES = [
    # accessories and supplies first
    ("dod/maske", "Maske i oprema za telefone", "Phone cases & accessories", W("maska|maskica|futrola|zastitno staklo|zastitna folija|kaljeno staklo|flip cover|back ?cover|backcover"), W("mask|futrol|zastitn|oprema za mobiln|oprema za telefon")),
    ("dod/nosaci", "Nosači i police", "Mounts & stands", W("nosac|drzac|tv polica|tv stalak|zidni nosac|stalak za|podni stalak"), W("nosac|polic|drzac")),
    ("dod/torbe", "Torbe i rančevi", "Bags & backpacks", W("torba|ranac|rucksack|backpack|sleeve"), W("torb|ranc")),
    ("dod/potrosni", "Toneri, kertridži i papir", "Ink, toner & paper", W("toner|kertridz|cartridge|ketridz|ribon|foto papir|papir a4|traka za stampac|drum|mastilo"), W("toner|kertridz|potrosn|mastil")),
    ("dod/3d", "3D štampa", "3D printing", W("3d stampac|3d printer|filament|materijal za 3d|3d olovka|resin"), W("3d")),
    ("dod/bt", "Dodaci za kućne aparate", "Appliance accessories", W("kese za usisivac|kesa za usisivac|filter za|hepa filter|cetka za usisivac|deterdzent|tablete za masinu|odstranjivac kamenca|cistac kamenca|so za masinu|cevi za|korpa za ves"), W("dodatna oprema za belu|dodatna oprema za usisiv|rezervni del|oprema za usisiv|korpe za ves")),
    ("dod/punjaci", "Punjači i baterije", "Chargers & batteries", W(r"punjac|power ?bank|eksterna baterija|baterije? za laptop|alkalne baterije|punjive baterije|baterija aa|baterija aaa|ups|stabilizator napona"), W("punjac|eksterne bater|bateri|ups")),
    ("dod/kablovi", "Kablovi i adapteri", "Cables & adapters", W("kabl|kabal|adapter|hdmi|displayport|razdelnik|produzni|usb hub|hub|konvertor|reduktor|docking|dock station|dock stanica|dock|antena"), W("kabl|adapter|anten|oprema za tv")),
    # computers before TVs: "OLED monitor" is a monitor
    ("pc/monitor", "Monitori", "Monitors", W("monitor"), W("monitor")),
    # TV, audio, photo
    ("tv/proj", "Projektori", "Projectors", W("projektor|platno za projektor"), W("projektor")),
    ("tv/tv", "Televizori", "TVs", W(r"televizor|televozor|smart tv|tv|led tv|oled tv|qled tv|\d{2} ?(inca|''|\") (led|oled|qled|uhd|4k)|android tv"), W("televiz|tv prijem")),
    ("tv/slus", "Slušalice", "Headphones", W("slusalice|bubice|earbuds|headset|headphones|airpods|audio naocare"), W("slusalic|bubic")),
    ("tv/zvuk", "Zvučnici i audio", "Speakers & audio", W("zvucnik|soundbar|sound bar|kucni bioskop|audio sistem|mini linija|muzicki sistem|radio|radio budilnik|gramofon|pojacalo|risiver|av receiver|subwoofer|karaoke|mikrolinija|linija"), W("zvucni|audio|hi fi|hifi|kucni bioskop")),
    ("tv/foto", "Foto i video kamere", "Cameras", W("fotoaparat|digitalni aparat|akciona kamera|action cam|gopro|objektiv|dron|instax|kamkorder|video kamera|camera|inspekciona kamera|dvogled"), W("fotoaparat|foto|kamere|dron|optika|akcione kamere")),
    # computers
    ("pc/periferija", "Tastature, miševi i web kamere", "Keyboards, mice & webcams", W("tastatura|mis|misevi|gaming mis|podloga za mis|web ?kamera|webcam|mikrofon|gamepad|game pad|joypad|dzojstik|joystick|volan|graficka tabla"), W("tastatur|misev|periferij|web kamer|mikrofon|gamepad|game pad|joystick")),
    ("pc/laptop", "Laptopovi", "Laptops", W("laptop|notebook|macbook|ultrabook|chromebook|prenosni racunar|zenbook|vivobook|ideapad|thinkpad|thinkbook|probook|elitebook|pavilion|inspiron|latitude|aspire|swift|predator helios|nitro v|legion|rog strix g|tuf gaming"), W("laptop|notebook|prenosni racun")),
    ("pc/tablet", "Tableti i e-čitači", "Tablets & e-readers", W("tablet|ipad|kindle|e ?citac|ebook reader|galaxy tab"), W("tablet|e citac")),
    ("pc/stampac", "Štampači i skeneri", "Printers & scanners", W("stampac|printer|skener|multifunkcijski uredjaj|mfp|laserski mf|i sensys|ecotank|laserjet|deskjet|pixma"), W("stampac|skener|multifunkcij")),
    ("pc/mreza", "Mrežna oprema", "Networking", W("ruter|router|switch|svic|access point|mesh|wifi adapter|wi fi adapter|mrezna kartica|range extender|repeater|powerline|nas|ip kamera|kamera za nadzor|lan adapter|modem|poe|4g lte|mifi"), W("mrezn|mreza|networking|video nadzor|access point|ruter")),
    ("pc/skladiste", "Diskovi, USB i memorijske kartice", "Storage", W("usb flash|usb memorija|flash memorija|fles|memorijska kartica|micro ?sd|sd kartica|eksterni (hard )?disk|eksterni ssd|portable ssd"), W("skladist|usb memorij|memorijske kartic|eksterni disk|eksterni hard|externi")),
    ("pc/komponente", "Komponente", "Components", W(r"graficka karta|graficka kartica|geforce|radeon|rtx ?\d{4}|gtx ?\d{4}|procesor|cpu|maticna ploca|motherboard|ram memorija|ddr[345]|ssd|hard disk|hdd|nvme|m\.2|napajanje|psu|kuciste|kuler|hladnjak za procesor|vodeno hladjenje|aio|argb|termalna pasta|zvucna karta|opticki uredjaj|pci ?express|pcie|kontroler"), W("komponent|graficke kart|procesor|maticne ploc|memorij|ssd|hard disk|napajanj|kucist|hladjenj")),
    ("pc/desktop", "Desktop računari", "Desktop PCs", W("desktop|racunar|all in one|aio pc|mini pc|gaming pc|pc konfiguracija|imac|mac mini|dt"), W("desktop|racunari|konfiguracij")),
    # phones and watches
    ("tel/sat", "Pametni satovi i narukvice", "Smartwatches & bands", W(r"pametni sat|smart ?watch|fitnes narukvica|fitness tracker|smart band|apple watch|galaxy watch|mi band|watch (gt|fit|\d+)"), W("pametni sat|smart watch|smartwatch|wearable|narukvice za pametne")),
    ("tel/mob", "Mobilni telefoni", "Mobile phones", W(r"mobilni telefon|smartphone|iphone \d+|galaxy [asmz]\d+|redmi|poco|xiaomi \d+|honor \d+|motorola|moto g\d+|nokia|telefon"), W("mobilni telefon|smartphone|telefoni")),
    # gaming
    ("game/igre", "Igre", "Games", W("igra za|igrica|ps[45] igra|game for"), W("igre|igrice|video igr")),
    ("game/konzole", "Konzole", "Consoles", W("playstation|ps5|ps4|xbox|nintendo switch|konzola|steam deck"), W("konzol")),
    ("game/oprema", "Gejming oprema", "Gaming gear", W("gaming stolica|gejmerska stolica|gaming sto"), W("gaming|gejming")),
    # large appliances
    ("bt/frizider", "Frižideri i zamrzivači", "Fridges & freezers", W("frizider|zamrzivac|kombinovani hladnjak|hladnjak|vitrina za vino|vinska vitrina|rashladna vitrina|ledomat|side by side"), W("frizider|zamrzivac|hladnjac")),
    ("bt/ves", "Veš mašine i sušilice", "Washers & dryers", W("masina za pranje vesa|ves masina|perilica rublja|masina za pranje i susenje|masina za susenje|susilica|susara za ves"), W("ves masin|masine za pranje vesa|susilic|masine za susenje")),
    ("bt/sudovi", "Mašine za sudove", "Dishwashers", W("sudomasina|masina za pranje sudova|perilica posuda"), W("masine za pranje sudova|sudomasin")),
    ("bt/sporet", "Šporeti, rerne i ploče", "Cookers, ovens & hobs", W("sporet|rerna|ugradna rerna|ploca za kuvanje|indukcijska ploca|staklokeramicka ploca|ugradna ploca|reso|kuhalo"), W("sporet|rerne|ploce za kuvanj|ugradne rern|reso")),
    ("bt/aspirator", "Aspiratori", "Cooker hoods", W("aspirator|kuhinjska napa"), W("aspirator")),
    ("bt/mikro", "Mikrotalasne rerne", "Microwaves", W("mikrotalasna|mikrotalasna rerna|mikrotalasni"), W("mikrotalasn")),
    ("bt/sudopera", "Sudopere i slavine", "Sinks & taps", W("sudopera|slavina|jednorucna baterija"), W("sudoper|slavin")),
    # small appliances
    ("mka/usisivac", "Usisivači", "Vacuum cleaners", W("usisivac|usisavac|robot usisivac|perac podova|cistac podova|parocistac"), W("usisivac")),
    ("mka/kafa", "Aparati za kafu", "Coffee machines", W("aparat za kafu|espresso|espreso|kafemat|mlin za kafu|kapsule|dzezva|french press|aparat za espreso"), W("aparati za kafu|kafa")),
    ("mka/pegla", "Pegle i šivenje", "Irons & sewing", W("pegla|parna stanica|masina za sivenje|aparat za sivenje|steamer|glacalo"), W("pegl|sivenj")),
    ("mka/nega", "Nega i lepota", "Personal care", W("fen|presa za kosu|figaro|uvijac|brijac|trimer|aparat za brijanje|epilator|cetkica za zube|zubni tus|aparat za sisanje|masazer|vaga za merenje|telesna vaga|termometar|inhalator|merac pritiska"), W("nega|lepot|zdravlj|fenovi|brijac|epilator")),
    ("mka/kuhinja", "Mali kuhinjski aparati", "Kitchen appliances", W("mikser|blender|toster|friteza|air ?fryer|airfryer|kuvalo za vodu|ketler|multipraktik|kuhinjski robot|sokovnik|presa za citruse|sendvic|grill|gril|seckalica|mesalica|multicooker|sporo kuvanje|parna kuvalica|vaga za kuhinju|kuhinjska vaga|aparat za hleb|pekac|vafl|mlin za meso|mlevenje mesa|masina za meso|digitalna vaga|dehidrator|aparat za kokice|vakumir\\w*|kuvalo|aparat za sladoled"), W("mali kuhinjski|kuhinjski aparat|kuhinjski robot|priprem|mikser|blender|mlevenje mesa|masine za meso|kuvanj|kuhinjske vage|cediljk|sokovnic|aparati za vodu")),
    # heating and cooling
    ("klima/klima", "Klima uređaji", "Air conditioners", W("klima uredjaj|klima|inverter klima|mobilna klima"), W("klima")),
    ("klima/bojler", "Bojleri", "Water heaters", W("bojler|protocni grejac"), W("bojler")),
    ("klima/grejanje", "Grejalice i radijatori", "Heaters", W("grejalica|radijator|kalorifer|uljni radijator|konvektor|kamin|termoakumulacion\\w*|ta pec|infracrveni panel"), W("grejanj|grejalic|radijator|peci i kamini|kamin")),
    ("klima/vazduh", "Ventilatori, prečišćivači i ovlaživači", "Fans & air purifiers", W("ventilator|precistac vazduha|precisivac|ovlazivac|odvlazivac|aroma difuzer"), W("ventilator|precistac|preciscivac|prečišćivač|ovlazivac|osvezivac|tretman vazduha")),
]
# shop categories that only tell the group
BROAD = [("bt", "bela tehnika"), ("mka", "mali kucni|mali kuhinjski|kucni aparat"), ("pc", "racunar|it oprema|komponente i periferije|kancelarijsk"),
         ("tel", "telefon|mobiln"), ("tv", "tv|audio|video"), ("klima", "klimatizacij|grejanj"), ("game", "gaming|gejming|konzol")]

def name_re(words): return r"\b(" + "|".join(words) + r")\b"
def cat_re(words, extra): return r"\b(" + "|".join(extra) + ")"     # shop categories: word starts (plural and case forms)

LABELS = {"sr": {}, "en": {}}
for g, (sr, en) in GROUPS.items(): LABELS["sr"][g] = sr; LABELS["en"][g] = en
for rid, sr, en, *_ in RULES: LABELS["sr"][rid] = sr; LABELS["en"][rid] = en
for g in GROUPS: LABELS["sr"].setdefault(g + "/ost", "Ostalo"); LABELS["en"].setdefault(g + "/ost", "Other")

def fold(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower().replace("đ", "d"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[-_/|,;()]+", " ", s)).strip()

_R = [(rid, re.compile(name_re(n)), re.compile(cat_re(n, c))) for rid, _, _, n, c in RULES]
_B = [(g, re.compile(r"\b(" + p + ")")) for g, p in BROAD]

def classify(name, cat=""):
    n, c = fold(name), fold(str(cat or "").split(" · seller")[0])
    head = " ".join(n.split()[:4])          # the product type is usually among the first words ("Monitor 27 … HDMI" is a monitor)
    for rid, rn, _ in _R:
        if rn.search(head): return rid
    for rid, rn, _ in _R:
        if rn.search(n): return rid
    for rid, _, rc in _R:
        if rc.search(c): return rid
    for g, rb in _B:
        if rb.search(c): return g + "/ost"
    return "ost/ost"

def to_sql(n="n", c="c"):
    """The same rules as a SQL CASE over already folded columns n (name) and c (shop category); fold_sql() folds."""
    q = lambda p: "'" + p.replace("\\b", "\\y").replace("'", "''") + "'"
    whens = [f"when {n} ~ {q(name_re(x))} then '{rid}'" for rid, _, _, x, _ in RULES]
    whens += [f"when {c} ~ {q(cat_re(x, y))} then '{rid}'" for rid, _, _, x, y in RULES]
    whens += [f"when {c} ~ {q(chr(92) + 'b(' + x + ')')} then '{g}/ost'" for g, x in BROAD]
    return "case " + " ".join(whens) + " else 'ost/ost' end"

def fold_sql(col):
    """Postgres version of fold(): lower, č ć š ž đ and other accents → plain letters, separators → space."""
    return (f"regexp_replace(translate(lower(split_part({col}, ' · seller', 1)), 'čćšžđáéíóúäöüß-_/|,;()', 'ccszdaeiouaous        '), '\\s+', ' ', 'g')")
