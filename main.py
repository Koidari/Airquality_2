import calendar
import io
import os
from urllib.parse import quote
import pandas as pd
import psycopg2
import requests
from dotenv import load_dotenv
load_dotenv()

# 1. Noudetaan bbox-koordinaatit kaupungille
def get_bbox(city):
    osm_url = f"https://nominatim.openstreetmap.org/search?q={quote(city)}&format=json"
    headers = {'User-Agent': 'OpenAQCityBBox'}

    response = requests.get(osm_url, headers=headers).json()

    if not response:
        return None

    osm_bbox = response[0]['boundingbox']
    min_lat, max_lat, min_lon, max_lon = osm_bbox
    openaq_bbox = f"{min_lon},{min_lat},{max_lon},{max_lat}"

    return openaq_bbox

API_KEY = os.getenv("API_KEY")

# 2. Noudetaan kaupungin mittauskohteet (locations)
def get_openaq_locations_by_bbox(_bbox):
    response = requests.get(
        f'https://api.openaq.org/v3/locations?limit=1000&page=1&order_by=id&sort_order=asc&bbox={_bbox}',
        headers={'X-API-Key': API_KEY})
    _locations = []

    if response.status_code == 200:
        _locations = response.json()['results']

    return _locations

# 3. Noudetaan kuukauden mittaustulokset ja yhdistetään ne yhdeksi csv tiedostoksi (saatava data on päiväkohtainen)
def download_month_file_by_location(location_id, year, month):
    # Haetaan kuukauden päivien lukumäärä ([0] = viikonpäivän numero [1]=päivien lkm)
    days_in_month = calendar.monthrange(year, month)[1]
    # Luodaan lista, johon tallennetaan päivittäiset tiedot
    all_data = []

    for day in range(1, days_in_month +1):
        date_str = f"{year}{month:02d}{day:02d}"
        base_url = "https://openaq-data-archive.s3.amazonaws.com"
        key = f"records/csv.gz/locationid={location_id}/year={year}/month={month:02d}/location-{location_id}-{date_str}.csv.gz"
        full_url = f"{base_url}/{key}"
        response = requests.get(full_url)

        if response.status_code == 200:
            df = pd.read_csv(io.BytesIO(response.content), compression='gzip')
            all_data.append(df)
        else:
            # Jos dataa ei löydy joltain päivältä ilmoitetaan siitä
            print(f"Error, no data on the day {response.status_code}")

    if all_data:
        combined_df = pd.concat(all_data)
        filename = f"{location_id}--{year}-{month:02d}.csv"
        combined_df.to_csv(filename, index=False)
    else:
        print("No data found")

#  4. Noudetaan maat lista
def fetch_countries():

    response = requests.get(
        f'https://api.openaq.org/v3/countries?order_by=id&sort_order=asc&limit=100&page=1',
        headers={'X-API-Key': API_KEY})

    if response.status_code == 200:
        countries = response.json()["results"]
        return countries
    else:
        print(f"Error (status {response.status_code})")
        return []
# 5. Tallennetaan  maat csv:lle
def save_countries_to_csv(countries, filename="countries.csv"):
    if not countries:
        print("No data found")
        return

    df = pd.DataFrame(countries)[["id", "name"]]
    df.to_csv(filename, index=False)
    print(f"CSV saved: {filename}")

# 6.Noudetaan parametrit lista
def fetch_parameters():
    response = requests.get(
        f'https://api.openaq.org/v3/parameters?order_by=id&sort_order=asc&limit=100&page=1',
        headers={'X-API-Key': API_KEY})

    if response.status_code == 200:
        parameters = response.json()["results"]
        return parameters
    else:
        print(f"Error (status {response.status_code})")
        return []
# 7. Tallennetaan parametrit csv:lle
def save_parameters_to_csv(parameters, filename="parameters.csv"):
    if not parameters:
        print("No data found")
        return

    df = pd.DataFrame(parameters)[["id", "name", "units"]]
    df.to_csv(filename, index=False)
    print(f"CSV saved: {filename}")

# 8. Tallennetaan mittauskohteet csv:lle
def save_locations_to_csv(locations, filename="locations.csv"):
    if not locations:
        print("No data found")
        return

    df = pd.DataFrame(locations)
    df.to_csv(filename, index=False)
    print(f"Saved: {filename}")

# 9. Viedään maat tietokantaan
def _populate_countries():
    df = pd.read_csv("countries.csv")
    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD'),) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM measurements")
            cur.execute("DELETE FROM sensors")
            cur.execute("DELETE FROM locations")
            cur.execute("DELETE FROM cities")
            cur.execute("DELETE FROM countries")
            conn.commit()

            _query = 'INSERT INTO countries(id, country_name) VALUES (%s, %s)'
            for _, row in df.iterrows():
                cur.execute(_query, (row["id"], row["name"]))
            conn.commit()
            print("Countries ladattu CSV:stä tietokantaan")

# 10. Viedään kaupungit tietokantaan (tässä tapauksessa vain yksi -> Helsinki, joka kovakoodattuna)
def _populate_cities():
    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD') ) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM cities")
            conn.commit()

            _query = 'INSERT INTO cities(id, country_id,  city_name) VALUES (%s, %s, %s)'
            cur.execute(_query, (1, 55, 'Helsinki'))
            conn.commit()

