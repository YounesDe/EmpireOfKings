from flask import Flask, request, redirect, session, render_template_string, abort
import sqlite3, os, time, html, random, re, secrets, hmac
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
SECRET_DIR = os.path.join(os.path.expanduser("~"), ".config", "empireofkings")
os.makedirs(SECRET_DIR, mode=0o700, exist_ok=True)
os.chmod(SECRET_DIR, 0o700)

SECRET_FILE = os.path.join(SECRET_DIR, "secret_key")

try:
    fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secrets.token_hex(32))
except FileExistsError:
    pass

os.chmod(SECRET_FILE, 0o600)

with open(SECRET_FILE, "r", encoding="utf-8") as f:
    persistent_secret = f.read().strip()

if len(persistent_secret) < 64:
    raise RuntimeError("کلید محرمانه معتبر نیست.")

app.secret_key = os.environ.get("GAME_SECRET") or persistent_secret
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

@app.before_request
def csrf_protect():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)

    if request.method == "POST":
        submitted = request.form.get("_csrf_token", "")
        expected = session.get("_csrf_token", "")

        if not submitted or not expected or not hmac.compare_digest(submitted, expected):
            abort(400, description="درخواست نامعتبر است. صفحه را تازه‌سازی کنید.")
DB = "empire.db"
ADMIN = "78Younes"

def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def init():
    c = db()
    c.execute("""
    CREATE TABLE IF NOT EXISTS players(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE,password TEXT,
    coins INTEGER DEFAULT 5000,
    food INTEGER DEFAULT 10000,
    wood INTEGER DEFAULT 10000,
    stone INTEGER DEFAULT 10000,
    iron INTEGER DEFAULT 5000,
    castle INTEGER DEFAULT 1,
    troops INTEGER DEFAULT 100)
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS buildings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER,name TEXT,level INTEGER DEFAULT 1,
    UNIQUE(player_id,name))
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS training_queue(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_id INTEGER NOT NULL,
        unit TEXT NOT NULL,
        quantity INTEGER NOT NULL,
        completes_at REAL NOT NULL
    )
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS research_levels(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_id INTEGER NOT NULL,
        tech TEXT NOT NULL,
        level INTEGER DEFAULT 0,
        UNIQUE(player_id, tech)
    )
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS research_queue(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player_id INTEGER NOT NULL UNIQUE,
        tech TEXT NOT NULL,
        target_level INTEGER NOT NULL,
        completes_at REAL NOT NULL
    )
    """)
    c.commit()
    c.close()


init()

