"""Edition-specific tournament facts and explicitly reviewed ESPN aliases.

Court setting is the tournament's scheduled setting, not actual roof state.
No cross-year inheritance. Sources are calendars or archived season summaries;
facts first observed during this audit, not historical point-in-time snapshots.
"""
from datetime import datetime, timezone

VERIFIED_AT = datetime(2026, 12, 28, 3, 40, tzinfo=timezone.utc)
ATP_SOURCES = {
    2024: "https://www.atptour.com/-/media/files/final-2024-atp-calendar.pdf",
    2025: "https://www.atptour.com/-/media/files/calendar-pdfs/2024/2025-atp-tour-calendar-25-november-2024.pdf",
    2026: "https://www.atptour.com/-/media/files/media-guide/2026/2026-atp-media-guide-full.pdf",
    2027: "https://www.atptour.com/-/media/files/calendar-pdfs/2026/2027-atp-tour-calendar-14-january-2026-updated.pdf",
}
WTA26 = "https://wtafiles.wtatennis.com/pdf/calendar/calendar.pdf"
WTA24 = "https://www.perfect-tennis.com/wp-content/uploads/2024/11/WTA-Calendar-2024.pdf"
WTA27 = "https://www.tennismajors.com/atp/atp-and-wta-2027-calendars-all-the-tournaments-and-dates-of-the-season-868131.html"
# Codes: H hard outdoor, IH hard indoor, C clay outdoor, IC clay indoor,
# G grass outdoor. Lowercase means setting not established by the source.
CODES = {"H":("hard","outdoor"),"IH":("hard","indoor"),
         "C":("clay","outdoor"),"IC":("clay","indoor"),"G":("grass","outdoor"),
         "h":("hard",None),"c":("clay",None),"g":("grass",None)}
ROWS = []

def add(tour, year, source, priority, code, names):
    for name in names.split("|"):
        if name.strip():
            ROWS.append((tour,year,name.strip(),*CODES[code],source,priority))

# Explicit ESPN display aliases (including sponsor labels); each group checked
# against the calendar for the particular year, not extrapolated from 2027.
for year in (2024,2025,2026,2027):
    src=ATP_SOURCES[year]
    add("ATP",year,src,1,"H","Australian Open|US Open|BNP Paribas Open|Miami Open presented by Itau|Miami Open|Bank of China Hong Kong Tennis Open|Adelaide International|ASB Classic|Qatar ExxonMobil Open|Dubai Duty Free Tennis Championships|Abierto Mexicano Telcel presentado por HSBC|Delray Beach Open|Cincinnati Open|Omnium Banque Nationale présenté par Rogers|National Bank Open presented by Rogers|Winston-Salem Open|Chengdu Open|Kinoshita Group Japan Open Tennis Championships|China Open|Rolex Shanghai Masters|Mubadala Citi DC Open|Mifel Tennis Open by Telcel Oppo")
    add("ATP",year,src,1,"IH","Nexo Dallas Open|Dallas Open|ABN Amro Open|Open Occitanie|Erste Bank Open|Swiss Indoors Basel|Rolex Paris Masters|Nitto ATP Finals|Bybit Stockholm Open|BNP Paribas Nordic Open|Almaty Open")
    add("ATP",year,src,1,"C","Roland Garros|French Open|IEB+ Argentina Open|Rio Open presented by Claro|BCI Seguros Chile Open|Rolex Monte-Carlo Masters|Mutua Madrid Open|Internazionali BNL d'Italia|Barcelona Open Banc Sabadell|BMW Open by Bitpanda|Grand Prix Hassan II|Gonet Geneva Open|Fayez Sarofim & Co. U.S. Men's Clay Court Championship|Hamburg Open|Nordea Open|EFG Swiss Open Gstaad|Generali Open|Plava Laguna Croatia Open Umag")
    add("ATP",year,src,1,"G","Wimbledon|The Championships, Wimbledon|Libéma Open|BOSS OPEN|Terra Wortmann Open|HSBC Championships|Vanda Pharmaceuticals Mallorca Championships|Lexus Eastbourne Open")
