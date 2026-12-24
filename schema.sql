-- =====================================================================
-- PROJET 4 : Gestion d'une bibliothèque universitaire / médiathèque
-- Script de création (SQLite 3.25+) : tables, contraintes, vues, triggers, jeu d'essai
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------------------------- TABLES ---------------------------------
CREATE TABLE categorie_adherent (
    id_categorie     INTEGER PRIMARY KEY AUTOINCREMENT,
    libelle          TEXT    NOT NULL UNIQUE,
    quota_emprunts   INTEGER NOT NULL CHECK (quota_emprunts > 0),
    duree_pret_jours INTEGER NOT NULL CHECK (duree_pret_jours > 0)
);

CREATE TABLE adherent (
    id_adherent        INTEGER PRIMARY KEY AUTOINCREMENT,
    numero_carte       TEXT NOT NULL UNIQUE,
    nom                TEXT NOT NULL,
    prenom             TEXT NOT NULL,
    email              TEXT NOT NULL UNIQUE CHECK (email LIKE '%_@_%._%'),
    telephone          TEXT,
    date_inscription   TEXT NOT NULL DEFAULT (date('now')),
    date_fin_validite  TEXT NOT NULL,
    date_fin_blocage   TEXT,                      -- NULL = jamais sanctionné
    id_categorie       INTEGER NOT NULL
        REFERENCES categorie_adherent(id_categorie) ON UPDATE CASCADE ON DELETE RESTRICT,
    CHECK (date_fin_validite > date_inscription)
);

CREATE TABLE theme (
    id_theme INTEGER PRIMARY KEY AUTOINCREMENT,
    libelle  TEXT NOT NULL UNIQUE
);

CREATE TABLE auteur (
    id_auteur INTEGER PRIMARY KEY AUTOINCREMENT,
    nom       TEXT NOT NULL,
    prenom    TEXT NOT NULL,
    UNIQUE (nom, prenom)
);

CREATE TABLE ouvrage (
    isbn          TEXT PRIMARY KEY
        CHECK (length(isbn) = 13 AND isbn NOT GLOB '*[^0-9]*'),
    titre         TEXT NOT NULL,
    annee_edition INTEGER CHECK (annee_edition BETWEEN 1450 AND 2100),
    editeur       TEXT,
    id_theme      INTEGER NOT NULL
        REFERENCES theme(id_theme) ON UPDATE CASCADE ON DELETE RESTRICT,
    couverture    BLOB
);

CREATE TABLE ecrire (                              -- association N,N Ouvrage-Auteur
    isbn      TEXT    NOT NULL REFERENCES ouvrage(isbn) ON UPDATE CASCADE ON DELETE CASCADE,
    id_auteur INTEGER NOT NULL REFERENCES auteur(id_auteur) ON DELETE RESTRICT,
    PRIMARY KEY (isbn, id_auteur)
);