# مهاجرت امن دیتابیس سپر صلح
_db = db()
_cols = {r["name"] for r in _db.execute("PRAGMA table_info(players)")}
if "created_at" not in _cols:
    _db.execute("ALTER TABLE players ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
_db.commit()
_db.close()

PEACE_SHIELD_SECONDS = 72 * 60 * 60

def peace_remaining(player):
    created = float(player["created_at"] or 0)
    return max(0, int(created + PEACE_SHIELD_SECONDS - time.time()))

def peace_format(seconds):
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes = remainder // 60
    return f"{hours} ساعت و {minutes} دقیقه"


# گزارش دائمی نبردها
c = db()
c.execute("""
CREATE TABLE IF NOT EXISTS battle_reports(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id INTEGER NOT NULL,
    enemy_name TEXT NOT NULL,
    result TEXT NOT NULL,
    sent INTEGER NOT NULL,
    losses INTEGER NOT NULL,
    attack_power INTEGER NOT NULL,
    enemy_power INTEGER NOT NULL,
    reward_coins INTEGER DEFAULT 0,
    reward_food INTEGER DEFAULT 0,
    reward_wood INTEGER DEFAULT 0,
    created_at REAL NOT NULL
)
""")
c.commit()
c.close()


BUILDINGS = {
 "castle":("قلعه اصلی",500,300,300,200),
 "farm":("مزرعه",100,80,0,0),
 "sawmill":("چوب‌بری",100,0,80,0),
 "quarry":("معدن سنگ",100,0,0,80),
 "iron_mine":("معدن آهن",200,100,100,0),
 "warehouse":("انبار",200,150,100,0),
 "barracks":("سربازخانه",200,100,100,0),
 "stable":("اصطبل",300,200,150,50),
 "archery_range":("میدان تیراندازی",250,150,150,50),
 "siege_workshop":("کارگاه محاصره",400,250,250,100),
 "university":("دانشگاه",300,200,200,100),
 "hospital":("بیمارستان",250,150,200,100),
 "wall":("دیوار قلعه",150,100,100,100),
 "watchtower":("برج دیده‌بانی",200,150,150,50),
 "turret":("برج دفاعی",350,200,250,150),
 "embassy":("سفارت",300,200,200,100),
 "royal_hall":("تالار پادشاهی",500,300,300,200),
 "drill_ground":("میدان تمرین",250,200,100,50),
 "wishing_well":("چاه آرزوها",400,200,200,100)
}

CASTLE_REQUIREMENTS = {
    2: {"wall":1},
    3: {"wall":2},
    4: {"wall":3,"sawmill":3},
    5: {"wall":4,"farm":4},
    6: {"wall":5,"warehouse":4},
    7: {"wall":6,"barracks":6},
    8: {"wall":7,"university":7},
    9: {"wall":8,"drill_ground":8},
    10: {"wall":9,"warehouse":9},
    11: {"wall":10,"university":10},
    12: {"wall":11,"stable":11},
    13: {"wall":12,"archery_range":12},
    14: {"wall":13,"hospital":13},
    15: {"wall":14,"embassy":14},
    16: {"wall":15,"siege_workshop":15},
    17: {"wall":16,"warehouse":16},
    18: {"wall":17,"university":17},
    19: {"wall":18,"barracks":18},
    20: {"wall":19,"turret":19},
    21: {"wall":20,"stable":20},
    22: {"wall":21,"hospital":21},
    23: {"wall":22,"embassy":22},
    24: {"wall":23,"stable":23},
    25: {"wall":24,"university":24},
    26: {"wall":25,"embassy":25},
    27: {"wall":26,"warehouse":26},
    28: {"wall":27,"barracks":27},
    29: {"wall":28,"siege_workshop":28},
    30: {"wall":29,"archery_range":29}
}

# پیش‌نیازهای اختصاصی سایر ساختمان‌ها
BUILDING_REQUIREMENTS = {
    "farm": {},
    "sawmill": {},
    "quarry": {},
    "iron_mine": {"quarry":1},
    "warehouse": {"sawmill":1},
    "barracks": {"farm":1},
    "stable": {"barracks":2},
    "archery_range": {"barracks":2},
    "siege_workshop": {"university":3,"barracks":3},
    "university": {"sawmill":2,"quarry":2},
    "hospital": {"university":2},
    "wall": {"quarry":1},
    "watchtower": {"wall":2},
    "turret": {"wall":5,"university":4},
    "embassy": {"royal_hall":2},
    "royal_hall": {"university":3},
    "drill_ground": {"barracks":3},
    "wishing_well": {"royal_hall":3}
}

def sync_buildings():
    c = db()
    players = c.execute("SELECT id FROM players").fetchall()
    for player in players:
        for name in BUILDINGS:
            c.execute(
                "INSERT OR IGNORE INTO buildings(player_id,name) VALUES(?,?)",
                (player["id"], name)
            )
    c.commit()
    c.close()

sync_buildings()

def current():
    if "id" not in session:
        return None
    c = db()
    p = c.execute(
        "SELECT * FROM players WHERE id=?",
        (session["id"],)
    ).fetchone()
    c.close()
    return p

def is_admin(p):
    return bool(p and p["username"] == ADMIN)


def page(content):
    token = session.get("_csrf_token", "")
    content = re.sub(
        r"""(<form\b(?=[^>]*\bmethod\s*=\s*["']?post\b)[^>]*>)""",
        lambda match: match.group(1) +
        '<input type="hidden" name="_csrf_token" value="' + token + '">',
        content,
        flags=re.IGNORECASE
    )
    return render_template_string("""
    <!DOCTYPE html>
    <html lang="fa" dir="rtl">
    <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>EMPIRE OF KINGS</title>
    <style>
    *{box-sizing:border-box}
    body{
      margin:0;background:#101820;color:#f5e8c8;
      font-family:tahoma,Arial;padding:12px;
    }
    h1{text-align:center;color:#e7c779;font-size:25px;margin:12px 0 20px}
    h2{color:#f3d58c}
    .hero{
      background:linear-gradient(145deg,#355847,#182c27);
      border:1px solid #8d7440;border-radius:20px;
      padding:22px 14px;text-align:center;margin-bottom:15px;
      box-shadow:0 5px 18px #0007;
    }
    .castle-icon{font-size:65px;margin:8px}
    .king-name{font-size:20px;font-weight:bold;color:#ffe3a0}
    .level{color:#d8c18a;margin-top:8px}
    .resources{
      display:grid;grid-template-columns:repeat(2,1fr);
      gap:9px;margin:14px 0;
    }
    .resource{
      background:#263b32;border:1px solid #536c50;
      padding:12px;border-radius:12px;text-align:center;
      font-size:14px;
    }
    .resource b{display:block;color:#ffe1a0;margin-top:6px}
    .section-title{
      margin:22px 2px 12px;color:#f1d28a;
      font-size:19px;border-right:4px solid #d5a744;
      padding-right:10px;
    }

    .kingdom-map{
      background:
        radial-gradient(ellipse at center,#53764a 0%,#36583d 55%,#263f32 100%);
      border:3px solid #947b46;
      border-radius:20px;
      padding:14px;
      margin:14px 0;
      box-shadow:inset 0 0 30px #14251b;
    }
    .map-title{text-align:center;color:#ffe4a0;margin:8px}
    .map-grid{
      display:grid;
      grid-template-columns:repeat(3,minmax(0,1fr));
      gap:9px;
      background:#a18b55;
      padding:9px;
      border-radius:15px;
      background-image:linear-gradient(90deg,#a18b55 1px,transparent 1px),
      linear-gradient(#a18b55 1px,transparent 1px);
    }
    .map-tile{
      min-height:105px;
      border:1px solid #d2bd79;
      border-radius:12px;
      background:linear-gradient(145deg,#496e48,#294c37);
      display:flex;
      flex-direction:column;
      align-items:center;
      justify-content:center;
      text-align:center;
      padding:7px 3px;
      color:#fff0c5;
      font-size:11px;
      box-shadow:0 3px 7px #0006;
    }
    .map-tile .emoji{font-size:31px;margin-bottom:5px}
    .map-link{display:block;text-decoration:none;color:inherit}
    .map-link:active .map-tile{transform:scale(.96);filter:brightness(1.3)}
    .building{scroll-margin-top:15px}
    .building:target{border:2px solid #f3d58c;background:#405c42}
    .map-tile .tile-level{color:#ffe09a;margin-top:5px}
    .map-castle{
      background:linear-gradient(145deg,#b18a45,#75552b);
      border:2px solid #f2d58b;
      min-height:120px;
    }
    .map-castle .emoji{font-size:47px}
    .map-caption{text-align:center;font-size:11px;color:#f5e8c8;margin:12px 0 3px}
    .building-grid{
      display:grid;grid-template-columns:repeat(2,minmax(0,1fr));
      gap:10px;
    }
    .building{
      background:linear-gradient(150deg,#2c4438,#1c302a);
      border:1px solid #526b50;border-radius:14px;
      padding:13px 9px;text-align:center;min-width:0;
    }
    .building-name{font-weight:bold;font-size:14px;min-height:34px}
    .building-level{color:#e9ca7d;margin:8px 0;font-size:13px}
    .status{font-size:12px;margin:7px 0}
    .ok{color:#8fe2a4}
    .bad{color:#ff9d9d}
    .small{font-size:11px;color:#d6d6c8;line-height:1.9}
    button{
      background:linear-gradient(135deg,#e5bd62,#bd8b32);
      color:#241b0b;border:0;border-radius:9px;
      padding:11px;width:100%;font-weight:bold;
      font-size:13px;margin-top:9px;
    }
    a{color:#f5d477}
    .menu{
      display:flex;justify-content:space-around;gap:8px;
      background:#1c2d29;padding:13px;border-radius:13px;
      margin:15px 0;text-align:center;font-size:13px;
    }
    .menu a{text-decoration:none}
    .footer{text-align:center;color:#a9a18d;font-size:11px;margin:22px 0}
    hr{border:0;border-top:1px solid #ffffff20;margin:10px 0}
    @media(min-width:600px){
      .building-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
      .resources{grid-template-columns:repeat(5,minmax(0,1fr))}
    }
    </style>
    </head>
    <body>
    <h1>🏰 EMPIRE OF KINGS</h1>
    """ + content + """
    <div class="footer">EMPIRE OF KINGS • پادشاهی تو، فرمان تو</div>
    </body></html>
    """)

@app.route("/", methods=["GET","POST"])
def home():
    if current():
        return redirect("/game")

    msg = ""
    if request.method == "POST":
        u = request.form.get("username","").strip()
        pw = request.form.get("password","")

        if not u or not pw:
            msg = "نام کاربری و رمز را وارد کن."
        else:
            c = db()
            player = c.execute(
                "SELECT * FROM players WHERE username=?",
                (u,)
            ).fetchone()

            if player:
                if check_password_hash(player["password"], pw):
                    session.clear()
                    session["id"] = player["id"]
                    session["_csrf_token"] = secrets.token_urlsafe(32)
                    c.close()
                    return redirect("/game")
                msg = "رمز عبور اشتباه است."
            else:
                if len(u) > 24 or len(pw) < 6:
                    msg = "نام کاربری یا رمز نامعتبر است."
                else:
                    cur = c.execute(
                        "INSERT INTO players(username,password,created_at) VALUES(?,?,?)",
                        (u, generate_password_hash(pw), time.time())
                    )
                    pid = cur.lastrowid
                    for name in BUILDINGS:
                        c.execute(
                            "INSERT INTO buildings(player_id,name) VALUES(?,?)",
                            (pid,name)
                        )
                    c.commit()
                    session.clear()
                    session["id"] = pid
                    session["_csrf_token"] = secrets.token_urlsafe(32)
                    c.close()
                    return redirect("/game")

            c.close()

    return page(f"""
    <div class="card"><h2>ورود یا ثبت‌نام پادشاه</h2>
    <p>{msg}</p>
    <form method="post">
    <input name="username" placeholder="نام کاربری" required>
    <input name="password" type="password" placeholder="رمز عبور" required>
    <button>ورود / ساخت حساب</button>
    </form></div>
    """)

def get_levels(c, pid):
    rows = c.execute(
        "SELECT name,level FROM buildings WHERE player_id=?",
        (pid,)
    ).fetchall()
    return {r["name"]:r["level"] for r in rows}

def requirements_for(name, target):
    if name == "castle":
        return CASTLE_REQUIREMENTS.get(target, {})
    return BUILDING_REQUIREMENTS.get(name, {})


@app.route("/game")
def game():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    buildings = c.execute(
        "SELECT * FROM buildings WHERE player_id=?",
        (p["id"],)
    ).fetchall()
    levels = get_levels(c, p["id"])

    research_rows = c.execute(
        "SELECT tech, level FROM research_levels WHERE player_id=?",
        (p["id"],)
    ).fetchall()
    research = {r["tech"]: r["level"] for r in research_rows}
    c.close()

    remaining_peace = peace_remaining(p)
    peace_html = ""
    if remaining_peace > 0:
        peace_html = (
            '<div class="building">'
            '<h3>🛡️ سپر صلح فعال</h3>'
            f'<div class="small">زمان باقی‌مانده: {peace_format(remaining_peace)}</div>'
            '<div class="small">تا پایان سپر، امکان حمله و دریافت حمله وجود ندارد.</div>'
            '</div>'
        )

    # قدرت پایه هر سرباز
    army_units = [
        ("infantry", "پیاده‌نظام", 10, "infantry_attack", p["infantry"]),
        ("archers", "کماندار", 12, "archer_attack", p["archers"]),
        ("cavalry", "سواره‌نظام", 18, "cavalry_attack", p["cavalry"]),
        ("siege", "ماشین محاصره", 25, "siege_attack", p["siege"])
    ]

    army_power = 0
    army_details = ""

    for key, title, base_power, tech, count in army_units:
        tech_level = min(400, max(0, research.get(tech, 0)))
        multiplier = 1 + tech_level * 0.0025
        unit_power = int(count * base_power * multiplier)
        army_power += unit_power

        army_details += (
            f'<div class="small">{title}: {count:,} نیرو'
            f' | تحقیق سطح {tech_level}'
            f' | قدرت {unit_power:,}</div>'
        )

    defense_level = min(400, max(0, research.get("army_defense", 0)))
    defense_percent = defense_level * 0.25

    resources = [
        ("🪙","طلا",p["coins"]),
        ("🌾","غذا",p["food"]),
        ("🪵","چوب",p["wood"]),
        ("🪨","سنگ",p["stone"]),
        ("⚙️","آهن",p["iron"])
    ]

    resource_html = ""
    for emoji, title, amount in resources:
        resource_html += (
            f'<div class="resource">{emoji} {title}'
            f'<b>{amount:,}</b></div>'
        )

    bhtml = ""
    for b in buildings:
        key = b["name"]
        title, coins, wood, stone, iron = BUILDINGS[key]
        level = b["level"]
        target = level + 1
        reqs = requirements_for(key, target)
        free = is_admin(p)
        ready = True
        enough = True

        costs = [
            ("coins","طلا",coins*level),
            ("wood","چوب",wood*level),
            ("stone","سنگ",stone*level),
            ("iron","آهن",iron*level)
        ]

        cost_html = ""
        for field, label, amount in costs:
            if amount:
                if p[field] < amount:
                    enough = False
                cost_html += (
                    f'<div class="small">{label}: {amount:,} '
                    f'(موجود: {p[field]:,})</div>'
                )

        req_html = ""
        for req_name, req_level in reqs.items():
            actual = levels.get(req_name, 0)
            req_title = BUILDINGS[req_name][0]
            if actual < req_level:
                ready = False
            css = "ok" if actual >= req_level else "bad"
            req_html += (
                f'<div class="{css}">{req_title}: '
                f'{actual}/{req_level}</div>'
            )

        if key != "castle" and target > p["castle"]:
            ready = False
            req_html += (
                f'<div class="bad">قلعه: سطح {p["castle"]} '
                f'از {target}</div>'
            )

        if level >= 30:
            status = '<div class="status ok">⭐ حداکثر سطح</div>'
            button = ""
        elif not ready:
            status = '<div class="status bad">🔒 پیش‌نیاز ناقص</div>'
            button = ""
        elif not enough and not free:
            status = '<div class="status bad">منابع ناکافی</div>'
            button = ""
        else:
            status = '<div class="status ok">آماده ارتقا</div>'
            button = (
                f'<form method="post" action="/upgrade/{key}">'
                f'<button>ارتقا به سطح {target} ⬆️</button></form>'
            )

        if free:
            status += '<div class="status ok">👑 امتیاز VIP</div>'

        bhtml += f"""
        <div class="building" id="building-{key}">
          <div class="building-name">{title}</div>
          <div class="building-level">سطح {level} / ۳۰</div>
          <hr>
          <div class="small">هزینه ارتقای بعدی</div>
          {cost_html}
          <hr>
          <div class="small">پیش‌نیازها</div>
          {req_html if req_html else '<div class="small">بدون پیش‌نیاز</div>'}
          {status}
          {button}
        </div>
        """


    map_icons = {
        "castle":"🏰", "farm":"🌾", "sawmill":"🪵",
        "quarry":"⛏️", "iron_mine":"⚒️", "warehouse":"📦",
        "barracks":"⚔️", "stable":"🐎",
        "archery_range":"🏹", "siege_workshop":"🛠️",
        "university":"📚", "hospital":"🏥", "wall":"🧱",
        "watchtower":"🔭", "turret":"🗼", "embassy":"🏛️",
        "royal_hall":"👑", "drill_ground":"🎯",
        "wishing_well":"⛲"
    }

    map_order = [
        "farm","sawmill","quarry",
        "wall","castle","watchtower",
        "iron_mine","warehouse","barracks",
        "stable","university","archery_range",
        "hospital","siege_workshop","turret",
        "embassy","royal_hall","drill_ground",
        "wishing_well"
    ]

    map_html = ""
    by_name = {b["name"]: b for b in buildings}

    for key in map_order:
        if key not in by_name:
            continue
        item = by_name[key]
        title = BUILDINGS[key][0]
        icon = map_icons.get(key, "🏠")
        special = " map-castle" if key == "castle" else ""
        map_html += (
            f'<a class="map-link" href="#open-{key}" onclick="openBuilding(\'building-{key}\');return false;">'
            f'<div class="map-tile{special}">'
            f'<div class="emoji">{icon}</div>'
            f'<div>{title}</div>'
            f'<div class="tile-level">سطح {item["level"]}</div>'
            f'</div></a>'
        )

    admin_link = (
        '<a href="/admin">⚙️ مدیریت</a>'
        if is_admin(p) else ""
    )

    return page(f"""
    <div class="hero">
      <div class="castle-icon">🏰</div>
      <div class="king-name">👑 {p["username"]}</div>
      <div class="level">قلعه سطح {p["castle"]} از ۳۰</div>
      {peace_html}
    </div>

    <div class="section-title">📦 منابع پادشاهی</div>
    <div class="resources">{resource_html}</div>

    <div class="resource">⚔️ ارتش
      <b>{p["troops"]:,} سرباز</b>
    </div>

    <div class="section-title">🛡️ قدرت ارتش</div>
    <div class="building">
      <div class="building-level">قدرت تهاجمی: {army_power:,}</div>
      {army_details}
      <hr>
      <div class="small">
        پاداش دفاع ارتش: {defense_percent:.2f}٪
        (تحقیق سطح {defense_level} از ۴۰۰)
      </div>
    </div>

    <div class="menu">
      <a href="/game">🏰 قلعه</a>\n      <a href="/university">🏛️ دانشگاه</a>\n      <a href="/training">⚔️ آموزش سرباز</a>
      <a href="/battle">⚔️ میدان نبرد</a>
      <a href="/kingdoms">🗺️ نقشه پادشاهی</a>
      <a href="/pvp-reports">📜 گزارش نبردها</a>
      {admin_link}
      <form method="post" action="/logout"><button type="submit">🚪 خروج</button></form>
    </div>


    <div class="section-title">🗺️ نقشه پادشاهی</div>
    <div class="kingdom-map">
      <div class="map-title">قلمرو پادشاه {p["username"]}</div>
      <div class="map-grid">{map_html}</div>
      <div class="map-caption">سرزمین امپراتوری تو</div>
    </div>

    <div id="building-modal" style="display:none;position:fixed;inset:0;background:#000c;z-index:9999;align-items:center;justify-content:center;padding:18px;" onclick="if(event.target===this)closeBuilding()">
      <div style="background:#173b2b;border:2px solid #d5ad55;border-radius:18px;padding:18px;width:100%;max-width:430px;max-height:85vh;overflow:auto;color:#fff;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
          <b style="color:#f1ce79;">🏰 اطلاعات ساختمان</b>
          <button type="button" onclick="closeBuilding()" style="width:auto;padding:7px 13px;">✖ بستن</button>
        </div>
        <div id="building-modal-content"></div>
      </div>
    </div>

    <script>
    function openBuilding(id) {{
      const card = document.getElementById(id);
      if (!card) return;
      document.getElementById("building-modal-content").innerHTML = card.innerHTML;
      document.getElementById("building-modal").style.display = "flex";
    }}
    function closeBuilding() {{
      document.getElementById("building-modal").style.display = "none";
    }}
    </script>

    <div class="section-title">🏗️ جزئیات و ارتقای ساختمان‌ها</div>
    <div class="building-grid">{bhtml}</div>

    """)

@app.route("/upgrade/<name>", methods=["POST"])
def upgrade(name):
    p = current()
    if not p:
        return redirect("/")
    if name not in BUILDINGS:
        return redirect("/game")

    c = db()
    if request.method == "POST":
        c.execute("BEGIN IMMEDIATE")

    b = c.execute(
        "SELECT * FROM buildings WHERE player_id=? AND name=?",
        (p["id"],name)
    ).fetchone()

    if not b or b["level"] >= 30:
        c.close()
        return redirect("/game")

    target = b["level"] + 1
    levels = get_levels(c, p["id"])

    if name != "castle" and target > p["castle"]:
        c.close()
        return page(
            f'<div class="card">برای ارتقای این ساختمان به سطح '
            f'{target} ابتدا قلعه را به سطح {target} برسان.'
            f'<br><a href="/game">بازگشت</a></div>'
        )

    for req_name, req_level in requirements_for(name, target).items():
        actual = levels.get(req_name, 0)
        if actual < req_level:
            title = BUILDINGS[req_name][0]
            c.close()
            return page(
                f'<div class="card">پیش‌نیاز ناقص: {title} '
                f'باید به سطح {req_level} برسد. سطح فعلی: {actual}.'
                f'<br><a href="/game">بازگشت</a></div>'
            )

    _, coins, wood, stone, iron = BUILDINGS[name]
    n = b["level"]
    free = is_admin(p)

    if not free:
        amounts = (coins*n, wood*n, stone*n, iron*n)
        cur = c.execute("""
        UPDATE players SET
            coins=coins-?, wood=wood-?,
            stone=stone-?, iron=iron-?
        WHERE id=?
          AND coins>=? AND wood>=?
          AND stone>=? AND iron>=?
        """, amounts + (p["id"],) + amounts)

        if cur.rowcount != 1:
            c.rollback()
            c.close()
            return page(
                '<div class="card">منابع کافی نیست.'
                '<br><a href="/game">بازگشت</a></div>'
            )

    c.execute(
        "UPDATE buildings SET level=? WHERE id=?",
        (target,b["id"])
    )

    if name == "castle":
        c.execute(
            "UPDATE players SET castle=? WHERE id=?",
            (target,p["id"])
        )

    c.commit()
    c.close()
    return redirect("/game")

@app.route("/admin", methods=["GET","POST"])
def admin():
    p = current()
    if not p or not is_admin(p):
        return redirect("/game")
    if request.method == "POST":
        password = request.form.get("password","")
        expected = os.environ.get("ADMIN_PASSWORD","")
        if expected and hmac.compare_digest(password, expected):
            session["admin_ok"] = True
            session["_csrf_token"] = secrets.token_urlsafe(32)
    if not session.get("admin_ok"):
        return page("""
        <div class="card"><h2>ورود مدیریت</h2>
        <form method="post">
        <input type="password" name="password" placeholder="رمز مدیریت">
        <button>ورود</button></form></div>
        """)
    return page("""
    <div class="card"><h2>پنل مدیریت</h2>
    <form method="post" action="/admin/give">
    <button>افزودن منابع مدیریتی</button></form>
    <form method="post" action="/admin/troops">
    <button>افزودن سرباز</button></form>
    <a href="/game">بازگشت</a></div>
    """)

@app.route("/admin/give", methods=["POST"])
def give():
    p = current()
    if not p or not is_admin(p) or not session.get("admin_ok"):
        return redirect("/game")
    c = db()
    c.execute("""
    UPDATE players SET coins=coins+100000000,
    food=food+100000000,wood=wood+100000000,
    stone=stone+100000000,iron=iron+100000000
    WHERE id=?
    """, (p["id"],))
    c.commit()
    c.close()
    return redirect("/game")

@app.route("/admin/troops", methods=["POST"])
def troops():
    p = current()
    if not p or not is_admin(p) or not session.get("admin_ok"):
        return redirect("/game")
    c = db()
    c.execute(
        "UPDATE players SET troops=troops+1000000 WHERE id=?",
        (p["id"],)
    )
    c.commit()
    c.close()
    return redirect("/game")


UNIT_TYPES = {
    "infantry": {
        "title": "شمشیرزن پیاده",
        "building": "barracks",
        "emoji": "⚔️",
        "coins": 10, "food": 20, "wood": 5, "iron": 5
    },
    "archer": {
        "title": "کماندار",
        "building": "archery_range",
        "emoji": "🏹",
        "coins": 12, "food": 18, "wood": 10, "iron": 3
    },
    "cavalry": {
        "title": "سواره‌نظام",
        "building": "stable",
        "emoji": "🐎",
        "coins": 25, "food": 30, "wood": 5, "iron": 12
    },
    "siege": {
        "title": "ماشین محاصره",
        "building": "siege_workshop",
        "emoji": "🛠️",
        "coins": 40, "food": 15, "wood": 30, "iron": 25
    }
}


def finish_training(c, player_id):
    now = time.time()
    c.execute("BEGIN IMMEDIATE")

    done = c.execute(
        """SELECT id, unit, quantity FROM training_queue
           WHERE player_id=? AND completes_at<=?""",
        (player_id, now)
    ).fetchall()

    totals = {
        "infantry": 0,
        "archers": 0,
        "cavalry": 0,
        "siege": 0
    }

    mapping = {
        "infantry": "infantry",
        "archer": "archers",
        "cavalry": "cavalry",
        "siege": "siege"
    }

    for row in done:
        column = mapping.get(row["unit"])
        if column:
            totals[column] += row["quantity"]

    total = sum(totals.values())

    if done:
        c.execute(
            """UPDATE players SET
               troops=troops+?,
               infantry=infantry+?,
               archers=archers+?,
               cavalry=cavalry+?,
               siege=siege+?
               WHERE id=?""",
            (
                total,
                totals["infantry"],
                totals["archers"],
                totals["cavalry"],
                totals["siege"],
                player_id
            )
        )

        ids = [row["id"] for row in done]
        marks = ",".join("?" for _ in ids)
        c.execute(
            f"DELETE FROM training_queue WHERE id IN ({marks})",
            ids
        )

    c.commit()


@app.route("/training", methods=["GET", "POST"])
def training():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    finish_training(c, p["id"])

    if request.method == "POST":
        c.execute("BEGIN IMMEDIATE")

    speed_row = c.execute(
        """SELECT level FROM research_levels
           WHERE player_id=? AND tech='training_speed'""",
        (p["id"],)
    ).fetchone()

    speed_level = speed_row["level"] if speed_row else 0
    speed_level = min(400, max(0, speed_level))
    training_seconds = max(
        1, round(5 * (1 - speed_level * 0.002))
    )

    if request.method == "POST":
        unit = request.form.get("unit", "")
        try:
            quantity = int(request.form.get("quantity", "0"))
        except ValueError:
            quantity = 0

        if unit not in UNIT_TYPES or not 1 <= quantity <= 500:
            c.close()
            return page(
                '<div class="card">نوع نیرو یا تعداد واردشده معتبر نیست.'
                '<br><a href="/training">بازگشت</a></div>'
            )

        info = UNIT_TYPES[unit]
        building = c.execute(
            """SELECT level FROM buildings
               WHERE player_id=? AND name=?""",
            (p["id"], info["building"])
        ).fetchone()

        if not building or building["level"] < 1:
            c.close()
            return page(
                '<div class="card">برای آموزش این نیرو ابتدا ساختمان مربوطه را بساز.'
                '<br><a href="/training">بازگشت</a></div>'
            )

        active = c.execute(
            "SELECT COUNT(*) AS n FROM training_queue WHERE player_id=?",
            (p["id"],)
        ).fetchone()["n"]

        if active >= 3:
            c.close()
            return page(
                '<div class="card">صف آموزش پر است. حداکثر ۳ سفارش هم‌زمان.'
                '<br><a href="/training">بازگشت</a></div>'
            )

        costs = {
            key: info[key] * quantity
            for key in ("coins", "food", "wood", "iron")
        }

        if not is_admin(p):
            amounts = (
                costs["coins"], costs["food"],
                costs["wood"], costs["iron"]
            )
            cur = c.execute(
                """UPDATE players SET
                   coins=coins-?, food=food-?,
                   wood=wood-?, iron=iron-?
                   WHERE id=?
                   AND coins>=? AND food>=?
                   AND wood>=? AND iron>=?""",
                amounts + (p["id"],) + amounts
            )

            if cur.rowcount != 1:
                c.rollback()
                c.close()
                return page(
                    '<div class="card">منابع کافی برای این آموزش نداری.'
                    '<br><a href="/training">بازگشت</a></div>'
                )

        duration = quantity * training_seconds
        c.execute(
            """INSERT INTO training_queue
               (player_id, unit, quantity, completes_at)
               VALUES (?, ?, ?, ?)""",
            (p["id"], unit, quantity, time.time() + duration)
        )
        c.commit()
        c.close()
        return redirect("/training")

    p = current()
    jobs = c.execute(
        """SELECT * FROM training_queue
           WHERE player_id=? ORDER BY completes_at""",
        (p["id"],)
    ).fetchall()

    cards = ""
    for key, info in UNIT_TYPES.items():
        building = c.execute(
            "SELECT level FROM buildings WHERE player_id=? AND name=?",
            (p["id"], info["building"])
        ).fetchone()
        level = building["level"] if building else 0

        cards += f"""
        <div class="building">
          <h3>{info['emoji']} {info['title']}</h3>
          <div class="small">ساختمان موردنیاز: {BUILDINGS[info['building']][0]}</div>
          <div class="building-level">سطح ساختمان: {level}</div>
          <div class="small">
            طلا: {info['coins']} | غذا: {info['food']}<br>
            چوب: {info['wood']} | آهن: {info['iron']}<br>
            زمان هر نیرو: {training_seconds} ثانیه (تحقیق سطح {speed_level})
          </div>
          <form method="post">
            <input type="hidden" name="unit" value="{key}">
            <input type="number" name="quantity" min="1" max="500"
                   value="10" required>
            <button type="submit">شروع آموزش</button>
          </form>
        </div>
        """

    queue_html = ""
    for job in jobs:
        info = UNIT_TYPES[job["unit"]]
        remaining = max(0, int(job["completes_at"] - time.time()))
        queue_html += f"""
        <div class="building">
          {info['emoji']} {info['title']}
          <br>تعداد: {job['quantity']:,}
          <br>زمان باقی‌مانده: {remaining} ثانیه
        </div>
        """

    if not queue_html:
        queue_html = '<div class="small">صف آموزش خالی است.</div>'

    c.close()

    return page(f"""
    <div class="hero">
      <div class="castle-icon">⚔️</div>
      <div class="king-name">مرکز آموزش ارتش</div>
      <div class="level">تعداد کل سربازها: {p['troops']:,}</div>
    </div>

    <div class="section-title">🪖 انتخاب نیرو برای آموزش</div>
    <div class="building-grid">{cards}</div>

    <div class="section-title">⏳ صف آموزش</div>
    <div class="building-grid">{queue_html}</div>

    <div class="menu">
      <a href="/game">🏰 بازگشت به قلعه</a>
      <a href="/training">🔄 تازه‌سازی زمان</a>
    </div>
    """)



RESEARCH = {
    "infantry_attack": ("قدرت پیاده‌نظام", "⚔️", "نظامی", 400, 30, 20, 10, 10),
    "archer_attack": ("قدرت کمانداران", "🏹", "نظامی", 400, 30, 20, 15, 5),
    "cavalry_attack": ("قدرت سواره‌نظام", "🐎", "نظامی", 400, 40, 25, 10, 15),
    "siege_attack": ("قدرت محاصره", "🛠️", "نظامی", 400, 50, 30, 30, 20),
    "army_defense": ("دفاع ارتش", "🛡️", "نظامی", 400, 35, 25, 15, 15),
    "training_speed": ("سرعت آموزش سرباز", "⏱️", "نظامی", 400, 40, 30, 20, 15),

    "food_production": ("تولید غذا", "🌾", "اقتصادی", 100, 20, 10, 10, 0),
    "wood_production": ("تولید چوب", "🪵", "اقتصادی", 100, 20, 10, 10, 0),
    "stone_production": ("تولید سنگ", "🪨", "اقتصادی", 100, 20, 10, 10, 5),
    "iron_production": ("تولید آهن", "⚙️", "اقتصادی", 100, 25, 15, 10, 10),

    "build_speed": ("سرعت ساخت‌وساز", "🏗️", "توسعه", 100, 30, 20, 20, 5),
    "research_speed": ("سرعت تحقیقات", "📚", "توسعه", 100, 35, 20, 20, 10),
    "march_capacity": ("ظرفیت اعزام ارتش", "🚩", "توسعه", 100, 40, 25, 15, 10),

    "wall_defense": ("استحکام دیوار", "🧱", "دفاعی", 100, 25, 20, 20, 10),
    "hospital_capacity": ("ظرفیت بیمارستان", "🏥", "دفاعی", 100, 30, 20, 15, 10),
    "watchtower_range": ("برد دیده‌بانی", "🔭", "دفاعی", 100, 30, 15, 20, 10)
}


def finish_research(c, player_id):
    now = time.time()
    job = c.execute(
        """SELECT * FROM research_queue
           WHERE player_id=? AND completes_at<=?""",
        (player_id, now)
    ).fetchone()

    if job:
        c.execute(
            """INSERT INTO research_levels(player_id, tech, level)
               VALUES(?,?,?)
               ON CONFLICT(player_id,tech)
               DO UPDATE SET level=excluded.level""",
            (player_id, job["tech"], job["target_level"])
        )
        c.execute(
            "DELETE FROM research_queue WHERE id=?",
            (job["id"],)
        )
        c.commit()


@app.route("/university", methods=["GET", "POST"])
def university():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    finish_research(c, p["id"])

    if request.method == "POST":
        c.execute("BEGIN IMMEDIATE")

    university_building = c.execute(
        """SELECT level FROM buildings
           WHERE player_id=? AND name='university'""",
        (p["id"],)
    ).fetchone()

    university_level = university_building["level"] if university_building else 0

    if university_level < 1:
        c.close()
        return page(
            '<div class="card">ابتدا دانشگاه را در شهر بساز.'
            '<br><a href="/game">بازگشت</a></div>'
        )

    if request.method == "POST":
        tech = request.form.get("tech", "")

        if tech not in RESEARCH:
            c.close()
            return redirect("/university")

        active = c.execute(
            "SELECT id FROM research_queue WHERE player_id=?",
            (p["id"],)
        ).fetchone()

        if active:
            c.close()
            return page(
                '<div class="card">یک تحقیق در حال انجام است. '
                'ابتدا آن را به پایان برسان.'
                '<br><a href="/university">بازگشت</a></div>'
            )

        info = RESEARCH[tech]
        title, emoji, category, maximum, base_coins, base_food, base_wood, base_iron = info

        current_row = c.execute(
            """SELECT level FROM research_levels
               WHERE player_id=? AND tech=?""",
            (p["id"], tech)
        ).fetchone()

        current_level = current_row["level"] if current_row else 0
        target = current_level + 1

        if target > maximum:
            c.close()
            return redirect("/university")

        # هزینه بر اساس سطح بعدی
        costs = {
            "coins": base_coins * target,
            "food": base_food * target,
            "wood": base_wood * target,
            "iron": base_iron * target
        }

        if not is_admin(p):
            amounts = (
                costs["coins"], costs["food"],
                costs["wood"], costs["iron"]
            )
            cur = c.execute(
                """UPDATE players SET
                   coins=coins-?, food=food-?,
                   wood=wood-?, iron=iron-?
                   WHERE id=?
                   AND coins>=? AND food>=?
                   AND wood>=? AND iron>=?""",
                amounts + (p["id"],) + amounts
            )

            if cur.rowcount != 1:
                c.rollback()
                c.close()
                return page(
                    '<div class="card">منابع کافی برای این تحقیق نداری.'
                    '<br><a href="/university">بازگشت</a></div>'
                )

        duration = target * 10

        c.execute(
            """INSERT INTO research_queue
               (player_id, tech, target_level, completes_at)
               VALUES(?,?,?,?)""",
            (p["id"], tech, target, time.time() + duration)
        )

        c.commit()
        c.close()
        return redirect("/university")

    levels = c.execute(
        "SELECT tech, level FROM research_levels WHERE player_id=?",
        (p["id"],)
    ).fetchall()
    level_map = {row["tech"]: row["level"] for row in levels}

    job = c.execute(
        "SELECT * FROM research_queue WHERE player_id=?",
        (p["id"],)
    ).fetchone()

    cards = ""
    for tech, info in RESEARCH.items():
        title, emoji, category, maximum, bc, bf, bw, bi = info
        level = level_map.get(tech, 0)
        target = level + 1

        if target <= maximum:
            cost_html = (
                f"طلا: {bc*target:,} | غذا: {bf*target:,}<br>"
                f"چوب: {bw*target:,} | آهن: {bi*target:,}"
            )
            duration = target * 10
            button = f"""
            <form method="post">
              <input type="hidden" name="tech" value="{tech}">
              <button type="submit">شروع تحقیق سطح {target}</button>
            </form>
            """
        else:
            cost_html = "تحقیق به حداکثر سطح رسیده است."
            duration = 0
            button = '<div class="status ok">⭐ حداکثر سطح</div>'

        cards += f"""
        <div class="building">
          <h3>{emoji} {title}</h3>
          <div class="small">شاخه: {category}</div>
          <div class="building-level">سطح {level} / {maximum}</div>
          <div class="small">{cost_html}</div>
          <div class="small">زمان تحقیق بعدی: {duration} ثانیه</div>
          {button}
        </div>
        """

    if job:
        info = RESEARCH[job["tech"]]
        remaining = max(0, int(job["completes_at"] - time.time()))
        queue_html = f"""
        <div class="building">
          <h3>🔬 {info[0]}</h3>
          <div>در حال تحقیق سطح {job['target_level']}</div>
          <div class="building-level">زمان باقی‌مانده: {remaining} ثانیه</div>
        </div>
        """
    else:
        queue_html = '<div class="small">در حال حاضر تحقیقی در صف نیست.</div>'

    c.close()

    return page(f"""
    <div class="hero">
      <div class="castle-icon">🏛️</div>
      <div class="king-name">دانشگاه پادشاهی</div>
      <div class="level">سطح دانشگاه: {university_level}</div>
    </div>

    <div class="section-title">🔬 صف تحقیقات</div>
    <div class="building-grid">{queue_html}</div>

    <div class="section-title">⚔️ تحقیقات نظامی، حداکثر ۴۰۰</div>
    <div class="building-grid">
      {''.join(cards.split('</div>')[:0])}
    </div>

    <div class="building-grid">
      {''.join(
        f'<div class="building"><h3>{RESEARCH[k][1]} {RESEARCH[k][0]}</h3>'
        f'<div class="small">سطح {level_map.get(k,0)} / ۴۰۰</div>'
        f'<div class="small">هزینه سطح بعد: طلا {RESEARCH[k][4]*(level_map.get(k,0)+1):,}، '
        f'غذا {RESEARCH[k][5]*(level_map.get(k,0)+1):,}، '
        f'چوب {RESEARCH[k][6]*(level_map.get(k,0)+1):,}، '
        f'آهن {RESEARCH[k][7]*(level_map.get(k,0)+1):,}</div>'
        f'<form method="post"><input type="hidden" name="tech" value="{k}">'
        f'<button {"disabled" if level_map.get(k,0)>=400 else ""}>شروع تحقیق</button></form></div>'
        for k in RESEARCH if RESEARCH[k][2] == "نظامی"
      )}
    </div>

    <div class="section-title">🌾 تحقیقات اقتصادی، حداکثر ۱۰۰</div>
    <div class="building-grid">
      {''.join(
        f'<div class="building"><h3>{RESEARCH[k][1]} {RESEARCH[k][0]}</h3>'
        f'<div class="building-level">سطح {level_map.get(k,0)} / ۱۰۰</div>'
        f'<form method="post"><input type="hidden" name="tech" value="{k}">'
        f'<button {"disabled" if level_map.get(k,0)>=100 else ""}>شروع تحقیق</button></form></div>'
        for k in RESEARCH if RESEARCH[k][2] == "اقتصادی"
      )}
    </div>

    <div class="section-title">🏗️ تحقیقات توسعه، حداکثر ۱۰۰</div>
    <div class="building-grid">
      {''.join(
        f'<div class="building"><h3>{RESEARCH[k][1]} {RESEARCH[k][0]}</h3>'
        f'<div class="building-level">سطح {level_map.get(k,0)} / ۱۰۰</div>'
        f'<form method="post"><input type="hidden" name="tech" value="{k}">'
        f'<button {"disabled" if level_map.get(k,0)>=100 else ""}>شروع تحقیق</button></form></div>'
        for k in RESEARCH if RESEARCH[k][2] == "توسعه"
      )}
    </div>

    <div class="section-title">🛡️ تحقیقات دفاعی، حداکثر ۱۰۰</div>
    <div class="building-grid">
      {''.join(
        f'<div class="building"><h3>{RESEARCH[k][1]} {RESEARCH[k][0]}</h3>'
        f'<div class="building-level">سطح {level_map.get(k,0)} / ۱۰۰</div>'
        f'<form method="post"><input type="hidden" name="tech" value="{k}">'
        f'<button {"disabled" if level_map.get(k,0)>=100 else ""}>شروع تحقیق</button></form></div>'
        for k in RESEARCH if RESEARCH[k][2] == "دفاعی"
      )}
    </div>

    <div class="menu">
      <a href="/university">🔄 تازه‌سازی</a>
      <a href="/game">🏰 بازگشت به قلعه</a>
    </div>
    """)




# دشمنان NPC بازی
BATTLE_ENEMIES = {
    "goblins": {
        "name": "اردوگاه گابلین‌ها",
        "power": 350,
        "coins": 800,
        "food": 1200,
        "wood": 500
    },
    "bandits": {
        "name": "قلعه راهزنان",
        "power": 900,
        "coins": 1800,
        "food": 2500,
        "wood": 1200
    },
    "dark_king": {
        "name": "پادشاه تاریکی",
        "power": 2200,
        "coins": 4500,
        "food": 5000,
        "wood": 2500
    }
}

BATTLE_UNITS = {
    "infantry": ("پیاده‌نظام", 10, "infantry_attack"),
    "archers": ("کماندار", 12, "archer_attack"),
    "cavalry": ("سواره‌نظام", 18, "cavalry_attack"),
    "siege": ("ماشین محاصره", 25, "siege_attack")
}


@app.route("/battle", methods=["GET", "POST"])
def battle():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    message = ""
    result = request.args.get("result", "")

    if result == "win":
        message = "🏆 پیروزی! گزارش نبرد ثبت شد."
    elif result == "lose":
        message = "⚔️ شکست خوردی. گزارش نبرد ثبت شد."
    elif result == "invalid":
        message = "تعداد نیروها نامعتبر است."
    elif result == "empty":
        message = "هیچ نیرویی برای اعزام انتخاب نکردی."

    if request.method == "POST":
        enemy_id = request.form.get("enemy", "")
        enemy = BATTLE_ENEMIES.get(enemy_id)

        if not enemy:
            c.close()
            return redirect("/battle?result=invalid")

        player = c.execute(
            "SELECT * FROM players WHERE id=?",
            (p["id"],)
        ).fetchone()

        research_rows = c.execute(
            "SELECT tech,level FROM research_levels WHERE player_id=?",
            (p["id"],)
        ).fetchall()
        research = {r["tech"]: r["level"] for r in research_rows}

        sent_units = {}
        sent_total = 0
        attack_power = 0

        for key, (title, base, tech) in BATTLE_UNITS.items():
            try:
                quantity = int(request.form.get(key, "0"))
            except (TypeError, ValueError):
                quantity = -1

            available = int(player[key])
            if quantity < 0 or quantity > available:
                c.close()
                return redirect("/battle?result=invalid")

            sent_units[key] = quantity
            sent_total += quantity

            tech_level = min(400, max(0, int(research.get(tech, 0))))
            multiplier = 1 + tech_level * 0.0025
            attack_power += int(quantity * base * multiplier)

        if sent_total <= 0:
            c.close()
            return redirect("/battle?result=empty")

        enemy_power = enemy["power"]
        effective_power = int(attack_power * random.uniform(0.90, 1.10))
        won = effective_power >= enemy_power

        # تلفات فقط در چارچوب محاسبات بازی
        loss_rate = (
            random.uniform(0.04, 0.12)
            if won else random.uniform(0.18, 0.35)
        )
        total_losses = min(
            sent_total,
            int(sent_total * loss_rate)
        )

        losses_by_unit = {}
        remaining_losses = total_losses

        # توزیع تلفات میان نیروهای اعزامی
        for key in BATTLE_UNITS:
            count = sent_units[key]
            if count == 0:
                losses = 0
            else:
                losses = min(
                    count,
                    round(total_losses * count / sent_total)
                )
            losses_by_unit[key] = losses
            remaining_losses -= losses

        # اصلاح اختلاف گرد کردن
        for key in BATTLE_UNITS:
            if remaining_losses <= 0:
                break
            available_loss = sent_units[key] - losses_by_unit[key]
            extra = min(available_loss, remaining_losses)
            losses_by_unit[key] += extra
            remaining_losses -= extra

        if won:
            reward_coins = enemy["coins"]
            reward_food = enemy["food"]
            reward_wood = enemy["wood"]
            outcome = "پیروزی"
        else:
            reward_coins = 0
            reward_food = 0
            reward_wood = 0
            outcome = "شکست"

        # ثبت نیروهای باقی‌مانده و منابع در دیتابیس
        for key in BATTLE_UNITS:
            new_count = int(player[key]) - losses_by_unit[key]
            c.execute(
                f"UPDATE players SET {key}=? WHERE id=?",
                (new_count, p["id"])
            )

        c.execute("""
            UPDATE players
            SET troops=MAX(0,troops-?),
                coins=coins+?,
                food=food+?,
                wood=wood+?
            WHERE id=?
        """, (
            total_losses,
            reward_coins,
            reward_food,
            reward_wood,
            p["id"]
        ))

        c.execute("""
            INSERT INTO battle_reports(
                player_id,enemy_name,result,sent,losses,
                attack_power,enemy_power,reward_coins,
                reward_food,reward_wood,created_at
            )
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
        """, (
            p["id"],
            enemy["name"],
            outcome,
            sent_total,
            total_losses,
            attack_power,
            enemy_power,
            reward_coins,
            reward_food,
            reward_wood,
            time.time()
        ))

        c.commit()
        c.close()

        return redirect(
            "/battle?result=" + ("win" if won else "lose")
        )

    # اطلاعات نیروهای فعلی
    player = c.execute(
        "SELECT * FROM players WHERE id=?",
        (p["id"],)
    ).fetchone()

    forms_html = ""
    for enemy_id, enemy in BATTLE_ENEMIES.items():
        unit_inputs = ""
        for key, (title, base, tech) in BATTLE_UNITS.items():
            unit_inputs += f"""
            <label>{title} (موجود: {player[key]:,})</label>
            <input type="number" name="{key}" min="0"
                   max="{player[key]}" value="0">
            """

        forms_html += f"""
        <div class="building">
          <h3>🏴 {enemy['name']}</h3>
          <div class="building-level">
            قدرت دفاعی دشمن: {enemy['power']:,}
          </div>
          <form method="post">
            <input type="hidden" name="enemy" value="{enemy_id}">
            {unit_inputs}
            <button type="submit">⚔️ اعزام ارتش</button>
          </form>
        </div>
        """

    reports = c.execute("""
        SELECT * FROM battle_reports
        WHERE player_id=?
        ORDER BY id DESC LIMIT 15
    """, (p["id"],)).fetchall()

    reports_html = ""
    for r in reports:
        color = "ok" if r["result"] == "پیروزی" else "bad"
        date_text = time.strftime(
            "%Y/%m/%d %H:%M",
            time.localtime(r["created_at"])
        )
        reports_html += f"""
        <div class="building">
          <h3>{r['enemy_name']}</h3>
          <div class="{color}">نتیجه: {r['result']}</div>
          <div class="small">تاریخ: {date_text}</div>
          <div class="small">
            اعزام: {r['sent']:,} | تلفات: {r['losses']:,}
          </div>
          <div class="small">
            قدرت ارتش: {r['attack_power']:,}
            | قدرت دشمن: {r['enemy_power']:,}
          </div>
          <div class="small">
            پاداش: طلا {r['reward_coins']:,}
            | غذا {r['reward_food']:,}
            | چوب {r['reward_wood']:,}
          </div>
        </div>
        """

    c.close()

    return page(f"""
    <div class="hero">
      <div class="castle-icon">⚔️</div>
      <div class="king-name">میدان نبرد</div>
      <div class="level">اعزام ارتش و نبرد با دشمنان</div>
    </div>

    <div class="building">{message}</div>

    <div class="section-title">🏴 انتخاب دشمن</div>
    <div class="building-grid">{forms_html}</div>

    <div class="section-title">📜 گزارش نبردهای گذشته</div>
    <div class="building-grid">
      {reports_html if reports_html else
       '<div class="building">هنوز نبردی ثبت نشده است.</div>'}
    </div>

    <div class="menu">
      <a href="/game">🏰 بازگشت به قلعه</a>
      <a href="/training">⚔️ آموزش نیرو</a>
    </div>
    """)




# گزارش حمله میان بازیکنان
_pvp_db = db()
_pvp_db.execute("""
CREATE TABLE IF NOT EXISTS pvp_battles(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attacker_id INTEGER NOT NULL,
    defender_id INTEGER NOT NULL,
    attacker_name TEXT NOT NULL,
    defender_name TEXT NOT NULL,
    result TEXT NOT NULL,
    attacker_sent INTEGER NOT NULL,
    attacker_losses INTEGER NOT NULL,
    defender_losses INTEGER NOT NULL,
    attacker_power INTEGER NOT NULL,
    defender_power INTEGER NOT NULL,
    loot_coins INTEGER NOT NULL DEFAULT 0,
    loot_food INTEGER NOT NULL DEFAULT 0,
    loot_wood INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
)
""")
_pvp_db.commit()
_pvp_db.close()



def pvp_power(player, research, wall_level=0):
    bases = {
        "infantry": (10, "infantry_attack"),
        "archers": (12, "archer_attack"),
        "cavalry": (18, "cavalry_attack"),
        "siege": (25, "siege_attack")
    }
    total = 0
    for key, (base, tech) in bases.items():
        level = min(400, max(0, int(research.get(tech, 0))))
        total += int(player[key] * base * (1 + level * 0.0025))

    defense_level = min(
        400, max(0, int(research.get("army_defense", 0)))
    )
    total = int(total * (1 + defense_level * 0.0025))
    total = int(total * (1 + min(30, wall_level) * 0.03))
    return total


def pvp_losses(counts, total_losses):
    total = sum(counts.values())
    result = {key: 0 for key in counts}
    if total <= 0 or total_losses <= 0:
        return result

    left = min(total, total_losses)
    for key, count in counts.items():
        loss = min(count, int(total_losses * count / total))
        result[key] = loss
        left -= loss

    for key, count in counts.items():
        if left <= 0:
            break
        extra = min(count - result[key], left)
        result[key] += extra
        left -= extra

    return result


@app.route("/kingdoms")
def kingdoms():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    players = c.execute("""
        SELECT id, username, castle, troops
        FROM players
        WHERE id != ?
        ORDER BY castle DESC, troops DESC
    """, (p["id"],)).fetchall()
    c.close()

    cards = ""
    for enemy in players:
        name = html.escape(str(enemy["username"]))
        cards += f"""
        <div class="building">
          <h3>👑 {name}</h3>
          <div class="building-level">
            قلعه سطح {enemy['castle']}
          </div>
          <div class="small">
            مجموع نیروها: {enemy['troops']:,}
          </div>
          <a href="/kingdom/{enemy['id']}">مشاهده قلعه</a>
        </div>
        """

    if not cards:
        cards = """
        <div class="building">
          هنوز پادشاه دیگری ثبت‌نام نکرده است.
          برای حمله به بازیکن واقعی، باید حساب دیگری وجود داشته باشد.
        </div>
        """

    return page(f"""
    <div class="hero">
      <div class="castle-icon">🗺️</div>
      <div class="king-name">نقشه پادشاهی</div>
      <div class="level">پادشاهان دیگر امپراتوری</div>
    </div>
    <div class="building-grid">{cards}</div>
    <div class="menu">
      <a href="/game">🏰 قلعه من</a>
      <a href="/battle">⚔️ نبرد NPC</a>
    </div>
    """)


@app.route("/kingdom/<int:target_id>")
def kingdom_detail(target_id):
    p = current()
    if not p:
        return redirect("/")

    if target_id == p["id"]:
        return redirect("/game")

    c = db()
    target = c.execute("""
        SELECT id,username,castle,troops,infantry,archers,cavalry,siege,created_at
        FROM players WHERE id=?
    """, (target_id,)).fetchone()

    if not target:
        c.close()
        return redirect("/kingdoms")

    rows = c.execute("""
        SELECT tech,level FROM research_levels WHERE player_id=?
    """, (target_id,)).fetchall()
    research = {r["tech"]: r["level"] for r in rows}

    wall = c.execute("""
        SELECT level FROM buildings
        WHERE player_id=? AND name='wall'
    """, (target_id,)).fetchone()
    wall_level = wall["level"] if wall else 0

    defense = pvp_power(target, research, wall_level)
    c.close()

    target_peace = peace_remaining(target)
    attacker_peace = peace_remaining(p)

    if target_peace > 0 or attacker_peace > 0:
        if target_peace > 0:
            shield_message = (
                "این قلعه سپر صلح دارد. زمان باقی‌مانده: "
                + peace_format(target_peace)
            )
        else:
            shield_message = (
                "سپر صلح شما فعال است. زمان باقی‌مانده: "
                + peace_format(attacker_peace)
            )

        return page(f"""
        <div class="hero">
          <div class="castle-icon">🛡️</div>
          <div class="king-name">قلعه {html.escape(str(target["username"]))}</div>
          <div class="level">سطح قلعه: {target["castle"]}</div>
        </div>
        <div class="building">
          <h3>🛡️ سپر صلح فعال</h3>
          <div class="small">{shield_message}</div>
          <div class="small">در زمان فعال بودن سپر، حمله ممکن نیست.</div>
        </div>
        <div class="menu">
          <a href="/kingdoms">🗺️ بازگشت به نقشه</a>
          <a href="/game">🏰 قلعه من</a>
        </div>
        """)

    name = html.escape(str(target["username"]))

    return page(f"""
    <div class="hero">
      <div class="castle-icon">🏰</div>
      <div class="king-name">قلعه {name}</div>
      <div class="level">سطح قلعه: {target['castle']}</div>
    </div>

    <div class="building">
      <h3>🛡️ قدرت دفاعی: {defense:,}</h3>
      <div class="small">دیوار قلعه: سطح {wall_level}</div>
      <hr>
      <div class="small">پیاده‌نظام: {target['infantry']:,}</div>
      <div class="small">کماندار: {target['archers']:,}</div>
      <div class="small">سواره‌نظام: {target['cavalry']:,}</div>
      <div class="small">ماشین محاصره: {target['siege']:,}</div>
    </div>

    <div class="section-title">⚔️ انتخاب نیروهای حمله</div>
    <div class="building">
      <form method="post" action="/attack/{target_id}">
        <label>پیاده‌نظام (موجود: {p['infantry']:,})</label>
        <input type="number" name="infantry" min="0"
               max="{p['infantry']}" value="0" required>

        <label>کماندار (موجود: {p['archers']:,})</label>
        <input type="number" name="archers" min="0"
               max="{p['archers']}" value="0" required>

        <label>سواره‌نظام (موجود: {p['cavalry']:,})</label>
        <input type="number" name="cavalry" min="0"
               max="{p['cavalry']}" value="0" required>

        <label>ماشین محاصره (موجود: {p['siege']:,})</label>
        <input type="number" name="siege" min="0"
               max="{p['siege']}" value="0" required>

        <button type="submit">⚔️ حمله به این قلعه</button>
      </form>
    </div>

    <div class="menu">
      <a href="/kingdoms">🗺️ بازگشت به نقشه</a>
      <a href="/game">🏰 قلعه من</a>
    </div>
    """)


@app.route("/attack/<int:target_id>", methods=["POST"])
def attack_player(target_id):
    p = current()
    if not p:
        return redirect("/")

    if target_id == p["id"]:
        return redirect("/kingdoms")

    c = db()

    try:
        c.execute("BEGIN IMMEDIATE")

        attacker = c.execute(
            "SELECT * FROM players WHERE id=?",
            (p["id"],)
        ).fetchone()
        defender = c.execute(
            "SELECT * FROM players WHERE id=?",
            (target_id,)
        ).fetchone()

        if not attacker or not defender:
            c.rollback()
            c.close()
            return redirect("/kingdoms")

        # کنترل سپر صلح در سمت سرور
        if peace_remaining(attacker) > 0:
            c.rollback()
            c.close()
            return redirect("/game")

        if peace_remaining(defender) > 0:
            c.rollback()
            c.close()
            return redirect("/kingdom/" + str(target_id))

        # جلوگیری از حمله‌های پشت سر هم به یک بازیکن
        recent = c.execute("""
            SELECT created_at FROM pvp_battles
            WHERE attacker_id=? AND defender_id=?
            ORDER BY id DESC LIMIT 1
        """, (p["id"], target_id)).fetchone()

        if recent and time.time() - recent["created_at"] < 60:
            c.rollback()
            c.close()
            return redirect("/kingdom/" + str(target_id))

        sent = {}
        sent_total = 0

        for key in ("infantry", "archers", "cavalry", "siege"):
            try:
                amount = int(request.form.get(key, "0"))
            except (ValueError, TypeError):
                amount = -1

            if amount < 0 or amount > int(attacker[key]):
                c.rollback()
                c.close()
                return redirect("/kingdom/" + str(target_id))

            sent[key] = amount
            sent_total += amount

        if sent_total <= 0:
            c.rollback()
            c.close()
            return redirect("/kingdom/" + str(target_id))

        # تحقیقات هر دو پادشاه
        a_rows = c.execute("""
            SELECT tech,level FROM research_levels WHERE player_id=?
        """, (p["id"],)).fetchall()
        d_rows = c.execute("""
            SELECT tech,level FROM research_levels WHERE player_id=?
        """, (target_id,)).fetchall()

        a_research = {r["tech"]: r["level"] for r in a_rows}
        d_research = {r["tech"]: r["level"] for r in d_rows}

        wall = c.execute("""
            SELECT level FROM buildings
            WHERE player_id=? AND name='wall'
        """, (target_id,)).fetchone()
        wall_level = wall["level"] if wall else 0

        # قدرت مهاجم فقط با نیروهای اعزامی محاسبه می‌شود
        attacker_power = 0
        for key, (title, base, tech) in BATTLE_UNITS.items():
            level = min(400, max(0, int(a_research.get(tech, 0))))
            attacker_power += int(
                sent[key] * base * (1 + level * 0.0025)
            )

        defender_power = pvp_power(
            defender, d_research, wall_level
        )

        effective_attack = int(
            attacker_power * random.uniform(0.90, 1.10)
        )
        won = effective_attack > defender_power

        if won:
            attacker_rate = random.uniform(0.05, 0.12)
            defender_rate = random.uniform(0.15, 0.28)
            outcome = "پیروزی"
        else:
            attacker_rate = random.uniform(0.18, 0.30)
            defender_rate = random.uniform(0.03, 0.09)
            outcome = "شکست"

        attacker_losses = pvp_losses(
            sent, int(sent_total * attacker_rate)
        )

        defender_units = {
            key: int(defender[key])
            for key in ("infantry", "archers", "cavalry", "siege")
        }
        defender_total = sum(defender_units.values())
        defender_losses = pvp_losses(
            defender_units,
            int(defender_total * defender_rate)
        )

        lost_a = sum(attacker_losses.values())
        lost_d = sum(defender_losses.values())

        for key in ("infantry", "archers", "cavalry", "siege"):
            c.execute(
                f"UPDATE players SET {key}=? WHERE id=?",
                (int(attacker[key]) - attacker_losses[key], p["id"])
            )
            c.execute(
                f"UPDATE players SET {key}=? WHERE id=?",
                (int(defender[key]) - defender_losses[key], target_id)
            )

        c.execute(
            "UPDATE players SET troops=MAX(0,troops-?) WHERE id=?",
            (lost_a, p["id"])
        )
        c.execute(
            "UPDATE players SET troops=MAX(0,troops-?) WHERE id=?",
            (lost_d, target_id)
        )

        loot_coins = 0
        loot_food = 0
        loot_wood = 0

        if won:
            loot_coins = min(
                int(defender["coins"] * 0.03), 50000
            )
            loot_food = min(
                int(defender["food"] * 0.03), 50000
            )
            loot_wood = min(
                int(defender["wood"] * 0.03), 50000
            )

            c.execute("""
                UPDATE players
                SET coins=coins-?,food=food-?,wood=wood-?
                WHERE id=?
            """, (loot_coins, loot_food, loot_wood, target_id))

            c.execute("""
                UPDATE players
                SET coins=coins+?,food=food+?,wood=wood+?
                WHERE id=?
            """, (loot_coins, loot_food, loot_wood, p["id"]))

        c.execute("""
            INSERT INTO pvp_battles(
                attacker_id,defender_id,attacker_name,defender_name,
                result,attacker_sent,attacker_losses,defender_losses,
                attacker_power,defender_power,loot_coins,loot_food,
                loot_wood,created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            p["id"], target_id,
            attacker["username"], defender["username"],
            outcome, sent_total, lost_a, lost_d,
            attacker_power, defender_power,
            loot_coins, loot_food, loot_wood, time.time()
        ))

        c.commit()
        c.close()

        return redirect("/pvp-reports")

    except Exception:
        c.rollback()
        c.close()
        raise


@app.route("/pvp-reports")
def pvp_reports():
    p = current()
    if not p:
        return redirect("/")

    c = db()
    rows = c.execute("""
        SELECT * FROM pvp_battles
        WHERE attacker_id=? OR defender_id=?
        ORDER BY id DESC LIMIT 30
    """, (p["id"], p["id"])).fetchall()
    c.close()

    cards = ""
    for r in rows:
        is_attacker = r["attacker_id"] == p["id"]
        role = "مهاجم" if is_attacker else "مدافع"
        opponent = (
            r["defender_name"] if is_attacker
            else r["attacker_name"]
        )
        outcome = r["result"]
        if not is_attacker:
            outcome = "شکست" if outcome == "پیروزی" else "پیروزی"

        color = "ok" if outcome == "پیروزی" else "bad"
        date_text = time.strftime(
            "%Y/%m/%d %H:%M",
            time.localtime(r["created_at"])
        )

        cards += f"""
        <div class="building">
          <h3>⚔️ {html.escape(str(opponent))}</h3>
          <div class="small">نقش تو: {role}</div>
          <div class="{color}">نتیجه از دید تو: {outcome}</div>
          <div class="small">تاریخ: {date_text}</div>
          <div class="small">
            تلفات مهاجم: {r['attacker_losses']:,}
            | تلفات مدافع: {r['defender_losses']:,}
          </div>
          <div class="small">
            قدرت مهاجم: {r['attacker_power']:,}
            | قدرت مدافع: {r['defender_power']:,}
          </div>
          <div class="small">
            غنیمت: طلا {r['loot_coins']:,}
            | غذا {r['loot_food']:,}
            | چوب {r['loot_wood']:,}
          </div>
        </div>
        """

    return page(f"""
    <div class="hero">
      <div class="castle-icon">📜</div>
      <div class="king-name">گزارش نبردهای بازیکنان</div>
    </div>
    <div class="building-grid">
      {cards if cards else '<div class="building">هنوز نبردی ثبت نشده است.</div>'}
    </div>
    <div class="menu">
      <a href="/kingdoms">🗺️ نقشه پادشاهی</a>
      <a href="/game">🏰 قلعه من</a>
    </div>
    """)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/")

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
