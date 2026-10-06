"""Real geography: each city's state and official Zonal Council region (States
Reorganisation Act, 1956 zones — Northern/Central/Eastern/Western/Southern). Used to
give the map a genuine regional view instead of one undifferentiated pin cluster."""

CITY_STATE = {
    "Ahmedabad": "Gujarat",
    "Bengaluru": "Karnataka",
    "Chennai": "Tamil Nadu",
    "Coimbatore": "Tamil Nadu",
    "Delhi": "Delhi",
    "Ghaziabad": "Uttar Pradesh",
    "Hyderabad": "Telangana",
    "Indore": "Madhya Pradesh",
    "Jaipur": "Rajasthan",
    "Kanpur": "Uttar Pradesh",
    "Kochi": "Kerala",
    "Kolkata": "West Bengal",
    "Kozhikode": "Kerala",
    "Lucknow": "Uttar Pradesh",
    "Mumbai": "Maharashtra",
    "Nagpur": "Maharashtra",
    "Patna": "Bihar",
    "Pune": "Maharashtra",
    "Surat": "Gujarat",
}

STATE_ZONE = {
    "Delhi": "Northern",
    "Rajasthan": "Northern",
    "Uttar Pradesh": "Central",
    "Madhya Pradesh": "Central",
    "Bihar": "Eastern",
    "West Bengal": "Eastern",
    "Gujarat": "Western",
    "Maharashtra": "Western",
    "Karnataka": "Southern",
    "Tamil Nadu": "Southern",
    "Telangana": "Southern",
    "Kerala": "Southern",
}

CITY_ZONE = {city: STATE_ZONE[state] for city, state in CITY_STATE.items()}

ZONES = ["Northern", "Central", "Eastern", "Western", "Southern"]
