"""CareerCompass - Intelligent Placement Readiness & Skill Gap Analyzer (Flask)."""
import os, json, sqlite3
from flask import Flask, render_template, request, redirect, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd, numpy as np
from sklearn.metrics.pairwise import cosine_similarity

app = Flask(__name__); app.secret_key = os.getenv("SECRET_KEY", "careercompass-dev")
MYSQL = os.getenv("MYSQL_HOST")  # set MYSQL_HOST/USER/PASSWORD/DB to use MySQL, else SQLite

def db():
    if "db" not in g:
        if MYSQL:
            import pymysql
            g.db = pymysql.connect(host=MYSQL, user=os.getenv("MYSQL_USER", "root"), password=os.getenv("MYSQL_PASSWORD", ""),
                                   database=os.getenv("MYSQL_DB", "careercompass"), autocommit=True)
        else:
            g.db = sqlite3.connect("careercompass.db")
            g.db.executescript("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT,name,email UNIQUE,pw);"
                               "CREATE TABLE IF NOT EXISTS profile(user_id INTEGER PRIMARY KEY,data TEXT);")
    return g.db

def q(sql, args=(), one=False, commit=False):
    c = db().cursor(); c.execute(sql.replace("?", "%s") if MYSQL else sql, args)
    if commit: db().commit(); return None
    rows = c.fetchall(); return (rows[0] if rows else None) if one else rows

@app.teardown_appcontext
def close(_):
    d = g.pop("db", None)
    if d: d.close()

# ---- Form screens (the 6 input screens from the design) ----
LEVELS = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}
SKILLS = ["Python", "Java", "SQL", "HTML/CSS/JS", "Flask", "Data Structures", "System Design", "Machine Learning", "Communication", "Problem Solving"]
STEPS = {
    "profile": ("Student Profile", [("full_name", "Full Name", "text"), ("branch", "Branch / Stream", "text"), ("college", "College / University", "text"),
                ("cgpa", "CGPA (out of 10)", "number"), ("year", "Year of Study", "number")]),
    "skills": ("Skills & Proficiency", [(f"skill_{s}", s, "level") for s in SKILLS]),
    "projects": ("Projects & Experience", [("projects", "Projects (one per line)", "area"), ("internships", "Internships / Experience (one per line)", "area")]),
    "certs": ("Certifications & Achievements", [("certs", "Certifications (one per line)", "area"), ("achievements", "Achievements (optional)", "area")]),
    "preferences": ("Career Preference", [("role", "Target Role", "text"), ("company_type", "Preferred Company Type", "text")]),
}
ORDER = list(STEPS)

# ---- Analysis engine (pandas / numpy / scikit-learn) ----
COMPANIES = pd.DataFrame([
    ("TCS", "Software Developer", {"Java": 2, "SQL": 2, "Data Structures": 2, "Communication": 2}),
    ("Infosys", "Systems Engineer", {"Python": 2, "SQL": 2, "Problem Solving": 2, "Communication": 2}),
    ("Wipro", "Project Engineer", {"Java": 1, "SQL": 2, "HTML/CSS/JS": 2, "Communication": 2}),
    ("Accenture", "Associate Engineer", {"Python": 2, "Data Structures": 2, "System Design": 2, "Problem Solving": 2}),
    ("Cognizant", "Programmer Analyst", {"Java": 2, "SQL": 2, "Flask": 1, "Data Structures": 2}),
    ("Zoho", "Member Technical Staff", {"Data Structures": 3, "Problem Solving": 3, "System Design": 2, "Python": 2}),
], columns=["company", "role", "req"])

def vec(d): return np.array([d.get(s, 0) for s in SKILLS], dtype=float)

