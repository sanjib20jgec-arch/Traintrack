"""Seeded reference dataset (DEMO): 17 zones, divisions, ~107 major stations,
111 trains with stops/schedules (94 extended services beyond the original
17-train sample, incl. clearly-labelled illustrative MEMU/freight demo
services), schematic route geometry
(straight lines between consecutive stops, labelled `schematic` until the
OSM import script replaces them) and a few seed alerts.

Station coordinates/schedules are seeded reference data for demonstration,
not an NTES / Indian Railways live feed.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from .tracks import cumulative_lengths

ZONES: list[tuple[str, str]] = [
    ("NR", "Northern Railway"),
    ("NCR", "North Central Railway"),
    ("NER", "North Eastern Railway"),
    ("ER", "Eastern Railway"),
    ("ECR", "East Central Railway"),
    ("SER", "South Eastern Railway"),
    ("SECR", "South East Central Railway"),
    ("SCR", "South Central Railway"),
    ("SR", "Southern Railway"),
    ("ECOR", "East Coast Railway"),
    ("SWR", "South Western Railway"),
    ("NWR", "North Western Railway"),
    ("WR", "Western Railway"),
    ("CR", "Central Railway"),
    ("WCR", "West Central Railway"),
    ("NFR", "Northeast Frontier Railway"),
    ("MR", "Metro Railway, Kolkata"),
]

DIVISIONS: dict[str, list[str]] = {
    "NR": ["Delhi", "Ambala", "Firozpur", "Lucknow", "Moradabad"],
    "NCR": ["Prayagraj", "Agra", "Jhansi"],
    "NER": ["Gorakhpur", "Varanasi", "Izzatnagar"],
    "ER": ["Howrah", "Sealdah", "Malda", "Asansol"],
    "ECR": ["Danapur", "Dhanbad", "Mughalsarai", "Sonpur", "Samastipur"],
    "SER": ["Kharagpur", "Chakradharpur", "Ranchi", "Adra"],
    "SECR": ["Bilaspur", "Raipur", "Nagpur"],
    "SCR": ["Secunderabad", "Hyderabad", "Guntakal", "Nanded", "Vijayawada"],
    "SR": ["Chennai", "Madurai", "Tiruchchirappalli", "Palghat", "Salem", "Thiruvananthapuram"],
    "ECOR": ["Khurda Road", "Waltair", "Sambalpur"],
    "SWR": ["Hubballi", "Bengaluru", "Mysuru"],
    "NWR": ["Jaipur", "Ajmer", "Bikaner", "Jodhpur"],
    "WR": ["Mumbai Central", "Ahmedabad", "Vadodara", "Ratlam", "Bhavnagar", "Rajkot"],
    "CR": ["Mumbai", "Pune", "Solapur", "Bhusaval", "Nagpur"],
    "WCR": ["Jabalpur", "Bhopal", "Kota"],
    "NFR": ["Katihar", "Alipurduar", "Rangiya", "Lumding", "Tinsukia"],
    "MR": ["Kolkata Metro"],
}

# code, name, lat, lng, zone, division, type, platforms
STATIONS: list[tuple] = [
    ("NDLS", "New Delhi", 28.6448, 77.2167, "NR", "Delhi", "junction", 16),
    ("CDG", "Chandigarh", 30.7373, 76.7760, "NR", "Ambala", "junction", 5),
    ("UMB", "Ambala Cantt", 30.3780, 76.7720, "NR", "Ambala", "junction", 6),
    ("LDH", "Ludhiana", 30.9130, 75.8530, "NR", "Firozpur", "major", 5),
    ("ASR", "Amritsar Junction", 31.6338, 74.8723, "NR", "Firozpur", "major", 6),
    ("LKO", "Lucknow Charbagh", 26.8467, 80.9467, "NR", "Lucknow", "junction", 9),
    ("BE", "Bareilly", 28.3640, 79.4230, "NR", "Moradabad", "major", 4),
    ("MTJ", "Mathura Junction", 27.4920, 77.7000, "NCR", "Agra", "junction", 6),
    ("AGC", "Agra Cantt", 27.1580, 77.9920, "NCR", "Agra", "major", 5),
    ("GWA", "Gwalior", 26.2180, 78.1820, "NCR", "Jhansi", "major", 4),
    ("JHS", "Jhansi Junction", 25.4480, 78.5680, "NCR", "Jhansi", "junction", 5),
    ("BINA", "Bina Junction", 24.1830, 78.1020, "NCR", "Jhansi", "major", 4),
    ("PRYJ", "Prayagraj Junction", 25.4358, 81.8466, "NCR", "Prayagraj", "junction", 9),
    ("CNB", "Kanpur Central", 26.4700, 80.3500, "NCR", "Prayagraj", "junction", 10),
    ("GKP", "Gorakhpur Junction", 26.7600, 83.3700, "NER", "Gorakhpur", "junction", 8),
    ("VNS", "Varanasi Junction", 25.3240, 82.9870, "NER", "Varanasi", "junction", 8),
    ("HWH", "Howrah Junction", 22.5600, 88.3600, "ER", "Howrah", "junction", 23),
    ("SDAH", "Sealdah", 22.5660, 88.4060, "ER", "Sealdah", "junction", 21),
    ("BWN", "Bardhaman Junction", 23.2340, 87.8620, "ER", "Howrah", "major", 6),
    ("ASN", "Asansol Junction", 23.6800, 86.9800, "ER", "Asansol", "junction", 6),
    ("MLDT", "Malda Town", 25.0090, 88.1440, "ER", "Malda", "major", 4),
    ("PNBE", "Patna Junction", 25.5941, 85.1376, "ECR", "Danapur", "junction", 10),
    ("GAYA", "Gaya Junction", 24.7980, 85.0000, "ECR", "Mughalsarai", "junction", 6),
    ("DDU", "Pt Deen Dayal Upadhyaya Junction", 25.2830, 83.1230, "ECR", "Mughalsarai", "junction", 8),
    ("DHN", "Dhanbad Junction", 23.8000, 86.4300, "ECR", "Dhanbad", "junction", 6),
    ("SPJ", "Samastipur Junction", 25.8640, 85.7820, "ECR", "Samastipur", "junction", 5),
    ("KGP", "Kharagpur Junction", 22.3400, 87.3300, "SER", "Kharagpur", "junction", 6),
    ("TATA", "Tatanagar Junction", 22.7900, 86.1900, "SER", "Chakradharpur", "major", 5),
    ("RNC", "Ranchi Junction", 23.3370, 85.2850, "SER", "Ranchi", "major", 5),
    ("BSP", "Bilaspur Junction", 22.0790, 82.1490, "SECR", "Bilaspur", "junction", 6),
    ("R", "Raipur Junction", 21.2510, 81.6290, "SECR", "Raipur", "junction", 6),
    ("NGP", "Nagpur Junction", 21.1490, 79.0880, "SECR", "Nagpur", "junction", 8),
    ("SC", "Secunderabad Junction", 17.4330, 78.5010, "SCR", "Secunderabad", "junction", 10),
    ("HYB", "Hyderabad Deccan", 17.3850, 78.4887, "SCR", "Hyderabad", "major", 6),
    ("BZA", "Vijayawada Junction", 16.5180, 80.6180, "SCR", "Vijayawada", "junction", 10),
    ("WL", "Warangal", 17.9800, 79.5720, "SCR", "Secunderabad", "major", 4),
    ("GNT", "Guntur Junction", 16.3050, 80.4410, "SCR", "Vijayawada", "junction", 6),
    ("MAS", "Chennai Central", 13.0826, 80.2707, "SR", "Chennai", "junction", 12),
    ("MS", "Chennai Egmore", 13.0730, 80.2600, "SR", "Chennai", "major", 8),
    ("KPD", "Katpadi Junction", 12.9740, 79.1340, "SR", "Chennai", "major", 5),
    ("SA", "Salem Junction", 11.6630, 78.1410, "SR", "Salem", "junction", 5),
    ("ED", "Erode Junction", 11.3410, 77.7170, "SR", "Salem", "major", 5),
    ("CBE", "Coimbatore Junction", 10.9970, 76.9700, "SR", "Palghat", "junction", 6),
    ("PGT", "Palakkad Junction", 10.7690, 76.6530, "SR", "Palghat", "major", 4),
    ("MAQ", "Mangaluru Central", 12.8670, 74.8420, "SR", "Palghat", "major", 5),
    ("MDU", "Madurai Junction", 9.9190, 78.1190, "SR", "Madurai", "junction", 6),
    ("TPJ", "Tiruchchirappalli Junction", 10.7900, 78.6830, "SR", "Tiruchchirappalli", "junction", 6),
    ("TJ", "Thanjavur Junction", 10.7850, 79.1370, "SR", "Tiruchchirappalli", "major", 4),
    ("PURI", "Puri", 19.8100, 85.8330, "ECOR", "Khurda Road", "major", 4),
    ("BBS", "Bhubaneswar", 20.2770, 85.8220, "ECOR", "Khurda Road", "junction", 6),
    ("KUR", "Khurda Road Junction", 20.1650, 85.7220, "ECOR", "Khurda Road", "junction", 4),
    ("BAM", "Brahmapur", 19.3160, 84.8010, "ECOR", "Khurda Road", "major", 3),
    ("VZM", "Vizianagaram Junction", 18.1160, 83.3960, "ECOR", "Waltair", "major", 3),
    ("VSKP", "Visakhapatnam", 17.7210, 83.3010, "ECOR", "Waltair", "junction", 6),
    ("SBC", "KSR Bengaluru", 12.9719, 77.5811, "SWR", "Bengaluru", "junction", 10),
    ("MYS", "Mysuru Junction", 12.3070, 76.6390, "SWR", "Mysuru", "major", 5),
    ("UBL", "Hubballi Junction", 15.3510, 75.1340, "SWR", "Hubballi", "junction", 5),
    ("MAO", "Madgaon Junction", 15.2830, 73.9530, "SWR", "Hubballi", "major", 4),
    ("JP", "Jaipur", 26.9190, 75.7880, "NWR", "Jaipur", "junction", 6),
    ("AII", "Ajmer Junction", 26.4520, 74.6380, "NWR", "Ajmer", "junction", 6),
    ("JU", "Jodhpur Junction", 26.2920, 73.0160, "NWR", "Jodhpur", "junction", 5),
    ("BKN", "Bikaner Junction", 28.0220, 73.3110, "NWR", "Bikaner", "major", 4),
    ("MMCT", "Mumbai Central", 18.9720, 72.8282, "WR", "Mumbai Central", "junction", 8),
    ("BDTS", "Mumbai Bandra Terminus", 19.2100, 72.8400, "WR", "Mumbai Central", "major", 7),
    ("BVI", "Borivali", 19.2310, 72.8520, "WR", "Mumbai Central", "major", 7),
    ("ST", "Surat", 21.1700, 72.8310, "WR", "Ahmedabad", "major", 4),
    ("BRC", "Vadodara Junction", 22.2980, 73.1860, "WR", "Vadodara", "junction", 6),
    ("ADI", "Ahmedabad Junction", 23.0225, 72.5714, "WR", "Ahmedabad", "junction", 9),
    ("RTM", "Ratlam Junction", 23.3170, 75.3830, "WR", "Ratlam", "junction", 5),
    ("UJN", "Ujjain Junction", 23.1760, 75.7880, "WR", "Ratlam", "major", 4),
    ("CSMT", "Mumbai CSMT", 18.9418, 72.8308, "CR", "Mumbai", "junction", 18),
    ("KYN", "Kalyan Junction", 19.2370, 73.1310, "CR", "Mumbai", "junction", 6),
    ("NK", "Nashik Road", 19.9940, 73.7910, "CR", "Bhusaval", "major", 3),
    ("BSL", "Bhusaval Junction", 21.0450, 75.7780, "CR", "Bhusaval", "junction", 5),
    ("PUNE", "Pune Junction", 18.5280, 73.8740, "CR", "Pune", "junction", 8),
    ("DD", "Daund Junction", 18.4660, 74.5820, "CR", "Pune", "major", 4),
    ("KOTA", "Kota Junction", 25.2170, 75.5670, "WCR", "Kota", "junction", 5),
    ("JBP", "Jabalpur Junction", 23.1620, 79.9390, "WCR", "Jabalpur", "junction", 6),
    ("KTE", "Katni Junction", 23.8390, 80.3950, "WCR", "Jabalpur", "major", 4),
    ("STA", "Satna Junction", 24.5760, 80.8310, "WCR", "Jabalpur", "major", 3),
    ("BPL", "Bhopal Junction", 23.2590, 77.4010, "WCR", "Bhopal", "junction", 6),
    ("ET", "Itarsi Junction", 22.6130, 77.7630, "WCR", "Bhopal", "junction", 5),
    ("INDB", "Indore Junction", 22.7170, 75.8580, "WCR", "Bhopal", "major", 4),
    ("GHY", "Guwahati", 26.1440, 91.7360, "NFR", "Rangiya", "junction", 5),
    ("NJP", "New Jalpaiguri", 26.6820, 88.4460, "NFR", "Katihar", "junction", 5),
    ("APDJ", "Alipurduar Junction", 26.4930, 89.5270, "NFR", "Alipurduar", "major", 3),
    ("LMG", "Lumding Junction", 25.7520, 93.1830, "NFR", "Lumding", "major", 4),
    ("TSK", "Tinsukia Junction", 27.4910, 95.3610, "NFR", "Tinsukia", "major", 4),
    ("ESP", "Esplanade (Kolkata Metro)", 22.5640, 88.3500, "MR", "Kolkata Metro", "metro", 2),
    ("DDN", "Dehradun", 30.3160, 78.0420, "NR", "Moradabad", "major", 5),
    ("KLK", "Kalka", 30.8340, 76.9540, "NR", "Ambala", "major", 3),
    ("NZM", "Hazrat Nizamuddin", 28.5880, 77.2540, "NR", "Delhi", "junction", 9),
    ("ANVT", "Anand Vihar Terminal", 28.6520, 77.3130, "NR", "Delhi", "junction", 7),
    ("FZR", "Firozpur Cantt", 30.9140, 74.6140, "NR", "Firozpur", "major", 4),
    ("SAI", "Shirdi", 19.7640, 74.4760, "CR", "Solapur", "major", 3),
    ("LTT", "Lokmanya Tilak Terminus", 19.0740, 72.8940, "CR", "Mumbai", "major", 7),
    ("SBI", "Sabarmati Junction", 23.0610, 72.5800, "WR", "Ahmedabad", "major", 4),
    ("TPTY", "Tirupati", 13.6280, 79.4190, "SR", "Chennai", "major", 4),
    ("CAPE", "Kanyakumari", 8.0880, 77.5530, "SR", "Madurai", "major", 3),
    ("GUV", "Guruvayur", 10.5950, 76.0370, "SR", "Palghat", "major", 3),
    ("TVC", "Thiruvananthapuram Central", 8.4870, 76.9520, "SR", "Thiruvananthapuram", "junction", 5),
    ("DBG", "Darbhanga Junction", 26.1220, 85.8960, "ECR", "Samastipur", "junction", 4),
    ("CPR", "Chhapra Junction", 25.7850, 84.7650, "ECR", "Sonpur", "junction", 4),
    ("KIR", "Katihar Junction", 25.5370, 87.5770, "NFR", "Katihar", "junction", 4),
    ("SBP", "Sambalpur Junction", 21.4650, 83.9750, "ECOR", "Sambalpur", "junction", 4),
    ("JAT", "Jammu Tawi", 32.6920, 74.8720, "NR", "Firozpur", "junction", 5),
    ("RXL", "Raxaul Junction", 26.9820, 84.5040, "ECR", "Sonpur", "major", 3),
]

STATION_BY_CODE = {s[0]: s for s in STATIONS}

# number, name, category, stops, zone, avg_speed_kmh, start_time(HH:MM)
TRAINS: list[tuple] = [
    ("12951", "Mumbai Rajdhani Express", "rajdhani",
     ["MMCT", "BVI", "ST", "BRC", "RTM", "KOTA", "MTJ", "NDLS"], "WR", 92, "16:55"),
    ("12002", "Bhopal Shatabdi Express", "shatabdi",
     ["NDLS", "AGC", "GWA", "JHS", "BINA", "BPL"], "NCR", 98, "06:10"),
    ("12621", "Tamil Nadu Express", "express",
     ["MAS", "KPD", "GNT", "BZA", "WL", "SC", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SR", 74, "22:00"),
    ("12301", "Howrah Rajdhani Express", "rajdhani",
     ["HWH", "BWN", "ASN", "DHN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS"], "ER", 86, "16:50"),
    ("12259", "Sealdah Duronto Express", "duronto",
     ["SDAH", "BWN", "ASN", "PNBE", "PRYJ", "CNB", "NDLS"], "ER", 85, "18:05"),
    ("12801", "Purushottam Express", "express",
     ["PURI", "BAM", "VZM", "VSKP", "WL", "NGP", "KTE", "STA", "PRYJ", "CNB", "NDLS"], "ECOR", 68, "06:05"),
    ("12909", "Garib Nawaz Express", "express",
     ["BDTS", "BVI", "ST", "BRC", "RTM", "KOTA", "MTJ", "NDLS"], "WR", 70, "13:05"),
    ("12616", "Grand Trunk Express", "express",
     ["MAS", "KPD", "GNT", "BZA", "WL", "SC", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SR", 64, "18:25"),
    ("12723", "Telangana Express", "express",
     ["HYB", "SC", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SCR", 65, "06:00"),
    ("12155", "Bhopal Express", "express",
     ["NGP", "BPL", "ET", "JHS", "GWA", "AGC", "NDLS"], "WCR", 64, "21:05"),
    ("12009", "Mumbai Shatabdi Express", "shatabdi",
     ["MMCT", "BVI", "ST", "BRC", "ADI"], "WR", 80, "06:20"),
    ("12423", "Dibrugarh Rajdhani Express", "rajdhani",
     ["TSK", "LMG", "GHY", "APDJ", "NJP", "MLDT", "KGP", "PNBE", "PRYJ", "CNB", "NDLS"], "NFR", 72, "20:35"),
    ("12552", "Kamakhya AC Express", "express",
     ["GHY", "APDJ", "NJP", "MLDT", "BWN", "HWH", "PNBE", "PRYJ", "CNB", "NDLS"], "NFR", 58, "19:05"),
    ("12617", "Mangala Lakshadweep Express", "express",
     ["MAQ", "CBE", "ED", "SA", "KPD", "MAS", "BZA", "WL", "SC", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SR", 62, "13:35"),
    ("12229", "Lucknow Mail", "express",
     ["LKO", "CNB", "NDLS"], "NR", 76, "21:45"),
    ("12925", "Paschim Express", "express",
     ["MMCT", "BVI", "BRC", "RTM", "KOTA", "JP", "LDH", "ASR"], "WR", 58, "11:15"),
    ("12046", "Chandigarh Shatabdi Express", "shatabdi",
     ["NDLS", "UMB", "CDG"], "NR", 82, "07:05"),
]

SEED_ALERTS = [
    ("train", "12951", "delay", "high",
     "Mumbai Rajdhani running late near Ratlam",
     "Seeded demo alert: 12951 is running behind schedule on the Ratlam–Kota section."),
    ("train", "12621", "delay", "medium",
     "Tamil Nadu Express delayed on the Vijayawada section",
     "Seeded demo alert for 12621."),
    ("station", "NDLS", "congestion", "medium",
     "Congestion at New Delhi station approaches",
     "Seeded demo alert: bunching of arrivals at NDLS outer."),
    ("train", "12301", "delay", "low",
     "Howrah Rajdhani slightly behind schedule",
     "Seeded demo alert for 12301."),
]


def _fmt(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _is_valid_train_number(number: str) -> bool:
    """Numeric, fits in a signed int32 (the binary frame's train field)."""
    if not isinstance(number, str) or not number.isdigit():
        return False
    try:
        return -(2**31) <= int(number) <= 2**31 - 1
    except (ValueError, OverflowError):
        return False


def seed_all(conn: sqlite3.Connection) -> None:
    zone_ids: dict[str, int] = {}
    for code, name in ZONES:
        cur = conn.execute("INSERT INTO railway_zones(name, code) VALUES (?, ?)", (name, code))
        zone_ids[code] = cur.lastrowid

    div_ids: dict[tuple[str, str], int] = {}
    for zone_code, names in DIVISIONS.items():
        for i, dname in enumerate(names, start=1):
            cur = conn.execute(
                "INSERT INTO railway_divisions(name, zone_id, code) VALUES (?, ?, ?)",
                (dname, zone_ids[zone_code], f"{zone_code}-{i}"),
            )
            div_ids[(zone_code, dname)] = cur.lastrowid

    for code, name, lat, lng, zone, div, stype, platforms in STATIONS:
        conn.execute(
            "INSERT INTO stations(code, name, zone_id, division_id, latitude, longitude,"
            " platform_count, type) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (code, name, zone_ids[zone], div_ids[(zone, div)], lat, lng, platforms, stype),
        )

    for number, name, category, stops, zone, avg_speed, start in TRAINS + EXTENDED_TRAINS:
        # W2: only numeric train numbers fit the binary frame's int32 and the
        # downstream analytics; skip (never crash) on a malformed code.
        if not _is_valid_train_number(number):
            import sys as _sys
            print(f"  skipping train with non-numeric code: {number!r}", file=_sys.stderr)
            continue
        missing = [c for c in stops if c not in STATION_BY_CODE]
        if missing:
            raise ValueError(f"Train {number} references unknown stations: {missing}")
        conn.execute(
            "INSERT INTO trains(train_number, train_name, category, origin_station_code,"
            " destination_station_code, zone_code, avg_speed_kmh, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'active')",
            (number, name, category, stops[0], stops[-1], zone, avg_speed),
        )
        points = [(STATION_BY_CODE[c][2], STATION_BY_CODE[c][3]) for c in stops]
        cum = cumulative_lengths(points)
        start_dt = datetime(2026, 1, 1, int(start[:2]), int(start[3:5]))
        for i, code in enumerate(stops):
            arr_dt = start_dt + timedelta(hours=cum[i] / avg_speed) if i else None
            dep_dt = (arr_dt + timedelta(minutes=2)) if (i and i < len(stops) - 1) else arr_dt
            if i == 0:
                dep_dt = start_dt
            # W2 (M4): route_km is the arc length along the *stored* geometry
            # (schematic here; recomputed after OSM import). It stays consistent
            # with progress_km regardless of timetable distance_km.
            conn.execute(
                "INSERT INTO train_stops(train_number, station_code, sequence,"
                " scheduled_arrival, scheduled_departure, distance_km, route_km)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (number, code, i + 1, _fmt(arr_dt) if arr_dt else None,
                 _fmt(dep_dt) if dep_dt else None, round(cum[i], 1), round(cum[i], 1)),
            )
        geometry = [[lng, lat] for lat, lng in points]  # GeoJSON order [lng, lat]
        conn.execute(
            "INSERT INTO route_geometry(train_number, geometry_json, source)"
            " VALUES (?, ?, 'schematic')",
            (number, json.dumps(geometry)),
        )

    for ref_type, ref_id, atype, severity, title, desc in SEED_ALERTS:
        conn.execute(
            "INSERT INTO alerts(reference_type, reference_id, alert_type, severity, title,"
            " description, status) VALUES (?, ?, ?, ?, ?, ?, 'active')",
            (ref_type, ref_id, atype, severity, title, desc),
        )
    conn.commit()