for year in (2025,2026,2027):
    add("ATP",year,ATP_SOURCES[year],1,"H","Brisbane International|Brisbane International presented by ANZ|Hangzhou Open")
    add("ATP",year,ATP_SOURCES[year],1,"C","Tiriac Open")
for year in (2024,2025,2026):
    add("ATP",year,ATP_SOURCES[year],1,"IH","BNP Paribas Fortis European Open")
for year in (2024,2025):
    add("ATP",year,ATP_SOURCES[year],1,"IH","Moselle Open")
add("ATP",2024,ATP_SOURCES[2024],1,"C","Cordoba Open|Millennium Estoril Open|Olympics|Grand Prix Auvergne-Rhône-Alpes (defunct)|Grand Prix Auvergne-Rhône-Alpes")
add("ATP",2024,ATP_SOURCES[2024],1,"H","Atlanta Open")
add("ATP",2024,ATP_SOURCES[2024],1,"G","Cerity Partners Hall of Fame Open for the Van Alen Cup Presented by the Margaret Fund")
add("ATP",2024,"https://www.atptour.com/en/news/belgrade-2024-announcement",1,"IH","Belgrade Open")
add("ATP",2025,"https://www.atptour.com/en/tournaments/hellenic-championship/5100/overview",1,"IH","Vanda Pharmaceuticals Hellenic Championship")
add("ATP",2026,ATP_SOURCES[2026],1,"IH","Grand Prix Auvergne-Rhône-Alpes")
add("ATP",2027,ATP_SOURCES[2027],1,"IH","Grand Prix Auvergne-Rhône-Alpes")
add("ATP",2027,ATP_SOURCES[2027],1,"C","Millennium Estoril Open")
add("ATP",2024,"https://www.perfect-tennis.com/wp-content/uploads/2024/12/ATP-Calendar-2024.pdf",2,"IH","Next Gen ATP Finals")
add("ATP",2025,ATP_SOURCES[2025],1,"IH","Next Gen ATP Finals")

# WTA main tour, historical calendar crosswalk. Wiki fallback is explicit
# where a year-specific official calendar was not available in this audit.
for year in (2024,2025,2026):
    src=f"https://en.wikipedia.org/wiki/{year}_WTA_Tour"
    add("WTA",year,src,2,"h","Australian Open|US Open|Brisbane International presented by ANZ|Brisbane International|ASB Classic|Adelaide International|Hobart International|Mubadala Abu Dhabi Open presented by Abu Dhabi Sports Council|Qatar Doha Bank Open|Dubai Duty Free Tennis Championships|Mérida Open|ATX Open|BNP Paribas Open|Miami Open presented by Itau|Mubadala Citi DC Open|Omnium Banque Nationale présenté par Rogers|Cincinnati Open|Abierto GNP Seguros|Guadalajara Open presentado por Santander|Korea Open|China Open|Wuhan Open|Ningbo Open|Kinoshita Group Japan Open|Toray Pan Pacific Open Tennis|Guangzhou Open|Prudential Hong Kong Tennis Open|Jiangxi Open")
    add("WTA",year,src,2,"IH","Transylvania Open powered by Kaufland")
    add("WTA",year,src,2,"c","Roland Garros|Copa Colsanitas Colsubsidio|Mutua Madrid Open|Internazionali BNL d'Italia|Internationaux de Strasbourg presented by Mammotion|Grand Prix Son Altesse Royale  La Princesse Lalla Meryem|Unicredit Iasi Open")
    add("WTA",year,src,2,"IC","Open Capfinances Rouen Métropole|Porsche Tennis Grand Prix")
    add("WTA",year,src,2,"g","Wimbledon|Libéma Open|Lexus Nottingham Open|VANDA Pharmaceuticals Berlin Tennis Open|Bad Homburg Open powered by Solarwatt|Lexus Eastbourne Open")
    add("WTA",year,src,2,"c","MSC Hamburg Ladies Open")
for year in (2024,2025):
    src=f"https://en.wikipedia.org/wiki/{year}_WTA_Tour"
    add("WTA",year,src,2,"IH","Upper Austria Ladies Linz")
    add("WTA",year,src,2,"h","Tennis in the Land powered by Rocket")
