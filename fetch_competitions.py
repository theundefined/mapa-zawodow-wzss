import requests
from bs4 import BeautifulSoup
import json
import re
import csv
import os
import sys
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Set, Tuple, Any, Optional

URL = "https://portal.wzss.pl/competitions/current"
LOCATIONS_CSV_FILE = "locations.csv"
COMPETITIONS_JSON_FILE = "competitions.json"
REQUEST_TIMEOUT = 60
MONTHS = {
    "sty": 1,
    "lut": 2,
    "mar": 3,
    "kwi": 4,
    "maj": 5,
    "cze": 6,
    "lip": 7,
    "sie": 8,
    "wrz": 9,
    "paź": 10,
    "lis": 11,
    "gru": 12,
}


def sanitize_location(text: str) -> str:
    """Removes commas and quotes from a string."""
    return re.sub(r'[",]', "", text).strip()


def load_locations_data() -> Dict[str, Dict[str, Any]]:
    """Loads location data from the CSV file."""
    if not os.path.exists(LOCATIONS_CSV_FILE):
        return {}

    locations = {}
    for name, row in read_locations_rows().items():
        coords = {}
        for key in ("latitude", "longitude"):
            value = row.get(key)
            try:
                coords[key] = float(value) if value and value != "None" else None
            except ValueError:
                print(f"Invalid {key} {value!r} for '{name}' in {LOCATIONS_CSV_FILE}")
                coords[key] = None
        locations[name] = {**coords, "website": row.get("website") or ""}
    return locations


def read_locations_rows() -> Dict[str, Dict[str, str]]:
    """Reads the CSV rows as they are, keyed by location text."""
    if not os.path.exists(LOCATIONS_CSV_FILE):
        return {}
    with open(LOCATIONS_CSV_FILE, "r", encoding="utf-8") as f:
        return {row["location_text"]: row for row in csv.DictReader(f)}


def fetch_competitions_html() -> Optional[str]:
    """Fetches the competitions HTML from the URL."""
    try:
        response = requests.get(URL, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.text
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data from {URL}: {e}")
        return None


def parse_competitions(
    html: str, locations_data: Dict[str, Dict[str, Any]]
) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Set[str]]:
    """Parses the HTML to extract competition data."""
    soup = BeautifulSoup(html, "html.parser")

    locations_competitions: Dict[Tuple[str, str], Dict[str, Any]] = {}
    all_locations: Set[str] = set()
    club_websites: Dict[str, str] = {}

    # First pass: collect all websites per club
    month_headers = soup.find_all("p", class_="text-2xl")
    for i, header in enumerate(month_headers):
        for sibling in header.find_next_siblings():
            if (
                sibling.name == "p"
                and "text-2xl" in sibling.get("class", [])
                and sibling != header
            ):
                break

            if "sm:grid-cols-12" in sibling.get("class", []):
                club_p = sibling.find("p", class_="uppercase")
                if not club_p:
                    continue
                club_name = club_p.contents[0].strip()

                regulation_a = None
                for a in sibling.find_all("a", href=True):
                    if "Regulamin" in a.get_text():
                        regulation_a = a
                        break

                if regulation_a:
                    try:
                        website = "/".join(regulation_a["href"].split("/")[:3])
                        if website and club_name not in club_websites:
                            club_websites[club_name] = website
                    except Exception:
                        pass

    # Second pass: build the competition structure
    for i, header in enumerate(month_headers):
        for sibling in header.find_next_siblings():
            if (
                sibling.name == "p"
                and "text-2xl" in sibling.get("class", [])
                and sibling != header
            ):
                break

            if "sm:grid-cols-12" in sibling.get("class", []):
                club_p = sibling.find("p", class_="uppercase")
                location_p = sibling.find("p", class_="leading-4")

                if not (club_p and location_p):
                    continue

                club_name = club_p.contents[0].strip()
                location_text = location_p.text.strip()
                sanitized_location = sanitize_location(location_text)
                all_locations.add(sanitized_location)

                website = club_websites.get(club_name, "")

                location_key = (club_name, sanitized_location)
                if location_key not in locations_competitions:
                    coords = locations_data.get(sanitized_location, {})

                    locations_competitions[location_key] = {
                        "club": club_name,
                        "location": location_text,
                        "latitude": coords.get("latitude"),
                        "longitude": coords.get("longitude"),
                        "website": website or coords.get("website", ""),
                        "competitions": [],
                    }

                # Update website if we found one (might have been empty from CSV)
                if website and not locations_competitions[location_key]["website"]:
                    locations_competitions[location_key]["website"] = website

                competition = {}
                date_div = sibling.find("div", class_="whitespace-nowrap")
                if date_div:
                    competition["date"] = date_div.text.strip()

                name_strong = sibling.find(class_="competition-name")
                if name_strong:
                    competition["name"] = name_strong.text.strip()

                regulation_a = None
                for a in sibling.find_all("a", href=True):
                    if "Regulamin" in a.get_text():
                        regulation_a = a
                        break

                if regulation_a:
                    competition["regulation_link"] = regulation_a["href"]

                weapon_types_div = sibling.find("div", class_="grid-cols-2")
                if weapon_types_div:
                    weapons = [p.text.strip() for p in weapon_types_div.find_all("p")]
                    competition["weapons"] = weapons

                if competition:
                    locations_competitions[location_key]["competitions"].append(
                        competition
                    )

    return locations_competitions, all_locations


