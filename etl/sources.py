"""Real data source constants for the NexTrace ETL pipeline.

Every figure this pipeline produces traces back to NCRB ("Crime in India") official
statistics. See data/raw/ATTRIBUTION.md for exact citations.
"""

from pathlib import Path

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"

# Official NCRB "Crime in India 2024" report tables, re-hosted as clean XLSX by
# OpenCity's CKAN mirror of Government of India open data (data.opencity.in).
CITY_TOTALS_URL = (
    "https://data.opencity.in/dataset/7d883875-921a-4820-b298-713c6219bd90/"
    "resource/c120a034-bf9c-4a7f-8259-16dc1425bf72/download/table_1b.1.xlsx"
)
CITY_TOTALS_FILE = RAW_DIR / "table_1b.1_ipc_bns_2022-24.xlsx"
CITY_TOTALS_SHEET = "Table 1B.1"

CRIME_HEAD_NATIONAL_URL = (
    "https://data.opencity.in/dataset/7d883875-921a-4820-b298-713c6219bd90/"
    "resource/3d330926-b6a1-444d-b1c0-c7e61e6ea8db/download/table_1.2.xlsx"
)
CRIME_HEAD_NATIONAL_FILE = RAW_DIR / "table_1.2_crimehead_2022-24.xlsx"
CRIME_HEAD_NATIONAL_SHEET = "Table 1.2"

YEARS = [2022, 2023, 2024]
TARGET_YEAR = 2026

# India's urban population annual growth rate, World Bank / UN World Urbanization
# Prospects, 2024 figure (~2.2645%). Applied uniformly to every city's 2011 Census
# population because no consistent same-boundary-definition time series exists per
# city — see the app's disclosure page for this limitation.
URBAN_POP_ANNUAL_GROWTH_RATE = 0.022645
POPULATION_BASE_YEAR = 2011

# The ~10 standard crime heads NexTrace reports. The first 9 map to specific real
# NCRB Table 1.2 rows (by exact "Crime Head" label and SL code); "Other IPC/BNS
# Crimes" is deliberately computed as a residual (grand total minus the other 9) so
# no crime category is ever silently dropped — see etl/parse.py.
CRIME_HEADS = [
    "Murder",
    "Crimes Against Women & Children",
    "Kidnapping & Abduction",
    "Robbery & Dacoity",
    "Burglary",
    "Theft",
    "Riots",
    "Cheating & Fraud",
    "Criminal Breach of Trust",
    "Other IPC/BNS Crimes",
]

# (SL code, exact Crime Head label as it appears in column 1 of Table 1.2) for each
# named (non-residual) head. A head may sum more than one real row (e.g. Robbery +
# Dacoity are reported as separate NCRB rows but grouped here, matching classic NCRB
# "Robbery & Dacoity" chapter convention).
CRIME_HEAD_SOURCE_ROWS = {
    "Murder": [("23", "Murder")],
    # "Crimes Against Women & Children" is NOT looked up via its pre-computed total
    # row: that row only carries real 2024 values in the source table (2022/2023
    # are blank there). It's summed from the real individual SL 1-22 component rows
    # instead — see parse.compute_crime_head_shares / WOMEN_CHILDREN_SL_RANGE.
    "Kidnapping & Abduction": [("34", "Kidnapping and Abduction")],
    "Robbery & Dacoity": [("44", "Robbery"), ("45", "Dacoity")],
    "Burglary": [("51", "Burglary")],
    "Theft": [("41", "Theft")],
    "Riots": [(None, "Offences against Public Tranquillity (Total of Sl. 36-40)")],
    "Cheating & Fraud": [("53", "Forgery, Cheating & Fraud"), ("52", "Counterfeiting")],
    "Criminal Breach of Trust": [("49", "Criminal Breach of Trust")],
}
GRAND_TOTAL_ROW_LABEL = "Total Cognizable BNS/IPC crimes"

# Real SL range covering every "Offences against Women and Child" component row
# (summed directly because the table's own pre-computed total for this span is
# blank for 2022/2023 — see the note above).
WOMEN_CHILDREN_SL_RANGE = (1, 22)
WOMEN_CHILDREN_HEAD = "Crimes Against Women & Children"
