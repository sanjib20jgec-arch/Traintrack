"""Seeded reference dataset (DEMO): 17 zones, divisions, ~80 major stations,
17 long-distance trains with stops/schedules, schematic route geometry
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
    "SR": ["Chennai", "Madurai", "Tiruchchirappalli", "Palghat", "Salem"],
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

    for number, name, category, stops, zone, avg_speed, start in TRAINS:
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
            conn.execute(
                "INSERT INTO train_stops(train_number, station_code, sequence,"
                " scheduled_arrival, scheduled_departure, distance_km) VALUES (?, ?, ?, ?, ?, ?)",
                (number, code, i + 1, _fmt(arr_dt) if arr_dt else None,
                 _fmt(dep_dt) if dep_dt else None, round(cum[i], 1)),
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