def save_competitions_json(competitions: List[Dict[str, Any]]):
    """Saves the competition data to a JSON file."""
    with open(COMPETITIONS_JSON_FILE, "w", encoding="utf-8") as f:
        json.dump(competitions, f, ensure_ascii=False, indent=4)
    print(
        f"Successfully scraped {len(competitions)} locations and saved to {COMPETITIONS_JSON_FILE}"
    )


def update_locations_csv(
    all_locations: Set[str],
    locations_data: Dict[str, Dict[str, Any]],
    locations_competitions: Dict[Tuple[str, str], Dict[str, Any]],
):
    """Creates or updates the locations CSV file.

    Rows that are not in the current listing are kept, so hand-entered
    coordinates survive a club dropping off the portal for a while.
    """
    existing = read_locations_rows()
    names = sorted(all_locations | set(existing))
    with open(LOCATIONS_CSV_FILE, "w", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["location_text", "latitude", "longitude", "website"])
        for loc in names:
            row = existing.get(loc, {})
            website = ""
            for k, v in locations_competitions.items():
                if sanitize_location(v["location"]) == loc:
                    if v.get("website"):
                        website = v["website"]
                        break
            if not website:
                website = locations_data.get(loc, {}).get("website", "")

            writer.writerow(
                [loc, row.get("latitude", ""), row.get("longitude", ""), website]
            )
    print(
        f"{LOCATIONS_CSV_FILE} file updated with {len(names)} locations. Please fill in the missing coordinates."
    )


def main():
    """Main function to fetch, parse, and save competition data."""
    script_dir = os.path.dirname(os.path.realpath(__file__))
    global LOCATIONS_CSV_FILE
    global COMPETITIONS_JSON_FILE
    LOCATIONS_CSV_FILE = os.path.join(script_dir, LOCATIONS_CSV_FILE)
    COMPETITIONS_JSON_FILE = os.path.join(script_dir, COMPETITIONS_JSON_FILE)

    locations_data = load_locations_data()
    html = fetch_competitions_html()
    if not html:
        sys.exit("No data from the portal, keeping the previous files.")

    locations_competitions, all_locations = parse_competitions(html, locations_data)
    final_competitions = list(locations_competitions.values())

    # A maintenance page or a changed layout must not replace good data.
    if not any(
        comp.get("name") and parse_date_range_for_ics(comp.get("date", ""))
        for entry in final_competitions
        for comp in entry["competitions"]
    ):
        sys.exit("No competitions found in the page, keeping the previous files.")

    save_competitions_json(final_competitions)
    update_locations_csv(all_locations, locations_data, locations_competitions)
    save_calendars(final_competitions)


