"""CareerCompass - Intelligent Placement Readiness & Skill Gap Analyzer (Flask)."""
import os, json, sqlite3, random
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
    asm = assess_result(p)
    if asm: score = round(.6 * asm["total"] + .4 * score)  # assessment marks carry 60% of readiness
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
    parts = dict(Academic=round(academic), Skills=round(skills), Projects=round(projects), Experience=round(experience))
    if asm: parts["Assessment"] = asm["total"]
    return dict(score=score, level=level, parts=parts, no_assess=not asm,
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

# ---- Placement Readiness Assessment (20 MCQs, 4 categories) ----
DSA, CORE, TECH, GK = "Data Structures & Algorithms", "Core Concepts", "Technical Aptitude", "General Knowledge"
QUESTIONS = [
 (DSA, "Which principle does a stack follow?", ["FIFO", "LIFO", "Random access", "Priority order"], 1),
 (DSA, "Time complexity of binary search?", ["O(n)", "O(log n)", "O(n log n)", "O(1)"], 1),
 (DSA, "Which data structure follows FIFO?", ["Stack", "Queue", "Tree", "Graph"], 1),
 (DSA, "Which sort has O(n log n) worst-case time?", ["Bubble sort", "Merge sort", "Quick sort", "Insertion sort"], 1),
 (DSA, "Which BST traversal gives sorted order?", ["Preorder", "Inorder", "Postorder", "Level order"], 1),
 (CORE, "Which SQL command retrieves data?", ["GET", "SELECT", "FETCH", "EXTRACT"], 1),
 (CORE, "Which OOP concept hides internal data?", ["Inheritance", "Encapsulation", "Polymorphism", "Recursion"], 1),
 (CORE, "Which part of an OS manages processes and memory?", ["Compiler", "Kernel", "Assembler", "Loader"], 1),
 (CORE, "A primary key must be...", ["Allowed to be NULL", "Unique for each row", "Duplicated", "Always text"], 1),
 (CORE, "HTTP status code for 'Not Found'?", ["200", "301", "404", "500"], 2),
 (TECH, "Next number: 2, 6, 12, 20, ?", ["28", "30", "32", "36"], 1),
 (TECH, "5 machines make 5 items in 5 min. 100 machines make 100 items in?", ["100 min", "20 min", "5 min", "1 min"], 2),
 (TECH, "Binary of decimal 10?", ["1010", "1100", "1001", "1110"], 0),
 (TECH, "Output of print(2**3) in Python?", ["6", "8", "9", "5"], 1),
 (TECH, "Average of 10, 20, 30, 40?", ["20", "25", "30", "35"], 1),
 (GK, "CPU stands for?", ["Central Processing Unit", "Computer Personal Unit", "Central Program Utility", "Core Processing Utility"], 0),
 (GK, "Who created Python?", ["James Gosling", "Guido van Rossum", "Dennis Ritchie", "Linus Torvalds"], 1),
 (GK, "Android is developed by?", ["Apple", "Google", "Microsoft", "IBM"], 1),
 (GK, "HTML stands for?", ["HyperText Markup Language", "High Text Machine Language", "HyperTool Multi Language", "Home Text Markup Link"], 0),
 (GK, "Git is mainly used for?", ["Version control", "Image editing", "Web hosting", "Antivirus"], 0),
 (DSA, "Which data structure does BFS use?", ["Stack", "Queue", "Heap", "Set"], 1),
 (DSA, "Worst-case time of linear search?", ["O(1)", "O(log n)", "O(n)", "O(n^2)"], 2),
 (CORE, "Which SQL clause filters rows?", ["GROUP BY", "ORDER BY", "WHERE", "LIMIT"], 2),
 (CORE, "Which OSI layer handles routing?", ["Physical", "Network", "Session", "Application"], 1),
 (TECH, "What is 15% of 200?", ["20", "25", "30", "35"], 2),
 (TECH, "Next number: 1, 4, 9, 16, ?", ["20", "24", "25", "36"], 2),
 (GK, "Which language styles web pages?", ["SQL", "CSS", "Java", "C"], 1),
 (GK, "Which company makes the Chrome browser?", ["Mozilla", "Google", "Apple", "Opera"], 1),
 # Add more questions here: (category, "question", [4 options], index_of_correct_option)
]
PER_CAT = 5  # questions picked from each category per attempt (4 categories x 5 = 20)
from questions_bank import BANK  # extra questions live in questions_bank.py
_k = {"DSA": DSA, "CORE": CORE, "TECH": TECH, "GK": GK}
QUESTIONS += [(_k[c], q, o, a) for c, q, o, a in BANK]
def _mix(i, x):  # fixed shuffle of options so the correct answer is not always in the same spot
    c, t, o, a = x; ans = o[a]; o = o[:]; random.Random(i).shuffle(o); return (c, t, o, o.index(ans))
QUESTIONS[:] = [_mix(i, x) for i, x in enumerate(QUESTIONS)]

def pick_quiz():
    chosen = []
    for cat in (DSA, CORE, TECH, GK):
        ids = [i for i, x in enumerate(QUESTIONS) if x[0] == cat]
        chosen += random.sample(ids, min(PER_CAT, len(ids)))
    random.shuffle(chosen); return chosen

def assess_result(p):
    ans = p.get("answers")
    if not ans: return None
    quiz = p.get("quiz") or list(range(min(20, len(QUESTIONS))))
    cats = {}
    for pos, qi in enumerate(quiz):
        c, a = QUESTIONS[qi][0], QUESTIONS[qi][3]
        t = cats.setdefault(c, [0, 0]); t[1] += 1; t[0] += ans.get(str(pos)) == a
    right = sum(v[0] for v in cats.values())
    total = round(right / len(quiz) * 100)
    return dict(total=total, right=right, n=len(quiz), answered=len(ans), cats={c: round(v[0] / v[1] * 100) for c, v in cats.items()},
                level="Excellent" if total >= 80 else "Good" if total >= 65 else "Average" if total >= 45 else "Needs work")

def save_profile(p):
    q("DELETE FROM profile WHERE user_id=?", (session["uid"],), commit=True)
    q("INSERT INTO profile(user_id,data) VALUES(?,?)", (session["uid"], json.dumps(p)), commit=True)

@app.route("/assessment/restart")
def restart():
    p = get_profile(); p.pop("answers", None); p.pop("quiz", None); save_profile(p); return redirect("/assessment/0")

@app.route("/assessment/<int:n>", methods=["GET", "POST"])
def question(n):
    p = get_profile(); ans = p.setdefault("answers", {}); quiz = p.get("quiz")
    if not quiz: quiz = p["quiz"] = pick_quiz(); save_profile(p)
    if n >= len(quiz): return redirect("/assessment/results")
    if request.method == "POST":
        if request.form.get("skip"): ans.pop(str(n), None)
        elif request.form.get("opt"): ans[str(n)] = int(request.form["opt"])
        save_profile(p)
        return redirect(f"/assessment/{n+1}" if n + 1 < len(quiz) else "/assessment/results")
    return render_template("assessment.html", n=n, total=len(quiz), q=QUESTIONS[quiz[n]], sel=ans.get(str(n)))

@app.route("/assessment/results")
def assessment_results():
    r = assess_result(get_profile())
    return render_template("result.html", r=r, p=get_profile()) if r else redirect("/assessment/0")

if __name__ == "__main__": app.run(debug=True)