add("WTA",2024,WTA24,2,"c","Credit One Charleston Open|Palermo Ladies Open|Hungarian Grand Prix|Livesport Prague Open")
add("WTA",2024,WTA24,2,"h","Thailand Open|Cymbiotika San Diego Open|Jasmin Open Tunisia")
add("WTA",2024,"https://en.wikipedia.org/wiki/2024_WTA_Tour",2,"h","Thailand Open 2")
add("WTA",2024,"https://en.wikipedia.org/wiki/2024_WTA_Tour",2,"c","Olympics")
add("WTA",2024,WTA24,2,"g","Lexus Birmingham Open")
for year in (2025,2026):
    src=f"https://en.wikipedia.org/wiki/{year}_WTA_Tour"
    add("WTA",year,src,2,"IH","Singapore Tennis Open")
    add("WTA",year,src,2,"h","Livesport Prague Open|SP Open|Chennai Open")
    add("WTA",year,src,2,"g","The HSBC Championships")
    add("WTA",year,src,2,"c","Credit One Charleston Open")
add("WTA",2026,"https://en.wikipedia.org/wiki/2026_WTA_Tour",2,"IC","Upper Austria Ladies Linz")
add("WTA",2026,WTA26,1,"H","The Memphis Classic|Brisbane International presented by ANZ|Adelaide International|Hobart International|BNP Paribas Open|Miami Open presented by Itau|Qatar Doha Bank Open|Dubai Duty Free Tennis Championships|Mérida Open|ATX Open|Omnium Banque Nationale présenté par Rogers|Cincinnati Open|China Open|Wuhan Open|Ningbo Open|Kinoshita Group Japan Open|Toray Pan Pacific Open Tennis|Guangzhou Open|Prudential Hong Kong Tennis Open|Jiangxi Open|Korea Open|SP Open|Chennai Open|Abierto GNP Seguros|Guadalajara Open presentado por Santander|Mubadala Citi DC Open|Livesport Prague Open")
add("WTA",2026,WTA26,1,"C","Credit One Charleston Open|Copa Colsanitas Colsubsidio|Mutua Madrid Open|Internazionali BNL d'Italia|Internationaux de Strasbourg presented by Mammotion|Grand Prix Son Altesse Royale  La Princesse Lalla Meryem|Unicredit Iasi Open|MSC Hamburg Ladies Open")
add("WTA",2026,WTA26,1,"G","Libéma Open|The HSBC Championships|VANDA Pharmaceuticals Berlin Tennis Open|Lexus Nottingham Open|Bad Homburg Open powered by Solarwatt|Lexus Eastbourne Open")
add("WTA",2026,"https://en.wikipedia.org/wiki/2026_WTA_Tour",2,"h","Vanda Pharmaceuticals Athens Open")
add("WTA",2026,"https://en.wikipedia.org/wiki/2026_WTA_Tour",2,"IH","Ostrava Open")

# WTA 125. Historical facts from year-specific archived schedules. Deliberately
# no cross-year carryover, notably Prague and Kia Open changed surface.
for year,source in ((2024,"https://en.wikipedia.org/wiki/2024_WTA_125_tournaments"),
                    (2025,"https://en.wikipedia.org/wiki/2025_WTA_125_Circuit"),
                    (2026,"https://en.wikipedia.org/wiki/2026_WTA_125_Circuit")):
    add("WTA",year,source,2,"h","Workday Canberra International|L&T Maha Open|Warsaw T-Mobile Polish Open|Kia Open" if year!=2025 else "Workday Canberra International|L&T Maha Open|Warsaw T-Mobile Polish Open")
    add("WTA",year,source,2,"c","Oeiras Jamor Ladies Open|L'Open 35 de Saint Malo|Catalonia Open Solgironès|Parma Ladies Open presented by Iren|Trophée Clarins|Makarska Open|Open delle Puglie Trofeo|BBVA Open Internacional De Valencia|Nordea Open|Grand Est Open 88|Montreux Nestlé Open|Zavarovalnica Triglav Ljubljana|Reto Win Tennis Cali Open|LP Open by IND|IEB+ Argentina Open" if year!=2025 else "Oeiras Jamor Ladies Open|L'Open 35 de Saint Malo|Catalonia Open Solgironès|Parma Ladies Open presented by Iren|Trophée Clarins|Makarska Open|Open delle Puglie Trofeo|BBVA Open Internacional De Valencia|Nordea Open|Grand Est Open 88|Montreux Nestlé Open|Zavarovalnica Triglav Ljubljana|LP Open by IND|IEB+ Argentina Open")
    add("WTA",year,source,2,"IH","Open Angers Loire Trélazé|Open BLS de Limoges")
