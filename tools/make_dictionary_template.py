"""Write docs/dictionnaire-modele.xlsx and .csv: the files to copy and fill in.

uv run python tools/make_dictionary_template.py  (also copied to veilgate/data/)
"""

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

HEADERS = ["valeur", "type", "majuscule"]
ROWS = [  # every value is fake
    ["Hélène Dupuis", "nom complet", "non"],
    ["Dupuis", "nom", "non"],
    ["Jean-Pierre", "prénom", "non"],
    ["Rose", "prénom", "oui"],
    ["Atelier Morvan", "entreprise", "non"],
    ["Projet Hermine", "projet", "non"],
    ["contact@atelier-morvan.fr", "email", "non"],
]
NOTE = [
    "Une ligne par terme à masquer toujours. type : prénom, nom, nom complet, entreprise,",
    "projet, email, téléphone, adresse, ville, autre. majuscule = oui : masqué seulement s'il",
    "commence par une majuscule (pour les mots courants comme Rose). Les tirets, accents et",
    "majuscules manquants sont tolérés.",
]

docs = Path(__file__).resolve().parent.parent / "docs"
book = Workbook()
sheet = book.active
sheet.title = "À masquer"
sheet.append(HEADERS)
for cell in sheet[1]:
    cell.font = Font(bold=True)
    cell.fill = PatternFill("solid", fgColor="E7E9FB")
for row in ROWS:
    sheet.append(row)
for col, width in zip("ABC", (34, 16, 12), strict=True):
    sheet.column_dimensions[col].width = width
types = DataValidation(
    type="list",
    formula1='"prénom,nom,nom complet,entreprise,projet,email,téléphone,adresse,ville,autre"',
    allow_blank=True,
)
yes_no = DataValidation(type="list", formula1='"oui,non"', allow_blank=True)
sheet.add_data_validation(types)
sheet.add_data_validation(yes_no)
types.add("B2:B5000")
yes_no.add("C2:C5000")
help_sheet = book.create_sheet("Mode d'emploi")
for line in NOTE:
    help_sheet.append([line])
help_sheet.column_dimensions["A"].width = 100
book.save(docs / "dictionnaire-modele.xlsx")

with (docs / "dictionnaire-modele.csv").open("w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f, delimiter=";")
    writer.writerow(HEADERS)
    writer.writerows(ROWS)
print("docs/dictionnaire-modele.xlsx, docs/dictionnaire-modele.csv")
