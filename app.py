"""Bibliothèque universitaire - application Flask + SQLite.
Lancer :  pip install -r requirements.txt   puis   python app.py   ->  http://127.0.0.1:5000
La base 'bibliotheque.db' est créée automatiquement depuis schema.sql."""
import os, sqlite3
from io import BytesIO
from pathlib import Path
from datetime import date, timedelta
from flask import Flask, g, request, redirect, url_for, flash, render_template, abort, Response
from PIL import Image, ImageOps
from jinja2 import DictLoader, ChoiceLoader
from flask import session
from werkzeug.security import generate_password_hash, check_password_hash
import secrets

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "bibliotheque.db")
app = Flask(__name__)
app.secret_key = os.getenv("STRIX_SECRET") or os.getenv("ROCHD_SECRET") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
COVER_LIMIT = 5 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = COVER_LIMIT + 256 * 1024  # Enveloppe multipart
CONFIGURED_PASSWORD = os.getenv("STRIX_ADMIN_PASSWORD") or os.getenv("ROCHD_ADMIN_PASSWORD")
STAFF_PASSWORD = CONFIGURED_PASSWORD or secrets.token_urlsafe(12)

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close(_):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    if not os.path.exists(DB):
        c = sqlite3.connect(DB)
        c.executescript(open(os.path.join(BASE, "schema.sql"), encoding="utf8").read())
        c.close()
    with sqlite3.connect(DB) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS compte(id_adherent INTEGER PRIMARY KEY REFERENCES adherent ON DELETE CASCADE,
            hash TEXT NOT NULL, version TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS favori(id_adherent INTEGER REFERENCES adherent ON DELETE CASCADE,
            isbn TEXT REFERENCES ouvrage ON DELETE CASCADE ON UPDATE CASCADE, PRIMARY KEY(id_adherent,isbn));
        CREATE TABLE IF NOT EXISTS prolongation(id_emprunt INTEGER PRIMARY KEY REFERENCES emprunt ON DELETE CASCADE);
        """)
        # Une seule importation permet ensuite de retirer une couverture, même après redémarrage.
        if conn.execute("PRAGMA user_version").fetchone()[0] == 0:
            conn.execute("BEGIN IMMEDIATE")
            if not any(col[1] == "couverture" for col in conn.execute("PRAGMA table_info(ouvrage)")):
                conn.execute("ALTER TABLE ouvrage ADD COLUMN couverture BLOB")
            for image in (Path(BASE) / "covers").glob("*.jpg"):
                conn.execute("UPDATE ouvrage SET couverture=? WHERE isbn=? AND couverture IS NULL",
                             (image.read_bytes(), image.stem))
            conn.execute("PRAGMA user_version = 1")

def q(sql, *a): return db().execute(sql, a).fetchall()
def q1(sql, *a): return db().execute(sql, a).fetchone()

def run(sql, *a, ok="Opération effectuée."):
    """Exécute une écriture ; les règles métier (triggers, CHECK, FK) remontent comme erreurs."""
    try:
        db().execute(sql, a); db().commit(); flash(ok, "ok"); return True
    except sqlite3.Error as e:
        db().rollback(); flash("Refusé : " + str(e), "err"); return False

def back(default="index"):
    return redirect(request.referrer or url_for(default))

# ------------------------------ Tableau de bord ------------------------------
@app.before_request
def access():
    if request.endpoint in ('login', 'logout', 'static'):
        return
    if session.get('staff'):
        if request.endpoint in ('portal', 'action'):
            return redirect('/')
        return
    uid = session.get('member')
    if uid and q1('SELECT 1 FROM compte WHERE id_adherent=? AND version=?', uid, session.get('version')):
        if request.endpoint not in ('portal', 'action', 'cover'):
            return redirect('/espace')
        return
    return redirect('/connexion')

@app.after_request
def private(response):
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.route('/connexion', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        card = request.form['card'].strip()
        password = request.form['password']
        user = q1('SELECT * FROM compte JOIN adherent USING(id_adherent) WHERE numero_carte=?', card)
        session.clear()
        if card == 'admin' and secrets.compare_digest(password.encode(), STAFF_PASSWORD.encode()):
            session.update(staff=True, welcome=True)
            return redirect('/')
        if user and check_password_hash(user['hash'], password):
            session.update(welcome=True, member=user['id_adherent'], version=user['version'])
            return redirect('/espace')
        flash('Identifiant ou mot de passe incorrect.', 'err')
    return render_template('login.html')

@app.post('/sortir')
def logout():
    session.clear()
    return redirect('/connexion')

@app.post('/compte/<int:uid>')
def account(uid):
    password = request.form['password']
    if len(password) < 8:
        flash('Choisissez au moins 8 caractères.', 'err')
    else:
        run('INSERT OR REPLACE INTO compte VALUES(?,?,?)', uid, generate_password_hash(password),
            secrets.token_hex(16), ok='Accès étudiant enregistré.')
    return redirect('/adherents')

@app.get('/espace')
def portal():
    uid = session['member']
    search = request.args.get('q','').strip()
    member = q1('SELECT * FROM adherent JOIN categorie_adherent USING(id_categorie) WHERE id_adherent=?',uid)
    loans = q("""SELECT v.*, p.id_emprunt IS NOT NULL extended FROM v_emprunts_en_cours v
                 LEFT JOIN prolongation p USING(id_emprunt) WHERE id_adherent=? ORDER BY date_retour_prevue""",uid)
    holds = q("""SELECT reservation.*, titre FROM reservation JOIN ouvrage USING(isbn) WHERE id_adherent=?
                 AND statut IN ('EN_ATTENTE','DISPONIBLE') ORDER BY date_reservation""",uid)
    books = q("""SELECT v.*, o.couverture IS NOT NULL AS has_cover, f.isbn IS NOT NULL liked,
        nb_disponibles-(SELECT count(*) FROM reservation r WHERE r.isbn=v.isbn AND statut='DISPONIBLE') free,
        EXISTS(SELECT 1 FROM emprunt JOIN exemplaire USING(id_exemplaire) JOIN ouvrage USING(isbn)
               JOIN theme USING(id_theme) WHERE id_adherent=? AND libelle=v.theme) familiar,
        EXISTS(SELECT 1 FROM emprunt JOIN exemplaire USING(id_exemplaire)
               WHERE id_adherent=? AND isbn=v.isbn) borrowed
        FROM v_catalogue_disponibilite v JOIN ouvrage o USING(isbn)
        LEFT JOIN favori f ON f.isbn=v.isbn AND f.id_adherent=?
        ORDER BY familiar DESC, free DESC, v.titre""",uid,uid,uid)
    returned = q1('SELECT count(*) FROM emprunt WHERE id_adherent=? AND date_retour_effective IS NOT NULL',uid)[0]
    return render_template('portal.html', returned=returned, a=member, loans=loans, holds=holds,
        reserved=[r['isbn'] for r in holds], search=search,
        favorites=[b for b in books if b['liked']],
        picks=[b for b in books if b['free']>0 and not b['borrowed']][:3],
        books=[b for b in books if search.casefold() in ' '.join(b[k] for k in ('titre','auteurs','isbn','theme')).casefold()])

@app.post('/espace/<op>/<key>')
def action(op,key):
    uid = session['member']
    if op == 'reserve':
        run('INSERT INTO reservation(id_adherent,isbn) VALUES(?,?)',uid,key,ok='Réservation enregistrée.')
    elif op == 'cancel':
        run("""UPDATE reservation SET statut='ANNULEE' WHERE id_adherent=? AND id_reservation=?
               AND statut='EN_ATTENTE'""",uid,key)
    elif op == 'like':
        run('INSERT OR IGNORE INTO favori VALUES(?,?)',uid,key,ok='Ajouté aux favoris.')
    elif op == 'remove':
        run('DELETE FROM favori WHERE id_adherent=? AND isbn=?',uid,key,ok='Retiré des favoris.')
    elif op == 'renew':
        with db() as conn:
            result = conn.execute("""UPDATE emprunt SET date_retour_prevue=(
                SELECT date(date_retour_prevue,'+'||duree_pret_jours||' days')
                FROM adherent JOIN categorie_adherent USING(id_categorie)
                WHERE id_adherent=?) WHERE id_emprunt=? AND id_adherent=?
                AND date_retour_effective IS NULL AND date_retour_prevue>=date('now')
                AND NOT EXISTS(SELECT 1 FROM prolongation WHERE id_emprunt=?)
                AND EXISTS(SELECT 1 FROM adherent WHERE id_adherent=? AND date_fin_validite>=date('now')
                    AND coalesce(date_fin_blocage,'')<date('now'))
                AND NOT EXISTS(SELECT 1 FROM reservation JOIN exemplaire USING(isbn)
                    WHERE id_exemplaire=emprunt.id_exemplaire AND statut IN ('EN_ATTENTE','DISPONIBLE'))""",
                (uid,key,uid,key,uid))
            if result.rowcount:
                conn.execute('INSERT INTO prolongation VALUES(?)',(key,))
                flash('Prêt prolongé.', 'ok')
            else:
                flash('Prolongation impossible. Vérifiez la validité du compte, le retard ou les réservations.', 'err')
    return redirect('/espace')

def analytics():
    return dict(
        rates=q1("""SELECT (SELECT count(*) FROM v_exemplaire_libre) free,
            (SELECT count(*) FROM exemplaire WHERE etat NOT IN ('PERDU','RETIRE')) total,
            count(date_retour_effective) returned, count(CASE WHEN date_retour_effective>date_retour_prevue THEN 1 END) late
            FROM emprunt"""),
        charts=[
        ('Prêts sur six mois',q("""WITH RECURSIVE months(d) AS (
            SELECT date('now','start of month','-5 months') UNION ALL SELECT date(d,'+1 month')
            FROM months WHERE d<date('now','start of month'))
            SELECT strftime('%m/%Y',d), count(id_emprunt) FROM months LEFT JOIN emprunt
            ON date_emprunt>=d AND date_emprunt<date(d,'+1 month') GROUP BY d ORDER BY d""")),
        ('Prêts par jour',q("""SELECT strftime('%w',date_emprunt),count(*) n FROM emprunt GROUP BY 1 ORDER BY n DESC""")),
        ('Adhérents les plus actifs',q("""SELECT prenom||' '||nom,count(*) n FROM emprunt JOIN adherent
            USING(id_adherent) GROUP BY id_adherent ORDER BY n DESC,1 LIMIT 5""")),
        ('Auteurs les plus empruntés',q("""SELECT prenom||' '||nom,count(*) n FROM emprunt JOIN exemplaire
            USING(id_exemplaire) JOIN ecrire USING(isbn) JOIN auteur USING(id_auteur)
            GROUP BY id_auteur ORDER BY n DESC,1 LIMIT 5"""))],
        demand=q('SELECT * FROM v_catalogue_disponibilite WHERE nb_en_attente>0 ORDER BY nb_en_attente DESC'),
        unused=q("""SELECT o.isbn, o.titre FROM ouvrage o WHERE NOT EXISTS(SELECT 1 FROM exemplaire JOIN emprunt
            USING(id_exemplaire) WHERE isbn=o.isbn) ORDER BY titre"""))

@app.route("/")
def index():
    stats = {
        "ouvrages": q1("SELECT COUNT(*) n FROM ouvrage")["n"],
        "exemplaires": q1("SELECT COUNT(*) n FROM exemplaire")["n"],
        "adherents": q1("SELECT COUNT(*) n FROM adherent")["n"],
        "en_cours": q1("SELECT COUNT(*) n FROM emprunt WHERE date_retour_effective IS NULL")["n"],
        "retards": q1("SELECT COUNT(*) n FROM v_emprunts_en_cours WHERE jours_retard>0")["n"],
        "bloques": q1("SELECT COUNT(*) n FROM adherent WHERE date_fin_blocage >= date('now')")["n"],
    }
    return render_template("index.html", s=stats, **analytics(),
        top=q("""SELECT v.*, o.couverture IS NOT NULL AS has_cover
                 FROM v_top_ouvrages v JOIN ouvrage o USING(isbn)
                 ORDER BY v.nb_emprunts DESC, v.titre LIMIT 5"""),
        retards=q("SELECT * FROM v_emprunts_en_cours WHERE jours_retard>0 ORDER BY jours_retard DESC"),
        par_cat=q("""SELECT c.libelle, COUNT(e.id_emprunt) n FROM categorie_adherent c
                     LEFT JOIN adherent a USING(id_categorie) LEFT JOIN emprunt e USING(id_adherent)
                     GROUP BY c.id_categorie"""),
        par_theme=q("""SELECT t.libelle, COUNT(e.id_emprunt) n FROM theme t LEFT JOIN ouvrage o USING(id_theme)
                       LEFT JOIN exemplaire x ON x.isbn=o.isbn LEFT JOIN emprunt e USING(id_exemplaire)
                       GROUP BY t.id_theme ORDER BY n DESC"""))

# ------------------------------ Catalogue (ouvrages) ------------------------------
@app.get("/ouvrages/<isbn>/couverture")
def cover(isbn):
    row = q1("SELECT couverture FROM ouvrage WHERE isbn=?", isbn)
    if not row or not row["couverture"]:
        abort(404)
    return Response(row["couverture"], mimetype="image/jpeg")

def read_cover(upload):
    data = upload.read(COVER_LIMIT + 1)
    if len(data) > COVER_LIMIT:
        raise ValueError("La couverture dépasse 5 Mo.")
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError("La couverture dépasse 20 mégapixels.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((800, 1200))
            rgba = image.convert("RGBA")
            result = Image.new("RGB", image.size, "white")
            result.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            result.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("Couverture illisible. Choisissez une image JPEG, PNG ou WebP.") from error

@app.errorhandler(413)
def too_large(error):
    flash("Envoi trop volumineux. La couverture est limitée à 5 Mo.", "err")
    return back("ouvrages")

@app.route("/ouvrages")
def ouvrages():
    t, a, th, dispo = (request.args.get(k, "").strip() for k in ("titre", "auteur", "theme", "dispo"))
    sql, p = """SELECT v.*, o.couverture IS NOT NULL AS has_cover
                FROM v_catalogue_disponibilite v JOIN ouvrage o USING(isbn) WHERE 1=1""", []
    if t: sql += " AND v.titre LIKE ?"; p.append(f"%{t}%")
    if a: sql += " AND auteurs LIKE ?"; p.append(f"%{a}%")
    if th: sql += " AND theme = ?"; p.append(th)
    if dispo: sql += " AND nb_disponibles > 0"
    return render_template("ouvrages.html", rows=db().execute(sql + " ORDER BY v.titre", p).fetchall(),
                           themes=q("SELECT * FROM theme ORDER BY libelle"), auteurs=q("SELECT * FROM auteur ORDER BY nom"),
                           f=request.args)

def save_ouvrage(isbn=None):
    f = request.form
    new = isbn is None
    isbn = f["isbn"].strip() if new else isbn
    try:
        upload = request.files.get("couverture")
        image = read_cover(upload) if upload else None
    except ValueError as error:
        flash(str(error), "err")
        return redirect(url_for("ouvrages") if new else url_for("ouvrage", isbn=isbn))
    try:
        d = db()
        if new:
            d.execute("INSERT INTO ouvrage(isbn,titre,annee_edition,editeur,id_theme) VALUES (?,?,?,?,?)",
                      (isbn, f["titre"], f["annee"] or None, f["editeur"], f["id_theme"]))
        else:
            d.execute("UPDATE ouvrage SET titre=?,annee_edition=?,editeur=?,id_theme=? WHERE isbn=?",
                      (f["titre"], f["annee"] or None, f["editeur"], f["id_theme"], isbn))
            d.execute("DELETE FROM ecrire WHERE isbn=?", (isbn,))
        if image is not None or f.get("retirer_couverture"):
            d.execute("UPDATE ouvrage SET couverture=? WHERE isbn=?", (image, isbn))
        for au in f.getlist("auteurs"):
            d.execute("INSERT INTO ecrire(isbn,id_auteur) VALUES (?,?)", (isbn, au))
        d.commit(); flash("Ouvrage enregistré.", "ok")
    except sqlite3.Error as e:
        db().rollback(); flash("Refusé : " + str(e), "err"); return back("ouvrages")
    return redirect(url_for("ouvrage", isbn=isbn))

@app.post("/ouvrages/new")
def ouvrage_new(): return save_ouvrage()

@app.get("/ouvrages/<isbn>")
def ouvrage(isbn):
    o = q1("""SELECT isbn, titre, annee_edition, editeur, id_theme, couverture IS NOT NULL AS has_cover
              FROM ouvrage WHERE isbn=?""", isbn)
    if not o: flash("Ouvrage introuvable.", "err"); return redirect(url_for("ouvrages"))
    return render_template("ouvrage.html", o=o, themes=q("SELECT * FROM theme ORDER BY libelle"),
        auteurs=q("SELECT * FROM auteur ORDER BY nom"),
        sel={r["id_auteur"] for r in q("SELECT id_auteur FROM ecrire WHERE isbn=?", isbn)},
        exs=q("""SELECT x.*, (SELECT a.prenom||' '||a.nom FROM emprunt e JOIN adherent a USING(id_adherent)
                 WHERE e.id_exemplaire=x.id_exemplaire AND e.date_retour_effective IS NULL) AS emprunteur
                 FROM exemplaire x WHERE isbn=? ORDER BY code_barre""", isbn),
        file=q("""SELECT ROW_NUMBER() OVER (ORDER BY date_reservation, id_reservation) rang, r.*, a.prenom||' '||a.nom adherent
                  FROM reservation r JOIN adherent a USING(id_adherent)
                  WHERE isbn=? AND statut IN ('EN_ATTENTE','DISPONIBLE')""", isbn))

@app.post("/ouvrages/<isbn>/edit")
def ouvrage_edit(isbn): return save_ouvrage(isbn)

@app.post("/ouvrages/<isbn>/delete")
def ouvrage_delete(isbn):
    return redirect(url_for("ouvrages")) if run("DELETE FROM ouvrage WHERE isbn=?", isbn, ok="Ouvrage supprimé.") else back()

# ------------------------------ Exemplaires, auteurs, thèmes ------------------------------
@app.post("/exemplaires/new")
def exemplaire_new():
    f = request.form
    run("INSERT INTO exemplaire(code_barre,etat,rayon,isbn) VALUES (?,?,?,?)", f["code_barre"], f["etat"], f["rayon"], f["isbn"])
    return back()

@app.post("/exemplaires/<int:i>/edit")
def exemplaire_edit(i):
    run("UPDATE exemplaire SET etat=?, rayon=? WHERE id_exemplaire=?", request.form["etat"], request.form["rayon"], i)
    return back()

@app.post("/exemplaires/<int:i>/delete")
def exemplaire_delete(i):
    run("DELETE FROM exemplaire WHERE id_exemplaire=?", i, ok="Exemplaire supprimé."); return back()

@app.post("/auteurs/new")
def auteur_new():
    run("INSERT INTO auteur(nom,prenom) VALUES (?,?)", request.form["nom"], request.form["prenom"]); return back()

@app.post("/themes/new")
def theme_new():
    run("INSERT INTO theme(libelle) VALUES (?)", request.form["libelle"]); return back()

# ------------------------------ Adhérents ------------------------------
@app.route("/adherents")
def adherents():
    s = request.args.get("q", "").strip()
    rows = q("""SELECT a.*, c.libelle categorie, c.quota_emprunts,
                (SELECT COUNT(*) FROM emprunt e WHERE e.id_adherent=a.id_adherent AND e.date_retour_effective IS NULL) nb_prets,
                (a.date_fin_blocage >= date('now')) bloque, (a.date_fin_validite < date('now')) expire
                FROM adherent a JOIN categorie_adherent c USING(id_categorie)
                WHERE a.nom LIKE ? OR a.prenom LIKE ? OR a.numero_carte LIKE ? ORDER BY a.nom""", *[f"%{s}%"] * 3)
    return render_template("adherents.html", rows=rows, cats=q("SELECT * FROM categorie_adherent"), a=None, s=s)

@app.route("/adherents/<int:i>/edit", methods=["GET", "POST"])
def adherent_edit(i):
    if request.method == "POST":
        f = request.form
        run("""UPDATE adherent SET numero_carte=?,nom=?,prenom=?,email=?,telephone=?,date_fin_validite=?,id_categorie=?
               WHERE id_adherent=?""", f["numero_carte"], f["nom"], f["prenom"], f["email"], f["telephone"],
            f["date_fin_validite"], f["id_categorie"], i)
        return redirect(url_for("adherents"))
    return render_template("adherents.html", rows=[], cats=q("SELECT * FROM categorie_adherent"),
                           a=q1("SELECT * FROM adherent WHERE id_adherent=?", i), s="")

@app.post("/adherents/new")
def adherent_new():
    f = request.form
    run("""INSERT INTO adherent(numero_carte,nom,prenom,email,telephone,date_fin_validite,id_categorie)
           VALUES (?,?,?,?,?,?,?)""", f["numero_carte"], f["nom"], f["prenom"], f["email"], f["telephone"],
        f["date_fin_validite"], f["id_categorie"])
    return redirect(url_for("adherents"))

@app.post("/adherents/<int:i>/delete")
def adherent_delete(i):
    run("DELETE FROM adherent WHERE id_adherent=?", i, ok="Adhérent supprimé."); return back()

@app.post("/adherents/<int:i>/debloquer")
def adherent_debloquer(i):
    run("UPDATE adherent SET date_fin_blocage=NULL WHERE id_adherent=?", i, ok="Blocage levé manuellement."); return back()

# ------------------------------ Prêts / retours ------------------------------
@app.route("/emprunts")
def emprunts():
    return render_template("emprunts.html", en_cours=q("SELECT * FROM v_emprunts_en_cours ORDER BY date_retour_prevue"),
        adherents=q("SELECT id_adherent, numero_carte, prenom||' '||nom n FROM adherent ORDER BY nom"),
        libres=q("""SELECT x.id_exemplaire, x.code_barre, o.titre FROM v_exemplaire_libre l
                    JOIN exemplaire x USING(id_exemplaire) JOIN ouvrage o ON o.isbn=x.isbn ORDER BY o.titre"""),
        histo=q("""SELECT e.*, a.prenom||' '||a.nom adherent, o.titre, s.nb_jours_retard FROM emprunt e
                   JOIN adherent a USING(id_adherent) JOIN exemplaire x USING(id_exemplaire) JOIN ouvrage o ON o.isbn=x.isbn
                   LEFT JOIN sanction s USING(id_emprunt) WHERE e.date_retour_effective IS NOT NULL
                   ORDER BY e.date_retour_effective DESC LIMIT 15"""))

@app.post("/emprunts/new")
def emprunt_new():
    ad = q1("""SELECT c.duree_pret_jours d FROM adherent a JOIN categorie_adherent c USING(id_categorie)
               WHERE id_adherent=?""", request.form["id_adherent"])
    today = date.today()
    due = today + timedelta(days=ad["d"])
    run("INSERT INTO emprunt(date_emprunt,date_retour_prevue,id_adherent,id_exemplaire) VALUES (?,?,?,?)",
        today.isoformat(), due.isoformat(), request.form["id_adherent"], request.form["id_exemplaire"],
        ok=f"Prêt enregistré, retour prévu le {due.isoformat()}.")
    return redirect(url_for("emprunts"))

@app.post("/emprunts/<int:i>/retour")
def emprunt_retour(i):
    if run("UPDATE emprunt SET date_retour_effective=? WHERE id_emprunt=?", date.today().isoformat(), i, ok="Retour enregistré."):
        s = q1("SELECT nb_jours_retard n, date_fin FROM sanction WHERE id_emprunt=?", i)
        if s: flash(f"Retard de {s['n']} j : adhérent bloqué jusqu'au {s['date_fin']}.", "err")
    return redirect(url_for("emprunts"))

# ------------------------------ Réservations ------------------------------
@app.route("/reservations")
def reservations():
    return render_template("reservations.html",
        rows=q("""SELECT ROW_NUMBER() OVER (PARTITION BY r.isbn ORDER BY r.date_reservation, r.id_reservation) rang,
                  r.*, a.prenom||' '||a.nom adherent, o.titre FROM reservation r
                  JOIN adherent a USING(id_adherent) JOIN ouvrage o USING(isbn)
                  WHERE r.statut IN ('EN_ATTENTE','DISPONIBLE') ORDER BY o.titre, rang"""),
        adherents=q("SELECT id_adherent, numero_carte, prenom||' '||nom n FROM adherent ORDER BY nom"),
        ouvrages=q("SELECT isbn, titre, nb_disponibles FROM v_catalogue_disponibilite ORDER BY titre"))

@app.post("/reservations/new")
def reservation_new():
    run("INSERT INTO reservation(date_reservation,id_adherent,isbn) VALUES (?,?,?)", date.today().isoformat(),
        request.form["id_adherent"], request.form["isbn"], ok="Réservation ajoutée à la file d'attente.")
    return redirect(url_for("reservations"))

@app.post("/reservations/<int:i>/annuler")
def reservation_annuler(i):
    run("UPDATE reservation SET statut='ANNULEE' WHERE id_reservation=?", i, ok="Réservation annulée.")
    return redirect(url_for("reservations"))

# ------------------------------ Gabarits ------------------------------
T = {}
T["base.html"] = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Strix · Bibliothèque</title><link rel="icon" href="/static/strix.svg"><style>
 :root{color-scheme:dark;--primary:#235dd9;--bg:#060910;--fg:#edf4ff;--card:#101827;--mut:#a8bbd4;--ac:#76bcff;--bd:#293951;--ok:#a5deff;--okb:#153760;--er:#ffabb6;--erb:#411f30}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg)}
nav{background:#080d17;border-bottom:1px solid var(--bd);padding:10px 20px;display:flex;gap:18px;flex-wrap:wrap;align-items:center}
nav b{margin-right:10px}a{color:var(--ac);text-decoration:none}main{max-width:1100px;margin:20px auto;padding:0 16px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:16px;margin-bottom:18px;overflow-x:auto}
table{border-collapse:collapse;width:100%}th,td{padding:7px 9px;border-bottom:1px solid var(--bd);text-align:left;vertical-align:middle}th{color:var(--mut);font-weight:600;font-size:13px}
input,select,button{font:inherit;padding:6px 9px;border:1px solid var(--bd);border-radius:6px;background:var(--bg);color:var(--fg)}
button{background:var(--primary);color:#fff;border:0;cursor:pointer}button.s{background:transparent;color:var(--er);border:1px solid var(--er)}
form.inline{display:inline}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:end}.row label{display:flex;flex-direction:column;font-size:12px;color:var(--mut)}
.msg{padding:9px 14px;border-radius:8px;margin-bottom:10px}.ok{background:var(--okb);color:var(--ok)}.err{background:var(--erb);color:var(--er)}

main{max-width:1210px;margin:30px auto;padding:0 22px}
nav{padding:14px max(22px,calc(50% - 583px));gap:6px}
nav a{padding:8px 12px;font-size:14px;font-weight:550;color:var(--fg)}
nav a:hover,nav [aria-current]{background:#153760;border-radius:8px}
nav .brand{margin-right:auto;padding-left:0;display:flex;align-items:center;gap:9px}
h1,h2{font-family:Georgia,serif;margin:0 0 18px}h1{font-size:36px}h2{font-size:22px}
.card{padding:22px;border-radius:15px;box-shadow:0 3px 9px #30250005}
.g2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}
td{padding:12px 8px}tbody tr:hover{background:#192942}td a:hover{text-decoration:underline}
input,select{background:var(--bg);max-width:100%;font-size:14px}
label{max-width:100%}button{padding:8px 16px;font-size:14px;font-weight:600}
button:hover{filter:brightness(1.2)}
:focus-visible{outline:3px solid #76bcff;outline-offset:2px}
.tag{display:inline-block;border-radius:20px;padding:3px 10px;font-size:13px;background:var(--erb);color:var(--er)}
.tag.g{background:var(--okb);color:var(--ok)}
.hero{border:1px solid #294779;background:linear-gradient(115deg,#101827,#153760);border-radius:20px;color:#edf4ff;position:relative;overflow:hidden;padding:40px}
.hero small{letter-spacing:2.5px;color:#76bcff;font-weight:bold;font-size:11px}
.hero h1{font-size:clamp(32px,4vw,52px);margin:9px 0 23px;font-weight:normal}
.hero form{display:flex;padding:5px;background:var(--bg);border-radius:10px;max-width:490px}
.hero input{flex:1;min-width:0;border:0}
.hero button{background:#a5deff;color:#08132c}
.hero svg{position:absolute;right:1%;height:100%;width:44%;top:0;pointer-events:none}
.kpi{display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin:20px 0}
.kpi a{background:var(--card);border:1px solid var(--bd);border-radius:13px;padding:16px;color:inherit;font-size:13px}
.kpi b{display:block;font: bold 30px Georgia;margin-bottom:5px}
.kpi a:hover{border-color:var(--ac)}
.kpi a:nth-last-child(-n+2) b{color:var(--er)}
.heading{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:16px}
.heading h2{margin:0}
.shelf{display:grid;grid-template-columns:repeat(auto-fill,minmax(178px,1fr));gap:22px;padding:6px 3px}
.book{color:inherit;font-size:13px;min-width:0}
.cover{display:flex;flex-direction:column;align-items:center;text-align:center;justify-content:space-between;gap:12px;background:linear-gradient(90deg,#0003,transparent 4%,#fff2 5%,#0002 6%,transparent 9%),#214ea2;color:#fff5da;min-height:214px;height:calc(100% - 54px);border-radius:4px 10px 9px 4px;padding:20px 13px 16px 22px;box-shadow:0 3px #e4dac6,0 5px #635944,0 9px 12px #39290920;margin-bottom:15px;transition:transform .2s}
.cover.c1{background-color:#ad5338}
.cover.c2{background-color:#354863}
.cover.c3{background-color:#79602d}
.cover.c4{background-color:#614059}
.cover strong{font: bold 19px/1.16 Georgia;overflow-wrap:anywhere}
.cover small{letter-spacing:2px;text-transform:uppercase;border-bottom:1px solid #a5deff;padding-bottom:6px}
.cover i{font:46px Georgia;color:#ffda91}
.book:hover .cover,.book:focus-visible .cover{transform:translateY(-5px)}
.book span{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@media(max-width:960px){.kpi{grid-template-columns:repeat(3,1fr)}.hero form{max-width:55%}nav .brand{width:100%}}
@media(max-width:740px){.g2{display:block}.hero svg{position:static;width:100%;height:148px;display:block}.hero{padding:20px}.hero form{max-width:none}.kpi{grid-template-columns:repeat(2,1fr)}main{padding:0 12px;margin:14px auto}.card{padding:14px}.shelf{grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.cover{padding:14px 7px 14px 13px}.cover strong{font-size:16px}.cover small{letter-spacing:0;overflow-wrap:anywhere}nav{padding:8px}nav a{padding:6px;font-size:13px}}
</style><script src="/static/atmosphere.js"></script>{% if request.endpoint in ['login','index'] %}<link rel="stylesheet" href="/static/home.css"><script defer src="/static/home.js"></script>{% endif %}
<link rel="stylesheet" href="/static/motion.css"><script defer src="/static/motion.js"></script><link rel="stylesheet" href="/static/atmosphere.css"><link rel="stylesheet" href="/static/covers.css"></head><body class="{{ 'arrival' if session.pop('welcome', False) else '' }}">
<div class="skybooks" aria-hidden="true">{% for i in range(4) %}<i></i>{% endfor %}</div>
<nav><a class="brand" href="/"><img src="/static/strix.svg" width="42" height="42" alt="">{% include 'wordmark.html' %}</a>{% include 'owl.html' %}
{% if session.staff %}{% for path,label in [('/','Tableau de bord'),('/ouvrages','Catalogue'),('/adherents','Adhérents'),('/emprunts','Prêts & retours'),('/reservations','Réservations')] %}
<a href="{{path}}" {% if request.path==path or request.path.startswith(path+'/') %}aria-current="page"{% endif %}>{{label}}</a>
{% endfor %}{% endif %}
{% if session.staff or session.member %}<form class="logout" method="post" action="/sortir"><button>Déconnexion</button></form>{% endif %}</nav><main>
{% for c,m in get_flashed_messages(with_categories=true) %}<div class="msg {{c}}">{{m}}</div>{% endfor %}
{% block c %}{% endblock %}</main></body></html>"""

T["index.html"] = """{% extends 'base.html' %}{% block c %}<section class="hero">
{% if top %}{% include 'featured.html' %}{% else %}{% include 'orbit.html' %}{% endif %}
<small data-date>BIBLIOTHÈQUE UNIVERSITAIRE</small><h1>Tableau de bord</h1>
<form action="/ouvrages" role="search"><input type="search" name="titre" aria-label="Titre" placeholder="Rechercher un titre…"><button>Rechercher</button></form>
<div class="shortcuts"><a href="/emprunts">＋ Nouveau prêt</a><a href="/adherents">Adhérents ↗</a><a href="#retards">Retards ↓</a></div></section>
<div class="kpi">{% for n,label,path in [(s.ouvrages,'Ouvrages','ouvrages'),(s.exemplaires,'Exemplaires','ouvrages'),(s.adherents,'Adhérents','adherents'),(s.en_cours,'Prêts en cours','emprunts'),(s.retards,'En retard','#retards'),(s.bloques,'Adhérents bloqués','adherents')] %}
<a href="{{path}}"><b data-count="{{n}}" aria-hidden="true">{{n}}</b><span class="sr-count">{{n}} </span>{{label}}</a>{% endfor %}</div>
{% include 'analytics.html' %}
<section class="card"><div class="heading"><h2>Ouvrages les plus empruntés</h2><a href="/ouvrages">Voir le catalogue →</a></div>
{% set rows=top %}{% include 'shelf.html' %}</section>
<div class="g2"><div class="card"><h2>Prêts par catégorie d'adhérent</h2><table>{% for r in par_cat %}<tr><td>{{r.libelle}}</td><td>{{r.n}}</td></tr>{% endfor %}</table>
<h2 style="margin-top:14px">Prêts par thème</h2><table>{% for r in par_theme %}<tr><td>{{r.libelle}}</td><td>{{r.n}}</td></tr>{% endfor %}</table></div>
<div class="card" id="retards"><h2>Prêts en retard</h2><table><tr><th>Adhérent</th><th>Titre</th><th>Prévu le</th><th>Retard</th></tr>
{% for r in retards %}<tr><td>{{r.adherent}}</td><td>{{r.titre}}</td><td>{{r.date_retour_prevue}}</td><td><span class="tag">{{r.jours_retard}} j</span></td></tr>
{% else %}<tr><td colspan="4">Aucun retard.</td></tr>{% endfor %}</table></div></div>{% endblock %}"""

T["shelf.html"] = """<div class="shelf">{% for r in rows %}
<a class="book" href="/ouvrages/{{r.isbn}}">
{% if r.has_cover %}
<div class="edition"><div class="cover with-image"><img loading="lazy" src="{{url_for('cover', isbn=r.isbn)}}" alt=""></div></div>
<b class="book-title">{{r.titre}}</b>
{% else %}
{% set design=r.isbn[-3:]|int % 5 %}<div class="edition"><div class="cover c{{design}}"><small>{{r.theme|default('Strix')}}</small><strong>{{r.titre}}</strong><i aria-hidden="true">{{['⚛','✧','⚖','∞','Σ'][design]}}</i></div></div>
{% endif %}
{% if r.nb_emprunts is defined %}{{r.nb_emprunts}} prêt{{'s' if r.nb_emprunts!=1}}
{% else %}<span title="{{r.auteurs}}">{{r.auteurs}}</span>{{r.nb_disponibles}} / {{r.nb_exemplaires}} disponibles{% endif %}
</a>{% else %}Aucun ouvrage.{% endfor %}</div>"""

T["ouvrages.html"] = """{% extends 'base.html' %}{% block c %}<h1>Catalogue</h1>
<div class="card"><form class="row" method="get"><input type="hidden" name="vue" value="{{f.vue}}"><label>Titre<input name="titre" value="{{f.titre}}"></label><label>Auteur<input name="auteur" value="{{f.auteur}}"></label>
<label>Thème<select name="theme"><option value="">Tous</option>{% for t in themes %}<option {{'selected' if f.theme==t.libelle}}>{{t.libelle}}</option>{% endfor %}</select></label>
<label>&nbsp;<span><input type="checkbox" name="dispo" value="1" {{'checked' if f.dispo}}> Disponibles seulement</span></label><button>Rechercher</button></form></div>
<div class="card"><div class="heading"><h2>{{rows|length}} ouvrage{{'s' if rows|length!=1}}</h2>
{% set liste=f.vue=='liste' %}
<a href="{{url_for('ouvrages',titre=f.titre,auteur=f.auteur,theme=f.theme,dispo=f.dispo,vue='rayon' if liste else 'liste')}}">{{'Vue étagère' if liste else 'Vue liste'}} ⇄</a></div>
{% if not liste %}{% include 'shelf.html' %}{% else %}<table><tr><th>ISBN</th><th>Titre</th><th>Auteurs</th><th>Thème</th><th>Dispo</th><th>Attente</th></tr>
{% for r in rows %}<tr><td>{{r.isbn}}</td><td><a href="/ouvrages/{{r.isbn}}">{% if r.has_cover %}<img class="cover-thumb" loading="lazy" src="{{url_for('cover',isbn=r.isbn)}}" alt="">{% endif %}{{r.titre}}</a></td><td>{{r.auteurs}}</td><td>{{r.theme}}</td>
<td><span class="tag {{'g' if r.nb_disponibles}}">{{r.nb_disponibles}}/{{r.nb_exemplaires}}</span></td><td>{{r.nb_en_attente}}</td></tr>
{% else %}<tr><td colspan="6">Aucun résultat.</td></tr>{% endfor %}</table>{% endif %}</div>
<div class="g2"><div class="card"><h2>Nouvel ouvrage</h2><form method="post" action="/ouvrages/new" enctype="multipart/form-data" class="row">
<label>ISBN (13 chiffres)<input name="isbn" required maxlength="13"></label><label>Titre<input name="titre" required></label>
<label>Année<input name="annee" type="number" style="width:90px"></label><label>Éditeur<input name="editeur"></label>
<label>Thème<select name="id_theme">{% for t in themes %}<option value="{{t.id_theme}}">{{t.libelle}}</option>{% endfor %}</select></label>
<label>Auteurs (Ctrl+clic)<select name="auteurs" multiple size="4">{% for a in auteurs %}<option value="{{a.id_auteur}}">{{a.prenom}} {{a.nom}}</option>{% endfor %}</select></label>
{% include 'cover_field.html' %}
<button>Ajouter</button></form></div>
<div class="card"><h2>Auteurs &amp; thèmes</h2><form method="post" action="/auteurs/new" class="row"><label>Nom<input name="nom" required></label>
<label>Prénom<input name="prenom" required></label><button>Ajouter l'auteur</button></form><br>
<form method="post" action="/themes/new" class="row"><label>Thème<input name="libelle" required></label><button>Ajouter le thème</button></form></div></div>{% endblock %}"""

T["ouvrage.html"] = """{% extends 'base.html' %}{% block c %}<h1>{{o.titre}}</h1>
<div class="card"><h2>Modifier la fiche</h2><form method="post" action="/ouvrages/{{o.isbn}}/edit" enctype="multipart/form-data" class="row">
<label>Titre<input name="titre" value="{{o.titre}}" required></label><label>Année<input name="annee" type="number" style="width:90px" value="{{o.annee_edition or ''}}"></label>
<label>Éditeur<input name="editeur" value="{{o.editeur or ''}}"></label>
<label>Thème<select name="id_theme">{% for t in themes %}<option value="{{t.id_theme}}" {{'selected' if t.id_theme==o.id_theme}}>{{t.libelle}}</option>{% endfor %}</select></label>
<label>Auteurs<select name="auteurs" multiple size="4">{% for a in auteurs %}<option value="{{a.id_auteur}}" {{'selected' if a.id_auteur in sel}}>{{a.prenom}} {{a.nom}}</option>{% endfor %}</select></label>
{% include 'cover_field.html' %}
<button>Enregistrer</button></form><br><form method="post" action="/ouvrages/{{o.isbn}}/delete" class="inline" onsubmit="return confirm('Supprimer cet ouvrage ?')"><button class="s">Supprimer l'ouvrage</button></form></div>
<div class="card"><h2>Exemplaires physiques</h2><table><tr><th>Code-barres</th><th>État</th><th>Rayon</th><th>Situation</th><th></th></tr>
{% for x in exs %}<tr><form method="post" action="/exemplaires/{{x.id_exemplaire}}/edit"><td>{{x.code_barre}}</td>
<td><select name="etat">{% for e in ['NEUF','BON','USE','ABIME','PERDU','RETIRE'] %}<option {{'selected' if e==x.etat}}>{{e}}</option>{% endfor %}</select></td>
<td><input name="rayon" value="{{x.rayon}}" size="9"></td><td>{{('Emprunté par '+x.emprunteur) if x.emprunteur else 'Sur le rayon'}}</td>
<td><button>OK</button></form><form class="inline" method="post" action="/exemplaires/{{x.id_exemplaire}}/delete"><button class="s">Suppr.</button></form></td></tr>{% endfor %}</table><br>
<form method="post" action="/exemplaires/new" class="row"><input type="hidden" name="isbn" value="{{o.isbn}}"><label>Code-barres<input name="code_barre" required></label>
<label>État<select name="etat"><option>NEUF</option><option selected>BON</option><option>USE</option><option>ABIME</option></select></label>
<label>Rayon<input name="rayon" required></label><button>Ajouter un exemplaire</button></form></div>
<div class="card"><h2>File d'attente de réservation</h2><table><tr><th>Rang</th><th>Adhérent</th><th>Date</th><th>Statut</th></tr>
{% for r in file %}<tr><td>{{r.rang}}</td><td>{{r.adherent}}</td><td>{{r.date_reservation}}</td><td>{{r.statut}}</td></tr>{% else %}<tr><td colspan="4">Aucune réservation.</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["adherents.html"] = """{% extends 'base.html' %}{% block c %}<h1>Adhérents</h1>
{% if a %}<div class="card"><h2>Accès étudiant · {{a.numero_carte}}</h2>
<form class="row" method="post" action="/compte/{{a.id_adherent}}"><label>Nouveau mot de passe<input type="password" name="password" minlength="8" required autocomplete="new-password"></label><button>Définir le mot de passe</button></form></div>
<div class="card"><h2>Modifier {{a.prenom}} {{a.nom}}</h2><form method="post" class="row">
<label>N° carte<input name="numero_carte" value="{{a.numero_carte}}" required></label><label>Nom<input name="nom" value="{{a.nom}}" required></label>
<label>Prénom<input name="prenom" value="{{a.prenom}}" required></label><label>Email<input name="email" value="{{a.email}}" required></label>
<label>Téléphone<input name="telephone" value="{{a.telephone or ''}}"></label><label>Fin de validité<input type="date" name="date_fin_validite" value="{{a.date_fin_validite}}" required></label>
<label>Catégorie<select name="id_categorie">{% for c in cats %}<option value="{{c.id_categorie}}" {{'selected' if c.id_categorie==a.id_categorie}}>{{c.libelle}}</option>{% endfor %}</select></label>
<button>Enregistrer</button> <a href="/adherents">Annuler</a></form></div>
{% else %}<div class="card"><form class="row" method="get"><label>Recherche<input name="q" value="{{s}}"></label><button>Filtrer</button></form></div>
<div class="card"><table><tr><th>Carte</th><th>Nom</th><th>Catégorie</th><th>Prêts</th><th>Validité</th><th>Statut</th><th></th></tr>
{% for r in rows %}<tr><td>{{r.numero_carte}}</td><td>{{r.prenom}} {{r.nom}}<br><small>{{r.email}}</small></td><td>{{r.categorie}}</td><td>{{r.nb_prets}}/{{r.quota_emprunts}}</td>
<td>{{r.date_fin_validite}}</td><td>{% if r.expire %}<span class="tag">Expiré</span>{% elif r.bloque %}<span class="tag">Bloqué → {{r.date_fin_blocage}}</span>{% else %}<span class="tag g">Actif</span>{% endif %}</td>
<td><a href="/adherents/{{r.id_adherent}}/edit">Modifier</a>
{% if r.bloque %}<form class="inline" method="post" action="/adherents/{{r.id_adherent}}/debloquer"><button>Débloquer</button></form>{% endif %}
<form class="inline" method="post" action="/adherents/{{r.id_adherent}}/delete" onsubmit="return confirm('Supprimer ?')"><button class="s">Suppr.</button></form></td></tr>{% endfor %}</table></div>
<div class="card"><h2>Nouvel adhérent</h2><form method="post" action="/adherents/new" class="row"><label>N° carte<input name="numero_carte" required></label>
<label>Nom<input name="nom" required></label><label>Prénom<input name="prenom" required></label><label>Email<input name="email" required></label>
<label>Téléphone<input name="telephone"></label><label>Fin de validité<input type="date" name="date_fin_validite" required></label>
<label>Catégorie<select name="id_categorie">{% for c in cats %}<option value="{{c.id_categorie}}">{{c.libelle}} ({{c.quota_emprunts}} prêts, {{c.duree_pret_jours}} j)</option>{% endfor %}</select></label>
<button>Ajouter</button></form></div>{% endif %}{% endblock %}"""

T["emprunts.html"] = """{% extends 'base.html' %}{% block c %}<h1>Prêts &amp; retours</h1>
<div class="card"><h2>Nouveau prêt</h2><form method="post" action="/emprunts/new" class="row">
<label>Adhérent<select name="id_adherent">{% for a in adherents %}<option value="{{a.id_adherent}}">{{a.numero_carte}} - {{a.n}}</option>{% endfor %}</select></label>
<label>Exemplaire disponible<select name="id_exemplaire">{% for x in libres %}<option value="{{x.id_exemplaire}}">{{x.code_barre}} - {{x.titre}}</option>{% endfor %}</select></label>
<button>Enregistrer le prêt</button></form><small>La durée dépend de la catégorie ; quotas, blocages et réservations sont contrôlés par la base (trigger).</small></div>
<div class="card"><h2>Prêts en cours</h2><table><tr><th>Adhérent</th><th>Titre</th><th>Code</th><th>Emprunté</th><th>Retour prévu</th><th></th><th></th></tr>
{% for r in en_cours %}<tr><td>{{r.adherent}}<br><small>{{r.categorie}}</small></td><td>{{r.titre}}</td><td>{{r.code_barre}}</td><td>{{r.date_emprunt}}</td><td>{{r.date_retour_prevue}}</td>
<td>{% if r.jours_retard %}<span class="tag">{{r.jours_retard}} j de retard</span>{% endif %}</td>
<td><form class="inline" method="post" action="/emprunts/{{r.id_emprunt}}/retour"><button>Enregistrer le retour</button></form></td></tr>{% endfor %}</table></div>
<div class="card"><h2>Derniers retours</h2><table><tr><th>Adhérent</th><th>Titre</th><th>Prévu</th><th>Rendu</th><th>Sanction</th></tr>
{% for r in histo %}<tr><td>{{r.adherent}}</td><td>{{r.titre}}</td><td>{{r.date_retour_prevue}}</td><td>{{r.date_retour_effective}}</td>
<td>{% if r.nb_jours_retard %}<span class="tag">{{r.nb_jours_retard}} j</span>{% else %}-{% endif %}</td></tr>{% endfor %}</table></div>{% endblock %}"""

T["reservations.html"] = """{% extends 'base.html' %}{% block c %}<h1>Réservations</h1>
<div class="card"><h2>Nouvelle réservation</h2><form method="post" action="/reservations/new" class="row">
<label>Adhérent<select name="id_adherent">{% for a in adherents %}<option value="{{a.id_adherent}}">{{a.numero_carte}} - {{a.n}}</option>{% endfor %}</select></label>
<label>Ouvrage<select name="isbn">{% for o in ouvrages %}<option value="{{o.isbn}}">{{o.titre}} ({{o.nb_disponibles}} dispo)</option>{% endfor %}</select></label>
<button>Réserver</button></form><small>Possible uniquement si aucun exemplaire n'est disponible.</small></div>
<div class="card"><h2>Files d'attente actives</h2><table><tr><th>Ouvrage</th><th>Rang</th><th>Adhérent</th><th>Depuis</th><th>Statut</th><th></th></tr>
{% for r in rows %}<tr><td>{{r.titre}}</td><td>{{r.rang}}</td><td>{{r.adherent}}</td><td>{{r.date_reservation}}</td>
<td><span class="tag {{'g' if r.statut=='DISPONIBLE'}}">{{r.statut}}</span></td>
<td><form class="inline" method="post" action="/reservations/{{r.id_reservation}}/annuler"><button class="s">Annuler</button></form></td></tr>
{% else %}<tr><td colspan="6">Aucune réservation active.</td></tr>{% endfor %}</table></div>{% endblock %}"""

app.jinja_loader = ChoiceLoader([DictLoader(T), app.jinja_loader])
init_db()

if __name__ == "__main__":
    if not CONFIGURED_PASSWORD:
        print("Accès local admin • mot de passe temporaire", STAFF_PASSWORD)
    app.run()