def analyse(p):
    mine = {s: LEVELS.get(p.get(f"skill_{s}"), 0) for s in SKILLS}
    lines = lambda k: [x for x in (p.get(k) or "").splitlines() if x.strip()]
    academic = min(float(p.get("cgpa") or 0) / 10, 1) * 100
    skills = np.mean([min(v / 3, 1) for v in mine.values()]) * 100
    projects = min(len(lines("projects")) / 3, 1) * 100
    experience = min((len(lines("internships")) + len(lines("certs"))) / 3, 1) * 100
    score = round(.25 * academic + .35 * skills + .2 * projects + .2 * experience)
    level = "Excellent" if score >= 80 else "Good" if score >= 65 else "Average" if score >= 45 else "Needs work"
    wanted = pd.Series([max(r.get(s, 0) for r in COMPANIES.req) for s in SKILLS], index=SKILLS)
    gaps = [(s, int(wanted[s]), mine[s]) for s in SKILLS if mine[s] < wanted[s]]
    gaps.sort(key=lambda x: x[1] - x[2], reverse=True)
    sim = cosine_similarity([vec(mine)], [vec(r) for r in COMPANIES.req])[0] if any(mine.values()) else np.zeros(len(COMPANIES))
    rows = []
    for (_, c), s in zip(COMPANIES.iterrows(), sim):
        need = [k for k, v in c.req.items() if mine.get(k, 0) < v]
        rows.append(dict(company=c.company, role=c.role, match=round(s * 100), missing=need,
                         status="Eligible" if not need and s > .6 else "Partially eligible" if len(need) <= 2 else "Not eligible"))
    rows.sort(key=lambda r: r["match"], reverse=True)
    tips = [f"Move {g[0]} to {['', 'Beginner', 'Intermediate', 'Advanced'][g[1]]} level" for g in gaps[:4]]
    if projects < 100: tips.append("Add more projects (aim for 3) with GitHub links")
    if experience < 100: tips.append("Add an internship or certification")
    return dict(score=score, level=level, parts=dict(Academic=round(academic), Skills=round(skills), Projects=round(projects), Experience=round(experience)),
                mine=mine, gaps=gaps, companies=rows, tips=tips)

def get_profile():
    r = q("SELECT data FROM profile WHERE user_id=?", (session["uid"],), one=True)
    return json.loads(r[0]) if r else {}

@app.before_request
def guard():
    if request.endpoint not in ("login", "register", "static") and "uid" not in session:
        return redirect("/login")

@app.route("/")
def home(): return redirect("/step/profile")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT id,name,pw FROM users WHERE email=?", (request.form["email"].strip().lower(),), one=True)
        if u and check_password_hash(u[2], request.form["password"]):
            session.update(uid=u[0], name=u[1]); return redirect("/")
        flash("Email or password is incorrect.")
    return render_template("login.html", mode="login")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        try:
            q("INSERT INTO users(name,email,pw) VALUES(?,?,?)", (request.form["name"], request.form["email"].strip().lower(),
              generate_password_hash(request.form["password"])), commit=True)
            flash("Account created. Please log in."); return redirect("/login")
        except Exception: flash("That email is already registered.")
    return render_template("login.html", mode="register")

@app.route("/logout")
def logout(): session.clear(); return redirect("/login")

@app.route("/step/<name>", methods=["GET", "POST"])
def step(name):
    if name not in STEPS: return redirect("/")
    p = get_profile()
    if request.method == "POST":
        p.update({k: v for k, v in request.form.items()})
        q("DELETE FROM profile WHERE user_id=?", (session["uid"],), commit=True)
        q("INSERT INTO profile(user_id,data) VALUES(?,?)", (session["uid"], json.dumps(p)), commit=True)
        i = ORDER.index(name)
        return redirect(f"/step/{ORDER[i+1]}" if i + 1 < len(ORDER) else "/reports")
    return render_template("step.html", name=name, title=STEPS[name][0], fields=STEPS[name][1], p=p, levels=LEVELS, nxt=ORDER.index(name) + 1 == len(ORDER))

@app.route("/reports")
def reports(): return render_template("reports.html", r=analyse(get_profile()), p=get_profile())

if __name__ == "__main__": app.run(debug=True)