source="https://en.wikipedia.org/wiki/2024_WTA_125_tournaments"
add("WTA",2024,source,2,"c","Megasaray Hotels Open 2|Open Solgironès|Tiriac Foundation Trophy|Bolivia Open|Engie Open presented by MundoTênis Tours|Fifth Third Charleston 125 2")
add("WTA",2024,source,2,"h","Fifth Third Charleston 125|Puerto Vallarta Open|Guadalajara 125 Open|Hong Kong 125 Open|Abierto Tampico")
add("WTA",2024,source,2,"IH","Dow Tennis Classic")
add("WTA",2024,source,2,"g","Veneto Open promoted by Regione del Veneto")
source="https://en.wikipedia.org/wiki/2025_WTA_125_Circuit"
add("WTA",2025,source,2,"h","Cancun Tennis Open|Puerto Vallarta Open|Eupago Porto Open|Guadalajara 125 Open|Caldas da Rainha Ladies Open|Jingshan Tennis Open|Samsun Open|Suzhou Open|125 Jinan Open|Abierto Tampico|Austin 125")
add("WTA",2025,source,2,"c","Megasaray Hotels Open 1|Megasaray Hotels Open 2|Megasaray Hotels Open 3|Open Solgironès|Citta di Grado Tennis Cup|ATV Bancomat Tennis Open|Palermo Ladies Open|Changsha Open|Huzhou Open|Open Internacional de San Sebastian|Delta Motors Tolentino Open|Internazionali di Calabria|Vanda Pharmaceuticals Mallorca Women's Championships|Río Ladies Open by MundoTênis Tours|Queretaro Open|Engie Open presented by MundoTênis Tours|Kia Open|Tucumán Open by McDonald's|Quito Open")
add("WTA",2025,source,2,"IH","RoveretOpen Città della Pace")
add("WTA",2025,source,2,"g","Lexus Birmingham Open|Lexus Ilkley Open|Cerity Partners Hall of Fame Open for the Van Alen Cup Presented by the Margaret Fund")
source="https://en.wikipedia.org/wiki/2026_WTA_125_Circuit"
add("WTA",2026,source,2,"h","125 Philippine Women's Open|Austin 125 2|Figueira Da Foz Ladies Open|Enka Open|Odlum Brown VanOpen|Ennoble Care Philly Open|Caldas da Rainha Ladies Open|Eupago Porto Open|Turk Telekom Ankara Open|Jingshan Tennis Open|Adana Open|Suzhou Open|Samsun Open|Angola Ladies Open")
add("WTA",2026,source,2,"c","Megasaray Hotels Open 1|Megasaray Hotels Open 2|Megasaray Hotels Open 3|Dubrovnik Open|Grand Prix Open Villa de Madrid by Silverway|Oeiras Open CETO|Huzhou Open|Istanbul Open|Memorial Eugenio Fontana|Internazionali Femminili Di Brescia|Generali Open Ladies Kitzbühel|ATV Bancomat Tennis Open|Palermo Ladies Open|Axeria Open 2026 powered by Intaro Sport|ATIK Antalya Open|Delta Motors Tolentino Open|Vanda Pharmaceuticals Mallorca Women's Championships|Lisboa Belem Open|Queretaro Open|Curitiba Open|Quito Open")
add("WTA",2026,source,2,"g","Lexus Birmingham Open|Lexus Ilkley Open|Cerity Partners Hall of Fame Open for the Van Alen Cup Presented by the Margaret Fund")
add("WTA",2026,source,2,"IH","Oeiras 1 Jamor Indoor|Oeiras 2 Jamor Indoor|Dow Tennis Classic|Open Arena Les Sables d'Olonne|RoveretOpen Città della Pace|Valle D'Aosta Ladies Open")
add("WTA",2026,WTA26,1,"H","Workday Canberra International|L&T Maha Open|125 Philippine Women's Open|Austin 125 2")
add("WTA",2026,WTA26,1,"C","Megasaray Hotels Open 1|Megasaray Hotels Open 2|Megasaray Hotels Open 3|Dubrovnik Open|Grand Prix Open Villa de Madrid by Silverway|Oeiras Jamor Ladies Open|Oeiras Open CETO|L'Open 35 de Saint Malo|Catalonia Open Solgironès|Huzhou Open|Istanbul Open|Parma Ladies Open presented by Iren|Trophée Clarins|Makarska Open|Open delle Puglie Trofeo|Internazionali Femminili Di Brescia|Nordea Open|Grand Est Open 88")
add("WTA",2026,WTA26,1,"G","Lexus Birmingham Open|Lexus Ilkley Open|Cerity Partners Hall of Fame Open for the Van Alen Cup Presented by the Margaret Fund")
add("WTA",2026,WTA26,1,"IH","Oeiras 1 Jamor Indoor|Oeiras 2 Jamor Indoor|Dow Tennis Classic|Open Arena Les Sables d'Olonne")

