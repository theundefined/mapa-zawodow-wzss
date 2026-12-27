"""Testy na syntetycznym HTML o strukturze portalu; bez sieci."""

import csv
import json

import pytest

import fetch_competitions as fc


def row(date, name, club="TEST Klub", location="Strzelnica A, ul. Testowa 1"):
    return f"""
    <div class="grid sm:grid-cols-12">
      <div class="whitespace-nowrap">{date}</div>
      <strong class="competition-name">{name}</strong>
      <p class="uppercase">{club}</p>
      <p class="leading-4">{location}</p>
      <a href="https://example.org/regulamin/1">Regulamin</a>
      <div class="grid grid-cols-2"><p>Pistolet:
          Sportowa</p></div>
    </div>"""


def page(*rows):
    return f"<main><p class='text-2xl'>Styczeń</p>{''.join(rows)}</main>"


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "LOCATIONS_CSV_FILE", str(tmp_path / "locations.csv"))
    monkeypatch.setattr(
        fc, "COMPETITIONS_JSON_FILE", str(tmp_path / "competitions.json")
    )
    return tmp_path


def run_main(monkeypatch, html):
    monkeypatch.setattr(fc, "fetch_competitions_html", lambda: html)
    fc.main()


def calendar(files, name="test_klub"):
    raw = (files / "calendars" / f"{name}.ics").read_bytes()
    assert raw.endswith(b"END:VCALENDAR\r\n")
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    return raw.decode("utf-8").replace("\r\n ", "")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("10 sty 2026", ("20260110", "20260111")),
        ("27 - 28 lut 2026", ("20260227", "20260301")),
        ("31 gru 2026", ("20261231", "20270101")),
        ("27 lut - 1 mar 2026", ("20260227", "20260302")),
        ("31 gru - 2 sty 2027", ("20261231", "20270103")),
        ("31 gru 2026 - 2 sty 2027", ("20261231", "20270103")),
        ("31 lut 2026", None),
        ("wkrótce", None),
        ("", None),
    ],
)
def test_parse_date_range(text, expected):
    assert fc.parse_date_range_for_ics(text) == expected


def test_each_event_keeps_its_own_location(files, monkeypatch):
    run_main(
        monkeypatch,
        page(
            row("10 sty 2026", "Pierwsze", location="Strzelnica A"),
            row("11 sty 2026", "Drugie", location="Strzelnica B"),
        ),
    )
    events = calendar(files).split("BEGIN:VEVENT")[1:]
    assert "LOCATION:Strzelnica A" in events[0]
    assert "LOCATION:Strzelnica B" in events[1]


def test_text_is_escaped_and_folded(files, monkeypatch):
    run_main(
        monkeypatch,
        page(row("10 sty 2026", "Puchar; Ąćę, \\ " + "długa nazwa zawodów " * 6)),
    )
    ics = calendar(files)
    assert "SUMMARY:Puchar\\; Ąćę\\, \\\\ długa" in ics
    assert "LOCATION:Strzelnica A\\, ul. Testowa 1" in ics
    assert (
        "DESCRIPTION:Bronie: Pistolet: Sportowa\\nRegulamin: "
        "https://example.org/regulamin/1" in ics
    )


def test_whitespace_in_names_is_collapsed(files, monkeypatch):
    name = "Puchar\n\n          Prezesa     LOK"
    location = "Strzelnica  A,\n   ul. Testowa 1"
    run_main(monkeypatch, page(row("10 sty 2026", name, location=location)))
    ics = calendar(files)
    assert "SUMMARY:Puchar Prezesa LOK\r\n" in ics
    assert "LOCATION:Strzelnica A\\, ul. Testowa 1\r\n" in ics
    assert "UID:20260110-puchar_prezesa_lok@wzss.map\r\n" in ics
    data = json.loads((files / "competitions.json").read_text(encoding="utf-8"))
    assert data[0]["competitions"][0]["name"] == name


@pytest.mark.parametrize(
    "html", [None, "<html><body>Przerwa techniczna</body></html>", page()]
)
def test_empty_or_failed_source_keeps_previous_files(files, monkeypatch, html):
    (files / "competitions.json").write_text("[1]", encoding="utf-8")
    csv_text = "location_text,latitude,longitude,website\nStare,52.1,16.9,\n"
    (files / "locations.csv").write_text(csv_text, encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        run_main(monkeypatch, html)

    assert error.value.code
    assert (files / "competitions.json").read_text(encoding="utf-8") == "[1]"
    assert (files / "locations.csv").read_text(encoding="utf-8") == csv_text


def test_locations_csv_never_loses_coordinates(files, monkeypatch):
    (files / "locations.csv").write_text(
        "location_text,latitude,longitude,website\n"
        'Literówka,"52,4",16.9,\n'
        "Nieobecna w tym roku,52.5,16.5,https://example.org\n"
        "Strzelnica A ul. Testowa 1,52.1,16.9,\n",
        encoding="utf-8",
    )

    run_main(monkeypatch, page(row("10 sty 2026", "Zawody")))

    with open(files / "locations.csv", encoding="utf-8") as f:
        rows = {r["location_text"]: r for r in csv.DictReader(f)}
    assert rows["Nieobecna w tym roku"]["latitude"] == "52.5"
    assert rows["Literówka"]["latitude"] == "52,4"
    assert rows["Strzelnica A ul. Testowa 1"]["longitude"] == "16.9"
    data = json.loads((files / "competitions.json").read_text(encoding="utf-8"))
    assert data[0]["latitude"] == 52.1


def test_parsing_twice_does_not_accumulate():
    html = page(row("10 sty 2026", "Zawody"))
    fc.parse_competitions(html, {})
    result, _ = fc.parse_competitions(html, {})
    assert [len(v["competitions"]) for v in result.values()] == [1]