# 11. Viedään mittauskohteet (locations) tietokantaan
def _populate_locations():
    df = pd.read_csv("locations.csv")
    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD') ) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM locations")
            conn.commit()

            # Haetaan cities taulukosta Helsingin id:n
            cur.execute("SELECT id FROM cities WHERE city_name = %s", ("Helsinki",))
            city_id = cur.fetchone()[0]

            _query = 'INSERT INTO locations(id, name, city_id) VALUES (%s, %s, %s)'
            for _, row in df.iterrows():
                cur.execute(_query, (row["id"], row["name"], city_id))
            conn.commit()
            print("Locations ladattu CSV:stä tietokantaan")

# 12. Noudetaan anturit
def fetch_sensors():
    response = requests.get(
        f'https://api.openaq.org/v3/locations/4529/sensors',
        headers={'X-API-Key': API_KEY})

    if response.status_code == 200:
        sensors = response.json()["results"]
        return sensors
    else:
        print(f"Error (status {response.status_code})")
        return []
# 13. Tallennetaan sensorit csv:lle
def save_sensors_to_csv(sensors, filename="sensors.csv"):
    if not sensors:
        print("No data found")
        return

    df = pd.DataFrame(sensors)[["id", "name"]]
    df.to_csv(filename, index=False)
    print(f"CSV tallennettu: {filename}")

# 14. Viedään sensorit tietokantaan
def _populate_sensors():
    df = pd.read_csv("sensors.csv")
    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD') ) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sensors")
            conn.commit()

            _query = 'INSERT INTO sensors(id, name, location_id) VALUES (%s, %s, %s)'
            for _, row in df.iterrows():
                cur.execute(_query, (row["id"], row["name"], 4529))
            conn.commit()


# 15. Viedään parametrit tietokantaan
def _populate_parameters():
    df = pd.read_csv("parameters.csv")
    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD') ) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM parameters")
            conn.commit()

            _query = 'INSERT INTO parameters(id, name, units) VALUES (%s, %s, %s)'
            for _, row in df.iterrows():
                cur.execute(_query, (row["id"], row["name"], row["units"]))
            conn.commit()
            print("Countries ladattu CSV:stä tietokantaan")

# 16. Viedään mittaustulokset tietokantaan
def _populate_measurements():
    # Luetaan sekä mittaustaulu, että parameters taulu josta saadaan nimi ja yksikkö

    df = pd.read_csv("4529--2023-07.csv")
    parameters = pd.read_csv("parameters.csv")

    # Parameters taulussa oli samalla nimellä kaksi yksikköä, tämä takia myös units otetaan mukaan
    # Luodaan sanakirja, jossa id numero, nimi ja units yhdistyvät
    parameter_dict = {}
    for _, row in parameters.iterrows():
        key = (row["name"], row["units"])
        value = row["id"]
        parameter_dict[key] = value

    with psycopg2.connect(dbname=os.getenv('DB'), user=os.getenv('DB_USER'),password=os.getenv('DB_PWD') ) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM measurements")
            conn.commit()

            _query = 'INSERT INTO measurements(value, measure_date_and_time, sensor_id, parameter_id) VALUES (%s, %s, %s, %s)'
            for _, row in df.iterrows():
                key = (row["parameter"], row["units"])
                par_id = parameter_dict[key]
                cur.execute(_query, (row["value"], row["datetime"], row["sensors_id"], par_id))
            conn.commit()
        print("Mittaukset CSV:stä ladattu tietokantaan.")

def run():
    # ikiluuppi pyörii koko ajan, jos ei käyttäjä katkaise suoritusta valitsemalla 0
    while True:
        _choice = input(
            "Valitse, mitä haluat tehdä:  "
            "\n(0: Lopeta "
            "\n1: Hae koordinaatit"
            "\n2: Hae mittauspisteet "
            "\n3: Hae mitaustulokset ja muuta csv tiedostoksi"
            "\n4: Hae maat"
            "\n5: Tallenna maat csv tiedostoon"
            "\n6: Hae parametrit"
            "\n7: Tallenna parametrit csv tiedostoon"
            "\n8: Tallenna lokaatiot csv tiedostoon"
            "\n9: Vie maat tietokantaan"
            "\n10: Vie kaupungit tietokantaan"
            "\n11: Vie lokaatiot tietokantaan"
            "\n12: Hae sensorit"
            "\n13: Tallenna sensorit csv tiedostoon"
            "\n14: Vie sensorit tietokantaan"
            "\n15: Vie parametrit tietokantaan"
            "\n16: Vie mittausdata tietokantaan)"
        )

        # Jos käyttäjä valitsee 0, ohjelman suoritus lopetetaan
        if _choice == "0":
            break
        elif _choice == "1":
            get_bbox("Helsinki")
        elif _choice == "2":
            bbox = get_bbox("Helsinki")
            get_openaq_locations_by_bbox(bbox)
        elif _choice == "3":
            download_month_file_by_location(4529, 2023,7)
        elif _choice == "4":
            fetch_countries()
        elif _choice == "5":
            countries = fetch_countries()
            save_countries_to_csv(countries)
        elif _choice == "6":
            fetch_parameters()
        elif _choice == "7":
            parameters = fetch_parameters()
            save_parameters_to_csv(parameters)
        elif _choice == "8":
            bbox = get_bbox("Helsinki")
            locations = get_openaq_locations_by_bbox(bbox)
            save_locations_to_csv(locations)
        elif _choice == "9":
            _populate_countries()
        elif _choice == "10":
            _populate_cities()
        elif _choice == "11":
            _populate_locations()
        elif _choice == "12":
            fetch_sensors()
        elif _choice == "13":
            sensors = fetch_sensors()
            save_sensors_to_csv(sensors)
        elif _choice == "14":
            _populate_sensors()
        elif _choice == "15":
            _populate_parameters()
        elif _choice == "16":
            _populate_measurements()

if __name__ == "__main__":
    run()