# 2027 schedule is preliminary. Named edition only; future changes need new
# verification. No claims about WTA 125 absent a published schedule.
add("WTA",2027,WTA27,2,"h","Brisbane International presented by ANZ|Brisbane International|ASB Classic|Adelaide International|Hobart International|Mubadala Abu Dhabi Open presented by Abu Dhabi Sports Council|Qatar Doha Bank Open|Dubai Duty Free Tennis Championships|Mérida Open|ATX Open|BNP Paribas Open|Miami Open presented by Itau|Omnium Banque Nationale présenté par Rogers|Cincinnati Open|Mubadala Citi DC Open|The Memphis Classic|Livesport Prague Open|Vanda Pharmaceuticals Athens Open|Abierto GNP Seguros|Guadalajara Open presentado por Santander|SP Open|Korea Open|China Open|Wuhan Open|Ningbo Open|Kinoshita Group Japan Open|Toray Pan Pacific Open Tennis|Guangzhou Open|Prudential Hong Kong Tennis Open")
add("WTA",2027,WTA27,2,"c","Copa Colsanitas Colsubsidio|Mutua Madrid Open|Internazionali BNL d'Italia|Internationaux de Strasbourg presented by Mammotion|Grand Prix Son Altesse Royale  La Princesse Lalla Meryem|Unicredit Iasi Open|MSC Hamburg Ladies Open")
add("WTA",2027,WTA27,2,"g","Libéma Open|The HSBC Championships|VANDA Pharmaceuticals Berlin Tennis Open|Lexus Nottingham Open|Bad Homburg Open powered by Solarwatt|Lexus Eastbourne Open")

# These historically misleading display names are intentionally withheld:
# WTA Finals "Indian Wells" vs Riyadh; duplicate/uncertain edition identities.
add("WTA",2026,"https://www.wtatennis.com/tournaments/528/Linz/2026",1,"IC","Upper Austria Ladies Linz")
add("WTA",2025,"https://www.wtatennis.com/tournaments/1110/Cali/2025",1,"C","Reto Win Tennis Cali Open")
add("ATP",2024,"https://www.world.tennis/en/tournament/bucharest/rou/2024/m-250-rou-2024-001/draws-and-results/",1,"C","Tiriac Open")
add("ATP",2024,"https://www.itftennis.com/en/tournament/hangzhou-open/chn/2024/m-250-chn-2024-001/draws-and-results/",1,"H","Hangzhou Open")
add("ATP",2024,"https://www.atptour.com/en/tournaments/brisbane/339/overview",1,"h","Brisbane International presented by ANZ")
add("ATP",2026,"https://www.nextgenatpfinals.com/en/news/next-gen-atp-finals-2026-history-draw-schedule",1,"IH","Next Gen ATP Finals")
add("WTA",2026,"https://www.wtatennis.com/tournaments/1181/directv-open-presentado-por-compesar/2026",1,"C","DIRECTV Open Presentado por Compesar")
