"""Fiche d'identite de chaque titre de la watchlist : nom complet, ISIN, activite en 2-3 lignes.

Les ISIN sont saisis a la main (Yahoo n'en fournit pas de maniere fiable). Le test
`python test_companies.py` verifie la cle de controle de chacun, ce qui attrape les fautes de frappe.
A verifier quand meme sur le site de l'emetteur avant tout ordre reel.
"""

COMPANIES = {
    "AAPL": ("Apple Inc.", "US0378331005",
             "Conçoit et vend l'iPhone, le Mac, l'iPad et l'Apple Watch, et tire une part croissante de ses revenus "
             "des services (App Store, iCloud, Apple Music, Apple Pay). Siège à Cupertino, aux États-Unis."),
    "MSFT": ("Microsoft Corporation", "US5949181045",
             "Éditeur de Windows et de Microsoft 365, deuxième acteur mondial du cloud avec Azure. "
             "Possède aussi LinkedIn, GitHub et Xbox, et investit massivement dans l'intelligence artificielle."),
    "NVDA": ("NVIDIA Corporation", "US67066G1040",
             "Conçoit les processeurs graphiques (GPU) utilisés dans les jeux vidéo et surtout dans les centres de "
             "données pour l'intelligence artificielle. Fournit aussi les logiciels associés, comme CUDA."),
    "GOOGL": ("Alphabet Inc. (classe A)", "US02079K3059",
              "Maison mère de Google : moteur de recherche, YouTube, Android et Chrome, financés surtout par la "
              "publicité en ligne. Développe aussi Google Cloud, l'IA et Waymo, la voiture autonome."),
    "AMZN": ("Amazon.com, Inc.", "US0231351067",
             "Géant du commerce en ligne et de la logistique, et leader mondial du cloud avec AWS, qui produit "
             "l'essentiel de ses bénéfices. Exploite aussi Prime, Prime Video et une activité publicitaire."),
    "JNJ": ("Johnson & Johnson", "US4781601046",
            "Groupe de santé américain centré sur les médicaments innovants (cancer, immunologie, neurosciences) et "
            "les dispositifs médicaux. A séparé son activité grand public, Kenvue, en 2023."),
    "V": ("Visa Inc.", "US92826C8394",
          "Exploite l'un des plus grands réseaux de paiement par carte au monde. Gagne une commission sur chaque "
          "transaction, sans prêter d'argent ni porter le risque de crédit."),
    "COST": ("Costco Wholesale Corporation", "US22160K1051",
             "Distributeur américain en entrepôts-clubs : les clients paient un abonnement annuel pour acheter en "
             "grandes quantités à prix bas. Plusieurs centaines de magasins dans le monde."),
    "ASML.AS": ("ASML Holding N.V.", "NL0010273215",
                "Groupe néerlandais, seul fabricant au monde des machines de lithographie EUV qui gravent les puces "
                "les plus avancées. Ses clients sont les grands fabricants de puces, comme TSMC, Samsung et Intel."),
    "MC.PA": ("LVMH Moët Hennessy Louis Vuitton SE", "FR0000121014",
              "Numéro un mondial du luxe : mode et maroquinerie (Louis Vuitton, Dior), vins et spiritueux "
              "(Moët & Chandon, Hennessy), parfums, montres et joaillerie (Tiffany, Bulgari)."),
    "OR.PA": ("L'Oréal S.A.", "FR0000120321",
              "Leader mondial de la cosmétique : soin de la peau, maquillage, coloration et parfums "
              "(Lancôme, Garnier, Maybelline, La Roche-Posay)."),
    "SAP.DE": ("SAP SE", "DE0007164600",
               "Premier éditeur européen de logiciels : progiciels de gestion (ERP) utilisés par les grandes "
               "entreprises pour piloter finances, production et ressources humaines, de plus en plus dans le cloud."),
    "SU.PA": ("Schneider Electric SE", "FR0000121972",
              "Spécialiste de la gestion de l'énergie et de l'automatisation : appareillage électrique et solutions "
              "pour les bâtiments, les industries et les centres de données."),
    "AIR.PA": ("Airbus SE", "NL0000235190",
               "Construit des avions commerciaux (famille A320, A350), des hélicoptères et des équipements de défense "
               "et d'espace. Forme avec Boeing le duopole mondial de l'aviation commerciale."),
    "ABI.BR": ("Anheuser-Busch InBev SA/NV", "BE0974293251",
               "Premier brasseur mondial, basé à Louvain, en Belgique : Budweiser, Stella Artois, Corona, Leffe. "
               "Présent sur tous les continents."),
    "UCB.BR": ("UCB SA", "BE0003739530",
               "Groupe biopharmaceutique belge, basé à Bruxelles, spécialisé dans les maladies neurologiques et "
               "immunologiques : épilepsie, psoriasis, maladies inflammatoires, myasthénie."),
    "IWDA.AS": ("iShares Core MSCI World UCITS ETF USD (Acc)", "IE00B4L5Y983",
                "Fonds indiciel (ETF) qui réplique l'indice MSCI World : environ 1 500 entreprises de pays "
                "développés, dominées par les États-Unis. Capitalisant : les dividendes sont réinvestis."),
    "VWCE.DE": ("Vanguard FTSE All-World UCITS ETF USD Acc", "IE00BK5BQT80",
                "ETF qui réplique l'indice FTSE All-World : des milliers d'entreprises de pays développés et "
                "émergents. Capitalisant : les dividendes sont réinvestis."),
    "CSPX.AS": ("iShares Core S&P 500 UCITS ETF USD (Acc)", "IE00B5BMR087",
                "ETF qui réplique les 500 plus grandes entreprises américaines (indice S&P 500). "
                "Capitalisant : les dividendes sont réinvestis."),
}


def identity(ticker: str, fallback_name: str | None = None) -> dict:
    name, isin, desc = COMPANIES.get(ticker, (fallback_name or ticker, None, None))
    return {"name": name, "isin": isin, "description": desc}


def isin_ok(isin: str) -> bool:
    """Cle de controle ISIN (algorithme de Luhn applique aux lettres converties en chiffres)."""
    if len(isin) != 12 or not isin[:2].isalpha() or not isin.isalnum():
        return False
    digits = "".join(str(int(c, 36)) for c in isin)
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
        alt = not alt
    return total % 10 == 0