def generate_slug(text: str) -> str:
    """Generates a URL-safe slug from text."""
    # Transliterate Polish chars manually for simplicity if needed, or just let regex handle it
    # Ideally we'd use unidecode but let's stick to stdlib
    replacements = {
        "ą": "a",
        "ć": "c",
        "ę": "e",
        "ł": "l",
        "ń": "n",
        "ó": "o",
        "ś": "s",
        "ź": "z",
        "ż": "z",
        "Ą": "A",
        "Ć": "C",
        "Ę": "E",
        "Ł": "L",
        "Ń": "N",
        "Ó": "O",
        "Ś": "S",
        "Ź": "Z",
        "Ż": "Z",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)

    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def parse_date_range_for_ics(date_str: str) -> Optional[Tuple[str, str]]:
    """Parses a date or a date range into (DTSTART, exclusive DTEND) as YYYYMMDD.

    Handles '10 sty 2026', '27 - 28 lut 2026', '27 lut - 1 mar 2026' and
    ranges crossing a year ('31 gru - 2 sty 2027').
    """
    match = re.match(
        r"\s*(\d{1,2})(?:\s*([^\W\d_]+))?(?:\s+(\d{4}))?"
        r"(?:\s*[-–]\s*(\d{1,2})(?:\s*([^\W\d_]+))?(?:\s+(\d{4}))?)?",
        date_str,
    )
    if not match:
        return None
    day1, month1, year1, day2, month2, year2 = match.groups()

    start_month = MONTHS.get((month1 or month2 or "")[:3].lower())
    end_month = MONTHS.get((month2 or month1 or "")[:3].lower())
    if not start_month or not end_month:
        return None

    end_year = int(year2 or year1 or date.today().year)
    if year1:
        start_year = int(year1)
    else:
        # Only the end year is given: "31 gru - 2 sty 2027" starts in 2026.
        start_year = end_year - 1 if start_month > end_month else end_year

    try:
        start = date(start_year, start_month, int(day1))
        end = date(end_year, end_month, int(day2 or day1))
    except ValueError as e:
        print(f"Error parsing date '{date_str}': {e}")
        return None
    if end < start:
        return None

    return start.strftime("%Y%m%d"), (end + timedelta(days=1)).strftime("%Y%m%d")


def clean_text(text: str) -> str:
    """Collapses the newlines and runs of spaces the portal leaves in texts."""
    return re.sub(r"\s+", " ", text).strip()


def escape_ics(text: str) -> str:
    """Escapes a TEXT value (RFC 5545, 3.3.11)."""
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"\r\n|\r|\n", "\\\\n", text)


def fold_ics_line(line: str) -> str:
    """Folds a content line to at most 75 octets without splitting characters."""
    parts = []
    current, size = "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += char
        size += width
    parts.append(current)
    return "\r\n".join(parts)


def save_calendars(competitions_data: List[Dict[str, Any]]):
    """Generates and saves ICS files for each club."""
    calendars_dir = os.path.join(os.path.dirname(COMPETITIONS_JSON_FILE), "calendars")
    os.makedirs(calendars_dir, exist_ok=True)

    # Group by club
    clubs_data = {}
    for entry in competitions_data:
        club_name = entry["club"]
        if club_name not in clubs_data:
            clubs_data[club_name] = []
        # One club can hold competitions at several ranges, keep the location
        clubs_data[club_name].extend(
            (entry["location"], comp) for comp in entry["competitions"]
        )

    now_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    for club_name, events in clubs_data.items():
        slug = generate_slug(club_name)
        filepath = os.path.join(calendars_dir, f"{slug}.ics")

        ics_content = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//WZSS//Mapa Zawodow//PL",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{escape_ics(clean_text(club_name))} - Zawody",
            "REFRESH-INTERVAL;VALUE=DURATION:P1D",  # Suggest daily refresh
        ]

        for location, comp in events:
            if not comp.get("date") or not comp.get("name"):
                continue

            dates = parse_date_range_for_ics(comp["date"])
            if not dates:
                continue

            start_date, end_date = dates

            # Clean weapons text
            weapons_desc = ", ".join(
                [w.replace("\n", " ").strip() for w in comp.get("weapons", [])]
            )
            weapons_desc = re.sub(r"\s+", " ", weapons_desc)

            description = escape_ics(f"Bronie: {weapons_desc}")
            if comp.get("regulation_link"):
                description += "\\n" + escape_ics(
                    f"Regulamin: {comp['regulation_link']}"
                )

            uid = f"{start_date}-{generate_slug(comp['name'])}@wzss.map"

            ics_content.extend(
                [
                    "BEGIN:VEVENT",
                    f"DTSTART;VALUE=DATE:{start_date}",
                    f"DTEND;VALUE=DATE:{end_date}",
                    f"DTSTAMP:{now_str}",
                    f"UID:{uid}",
                    f"SUMMARY:{escape_ics(clean_text(comp['name']))}",
                    f"DESCRIPTION:{description}",
                    f"LOCATION:{escape_ics(clean_text(location))}",
                    "END:VEVENT",
                ]
            )

        ics_content.append("END:VCALENDAR")

        with open(filepath, "w", encoding="utf-8") as f:
            f.write("".join(fold_ics_line(x) + "\r\n" for x in ics_content))

    print(f"Generated {len(clubs_data)} ICS calendars in {calendars_dir}")


if __name__ == "__main__":
    main()
