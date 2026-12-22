#!/usr/bin/env python3
"""kerb-data/tools/fetch-weather.py — 레이스 주말 서킷 날씨를 MET Norway에서 받아 정적 파일로 올린다(안드로이드 앱용).

왜 이렇게 하나
  MET Norway Locationforecast는 상업적 용도까지 무료(CC BY 4.0)지만 약관상 모바일 앱이 API를 직접 부르지 말고
  중간 서버(프록시)를 쓰라고 한다. 별도 서버 대신 이 저장소의 GitHub Actions가 서킷당 한 번 받아
  weather/{trackId}.json 으로 커밋하고, 앱은 GitHub Pages의 이 파일만 읽는다.
  → 요청 수는 사용자 수와 상관없이 "진행 중인 서킷 1곳 × 약 30분에 1번"이고, 사용자 IP·위치는 MET에 가지 않는다.

약관 지키기
  - User-Agent: 앱 이름 + 연락처(공개 지원 주소).
  - Expires 헤더 시각 전에는 다시 요청하지 않는다(파일에 expires를 저장해 두고 확인).
  - If-Modified-Since로 바뀌지 않은 데이터는 다시 받지 않는다(304).
  - 좌표는 소수 4자리로 자른다.
  - 화면에는 출처 표기(MET Norway, CC BY 4.0)를 둔다 — 파일의 attribution 필드.

대상: Jolpica 일정에서 "첫 세션 시작 2일 전 ~ 결승 시작 4시간 뒤" 안에 있는 라운드(보통 1곳).
쓰는 값: 시간별(앞으로 48시간) 기온(°C)·날씨 기호(symbol_code)·1시간 강수량(mm). MET 전 세계 예보에는 강수 확률이 없다.

사용
  fetch-weather.py                     # 자동 모드(워크플로)
  fetch-weather.py --track monza --force --root /tmp/x   # 시간 조건 무시하고 한 서킷 받기(확인용)
  --now <ISO UTC>(테스트용)
종료 코드: 0 성공·할 일 없음, 3 일시적 네트워크 오류(다음 실행에서 재시도)
"""
import argparse, datetime as dt, email.utils, json, os, sys, time, urllib.error, urllib.request

JOLPICA = "https://api.jolpi.ca/ergast/f1"
MET = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
UA_MET = "KERB/1.0 kerbformula@gmail.com"   # MET 약관: 앱 이름 + 연락처
UA_JOLPICA = "kerb-data-weather/1.0 (+https://github.com/wendell1265-ctrl/kerb-data)"
HOURS = 48
ATTRIBUTION = {
    "text": "Weather data: MET Norway (CC BY 4.0)",
    "url": "https://api.met.no/",
    "license": "https://creativecommons.org/licenses/by/4.0/",
}


class NetworkFail(Exception):
    pass


def http(url, ua, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "identity", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, dict(e.headers), b""
        if e.code in (408, 429) or e.code >= 500:
            raise NetworkFail(f"{url}: HTTP {e.code}")
        raise
    except (urllib.error.URLError, TimeoutError) as e:
        raise NetworkFail(f"{url}: {e}")


def iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def at(date, time_):
    return iso(f"{date}T{time_ or '00:00:00Z'}")


def schedule(year):
    _, _, body = http(f"{JOLPICA}/{year}.json", UA_JOLPICA)
    return json.loads(body)["MRData"]["RaceTable"]["Races"]


def active_rounds(races, now):
    """첫 세션 2일 전 ~ 결승 시작 4시간 뒤 안의 라운드."""
    out = []
    for r in races:
        race = at(r["date"], r.get("time"))
        starts = [race] + [at(v["date"], v.get("time")) for k, v in r.items()
                           if isinstance(v, dict) and "date" in v and k not in ("Circuit",)]
        if min(starts) - dt.timedelta(days=2) <= now <= race + dt.timedelta(hours=4):
            out.append(r)
    return out


def slim(met_json, now):
    """시간별 앞으로 48시간: time, temp, symbol, precip(mm)."""
    hours = []
    for t in met_json["properties"]["timeseries"]:
        when = iso(t["time"])
        if when < now.replace(minute=0, second=0, microsecond=0) or len(hours) >= HOURS:
            continue
        d = t["data"]
        n1 = d.get("next_1_hours")
        if not n1:                       # 먼 미래는 6시간 단위만 있다 — 시간별이 끊기면 멈춘다
            break
        hours.append({
            "time": t["time"],
            "temp": d["instant"]["details"].get("air_temperature"),
            "symbol": n1["summary"]["symbol_code"],
            "precip": n1["details"].get("precipitation_amount", 0.0),
        })
    return hours


def fetch_track(root, track_id, lat, lon, now, force=False):
    path = os.path.join(root, "weather", f"{track_id}.json")
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        if not force and old.get("expires") and now < iso(old["expires"]):
            print(f"{track_id}: Expires({old['expires']}) 전이라 건너뜀")
            return False
    lat4, lon4 = f"{float(lat):.4f}", f"{float(lon):.4f}"
    headers = {}
    if old and old.get("lastModified"):
        headers["If-Modified-Since"] = old["lastModified"]
    status, h, body = http(f"{MET}?lat={lat4}&lon={lon4}", UA_MET, headers)
    expires = h.get("Expires")
    expires_iso = email.utils.parsedate_to_datetime(expires).astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z") if expires else None
    if status == 304:
        old["expires"] = expires_iso or old.get("expires")
        data = old
        print(f"{track_id}: 304 바뀐 것 없음")
    else:
        met = json.loads(body)
        data = {
            "trackId": track_id,
            "lat": float(lat4), "lon": float(lon4),
            "updatedAt": met["properties"]["meta"]["updated_at"],
            "lastModified": h.get("Last-Modified"),
            "expires": expires_iso,
            "units": {"temp": "celsius", "precip": "mm"},
            "attribution": ATTRIBUTION,
            "hours": slim(met, now),
        }
        print(f"{track_id}: {len(data['hours'])}시간, 예보 {data['updatedAt']}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    if old is not None and json.dumps(old, sort_keys=True) == json.dumps(data, sort_keys=True):
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--now")
    ap.add_argument("--track")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    now = iso(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    with open(os.path.join(a.root, "circuit-map.json"), encoding="utf-8") as f:
        cmap = json.load(f)["circuits"]
    try:
        races = []
        for year in (now.year - 1, now.year, now.year + 1):   # 연말·연초 경계(12월 최종전, 3월 개막) 모두 대비
            races += schedule(year)
            time.sleep(0.4)
        targets = races if a.track else active_rounds(races, now)
        changed = False
        for r in targets:
            c = r["Circuit"]
            track_id = cmap.get(c["circuitId"])
            if not track_id or (a.track and track_id != a.track):
                continue
            loc = c["Location"]
            changed |= fetch_track(a.root, track_id, loc["lat"], loc["long"], now, a.force)
            if a.track:
                break
        if not targets:
            print("진행 중인 레이스 주말 없음")
        print("changed" if changed else "unchanged")
        return 0
    except NetworkFail as e:
        print(f"::warning::{e}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
