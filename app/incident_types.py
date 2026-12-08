"""Crime types an individual incident report can carry: the NCRB heads plus Assault."""

from etl.sources import CRIME_HEADS

INCIDENT_TYPES = [*CRIME_HEADS[:-1], "Assault", CRIME_HEADS[-1]]

# Publishing the exact spot of these can identify a victim, so the public map shows
# an approximate position (about 1 km) for them.
SENSITIVE_TYPES = {"Crimes Against Women & Children"}
