"""Small English <-> Italian word list for common searches.

Search sends the member's words to Google in both languages, so "pediatrician"
also finds businesses listed in Italian as "pediatra". Add words as needed:
left side English, right side Italian (lower case).
"""

import re

EN_IT = {
    # healthcare
    "pediatrician": "pediatra", "paediatrician": "pediatra", "children's doctor": "pediatra",
    "kids doctor": "pediatra", "doctor": "medico", "family doctor": "medico di base",
    "gp": "medico di base", "dentist": "dentista", "orthodontist": "ortodontista",
    "gynecologist": "ginecologo", "gynaecologist": "ginecologo", "dermatologist": "dermatologo",
    "cardiologist": "cardiologo", "eye doctor": "oculista", "ophthalmologist": "oculista",
    "optician": "ottico", "psychologist": "psicologo", "psychiatrist": "psichiatra",
    "therapist": "terapeuta", "physiotherapist": "fisioterapista", "physical therapist": "fisioterapista",
    "osteopath": "osteopata", "pharmacy": "farmacia", "chemist": "farmacia", "hospital": "ospedale",
    "clinic": "clinica", "ent": "otorinolaringoiatra", "midwife": "ostetrica",
    "speech therapist": "logopedista", "vet": "veterinario", "veterinarian": "veterinario",
    # wellness
    "massage": "massaggio", "hairdresser": "parrucchiere", "hair salon": "parrucchiere",
    "barber": "barbiere", "beautician": "estetista", "beauty salon": "centro estetico",
    "gym": "palestra", "yoga": "yoga", "nails": "unghie", "spa": "spa",
    # household services
    "plumber": "idraulico", "electrician": "elettricista", "handyman": "tuttofare",
    "locksmith": "fabbro", "painter": "imbianchino", "carpenter": "falegname",
    "cleaner": "impresa di pulizie", "cleaning": "pulizie", "movers": "traslochi",
    "moving company": "traslochi", "builder": "impresa edile", "gardener": "giardiniere",
    "tailor": "sarta", "dry cleaner": "lavanderia", "laundry": "lavanderia",
    "shoe repair": "calzolaio", "appliance repair": "riparazione elettrodomestici",
    "heating": "riscaldamento", "air conditioning": "aria condizionata",
    "babysitter": "babysitter", "nanny": "tata",
    # immigration / taxes / legal
    "lawyer": "avvocato", "attorney": "avvocato", "immigration lawyer": "avvocato immigrazione",
    "notary": "notaio", "accountant": "commercialista", "tax advisor": "commercialista",
    "tax accountant": "commercialista", "translator": "traduttore", "interpreter": "interprete",
    "bank": "banca", "insurance": "assicurazione", "post office": "ufficio postale",
    "consulate": "consolato", "embassy": "ambasciata", "police station": "questura",
    "driving school": "autoscuola",
    # children
    "kindergarten": "scuola dell'infanzia", "nursery": "asilo nido", "daycare": "asilo nido",
    "preschool": "scuola materna", "school": "scuola", "tutor": "ripetizioni",
    "english teacher": "insegnante di inglese", "music lessons": "lezioni di musica",
    "swimming lessons": "corsi di nuoto", "toy store": "negozio di giocattoli",
    # food & drink
    "bakery": "panetteria", "butcher": "macelleria", "fishmonger": "pescheria",
    "grocery": "alimentari", "supermarket": "supermercato", "restaurant": "ristorante",
    "cafe": "bar", "coffee": "caffè", "ice cream": "gelateria", "pastry shop": "pasticceria",
    "wine shop": "enoteca", "market": "mercato", "cheese shop": "formaggeria",
    # real estate
    "real estate agent": "agenzia immobiliare", "real estate": "immobiliare",
    "estate agent": "agenzia immobiliare", "realtor": "agenzia immobiliare",
    "apartment": "appartamento", "rental": "affitto",
    # pets
    "dog groomer": "toelettatura", "pet groomer": "toelettatura", "pet shop": "negozio animali",
    "dog sitter": "dog sitter", "kennel": "pensione per cani",
}
IT_EN = {}
for en, it in EN_IT.items():
    IT_EN.setdefault(it, en)


def _swap(text: str, table: dict) -> str:
    """Replace known words/phrases in one pass (longest first, whole words only)."""
    keys = sorted(table, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w'])(" + "|".join(re.escape(k) for k in keys) + r")(?![\w'])")
    return pattern.sub(lambda m: table[m.group(1)], text)


def other_language(query: str) -> str | None:
    """The query in the other language, or None if no known words were found."""
    q = query.lower().strip()
    for table in (EN_IT, IT_EN):
        swapped = _swap(q, table)
        if swapped != q:
            return swapped
    return None