# Extended seeded services (still DEMO seed data, not live NTES records):
# well-known long-distance trains added in the dataset expansion, plus a few
# clearly-labelled illustrative MEMU/DEMU-style regional services (names
# carry "(DEMO service)"). Stops reuse the seeded station network; geometry
# remains schematic straight lines between stops until OSM import runs.
# Format: number, name, category, stops, zone, avg_speed_kmh, start_time
EXTENDED_TRAINS: list[tuple] = [
    # Rajdhani / Duronto / Shatabdi
    ("22691", "KSR Bengaluru Rajdhani Express", "rajdhani", ["SBC", "KPD", "BZA", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SR", 80, "19:50"),
    ("12431", "Thiruvananthapuram Rajdhani Express", "rajdhani", ["NDLS", "AGC", "JHS", "BPL", "ET", "NGP", "WL", "BZA", "GNT", "MAS", "KPD", "SA", "ED", "PGT", "TVC"], "NR", 74, "20:05"),
    ("22823", "Bhubaneswar Rajdhani Express", "rajdhani", ["NDLS", "CNB", "PRYJ", "STA", "KTE", "BSP", "R", "VZM", "BAM", "BBS"], "ECOR", 80, "12:00"),
    ("12433", "Chennai Rajdhani Express", "rajdhani", ["NDLS", "AGC", "JHS", "BPL", "NGP", "WL", "SC", "BZA", "GNT", "MAS"], "SR", 78, "15:55"),
    ("12953", "August Kranti Rajdhani Express", "rajdhani", ["MMCT", "BVI", "ST", "BRC", "RTM", "KOTA", "MTJ", "NZM"], "WR", 85, "17:05"),
    ("12436", "Dibrugarh Rajdhani Express", "rajdhani", ["ANVT", "NDLS", "CNB", "PRYJ", "PNBE", "SPJ", "KIR", "NJP", "APDJ", "GHY", "LMG", "TSK"], "NFR", 72, "13:55"),
    ("12441", "Bilaspur Rajdhani Express", "rajdhani", ["NDLS", "CNB", "PRYJ", "STA", "KTE", "BSP"], "SECR", 80, "17:10"),
    ("12453", "Ranchi Rajdhani Express", "rajdhani", ["NDLS", "CNB", "PRYJ", "DDU", "GAYA", "DHN", "TATA", "RNC"], "SER", 72, "17:10"),
    ("12267", "Mumbai Duronto Express", "duronto", ["MMCT", "BVI", "ST", "BRC", "RTM", "KOTA", "MTJ", "NDLS"], "WR", 88, "23:05"),
    ("12285", "Secunderabad Duronto Express", "duronto", ["SC", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SCR", 80, "06:00"),
    ("12295", "Bengaluru Duronto Express", "duronto", ["SBC", "KPD", "BZA", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "SWR", 80, "23:55"),
    ("12297", "Pune Duronto Express", "duronto", ["PUNE", "DD", "BSL", "ET", "BPL", "JHS", "AGC", "NDLS"], "CR", 76, "20:10"),
    ("12274", "Howrah Puri Duronto Express", "duronto", ["HWH", "KGP", "BBS", "PURI"], "ER", 78, "22:35"),
    ("12004", "Lucknow Shatabdi Express", "shatabdi", ["LKO", "CNB", "NDLS"], "NR", 88, "06:55"),
    ("12033", "Kanpur Shatabdi Express", "shatabdi", ["CNB", "NDLS"], "NCR", 90, "15:10"),
    ("12015", "Ajmer Shatabdi Express", "shatabdi", ["NDLS", "JP", "AII"], "NWR", 95, "06:10"),
    ("12059", "Kota Shatabdi Express", "shatabdi", ["NDLS", "MTJ", "KOTA"], "WCR", 92, "06:00"),
    ("12011", "Kalka Shatabdi Express", "shatabdi", ["NDLS", "UMB", "CDG", "KLK"], "NR", 85, "07:40"),
    ("12018", "Dehradun Shatabdi Express", "shatabdi", ["NDLS", "UMB", "CDG", "DDN"], "NR", 82, "17:00"),
    ("12028", "Chennai Bengaluru Shatabdi Express", "shatabdi", ["MAS", "KPD", "SBC"], "SR", 88, "06:00"),
    ("12078", "Secunderabad Vijayawada Shatabdi Express", "shatabdi", ["SC", "WL", "BZA"], "SCR", 85, "06:15"),
    ("12075", "Bhubaneswar Howrah Jan Shatabdi Express", "shatabdi", ["BBS", "KGP", "HWH"], "ECOR", 80, "06:25"),
    ("12044", "Bhubaneswar New Delhi Jan Shatabdi Express", "shatabdi", ["BBS", "VZM", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "ECOR", 78, "06:10"),
    ("12467", "Bikaner Shatabdi Express", "shatabdi", ["NDLS", "JP", "BKN"], "NWR", 82, "05:55"),
    ("12050", "Gatimaan Express", "shatabdi", ["NDLS", "MTJ", "AGC", "GWA"], "NCR", 100, "08:10"),
    ("12037", "Firozpur Shatabdi Express", "shatabdi", ["NDLS", "UMB", "LDH", "FZR"], "NR", 84, "07:25"),
    ("12008", "Mysuru Shatabdi Express", "shatabdi", ["SBC", "MYS"], "SWR", 78, "18:15"),
    # Express / Superfast / Sampark Kranti / Garib Rath
    ("12205", "Nanda Devi Express", "express", ["NDLS", "CDG", "DDN"], "NR", 70, "23:25"),
    ("12280", "Taj Express", "express", ["NDLS", "MTJ", "AGC"], "NCR", 75, "07:15"),
    ("12123", "Deccan Queen", "express", ["CSMT", "KYN", "PUNE"], "CR", 72, "17:10"),
    ("12125", "Pragati Express", "express", ["CSMT", "KYN", "PUNE"], "CR", 74, "16:25"),
    ("12129", "Azad Hind Express", "express", ["PUNE", "DD", "BSL", "ET", "BPL", "JBP", "KTE", "STA", "PRYJ", "DDU", "GAYA", "DHN", "ASN", "BWN", "HWH"], "CR", 62, "20:30"),
    ("12701", "Jharkhand Sampark Kranti Express", "express", ["HYB", "SC", "WL", "BZA", "VSKP", "BBS", "KGP", "HWH"], "SCR", 68, "18:25"),
    ("12721", "Hyderabad Hubballi Express", "express", ["HYB", "SC", "UBL"], "SCR", 60, "22:00"),
    ("17229", "Secunderabad Shirdi Express", "express", ["SC", "WL", "NGP", "BSL", "NK", "SAI"], "SCR", 58, "18:15"),
    ("18005", "Samaleswari Express", "express", ["HWH", "KGP", "TATA", "RNC", "BSP", "SBP"], "SER", 60, "19:05"),
    ("18047", "Amaravati Express", "express", ["HWH", "KGP", "TATA", "BSP", "R", "NGP", "BSL", "NK", "PUNE", "MAO"], "SER", 58, "11:30"),
    ("22807", "Chennai New Jalpaiguri Superfast Express", "express", ["MAS", "GNT", "BZA", "VSKP", "BBS", "KGP", "MLDT", "NJP"], "SR", 72, "22:55"),
    ("22815", "Puri New Delhi Superfast Express", "express", ["PURI", "BAM", "VSKP", "BZA", "WL", "NGP", "BPL", "JHS", "AGC", "NDLS"], "ECOR", 70, "13:45"),
    ("12303", "Poorva Express", "express", ["HWH", "BWN", "ASN", "DHN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS"], "ER", 66, "08:00"),
    ("12565", "Bihar Sampark Kranti Express", "express", ["DBG", "SPJ", "PNBE", "DDU", "PRYJ", "CNB", "NDLS"], "ECR", 68, "11:35"),
    ("12561", "Swatantrata Senani Express", "express", ["NDLS", "CNB", "PRYJ", "DDU", "PNBE", "SPJ", "DBG"], "ECR", 66, "21:05"),
    ("12510", "Guwahati Bengaluru Express", "express", ["GHY", "APDJ", "NJP", "MLDT", "HWH", "KGP", "BBS", "VSKP", "BZA", "KPD", "SBC"], "NFR", 62, "10:45"),
    ("12504", "Kamakhya Sampark Kranti Express", "express", ["NDLS", "CNB", "PRYJ", "PNBE", "NJP", "APDJ", "GHY"], "NFR", 62, "15:20"),
    ("12560", "Shiv Ganga Express", "express", ["VNS", "PRYJ", "CNB", "NDLS"], "NER", 76, "21:00"),
    ("12915", "Ashram Express", "express", ["SBI", "ST", "BRC", "RTM", "KOTA", "MTJ", "NDLS"], "WR", 72, "15:15"),
    ("12937", "Chhatrapati Shivaji Maharaj Terminus Patna Garib Rath Express", "express", ["MMCT", "BVI", "BRC", "RTM", "KOTA", "MTJ", "CNB", "PRYJ", "DDU", "PNBE"], "WR", 72, "13:35"),
    ("12611", "Chennai Garib Rath Express", "express", ["MAS", "GNT", "BZA", "WL", "SC", "NGP"], "SR", 78, "20:05"),
    ("12881", "Puri Anand Vihar Garib Rath Express", "express", ["PURI", "BAM", "VSKP", "BZA", "WL", "SC", "BPL", "NDLS", "ANVT"], "ECOR", 74, "13:05"),
    ("12760", "Tirupati Express", "express", ["SC", "WL", "KPD", "TPTY"], "SCR", 64, "22:35"),
    ("16381", "Kanyakumari Express", "express", ["MS", "TPJ", "MDU", "CAPE"], "SR", 62, "19:00"),
    ("16340", "Nagercoil Express", "express", ["MS", "SA", "ED", "CBE", "PGT", "CAPE"], "SR", 58, "14:30"),
    ("16127", "Guruvayur Express", "express", ["MS", "KPD", "SA", "ED", "CBE", "PGT", "GUV"], "SR", 56, "13:00"),
    ("12609", "Mysuru Express", "express", ["MS", "KPD", "SBC", "MYS"], "SR", 66, "22:00"),
    ("12627", "Karnataka Express", "express", ["MAS", "KPD", "SBC"], "SR", 70, "19:10"),
    ("11014", "Coimbatore Express", "express", ["LTT", "KYN", "PUNE", "DD", "SA", "ED", "CBE"], "CR", 68, "21:55"),
    ("15707", "Katihar Amritsar Express", "express", ["KIR", "BE", "LDH", "ASR"], "NFR", 58, "21:15"),
    ("13151", "Jammu Tawi Kolkata Express", "express", ["JAT", "LDH", "UMB", "NDLS", "CNB", "PRYJ", "DDU", "GAYA", "DHN", "ASN", "HWH"], "NR", 64, "11:45"),
    ("13005", "Amritsar Howrah Mail", "express", ["ASR", "LDH", "UMB", "NDLS", "CNB", "PRYJ", "DDU", "GAYA", "DHN", "ASN", "HWH"], "NR", 60, "07:30"),
    ("13009", "Doon Express", "express", ["HWH", "BWN", "ASN", "DHN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS", "UMB", "KLK", "DDN"], "ER", 60, "20:25"),
    ("15909", "Avadh Assam Express", "express", ["NDLS", "CNB", "PRYJ", "DDU", "PNBE", "SPJ", "KIR", "NJP", "APDJ", "GHY", "LMG"], "NER", 60, "19:10"),
    ("12488", "Sealdah Anand Vihar Express", "express", ["SDAH", "BWN", "ASN", "DHN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS", "ANVT"], "ER", 70, "11:55"),
    ("12747", "Visakha Express", "express", ["SC", "WL", "BZA", "VSKP"], "SCR", 72, "18:20"),
    ("12703", "Falaknuma Express", "express", ["HWH", "KGP", "BBS", "VSKP", "BZA", "WL", "SC"], "ER", 68, "14:15"),
    ("22863", "Howrah Yesvantpur Superfast Express", "express", ["HWH", "KGP", "BBS", "VSKP", "BZA", "KPD", "SBC"], "ER", 72, "11:00"),
    ("15065", "Gorakhpur Patna Express", "express", ["GKP", "VNS", "PNBE"], "NER", 58, "21:40"),
    ("12464", "Rajya Rani Express", "express", ["DDN", "BE", "LKO"], "NR", 66, "06:10"),
    ("12860", "Gitanjali Express", "express", ["CSMT", "KYN", "NK", "BSL", "NGP", "BSP", "STA", "PRYJ", "DDU", "GAYA", "DHN", "ASN", "HWH"], "CR", 64, "18:05"),
    ("11059", "Chhapra Lokmanya Tilak Express", "express", ["CPR", "PNBE", "PRYJ", "CNB", "JHS", "BPL", "INDB", "UJN", "RTM", "BVI", "LTT"], "ECR", 62, "12:10"),
    ("15273", "Raxaul New Delhi Express", "express", ["RXL", "SPJ", "PNBE", "DDU", "PRYJ", "CNB", "NDLS"], "ECR", 60, "20:40"),
    ("12451", "Shram Shakti Express", "express", ["NDLS", "CNB"], "NR", 78, "06:00"),
    ("22845", "Bilaspur Tirupati Superfast Express", "express", ["BSP", "R", "VSKP", "BZA", "TPTY"], "SECR", 70, "23:30"),
    ("18237", "Chhattisgarh Express", "express", ["BSP", "R", "NGP", "BPL", "JHS", "NDLS", "UMB", "LDH", "ASR"], "SECR", 60, "12:35"),
    ("12495", "Bandara Mumbai Jodhpur Express", "express", ["BVI", "ST", "BRC", "RTM", "KOTA", "JP", "JU"], "WR", 64, "15:55"),
    ("12483", "Hazrat Nizamuddin Jodhpur Express", "express", ["NZM", "MTJ", "KOTA", "JP", "JU"], "NR", 70, "20:45"),
    ("12457", "Bikaner New Delhi Express", "express", ["BKN", "JP", "NDLS"], "NWR", 66, "19:20"),
    ("12311", "Netaji Express", "express", ["HWH", "BWN", "ASN", "DHN", "GAYA", "DDU", "PRYJ", "CNB", "NDLS", "UMB", "CDG", "KLK"], "ER", 64, "21:35"),
    ("16593", "Kacheguda Yesvantpur Express", "express", ["HYB", "SC", "KPD", "SBC"], "SCR", 66, "21:30"),
    ("22641", "Thiruvananthapuram Chennai Express", "express", ["TVC", "PGT", "ED", "SA", "KPD", "MAS"], "SR", 66, "15:30"),
    ("10103", "Konkan Kanya Express", "express", ["CSMT", "KYN", "MAO"], "CR", 62, "23:00"),
    # Freight demonstrators (Western / Eastern Dedicated Freight Corridors)
    ("30451", "Western DFC Freight (DEMO)", "freight", ["BVI", "ST", "BRC", "RTM", "KOTA", "JP", "NDLS"], "WR", 45, "04:00"),
    ("30551", "Eastern DFC Freight (DEMO)", "freight", ["HWH", "ASN", "DHN", "DDU", "PRYJ", "CNB", "NDLS"], "ER", 45, "03:00"),
    # Illustrative regional MEMU/DEMU services (labelled DEMO in name)
    ("66601", "New Delhi Mathura MEMU (DEMO service)", "express", ["NDLS", "MTJ"], "NCR", 60, "07:00"),
    ("66602", "Agra Jhansi MEMU (DEMO service)", "express", ["AGC", "GWA", "JHS"], "NCR", 58, "08:00"),
    ("66611", "Kanpur Lucknow MEMU (DEMO service)", "express", ["CNB", "LKO"], "NR", 62, "09:00"),
    ("66621", "Bhopal Itarsi MEMU (DEMO service)", "express", ["BPL", "ET"], "WCR", 58, "07:30"),
    ("66631", "Nagpur Bilaspur MEMU (DEMO service)", "express", ["NGP", "R", "BSP"], "SECR", 60, "06:30"),
    ("66641", "Pune Daund MEMU (DEMO service)", "express", ["PUNE", "DD"], "CR", 55, "08:30"),
    ("66651", "Ahmedabad Surat MEMU (DEMO service)", "express", ["ADI", "BRC", "ST"], "WR", 62, "07:45"),
    ("66661", "Bilaspur Kharagpur MEMU (DEMO service)", "express", ["BSP", "TATA", "KGP"], "SECR", 58, "10:00"),
    ("66671", "Chennai Katpadi MEMU (DEMO service)", "express", ["MAS", "KPD"], "SR", 60, "06:45"),
    ("66681", "Bengaluru Mysuru MEMU (DEMO service)", "express", ["SBC", "MYS"], "SWR", 62, "09:15"),
    ("66691", "Guwahati New Jalpaiguri DEMU (DEMO service)", "express", ["GHY", "NJP"], "NFR", 55, "05:30"),
    ("66701", "Bhubaneswar Khurda Road MEMU (DEMO service)", "express", ["BBS", "KUR"], "ECOR", 45, "07:00"),
]