CREATE TABLE exemplaire (
    id_exemplaire    INTEGER PRIMARY KEY AUTOINCREMENT,
    code_barre       TEXT NOT NULL UNIQUE,
    etat             TEXT NOT NULL DEFAULT 'BON'
        CHECK (etat IN ('NEUF','BON','USE','ABIME','PERDU','RETIRE')),
    rayon            TEXT NOT NULL,
    date_acquisition TEXT NOT NULL DEFAULT (date('now')),
    isbn             TEXT NOT NULL REFERENCES ouvrage(isbn) ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE emprunt (
    id_emprunt            INTEGER PRIMARY KEY AUTOINCREMENT,
    date_emprunt          TEXT NOT NULL DEFAULT (date('now')),
    date_retour_prevue    TEXT NOT NULL,
    date_retour_effective TEXT,
    id_adherent   INTEGER NOT NULL REFERENCES adherent(id_adherent)     ON DELETE RESTRICT,
    id_exemplaire INTEGER NOT NULL REFERENCES exemplaire(id_exemplaire) ON DELETE RESTRICT,
    CHECK (date_retour_prevue > date_emprunt),
    CHECK (date_retour_effective IS NULL OR date_retour_effective >= date_emprunt)
);
-- Un exemplaire ne peut avoir qu'un seul prêt ouvert à la fois
CREATE UNIQUE INDEX ux_emprunt_ouvert ON emprunt(id_exemplaire) WHERE date_retour_effective IS NULL;

CREATE TABLE reservation (                         -- porte sur l'OUVRAGE (abstrait)
    id_reservation    INTEGER PRIMARY KEY AUTOINCREMENT,
    date_reservation  TEXT NOT NULL DEFAULT (date('now')),
    statut            TEXT NOT NULL DEFAULT 'EN_ATTENTE'
        CHECK (statut IN ('EN_ATTENTE','DISPONIBLE','HONOREE','ANNULEE')),
    date_disponibilite TEXT,
    id_adherent INTEGER NOT NULL REFERENCES adherent(id_adherent) ON DELETE RESTRICT,
    isbn        TEXT    NOT NULL REFERENCES ouvrage(isbn)         ON DELETE RESTRICT
);
-- Une seule réservation active par adhérent et par ouvrage
CREATE UNIQUE INDEX ux_reservation_active ON reservation(id_adherent, isbn)
    WHERE statut IN ('EN_ATTENTE','DISPONIBLE');

CREATE TABLE sanction (
    id_sanction     INTEGER PRIMARY KEY AUTOINCREMENT,
    nb_jours_retard INTEGER NOT NULL CHECK (nb_jours_retard > 0),
    date_debut      TEXT NOT NULL,
    date_fin        TEXT NOT NULL,
    id_emprunt      INTEGER NOT NULL UNIQUE REFERENCES emprunt(id_emprunt) ON DELETE CASCADE,
    CHECK (date_fin >= date_debut)
);

-- ----------------------------- VUES -----------------------------------
-- Vue technique : exemplaires prêtables (ni perdus/retirés, ni en prêt)
CREATE VIEW v_exemplaire_libre AS
SELECT x.id_exemplaire, x.isbn
FROM exemplaire x
WHERE x.etat NOT IN ('PERDU','RETIRE')
  AND NOT EXISTS (SELECT 1 FROM emprunt e
                  WHERE e.id_exemplaire = x.id_exemplaire AND e.date_retour_effective IS NULL);

-- Vue métier 1 : catalogue et disponibilité
CREATE VIEW v_catalogue_disponibilite AS
SELECT o.isbn, o.titre, o.annee_edition, t.libelle AS theme,
       COALESCE((SELECT group_concat(a.prenom || ' ' || a.nom, ', ')
                 FROM ecrire w JOIN auteur a USING (id_auteur) WHERE w.isbn = o.isbn), '') AS auteurs,
       (SELECT COUNT(*) FROM exemplaire x WHERE x.isbn = o.isbn AND x.etat NOT IN ('PERDU','RETIRE')) AS nb_exemplaires,
       (SELECT COUNT(*) FROM v_exemplaire_libre l WHERE l.isbn = o.isbn) AS nb_disponibles,
       (SELECT COUNT(*) FROM reservation r WHERE r.isbn = o.isbn AND r.statut = 'EN_ATTENTE') AS nb_en_attente
FROM ouvrage o JOIN theme t USING (id_theme);

-- Vue métier 2 : prêts en cours avec jours de retard
CREATE VIEW v_emprunts_en_cours AS
SELECT e.id_emprunt, a.id_adherent, a.numero_carte, a.prenom || ' ' || a.nom AS adherent,
       c.libelle AS categorie, o.titre, x.code_barre,
       e.date_emprunt, e.date_retour_prevue,
       CASE WHEN e.date_retour_prevue < date('now')
            THEN CAST(julianday(date('now')) - julianday(e.date_retour_prevue) AS INTEGER) ELSE 0 END AS jours_retard
FROM emprunt e
JOIN adherent a USING (id_adherent)
JOIN categorie_adherent c USING (id_categorie)
JOIN exemplaire x USING (id_exemplaire)
JOIN ouvrage o ON o.isbn = x.isbn
WHERE e.date_retour_effective IS NULL;

-- Vue métier 3 : ouvrages les plus empruntés
CREATE VIEW v_top_ouvrages AS
SELECT o.isbn, o.titre, COUNT(e.id_emprunt) AS nb_emprunts
FROM ouvrage o
JOIN exemplaire x ON x.isbn = o.isbn
JOIN emprunt e ON e.id_exemplaire = x.id_exemplaire
GROUP BY o.isbn, o.titre
ORDER BY nb_emprunts DESC, o.titre;

-- --------------------------- TRIGGERS ---------------------------------
-- T1 : contrôle des règles de gestion avant un prêt
CREATE TRIGGER trg_emprunt_controle BEFORE INSERT ON emprunt
BEGIN
    SELECT RAISE(ABORT, 'Adhésion expirée')
     WHERE (SELECT date_fin_validite FROM adherent WHERE id_adherent = NEW.id_adherent) < NEW.date_emprunt;
    SELECT RAISE(ABORT, 'Adhérent bloqué : sanction pour retard en cours')
     WHERE EXISTS (SELECT 1 FROM adherent WHERE id_adherent = NEW.id_adherent
                   AND date_fin_blocage IS NOT NULL AND date_fin_blocage >= NEW.date_emprunt);
    SELECT RAISE(ABORT, 'Adhérent bloqué : un prêt en retard n''est pas rendu')
     WHERE EXISTS (SELECT 1 FROM emprunt WHERE id_adherent = NEW.id_adherent
                   AND date_retour_effective IS NULL AND date_retour_prevue < NEW.date_emprunt);
    SELECT RAISE(ABORT, 'Quota d''emprunts de la catégorie atteint')
     WHERE (SELECT COUNT(*) FROM emprunt WHERE id_adherent = NEW.id_adherent AND date_retour_effective IS NULL)
        >= (SELECT c.quota_emprunts FROM adherent a JOIN categorie_adherent c USING (id_categorie)
            WHERE a.id_adherent = NEW.id_adherent);
    SELECT RAISE(ABORT, 'Exemplaire perdu ou retiré du fonds')
     WHERE (SELECT etat FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire) IN ('PERDU','RETIRE');
    SELECT RAISE(ABORT, 'Exemplaire déjà emprunté')
     WHERE EXISTS (SELECT 1 FROM emprunt WHERE id_exemplaire = NEW.id_exemplaire AND date_retour_effective IS NULL);
    -- Priorité aux réservations : les exemplaires libres sont gardés pour les réservataires notifiés
    SELECT RAISE(ABORT, 'Exemplaire réservé pour un autre adhérent')
     WHERE (SELECT COUNT(*) FROM reservation r
            WHERE r.isbn = (SELECT isbn FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire)
              AND r.statut = 'DISPONIBLE' AND r.id_adherent <> NEW.id_adherent)
        >= (SELECT COUNT(*) FROM v_exemplaire_libre
            WHERE isbn = (SELECT isbn FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire));
END;

-- T2 : après un prêt, la réservation de l'adhérent sur cet ouvrage est honorée
CREATE TRIGGER trg_emprunt_honore_reservation AFTER INSERT ON emprunt
BEGIN
    UPDATE reservation SET statut = 'HONOREE'
     WHERE id_adherent = NEW.id_adherent AND statut IN ('EN_ATTENTE','DISPONIBLE')
       AND isbn = (SELECT isbn FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire);
END;

-- T3 : au retour -> sanction automatique si retard (1 jour de blocage par jour de retard)
--      et passage de la 1re réservation de la file en DISPONIBLE
CREATE TRIGGER trg_retour AFTER UPDATE OF date_retour_effective ON emprunt
WHEN OLD.date_retour_effective IS NULL AND NEW.date_retour_effective IS NOT NULL
BEGIN
    INSERT INTO sanction (nb_jours_retard, date_debut, date_fin, id_emprunt)
    SELECT CAST(julianday(NEW.date_retour_effective) - julianday(NEW.date_retour_prevue) AS INTEGER),
           NEW.date_retour_effective,
           date(NEW.date_retour_effective, '+' || CAST(julianday(NEW.date_retour_effective) - julianday(NEW.date_retour_prevue) AS INTEGER) || ' days'),
           NEW.id_emprunt
    WHERE NEW.date_retour_effective > NEW.date_retour_prevue;

    UPDATE adherent
       SET date_fin_blocage = (SELECT date_fin FROM sanction WHERE id_emprunt = NEW.id_emprunt)
     WHERE id_adherent = NEW.id_adherent
       AND EXISTS (SELECT 1 FROM sanction WHERE id_emprunt = NEW.id_emprunt)
       AND (date_fin_blocage IS NULL
            OR date_fin_blocage < (SELECT date_fin FROM sanction WHERE id_emprunt = NEW.id_emprunt));

    UPDATE reservation
       SET statut = 'DISPONIBLE', date_disponibilite = NEW.date_retour_effective
     WHERE id_reservation = (
            SELECT id_reservation FROM reservation
             WHERE statut = 'EN_ATTENTE'
               AND isbn = (SELECT isbn FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire)
             ORDER BY date_reservation, id_reservation LIMIT 1)
       AND (SELECT etat FROM exemplaire WHERE id_exemplaire = NEW.id_exemplaire) NOT IN ('PERDU','RETIRE');
END;

-- T4 : contrôle avant réservation
CREATE TRIGGER trg_reservation_controle BEFORE INSERT ON reservation
BEGIN
    SELECT RAISE(ABORT, 'Adhérent bloqué : réservation impossible')
     WHERE EXISTS (SELECT 1 FROM adherent WHERE id_adherent = NEW.id_adherent
                   AND date_fin_blocage IS NOT NULL AND date_fin_blocage >= NEW.date_reservation);
    SELECT RAISE(ABORT, 'Adhésion expirée')
     WHERE (SELECT date_fin_validite FROM adherent WHERE id_adherent = NEW.id_adherent) < NEW.date_reservation;
    SELECT RAISE(ABORT, 'L''adhérent a déjà cet ouvrage en prêt')
     WHERE EXISTS (SELECT 1 FROM emprunt e JOIN exemplaire x USING (id_exemplaire)
                   WHERE e.id_adherent = NEW.id_adherent AND x.isbn = NEW.isbn AND e.date_retour_effective IS NULL);
    SELECT RAISE(ABORT, 'Un exemplaire est disponible : empruntez-le directement')
     WHERE (SELECT COUNT(*) FROM v_exemplaire_libre WHERE isbn = NEW.isbn)
         > (SELECT COUNT(*) FROM reservation WHERE isbn = NEW.isbn AND statut = 'DISPONIBLE');
END;

-- ------------------------- JEU DE DONNÉES ------------------------------
INSERT INTO categorie_adherent (libelle, quota_emprunts, duree_pret_jours) VALUES
 ('Étudiant', 3, 21), ('Enseignant', 8, 30), ('Personnel administratif', 4, 21);

INSERT INTO adherent (numero_carte, nom, prenom, email, telephone, date_inscription, date_fin_validite, id_categorie) VALUES
 ('ETU-0001','Zahidi','Amine','amine.zahidi@example.invalid',NULL,'2026-09-01','2027-08-31',1),
 ('ETU-0002','Alaoui','Sara','sara.alaoui@example.invalid',NULL,'2026-09-01','2027-08-31',1),
 ('ETU-0003','Tazi','Youssef','youssef.tazi@example.invalid',NULL,'2026-09-02','2027-08-31',1),
 ('ETU-0004','Bennani','Hajar','hajar.bennani@example.invalid',NULL,'2026-09-02','2027-08-31',1),
 ('ENS-0001','Fassi','Rachid','r.fassi@example.invalid',NULL,'2025-09-01','2027-08-31',2),
 ('ENS-0002','Chraibi','Nadia','n.chraibi@example.invalid',NULL,'2025-09-01','2027-08-31',2),
 ('ADM-0001','Benkirane','Omar','o.benkirane@example.invalid',NULL,'2026-01-15','2027-01-14',3),
 ('ETU-0005','Lahlou','Mehdi','mehdi.lahlou@example.invalid',NULL,'2025-09-01','2026-06-30',1);

INSERT INTO theme (libelle) VALUES ('Informatique'),('Littérature'),('Sciences'),('Économie');

INSERT INTO auteur (nom, prenom) VALUES
 ('Lambert','Marc'),('Benali','Salma'),('Girard','Paul'),('Hugo','Victor'),
 ('de Saint-Exupéry','Antoine'),('Camus','Albert'),('Moreau','Claire'),('El Idrissi','Karim');

INSERT INTO ouvrage (isbn, titre, annee_edition, editeur, id_theme) VALUES
 ('9782100000011','Merise : conception des systèmes d''information',2019,'Éditions Universitaires',1),
 ('9782100000028','Bases de données relationnelles et SQL',2021,'Éditions Universitaires',1),
 ('9782100000035','Algorithmique et structures de données',2018,'Éditions Universitaires',1),
 ('9782070000049','Les Misérables',1862,'Gallimard',2),
 ('9782070000056','Le Petit Prince',1943,'Gallimard',2),
 ('9782070000063','L''Étranger',1942,'Gallimard',2),
 ('9782100000070','Physique générale',2017,'Éditions Universitaires',3),
 ('9782100000087','Principes d''économie',2020,'Éditions Universitaires',4);

INSERT INTO ecrire (isbn, id_auteur) VALUES
 ('9782100000011',1),('9782100000011',2),('9782100000028',2),('9782100000028',3),
 ('9782100000035',3),('9782070000049',4),('9782070000056',5),('9782070000063',6),
 ('9782100000070',7),('9782100000087',8);

INSERT INTO exemplaire (code_barre, etat, rayon, date_acquisition, isbn) VALUES
 ('EX-0001','BON','INFO-A1','2022-01-10','9782100000011'),
 ('EX-0002','BON','INFO-A1','2022-01-10','9782100000011'),
 ('EX-0003','NEUF','INFO-A2','2023-02-05','9782100000028'),
 ('EX-0004','BON','INFO-A2','2023-02-05','9782100000028'),
 ('EX-0005','BON','INFO-A2','2023-02-05','9782100000028'),
 ('EX-0006','BON','INFO-B1','2021-09-12','9782100000035'),
 ('EX-0007','USE','LIT-C1','2015-05-20','9782070000049'),
 ('EX-0008','BON','LIT-C1','2018-03-14','9782070000049'),
 ('EX-0009','BON','LIT-C2','2019-11-02','9782070000056'),
 ('EX-0010','USE','LIT-C2','2016-06-18','9782070000056'),
 ('EX-0011','BON','LIT-C3','2017-04-09','9782070000063'),
 ('EX-0012','BON','SCI-D1','2020-10-01','9782100000070'),
 ('EX-0013','BON','SCI-D1','2020-10-01','9782100000070'),
 ('EX-0014','NEUF','ECO-E1','2024-09-15','9782100000087'),
 ('EX-0015','ABIME','INFO-B1','2019-09-12','9782100000035');

-- Prêts déjà rendus (historique, rendus à temps)
INSERT INTO emprunt (date_emprunt, date_retour_prevue, date_retour_effective, id_adherent, id_exemplaire) VALUES
 ('2026-09-10','2026-10-01','2026-09-28',1,1),
 ('2026-09-15','2026-10-06','2026-10-05',2,3),
 ('2026-10-07','2026-11-06','2026-10-30',5,3),
 ('2026-10-02','2026-10-23','2026-10-20',1,7),
 ('2026-10-10','2026-10-31','2026-10-29',4,9),
 ('2026-10-12','2026-11-11','2026-11-05',6,12),
 ('2026-10-15','2026-11-05','2026-11-04',2,1),
 ('2026-10-20','2026-11-10','2026-11-09',7,14);

-- Prêt rendu EN RETARD : le trigger crée la sanction et bloque l'adhérent 3 jusqu'au 2026-12-20
INSERT INTO emprunt (date_emprunt, date_retour_prevue, id_adherent, id_exemplaire)
VALUES ('2026-10-20','2026-11-10',3,6);
UPDATE emprunt SET date_retour_effective = '2026-11-30' WHERE id_adherent = 3 AND id_exemplaire = 6;

-- Prêts en cours (le n°10 de l'enseignant Fassi est en retard)
INSERT INTO emprunt (date_emprunt, date_retour_prevue, id_adherent, id_exemplaire) VALUES
 ('2026-11-01','2026-11-30',5,10),
 ('2026-11-18','2026-12-09',2,5),
 ('2026-11-15','2026-12-15',5,8),
 ('2026-11-20','2026-12-11',1,2),
 ('2026-11-25','2026-12-16',1,4),
 ('2026-11-22','2026-12-13',7,7),
 ('2026-11-26','2026-12-17',4,6),
 ('2026-11-27','2026-12-27',6,9),
 ('2026-11-28','2026-12-28',6,11);

-- Réservations (ouvrages dont tous les exemplaires sont sortis)
INSERT INTO reservation (date_reservation, id_adherent, isbn) VALUES
 ('2026-11-29',2,'9782070000056'),
 ('2026-11-30',4,'9782070000056'),
 ('2026-11-30',1,'9782070000063');

-- Deuxième série de démonstration. Les dates de cette série sont relatives
-- au chargement initial pour alimenter le tableau de bord sur les six derniers mois.
WITH inscriptions(carte, nom, prenom, email, anciennete, categorie) AS (VALUES
 ('ETU-0006','Amrani','Lina','lina.amrani',184,1),
 ('ETU-0007','Berrada','Yassine','yassine.berrada',182,1),
 ('ETU-0008','El Mansouri','Inès','ines.elmansouri',181,1),
 ('ETU-0009','Ouazzani','Adam','adam.ouazzani',177,1),
 ('ETU-0010','Idrissi','Salma','salma.idrissi',168,1),
 ('ETU-0011','Saïdi','Hamza','hamza.saidi',161,1),
 ('ETU-0012','Boukili','Aya','aya.boukili',159,1),
 ('ETU-0013','Rami','Ilyas','ilyas.rami',155,1),
 ('ETU-0014','El Fadili','Meryem','meryem.elfadili',149,1),
 ('ETU-0015','Haddad','Anas','anas.haddad',146,1),
 ('ETU-0016','Kadiri','Nour','nour.kadiri',140,1),
 ('ETU-0017','Chakir','Ismaïl','ismail.chakir',135,1),
 ('ETU-0018','Belkadi','Kenza','kenza.belkadi',131,1),
 ('ETU-0019','El Amrani','Zakaria','zakaria.elamrani',128,1),
 ('ENS-0003','Tahiri','Asmae','asmae.tahiri',245,2),
 ('ENS-0004','Mouline','Driss','driss.mouline',234,2),
 ('ENS-0005','Azizi','Leïla','leila.azizi',218,2),
 ('ENS-0006','Bennis','Nabil','nabil.bennis',206,2),
 ('ADM-0002','Chafai','Soukaina','soukaina.chafai',190,3),
 ('ADM-0003','Bousfiha','Adil','adil.bousfiha',185,3)
)
INSERT INTO adherent (numero_carte, nom, prenom, email, date_inscription, date_fin_validite, id_categorie)
SELECT carte, nom, prenom, email || '@example.invalid',
       date('now', '-' || anciennete || ' days'), date('now', '+1 year'), categorie
FROM inscriptions;

INSERT INTO auteur(nom, prenom) VALUES
 ('Zola','Émile'), ('Verne','Jules'), ('Dumas','Alexandre'),
 ('El Khatib','Sofia'), ('Aït Ali','Othmane'), ('Bensaïd','Nora');

-- ISBN de démonstration et couvertures originales Strix.
INSERT INTO ouvrage(isbn, titre, annee_edition, editeur, id_theme) VALUES
 ('9782990000093','Germinal',1885,'Strix Classiques',2),
 ('9782990000109','Notre-Dame de Paris',1831,'Strix Classiques',2),
 ('9782990000116','Vingt mille lieues sous les mers',1870,'Strix Classiques',2),
 ('9782990000123','Le Comte de Monte-Cristo',1846,'Strix Classiques',2),
 ('9782990000130','Le Tour du monde en quatre-vingts jours',1873,'Strix Classiques',2),
 ('9782990000147','Python par la pratique',2024,'Éditions Universitaires',1),
 ('9782990000154','Réseaux informatiques',2023,'Éditions Universitaires',1),
 ('9782990000161','Algèbre linéaire',2022,'Éditions Universitaires',3),
 ('9782990000178','Astronomie et astrophysique',2025,'Éditions Universitaires',3),
 ('9782990000185','Microéconomie',2024,'Éditions Universitaires',4);

INSERT INTO ecrire(isbn, id_auteur) VALUES
 ('9782990000093',9), ('9782990000109',4), ('9782990000116',10),
 ('9782990000123',11), ('9782990000130',10), ('9782990000147',12),
 ('9782990000154',13), ('9782990000161',14), ('9782990000178',7), ('9782990000185',8);

WITH rayons(isbn, rayon, numero) AS (VALUES
 ('9782990000093','LIT-C4',16), ('9782990000109','LIT-C1',18),
 ('9782990000116','LIT-C5',20), ('9782990000123','LIT-C6',22),
 ('9782990000130','LIT-C5',24), ('9782990000147','INFO-B2',26),
 ('9782990000154','INFO-B3',28), ('9782990000161','SCI-D2',30),
 ('9782990000178','SCI-D3',32), ('9782990000185','ECO-E1',34)
), copies(delta, etat) AS (VALUES (0,'BON'),(1,'NEUF'))
INSERT INTO exemplaire(code_barre, etat, rayon, date_acquisition, isbn)
SELECT printf('EX-%04d', numero + delta), etat, rayon, date('now','-190 days'), isbn
FROM rayons CROSS JOIN copies ORDER BY numero, delta;

-- Ancienneté du prêt et du retour en jours. NULL désigne un prêt en cours.
-- Le quota et les durées restent ceux de la catégorie de chaque lecteur.
WITH prets(carte, copie, depart, retour) AS (VALUES
 ('ETU-0006',16,150,136), ('ETU-0007',20,147,132),
 ('ENS-0003',30,145,121), ('ETU-0008',26,140,124),
 ('ETU-0009',18,134,115), ('ADM-0002',22,130,112),
 ('ENS-0004',28,123,99),  ('ETU-0010',24,119,104),
 ('ETU-0011',32,112,95),  ('ETU-0012',34,108,91),
 ('ETU-0013',27,101,84),  ('ETU-0014',21,95,77),
 ('ENS-0005',31,89,62),   ('ETU-0015',17,83,68),
 ('ETU-0016',19,78,65),   ('ADM-0003',23,74,54),
 ('ETU-0017',25,69,51),   ('ETU-0018',26,64,48),
 ('ENS-0006',33,61,34),   ('ETU-0019',29,52,37),
 ('ETU-0006',26,18,NULL), ('ETU-0007',27,15,NULL),
 ('ENS-0003',20,14,NULL), ('ETU-0008',21,12,NULL),
 ('ETU-0009',30,12,NULL), ('ETU-0010',31,11,NULL),
 ('ETU-0011',16,10,NULL), ('ADM-0002',17,9,NULL),
 ('ENS-0004',28,8,NULL),  ('ETU-0012',22,6,NULL),
 ('ETU-0013',32,4,NULL),  ('ETU-0014',24,2,NULL)
)
INSERT INTO emprunt(date_emprunt, date_retour_prevue, date_retour_effective, id_adherent, id_exemplaire)
SELECT date('now', -depart || ' days'), date('now', (c.duree_pret_jours - depart) || ' days'),
       date('now', -retour || ' days'), a.id_adherent, x.id_exemplaire
FROM prets p JOIN adherent a ON a.numero_carte = p.carte
JOIN categorie_adherent c USING(id_categorie)
JOIN exemplaire x ON x.code_barre = printf('EX-%04d', p.copie)
ORDER BY depart DESC, copie;

WITH demandes(carte, isbn, anciennete) AS (VALUES
 ('ETU-0015','9782990000147',7), ('ETU-0016','9782990000147',6),
 ('ETU-0017','9782990000116',5), ('ENS-0005','9782990000161',4),
 ('ETU-0018','9782990000093',3)
)
INSERT INTO reservation(date_reservation, id_adherent, isbn)
SELECT date('now', -anciennete || ' days'), a.id_adherent, d.isbn
FROM demandes d JOIN adherent a ON a.numero_carte = d.carte ORDER BY anciennete DESC;

-- Le retour de Python active la première réservation, la seconde reste en attente.
UPDATE emprunt SET date_retour_effective = date('now','-1 day')
WHERE id_exemplaire = (SELECT id_exemplaire FROM exemplaire WHERE code_barre='EX-0026')
  AND date_retour_effective IS NULL;

-- Troisième série de démonstration : 20 inscriptions sans accès au portail.
WITH inscriptions(carte, nom, prenom, email, categorie) AS (VALUES
 ('ETU-0020','El Alaoui','Malak','malak.elalaoui',1),
 ('ETU-0021','Aït Lahcen','Rayan','rayan.aitlahcen',1),
 ('ETU-0022','Ghali','Yasmine','yasmine.ghali',1),
 ('ETU-0023','Bouzidi','Ayoub','ayoub.bouzidi',1),
 ('ETU-0024','Mernissi','Rim','rim.mernissi',1),
 ('ETU-0025','Lazrak','Walid','walid.lazrak',1),
 ('ETU-0026','Slaoui','Ghita','ghita.slaoui',1),
 ('ETU-0027','Berrichi','Imane','imane.berrichi',1),
 ('ETU-0028','Kabbaj','Samir','samir.kabbaj',1),
 ('ETU-0029','El Mokri','Younes','younes.elmokri',1),
 ('ETU-0030','Bakkali','Sofia','sofia.bakkali',1),
 ('ETU-0031','Chraïbi','Marouane','marouane.chraibi',1),
 ('ETU-0032','El Gharbi','Douaa','douaa.elgharbi',1),
 ('ETU-0033','Naciri','Othmane','othmane.naciri',1),
 ('ENS-0007','Jouahri','Houda','houda.jouahri',2),
 ('ENS-0008','Zerouali','Karim','karim.zerouali',2),
 ('ENS-0009','Benjelloun','Naïma','naima.benjelloun',2),
 ('ENS-0010','Lahlali','Amine','amine.lahlali',2),
 ('ADM-0004','Réda','Hind','hind.reda',3),
 ('ADM-0005','Ouali','Hamid','hamid.ouali',3)
)
INSERT INTO adherent(numero_carte, nom, prenom, email, date_fin_validite, id_categorie)
SELECT carte, nom, prenom, email || '@example.invalid', date('now','+1 year'), categorie
FROM inscriptions;

-- Éditions et ISBN fictifs. Chaque ligne décrit un titre et ses deux exemplaires.
CREATE TEMP TABLE nouveautes (
    isbn TEXT PRIMARY KEY, titre TEXT, nom TEXT, prenom TEXT,
    theme INTEGER, rayon TEXT, premiere_copie INTEGER
);
INSERT INTO nouveautes VALUES
 ('9782990000192','L''Alchimiste','Coelho','Paulo',2,'LIT-C7',36),
 ('9782990000208','La Boîte à merveilles','Sefrioui','Ahmed',2,'LIT-C8',38),
 ('9782990000215','Le Pain nu','Choukri','Mohamed',2,'LIT-C8',40),
 ('9782990000222','La Nuit sacrée','Ben Jelloun','Tahar',2,'LIT-C8',42),
 ('9782990000239','Le Dernier Jour d''un condamné','Hugo','Victor',2,'LIT-C1',44),
 ('9782990000246','La Peste','Camus','Albert',2,'LIT-C3',46),
 ('9782990000253','Les Trois Mousquetaires','Dumas','Alexandre',2,'LIT-C6',48),
 ('9782990000260','Voyage au centre de la Terre','Verne','Jules',2,'LIT-C5',50),
 ('9782990000277','Au Bonheur des Dames','Zola','Émile',2,'LIT-C4',52),
 ('9782990000284','1984','Orwell','George',2,'LIT-C9',54),
 ('9782990000291','La Ferme des animaux','Orwell','George',2,'LIT-C9',56),
 ('9782990000307','Orgueil et Préjugés','Austen','Jane',2,'LIT-C9',58),
 ('9782990000314','Frankenstein','Shelley','Mary',2,'LIT-C9',60),
 ('9782990000321','Le Hobbit','Tolkien','J. R. R.',2,'LIT-C9',62),
 ('9782990000338','Dune','Herbert','Frank',2,'LIT-C9',64),
 ('9782990000345','Une brève histoire du temps','Hawking','Stephen',3,'SCI-D3',66),
 ('9782990000352','Cosmos','Sagan','Carl',3,'SCI-D3',68),
 ('9782990000369','Clean Code','Martin','Robert C.',1,'INFO-B2',70),
 ('9782990000376','Code','Petzold','Charles',1,'INFO-A1',72),
 ('9782990000383','La Richesse des nations','Smith','Adam',4,'ECO-E1',74),
 ('9782990000390','Alchemy','Sutherland','Rory',4,'ECO-E2',76);

INSERT INTO auteur(nom, prenom)
SELECT DISTINCT nom, prenom FROM nouveautes
EXCEPT SELECT nom, prenom FROM auteur;

INSERT INTO ouvrage(isbn, titre, annee_edition, editeur, id_theme)
SELECT isbn, titre, 2026, 'Éditions Strix', theme FROM nouveautes;

INSERT INTO ecrire(isbn, id_auteur)
SELECT isbn, id_auteur FROM nouveautes JOIN auteur USING(nom, prenom);

WITH copies(delta) AS (VALUES (0), (1))
INSERT INTO exemplaire(code_barre, etat, rayon, isbn)
SELECT printf('EX-%04d', premiere_copie + delta), 'NEUF', rayon, isbn
FROM nouveautes CROSS JOIN copies ORDER BY premiere_copie, delta;

DROP TABLE temp.nouveautes;
