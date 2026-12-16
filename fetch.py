#!/usr/bin/env python3
"""وسيط نتائج «عرضية»: يجلب مباريات اليوم من API-Football، والترتيب
والمباريات القادمة من ESPN العام (دون مفتاح)، ويكتب data.json بصيغة
قالب Blogger. ترتيب API-Football بالخطة المجانية محجوب للموسم الحالي
ومبارياته القادمة فارغة (يحجب تواريخ المستقبل غالباً)، لذا الترتيب
والمباريات القادمة من ESPN لثماني بطولات، ويبقى API-Football محاولة
لترتيب الإماراتي والقطري فقط.

- المفتاح من متغير البيئة API_FOOTBALL_KEY فقط، ولا يُكتب في أي ملف.
- مكتبة Python القياسية فقط.
- ميزانية الخطة المجانية 100 طلب/يوم: طلب واحد لمباريات اليوم في كل
  تشغيل (الجدولة كل 10 دقائق في ساعات المباريات)، والترتيب مرة واحدة
  يومياً (طلبا API-Football للإماراتي والقطري فقط)، والمباريات القادمة
  من ESPN دون حصة مرة واحدة يومياً، فيبقى مجموع API-Football ضمن
  ~68 طلباً في اليوم المزدحم.
- عند الفشل لا يُكتب فوق data.json الجيد؛ يبقى آخر ملف ناجح كما هو.

وضع تجريبي دون شبكة ودون مفتاح:  ARDIYA_DEMO=1 python3 fetch.py
"""
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

API_BASE = "https://v3.football.api-sports.io"
ESPN_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/soccer"

# أكواد ESPN للترتيب (مختبَرة 200)؛ الإماراتي والقطري بلا كود معروف
# (uae.1 وqat.1 أعادا 400) فيبقيان على محاولة API-Football.
ESPN_CODES = {
    "saudi": "ksa.1", "premier-league": "eng.1", "la-liga": "esp.1",
    "champions-league": "uefa.champions", "mls": "usa.1",
    "serie-a": "ita.1", "bundesliga": "ger.1", "ligue-1": "fra.1",
}
RIYADH = ZoneInfo("Asia/Riyadh")
OUTPUT = os.environ.get("ARDIYA_OUTPUT", "data.json")

# البطولات العشر: (مفتاح القالب، الاسم العربي، الاسم الإنجليزي، رقم API-Football)
# ⚠️ رقما الإماراتي (301) والقطري (305) قيم شائعة تحتاج تأكيداً من لوحة
# API-Football أو نقطة نهاية /leagues قبل أول تشغيل حقيقي؛ بقية الأرقام معروفة.
LEAGUES = [
    ("saudi", "الدوري السعودي", "Saudi Pro League", 307),
    ("uae", "الدوري الإماراتي", "UAE Pro League", 301),   # يحتاج تأكيداً
    ("qatar", "الدوري القطري", "Qatar Stars League", 305),  # يحتاج تأكيداً
    ("premier-league", "الدوري الإنجليزي", "Premier League", 39),
    ("champions-league", "دوري أبطال أوروبا", "UEFA Champions League", 2),
    ("la-liga", "الدوري الإسباني", "La Liga", 140),
    ("serie-a", "الدوري الإيطالي", "Serie A", 135),
    ("bundesliga", "الدوري الألماني", "Bundesliga", 78),
    ("ligue-1", "الدوري الفرنسي", "Ligue 1", 61),
    ("mls", "الدوري الأمريكي", "MLS", 253),
]
BY_ID = {lid: (key, ar, en) for key, ar, en, lid in LEAGUES}
ORDER = {key: i for i, (key, *_rest) in enumerate(LEAGUES)}

STATUS_AR = {
    "TBD": "لم تبدأ", "NS": "لم تبدأ",
    "1H": "جارية", "HT": "استراحة", "2H": "جارية", "ET": "جارية",
    "BT": "استراحة", "P": "ركلات ترجيح", "LIVE": "جارية", "INT": "متوقفة مؤقتاً",
    "FT": "انتهت", "AET": "انتهت", "PEN": "انتهت",
    "PST": "مؤجلة", "CANC": "ملغاة", "ABD": "موقوفة", "SUSP": "موقوفة",
    "AWD": "انتهت", "WO": "انتهت",
}

# أسماء الأيام بالعربية بترتيب weekday() (الاثنين=0 ... الأحد=6).
WEEKDAY_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس",
              "الجمعة", "السبت", "الأحد"]

