import json
import urllib.request

ages = {}
# ESPN site API team IDs 1..30 cover all 30 NBA teams
for tid in range(1, 31):
    url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/roster"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for a in data.get("athletes", []):
            pid = str(a.get("id", ""))
            age = a.get("age")
            if pid and age is not None:
                ages[pid] = int(age)
            name = (a.get("fullName") or "").lower().strip()
            if name and age is not None:
                ages[name] = int(age)
    except Exception as e:
        print(f"team {tid} err:", e)

with open("ages.json", "w") as f:
    json.dump(ages, f)
print("Saved ages.json entries:", len(ages))