# أيام المباريات القادمة بعد اليوم؛ طلب واحد لكل يوم مرة يومياً.
UPCOMING_DAYS = 7

# قاموس أسماء عربية يُبنى تدريجياً؛ غياب الترجمة يُبقي الاسم الإنجليزي.
TEAM_AR = {
    "Al Hilal": "الهلال", "Al Nassr": "النصر", "Al Ittihad": "الاتحاد",
    "Al Ahli": "الأهلي", "Al Shabab": "الشباب", "Al Ettifaq": "الاتفاق",
    "Al Taawoun": "التعاون", "Al Fateh": "الفتح", "Al Fayha": "الفيحاء",
    "Al Khaleej": "الخليج", "Al Riyadh": "الرياض", "Al Okhdood": "الأخدود",
    "Al Qadsiah": "القادسية", "Al Kholood": "الخلود", "Al Najma": "النجمة",
    "Al Hazem": "الحزم", "Damac": "ضمك", "Neom": "نيوم",
    "Arsenal": "أرسنال", "Liverpool": "ليفربول", "Manchester City": "مانشستر سيتي",
    "Manchester United": "مانشستر يونايتد", "Chelsea": "تشيلسي",
    "Tottenham": "توتنهام", "Tottenham Hotspur": "توتنهام",
    "Real Madrid": "ريال مدريد", "Barcelona": "برشلونة",
    "Atletico Madrid": "أتلتيكو مدريد", "Bayern Munich": "بايرن ميونخ",
    "Paris Saint Germain": "باريس سان جيرمان",
    "Paris Saint-Germain": "باريس سان جيرمان", "Inter": "إنتر",
    "Internazionale": "إنتر", "Atlético Madrid": "أتلتيكو مدريد",
    "AC Milan": "ميلان", "Juventus": "يوفنتوس", "Napoli": "نابولي",
}


def season_for(league_key, today):
    """الموسم تلقائياً: MLS بسنة تقويمية، والبقية تبدأ في الصيف."""
    if league_key == "mls":
        return today.year
    return today.year if today.month >= 7 else today.year - 1


class Api:
    def __init__(self, key):
        self.key = key
        self.requests = 0
        self.remaining = None

    def get(self, path):
        req = urllib.request.Request(
            API_BASE + path,
            headers={"x-apisports-key": self.key, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            self.requests += 1
            rem = resp.headers.get("x-ratelimit-requests-remaining")
            if rem is not None:
                try:
                    self.remaining = int(rem)
                except ValueError:
                    pass
            payload = json.loads(resp.read().decode("utf-8"))
        errors = payload.get("errors")
        if errors:
            raise RuntimeError(f"API errors for {path}: {errors}")
        return payload.get("response") or []


def team_name(name):
    return TEAM_AR.get(name, name)


def parse_matches(fixtures, by_date=False):
    matches = []
    for item in fixtures:
        league_id = (item.get("league") or {}).get("id")
        if league_id not in BY_ID:
            continue
        key, ar, en = BY_ID[league_id]
        fixture = item.get("fixture") or {}
        status = (fixture.get("status") or {})
        short = status.get("short") or "NS"
        kickoff = datetime.fromisoformat(
            (fixture.get("date") or "").replace("Z", "+00:00")
        ).astimezone(RIYADH)
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        match = {
            "league": key,
            "leagueAr": ar,
            "leagueEn": en,
            "home": team_name((teams.get("home") or {}).get("name") or ""),
            "away": team_name((teams.get("away") or {}).get("name") or ""),
            "status": STATUS_AR.get(short, "لم تبدأ"),
            "date": kickoff.strftime("%Y-%m-%d"),
            "time": kickoff.strftime("%H:%M"),
            "dayAr": WEEKDAY_AR[kickoff.weekday()],
        }
        if short in ("1H", "2H", "ET", "LIVE") and status.get("elapsed"):
            match["status"] = f"جارية {status['elapsed']}'"
        if goals.get("home") is not None and goals.get("away") is not None:
            match["homeScore"] = goals["home"]
            match["awayScore"] = goals["away"]
        matches.append(match)
    if by_date:  # المباريات القادمة: بالتاريخ ثم الوقت ثم ترتيب البطولة
        matches.sort(key=lambda m: (m["date"], m["time"], ORDER[m["league"]]))
    else:  # مباريات اليوم: بترتيب البطولة ثم الوقت
        matches.sort(key=lambda m: (ORDER[m["league"]], m["time"]))
    return matches


def parse_standings(response, key, ar, en):
    if not response:
        return None
    groups = ((response[0].get("league") or {}).get("standings")) or []
    rows = []
    for group in groups:  # MLS مؤتمران؛ بقية البطولات مجموعة واحدة
        for row in group:
            stats = row.get("all") or {}
            rows.append({
                "pos": row.get("rank"),
                "team": team_name((row.get("team") or {}).get("name") or ""),
                "played": stats.get("played"),
                "won": stats.get("win"),
                "drawn": stats.get("draw"),
                "lost": stats.get("lose"),
                "points": row.get("points"),
            })
    if not rows:
        return None
    return {"league": key, "leagueAr": ar, "leagueEn": en, "rows": rows}


def parse_espn_standings(payload, key, ar, en):
    """بنية ESPN: children[].standings.entries[] مع stats قائمة name/value.
    تُدمج المجموعات (مؤتمرا MLS مثلاً) في جدول واحد."""
    rows = []
    for child in (payload or {}).get("children") or []:
        entries = ((child.get("standings") or {}).get("entries")) or []
        for entry in entries:
            stats = {st.get("name"): st.get("value")
                     for st in entry.get("stats") or []}
            def num(name):
                v = stats.get(name)
                return int(v) if isinstance(v, (int, float)) else None
            rows.append({
                "pos": num("rank"),
                "team": team_name((entry.get("team") or {})
                                  .get("displayName") or ""),
                "played": num("gamesPlayed"),
                "won": num("wins"),
                "drawn": num("ties"),
                "lost": num("losses"),
                "points": num("points"),
            })
    rows = [r for r in rows if r["team"]]
    if not rows:
        return None
    rows.sort(key=lambda r: (r["pos"] is None, r["pos"] or 0))
    return {"league": key, "leagueAr": ar, "leagueEn": en, "rows": rows}


def fetch_espn_standings(key, ar, en):
    req = urllib.request.Request(
        f"{ESPN_BASE}/{ESPN_CODES[key]}/standings",
        headers={"Accept": "application/json",
                 "User-Agent": "ardiya-results/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_espn_standings(payload, key, ar, en)


def load_existing():
    try:
        with open(OUTPUT, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def standings_due(existing, today_str):
    """الترتيب مرة يومياً: إن غاب أو كان من يوم سابق بتوقيت الرياض."""
    if os.environ.get("ARDIYA_FORCE_STANDINGS") == "1":
        return True
    if not existing or not existing.get("standings"):
        return True
    stamp = existing.get("standings_date")
    return stamp != today_str


def upcoming_due(existing, today_str):
    """المباريات القادمة مرة يومياً: إن غابت أو كان جلبها من يوم سابق."""
    if os.environ.get("ARDIYA_FORCE_UPCOMING") == "1":
        return True
    if not existing or "upcoming" not in existing:
        return True
    return existing.get("upcoming_date") != today_str


def prune_upcoming(upcoming, today_str):
    """إبقاء المباريات بعد اليوم فقط (تُحذف ما صارت اليوم أو مضت)."""
    return [m for m in upcoming or []
            if isinstance(m, dict) and m.get("date", "") > today_str]


ESPN_STATUS_AR = {
    "STATUS_SCHEDULED": "لم تبدأ", "STATUS_POSTPONED": "مؤجلة",
    "STATUS_CANCELED": "ملغاة", "STATUS_CANCELLED": "ملغاة",
    "STATUS_DELAYED": "مؤجلة", "STATUS_SUSPENDED": "موقوفة",
}


def parse_espn_upcoming(payload, key, ar, en, today):
    """أحداث ESPN scoreboard إلى صيغة upcoming، مصفّاة لما بعد اليوم
    بتوقيت الرياض وحتى +7 أيام. يعيد قائمة (معرف الحدث، مباراة)."""
    out = []
    last_day = today + timedelta(days=UPCOMING_DAYS)
    for event in (payload or {}).get("events") or []:
        try:
            kickoff = datetime.fromisoformat(
                (event.get("date") or "").replace("Z", "+00:00")
            ).astimezone(RIYADH)
        except ValueError:
            continue
        if not (today < kickoff.date() <= last_day):
            continue
        comp = ((event.get("competitions") or [{}])[0]) or {}
        home = away = ""
        for side in comp.get("competitors") or []:
            name = (side.get("team") or {}).get("displayName") or ""
            if side.get("homeAway") == "home":
                home = name
            elif side.get("homeAway") == "away":
                away = name
        if not home or not away:
            continue
        status_name = (((event.get("status") or {}).get("type") or {})
                       .get("name") or "")
        out.append((event.get("id"), {
            "league": key,
            "leagueAr": ar,
            "leagueEn": en,
            "home": team_name(home),
            "away": team_name(away),
            "status": ESPN_STATUS_AR.get(status_name, "لم تبدأ"),
            "date": kickoff.strftime("%Y-%m-%d"),
            "time": kickoff.strftime("%H:%M"),
            "dayAr": WEEKDAY_AR[kickoff.weekday()],
        }))
    return out


def fetch_upcoming(today):
    """مباريات الغد حتى +7 أيام من ESPN العام دون مفتاح، للبطولات
    الثماني ذات الأكواد. نطاق dates=YYYYMMDD-YYYYMMDD يعيد 400 في
    كرة القدم، لذا يُستعلم عن كل يوم على حدة (من اليوم لالتقاط ما يقع
    غداً بتوقيت الرياض) وتُصفّى النتائج وتُزال المكررات بمعرف الحدث.
    يُرفع استثناء عند فشل أي طلب ليبقى القديم كما هو."""
    seen = {}
    for key, ar, en, _lid in LEAGUES:
        code = ESPN_CODES.get(key)
        if not code:
            continue
        for offset in range(0, UPCOMING_DAYS + 1):
            day = (today + timedelta(days=offset)).strftime("%Y%m%d")
            req = urllib.request.Request(
                f"{ESPN_SCOREBOARD}/{code}/scoreboard?dates={day}",
                headers={"Accept": "application/json",
                         "User-Agent": "ardiya-results/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            for event_id, match in parse_espn_upcoming(
                    payload, key, ar, en, today):
                seen[event_id or (key, match["date"], match["time"],
                                  match["home"], match["away"])] = match
    upcoming = list(seen.values())
    upcoming.sort(key=lambda m: (m["date"], m["time"], ORDER[m["league"]]))
    return upcoming


def validate(data):
    assert isinstance(data["matches"], list)
    assert isinstance(data["standings"], list)
    assert isinstance(data["upcoming"], list)
    for m in data["matches"] + data["upcoming"]:
        assert m["league"] in ORDER and m["home"] and m["away"]
        assert len(m["date"]) == 10 and len(m["time"]) == 5
    for s in data["standings"]:
        assert s["league"] in ORDER and s["rows"]


def write_atomic(data):
    directory = os.path.dirname(os.path.abspath(OUTPUT))
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, OUTPUT)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def demo_payloads(today_str):
    today = datetime.strptime(today_str, "%Y-%m-%d").date()
    tomorrow = (today + timedelta(days=1)).isoformat()
    in_three = (today + timedelta(days=3)).isoformat()
    fixtures = [
        {"league": {"id": 307},
         "fixture": {"date": f"{today_str}T17:00:00+00:00",
                     "status": {"short": "FT", "elapsed": 90}},
         "teams": {"home": {"name": "Al Hilal"}, "away": {"name": "Al Nassr"}},
         "goals": {"home": 2, "away": 1}},
        {"league": {"id": 39},
         "fixture": {"date": f"{today_str}T20:00:00+00:00",
                     "status": {"short": "NS", "elapsed": None}},
         "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Liverpool"}},
         "goals": {"home": None, "away": None}},
        {"league": {"id": 999},  # بطولة خارج العشر: يجب أن تُصفّى
         "fixture": {"date": f"{today_str}T18:00:00+00:00",
                     "status": {"short": "NS", "elapsed": None}},
         "teams": {"home": {"name": "X"}, "away": {"name": "Y"}},
         "goals": {"home": None, "away": None}},
    ]

    upcoming_fixtures = [
        {"league": {"id": 140},
         "fixture": {"date": f"{tomorrow}T20:00:00+00:00",
                     "status": {"short": "NS", "elapsed": None}},
         "teams": {"home": {"name": "Real Madrid"},
                   "away": {"name": "Barcelona"}},
         "goals": {"home": None, "away": None}},
        {"league": {"id": 307},
         "fixture": {"date": f"{in_three}T17:30:00+00:00",
                     "status": {"short": "NS", "elapsed": None}},
         "teams": {"home": {"name": "Al Ittihad"},
                   "away": {"name": "Al Ahli"}},
         "goals": {"home": None, "away": None}},
        {"league": {"id": 999},  # بطولة خارج العشر: يجب أن تُصفّى
         "fixture": {"date": f"{tomorrow}T18:00:00+00:00",
                     "status": {"short": "NS", "elapsed": None}},
         "teams": {"home": {"name": "X"}, "away": {"name": "Y"}},
         "goals": {"home": None, "away": None}},
    ]

    def standings(rows):
        return [{"league": {"standings": [[
            {"rank": i + 1, "team": {"name": name}, "points": pts,
             "all": {"played": p, "win": w, "draw": d, "lose": l}}
            for i, (name, p, w, d, l, pts) in enumerate(rows)]]}}]

    return fixtures, upcoming_fixtures, standings


def main():
    now_riyadh = datetime.now(RIYADH)
    today = now_riyadh.date()
    today_str = today.isoformat()
    existing = load_existing()
    demo = os.environ.get("ARDIYA_DEMO") == "1"

    if demo:
        fixtures, upcoming_fixtures, standings_fn = demo_payloads(today_str)
        matches = parse_matches(fixtures)
        upcoming = parse_matches(upcoming_fixtures, by_date=True)
        upcoming_date = today_str
        standings = []
        for key, ar, en, _lid in LEAGUES[:2]:
            parsed = parse_standings(standings_fn(
                [("Al Hilal", 12, 10, 1, 1, 31), ("Al Nassr", 12, 9, 2, 1, 29)]),
                key, ar, en)
            if parsed:
                standings.append(parsed)
        source_status = "ok"
        requests = 0
    else:
        key = os.environ.get("API_FOOTBALL_KEY", "").strip()
        if not key:
            print("API_FOOTBALL_KEY غير مضبوط؛ لم يُكتب شيء.", file=sys.stderr)
            return 2
        api = Api(key)
        try:
            fixtures = api.get(
                f"/fixtures?date={today_str}&timezone=Asia/Riyadh")
        except Exception as exc:  # يبقى data.json الجيد كما هو
            print(f"فشل جلب المباريات، أبقيت الملف السابق: {exc}", file=sys.stderr)
            return 1
        matches = parse_matches(fixtures)

        old_standings = {s["league"]: s
                         for s in (existing or {}).get("standings", [])}
        standings = list(old_standings.values())
        source_status = "ok"
        if standings_due(existing, today_str):
            # ESPN دون مفتاح ولا حصة لثماني بطولات؛ API-Football للإماراتي
            # والقطري فقط، ويخضع وحده لحارس الحصة.
            fresh = []
            for league_key, ar, en, lid in LEAGUES:
                parsed = None
                try:
                    if league_key in ESPN_CODES:
                        parsed = fetch_espn_standings(league_key, ar, en)
                    elif api.remaining is not None and api.remaining < 15:
                        print("حصة متبقية منخفضة؛ تخطيت ترتيب "
                              f"{league_key}.", file=sys.stderr)
                    else:
                        resp = api.get(
                            f"/standings?league={lid}"
                            f"&season={season_for(league_key, today)}")
                        parsed = parse_standings(resp, league_key, ar, en)
                except Exception as exc:
                    print(f"فشل ترتيب {league_key}: {exc}", file=sys.stderr)
                    source_status = "stale"
                if parsed is None and league_key in ESPN_CODES:
                    source_status = "stale"
                fresh.append(parsed or old_standings.get(league_key))
            standings = [s for s in fresh if s]
            standings.sort(key=lambda s: ORDER[s["league"]])

        # المباريات القادمة من ESPN مرة واحدة يومياً؛ في بقية التشغيلات
        # تُعاد كما هي بعد حذف ما صار اليوم أو مضى. عند الفشل يبقى القديم.
        upcoming = prune_upcoming((existing or {}).get("upcoming"), today_str)
        upcoming_date = (existing or {}).get("upcoming_date")
        if upcoming_due(existing, today_str):
            try:
                upcoming = fetch_upcoming(today)
                upcoming_date = today_str
            except Exception as exc:
                print(f"فشل جلب المباريات القادمة، أبقيت القديمة: {exc}",
                      file=sys.stderr)
                source_status = "stale"
        requests = api.requests

    data = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_status": source_status,
        "standings_date": today_str if standings else
                          (existing or {}).get("standings_date"),
        "matches": matches,
        "upcoming": upcoming,
        "upcoming_date": upcoming_date,
        "standings": standings,
    }
    validate(data)
    write_atomic(data)
    print(f"كُتب {OUTPUT}: {len(matches)} مباراة اليوم، "
          f"{len(upcoming)} مباراة قادمة، "
          f"{len(standings)} جدول ترتيب، طلبات API: {requests}، "
          f"الحالة: {source_status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
