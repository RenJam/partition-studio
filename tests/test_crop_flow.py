# -*- coding: utf-8 -*-
"""Tests de bout en bout de Partition Studio (interface Tk).

Couverture :
  1. Recadrage à la souris -> validation : ni détection ni reconnaissance ne
     doivent être lancées automatiquement, puis « Détecter les portées » et
     « Convertir en MIDI » font le reste.
  2. « Détecter les portées » : aucune reconnaissance automatique, une case à
     cocher par portée détectée (c'est la sélection des portées).
  3. Flux normal (régression).
  4. Sélection UNITAIRE de portée : sur une image à 2 portées, en exclure une
     ; la reconnaissance ne doit produire que les notes de la portée gardée.
  5. Audio à la demande : la reconnaissance n'écrit que MIDI + MusicXML ;
     « Générer l'audio » produit le WAV et réactive « Écouter ».

Le test pilote l'application avec une vraie boucle Tk (mainloop) : les
threads de reconnaissance planifient leurs callbacks via after(), ce qui
ne fonctionne que lorsque la boucle principale tourne.

Usage : python tests/test_crop_flow.py
"""
import os
import shutil
import sys
import tempfile
import time

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import scale_bench as sb  # noqa: E402  (dessins de portées synthétiques)
import app.studio as s   # noqa: E402
from app.preprocess import deskew_and_binarize  # noqa: E402
from app.staff import detect_staves  # noqa: E402


class Ev:
    def __init__(self, x, y):
        self.x = x
        self.y = y


def make_app(img_path):
    app = s.StudioApp()
    app.engine.set("Interne")          # moteur rapide, sans Audiveris
    app.all_pages.set(False)
    app.images = [s.load_pages(img_path)[0]]
    app.source_path = img_path
    app.page_idx = 0
    return app


def run_until(app, action, pred, timeout=180.0):
    """Exécute `action` dans la boucle Tk puis attend pred(app). Retourne
    un dict d'état capturé. La boucle est arrêtée avec quit() (la fenêtre
    subsiste : on peut relancer mainloop pour une phase suivante) ;
    l'appelant détruit l'application en fin de test."""
    state = {"done": False, "timed_out": True}
    deadline = time.time() + timeout

    def capture():
        state["done"] = True
        state["timed_out"] = False
        state["wav"] = app.wav_path
        state["btn_play"] = str(app.btn_play.cget("state"))
        state["btn_gen"] = str(app.btn_gen.cget("state"))
        state["status"] = app.status.cget("text")
        state["source"] = app.source_path
        state["busy"] = app._busy
        state["notes"] = ([(n.midi, n.duration) for n in app.score.notes]
                          if app.score else [])
        state["log"] = app.log.get("1.0", "end")
        app.quit()

    def tick():
        if pred(app):
            # laisse passer les callbacks after() en attente (_on_success
            # active le bouton Écouter)
            app.after(400, capture)
            return
        if time.time() > deadline:
            state["status"] = app.status.cget("text")
            state["log"] = app.log.get("1.0", "end")
            state["busy"] = app._busy
            app.quit()
            return
        app.after(50, tick)

    app.after(0, lambda: action(app))
    app.after(100, tick)
    app.mainloop()
    return state


def detection_done(app):
    """La détection des portées (lancée en tâche de fond) est terminée."""
    st = app.status.cget("text")
    return (not app._busy
            and ("détectée" in st or "Erreur" in st))


def recognition_done(app):
    """La reconnaissance est terminée. Elle n'écrit plus de WAV (audio à la
    demande) : le statut « Terminé — MIDI + MusicXML exportés » signale le
    succès, « Erreur » / « Aucune note » l'échec."""
    st = app.status.cget("text")
    return (not app._busy
            and ("Terminé" in st or "Erreur" in st or "Aucune note" in st))


def audio_done(app):
    """La génération audio à la demande est terminée (WAV prêt ou erreur)."""
    st = app.status.cget("text")
    return "Audio généré" in st or "Erreur" in st


def check_result(state, tmpdir, label):
    """Après « Reconnaître » : MIDI + MusicXML écrits dans le dossier
    d'export, aucun WAV (audio à la demande), « Générer l'audio » actif et
    « Écouter » encore inactif."""
    ok = True
    # le dossier d'export porte le nom de la source courante (après
    # recadrage : <base>_recadre_export)
    base = os.path.splitext(os.path.basename(state.get("source", "")))[0]
    exp_dir = os.path.join(tmpdir, base + "_export")
    for name in ("partition.mid", "partition.musicxml"):
        p = os.path.join(exp_dir, name)
        if not os.path.isfile(p):
            print(f"  [{label}] ÉCHEC : fichier attendu absent : {p}")
            ok = False
    if state.get("wav"):
        print(f"  [{label}] ÉCHEC : la reconnaissance ne doit plus écrire "
              f"de WAV (wav_path={state['wav']!r})")
        ok = False
    if "Terminé" not in state.get("status", ""):
        print(f"  [{label}] ÉCHEC : statut inattendu après reconnaissance : "
              f"{state.get('status', '')!r}")
        ok = False
    if state.get("btn_play") != "disabled":
        print(f"  [{label}] ÉCHEC : bouton Écouter = "
              f"{state.get('btn_play')!r} (attendu 'disabled' avant "
              "« Générer l'audio »)")
        ok = False
    if state.get("btn_gen") != "normal":
        print(f"  [{label}] ÉCHEC : bouton Générer l'audio = "
              f"{state.get('btn_gen')!r} (attendu 'normal')")
        ok = False
    print(f"  [{label}] statut : {state.get('status', '')}")
    if not ok:
        print(f"  [{label}] journal :\n{state.get('log', '')}")
    return ok


def check_audio(state, tmpdir, label):
    """Après « Générer l'audio » : le WAV existe et « Écouter » est actif."""
    ok = True
    wav = state.get("wav", "")
    if not wav or not os.path.isfile(wav):
        print(f"  [{label}] ÉCHEC : aucun WAV (wav_path={wav!r})")
        ok = False
    else:
        base = os.path.splitext(os.path.basename(state.get("source", "")))[0]
        expected = os.path.join(tmpdir, base + "_export", "partition.wav")
        if not os.path.isfile(expected):
            print(f"  [{label}] ÉCHEC : WAV attendu absent : {expected}")
            ok = False
    if state.get("btn_play") != "normal":
        print(f"  [{label}] ÉCHEC : bouton Écouter = "
              f"{state.get('btn_play')!r} (attendu 'normal')")
        ok = False
    print(f"  [{label}] statut : {state.get('status', '')}")
    if not ok:
        print(f"  [{label}] journal :\n{state.get('log', '')}")
    return ok


def check_no_auto_run(state, label, check_gen=True):
    """Après recadrage/extraction : aucune reconnaissance automatique.
    `check_gen` : vérifier aussi que « Générer l'audio » est désactivé. Vrai
    après un recadrage (qui réinitialise l'UI) ; à passer à False pour la
    simple détection, où le bouton reste à son état de départ (actif, mais
    protégé par _generate_audio qui exige un score)."""
    ok = True
    if state.get("wav"):
        print(f"  [{label}] ÉCHEC : reconnaissance auto lancée "
              f"(wav_path={state['wav']!r})")
        ok = False
    if state.get("btn_play") != "disabled":
        print(f"  [{label}] ÉCHEC : bouton Écouter = "
              f"{state.get('btn_play')!r} (attendu 'disabled')")
        ok = False
    if check_gen and state.get("btn_gen") != "disabled":
        print(f"  [{label}] ÉCHEC : bouton Générer l'audio = "
              f"{state.get('btn_gen')!r} (attendu 'disabled' sans score)")
        ok = False
    if ok:
        print(f"  [{label}] OK : pas de reconnaissance automatique, "
              "bouton Écouter inactif, portées détectées prêtes à "
              "sélectionner")
    return ok


def build_two_staves(path):
    """Image synthétique à DEUX portées : basse (étapes 0,2,4 -> Mi4, Sol4,
    Si4 = MIDI 64,67,71) puis haute (étapes 5,6,7 -> Do5, Ré5, Mi5 = MIDI
    72,74,76). Notes tenues dans la portée pour que le moteur les reconnaisse
    toutes. Réutilise les primitives de dessin de scale_bench en adaptant
    ses constantes."""
    img = Image.new("L", (1700, 700), 255)
    d = ImageDraw.Draw(img)
    for base_y, steps in ((100, (0, 2, 4)), (400, (5, 6, 7))):
        sb.LINES_Y = [base_y + i * sb.SP for i in range(5)]
        sb.Y_BOTTOM = sb.LINES_Y[-1]
        sb.draw_staff(d)
        sb.draw_clef(d)
        sb.draw_key_signature(d, 0, 0)
        x = 220.0
        for st in steps:
            sb.draw_note(d, x, st, 1.0, 0)
            x += 95
    img.save(path)
    return img


def main():
    tmpdir = tempfile.mkdtemp(prefix="cropflow_")
    img_path, _truth = sb.build_case("cropflow", 0, 0,
                                     [(-2 + i, 1.0, 0) for i in range(8)])
    src = os.path.join(tmpdir, "src.png")
    shutil.copy(img_path, src)
    failures = 0

    # --- test 1 : recadrage -> pas d'auto, puis détection et reconnaissance
    # manuelles. Depuis la refonte, le recadrage ne lance PLUS la détection
    # des portées automatiquement (elle se fait via « Détecter les portées »).
    print("Test 1 : recadrage à la souris -> validation (sans auto) "
          "-> détection + reconnaissance manuelles")
    app = make_app(src)

    def crop_action(a):
        a.crop_mode.set(True)
        # rectangle canevas couvrant la portée (image 1700x320 -> échelle ~0.52)
        a._crop_press(Ev(50, 220))
        a._crop_drag(Ev(800, 320))
        a._crop_release(Ev(800, 320))
        assert a._sel_rect is not None, "sélection rectangle non créée"
        a._validate_crop()

    state = run_until(app, crop_action,
                      lambda a: a.source_path.endswith("_recadre.png")
                      and not a._busy, timeout=30)
    if state.get("timed_out"):
        print("  ÉCHEC : recadrage jamais validé")
        failures += 1
    elif not check_no_auto_run(state, "recadrage"):
        failures += 1
    state = run_until(app, lambda a: a._detect_staves(), detection_done)
    if state.get("timed_out"):
        print("  ÉCHEC : détection jamais terminée")
        failures += 1
    state = run_until(app, lambda a: a._run(), recognition_done)
    if state.get("timed_out"):
        print("  ÉCHEC : reconnaissance manuelle jamais terminée")
        failures += 1
    elif not check_result(state, tmpdir, "recadrage+reconnaissance"):
        failures += 1
    app.destroy()

    # --- test 2 : « Détecter les portées » ne lance aucune reconnaissance et
    # remplit le panneau de sélection (une case à cocher par portée). Cela
    # remplace l'ancien test « Extraire la musique » : la sélection des
    # portées se fait désormais par détection + cases à cocher. -----------
    print("Test 2 : détection des portées (sans auto) -> cases à cocher")
    two_path = os.path.join(tmpdir, "two_staves.png")
    build_two_staves(two_path)
    app = make_app(two_path)
    state = run_until(app, lambda a: a._detect_staves(), detection_done)
    if state.get("timed_out"):
        print("  ÉCHEC : détection jamais terminée")
        failures += 1
    elif not check_no_auto_run(state, "détection", check_gen=False):
        failures += 1
    elif len(app.staff_vars) != 2:
        print(f"  ÉCHEC : {len(app.staff_vars)} case(s) à cocher au lieu de 2")
        failures += 1
    else:
        print(f"  [détection] OK : {len(app.staff_vars)} portée(s) proposée(s) "
              "à la sélection, aucune reconnaissance automatique")
    app.destroy()

    # --- test 3 : flux normal (régression) --------------------------------
    print("Test 3 : reconnaissance directe (flux normal)")
    app = make_app(src)
    state = run_until(app, lambda a: a._run(), recognition_done)
    if state.get("timed_out"):
        print("  ÉCHEC : délai dépassé")
        failures += 1
    elif not check_result(state, tmpdir, "flux normal"):
        failures += 1
    app.destroy()

    # --- test 4 : sélection d'UNE seule portée : sur une image à 2 portées,
    # en exclure une ; la reconnaissance ne doit produire que les notes de la
    # portée conservée (la sélection est appliquée par le moteur interne via
    # staff_sel, sans étape d'extraction séparée) ---------------------------
    print("Test 4 : sélection d'UNE seule portée (sur 2) -> reconnaissance")
    two_path = os.path.join(tmpdir, "two_staves.png")
    build_two_staves(two_path)
    # contrôle préalable : l'image contient bien 2 portées
    ink0, _ = deskew_and_binarize(np.asarray(Image.open(two_path),
                                             dtype=np.uint8))
    staves0 = detect_staves(ink0)
    if len(staves0) != 2:
        print(f"  ÉCHEC : image de test invalide — {len(staves0)} portée(s) "
              "détectée(s) au lieu de 2")
        failures += 1
    else:
        app = make_app(two_path)
        # la détection est nécessaire : c'est elle qui remplit l'aperçu que
        # la sélection d'exclusion vient filtrer
        state = run_until(app, lambda a: a._detect_staves(), detection_done)
        if state.get("timed_out"):
            print("  ÉCHEC : détection jamais terminée")
            failures += 1
        else:
            ok = True
            # n'exclure que la 1re portée : seule la 2e est gardée
            app.excluded = {0}
            state2 = run_until(app, lambda a: a._run(), recognition_done)
            if state2.get("timed_out"):
                print("  ÉCHEC : reconnaissance jamais terminée")
                ok = False
            elif not check_result(state2, tmpdir, "sélection unitaire"):
                ok = False
            else:
                notes = state2.get("notes", [])
                midis = [m for m, _d in notes]
                low = sorted({m for m in midis if m < 72})
                high = sorted({m for m in midis if m >= 72})
                if not midis:
                    print("  ÉCHEC : aucune note reconnue après sélection")
                    ok = False
                elif low and high:
                    print(f"  ÉCHEC : notes des DEUX portées présentes "
                          f"(sélection ignorée) : MIDI {sorted(set(midis))}")
                    ok = False
                else:
                    kept = high or low
                    print(f"  [sélection unitaire] OK : {len(midis)} note(s) "
                          f"reconnue(s), une seule portée (MIDI {kept})")
            if not ok:
                print(f"  journal :\n{state.get('log', '')}")
                failures += 1
        app.destroy()

    # --- test 5 : image à l'envers -> bouton « ↕ 180° » -> reconnaissance --
    print("Test 5 : image à l'envers -> bouton rotation 180° -> reconnaissance")
    upside = os.path.join(tmpdir, "upside.png")
    tr = getattr(Image, "Transpose", Image)
    Image.open(img_path).transpose(tr.ROTATE_180).save(upside)
    app = make_app(upside)

    # la rotation ne doit PAS lancer de détection automatique : l'utilisateur
    # clique lui-même sur « Détecter les portées »
    state = run_until(app, lambda a: a._rotate_current(180),
                      lambda a: not a._busy, timeout=20)
    rot_ok = not state.get("timed_out")
    if state.get("timed_out"):
        print("  ÉCHEC : rotation jamais terminée")
    if rot_ok and (app.staff_vars or app._busy):
        print("  ÉCHEC : détection automatique après rotation")
        rot_ok = False
    if rot_ok:
        state = run_until(app, lambda a: a._detect_staves(), detection_done)
        if state.get("timed_out"):
            print("  ÉCHEC : détection jamais terminée après rotation")
            rot_ok = False
    if rot_ok:
        state2 = run_until(app, lambda a: a._run(), recognition_done)
        if state2.get("timed_out"):
            print("  ÉCHEC : reconnaissance jamais terminée")
            failures += 1
        elif not check_result(state2, tmpdir, "rotation 180°"):
            failures += 1
        else:
            notes = state2.get("notes", [])
            if not notes:
                print("  ÉCHEC : aucune note reconnue après rotation")
                failures += 1
            else:
                print(f"  [rotation] OK : {len(notes)} note(s) reconnue(s) "
                      f"après redressement (MIDI "
                      f"{sorted({m for m, _ in notes})})")
    else:
        failures += 1
    app.destroy()

    # --- test 6 : scan penché -> bouton « Aligner » -> portées horizontales
    print("Test 6 : scan penche -> bouton Aligner -> portées horizontales")
    tilted = os.path.join(tmpdir, "tilted.png")
    Image.open(img_path).rotate(
        2, resample=Image.BILINEAR, expand=True, fillcolor=255).save(tilted)
    app = make_app(tilted)

    # l'alignement ne doit PAS lancer de détection automatique non plus
    state = run_until(app, lambda a: a._deskew_current(),
                      lambda a: not a._busy, timeout=60)
    align_ok = not state.get("timed_out")
    if state.get("timed_out"):
        print("  ÉCHEC : alignement jamais terminé")
    if align_ok and (app.staff_vars or app._busy):
        print("  ÉCHEC : détection automatique après alignement")
        align_ok = False
    if align_ok:
        state = run_until(app, lambda a: a._detect_staves(), detection_done)
        if state.get("timed_out"):
            print("  ÉCHEC : détection jamais terminée après alignement")
            align_ok = False
    if align_ok:
        ok = True
        # l'image corrigée doit être jugée droite par l'estimateur
        _ink, ang = deskew_and_binarize(np.asarray(app.images[0],
                                                   dtype=np.uint8))
        if ang != 0:
            print(f"  ÉCHEC : image toujours inclinée (angle estimé {ang}°)")
            ok = False
        state2 = run_until(app, lambda a: a._run(), recognition_done)
        if state2.get("timed_out"):
            print("  ÉCHEC : reconnaissance jamais terminée")
            ok = False
        elif not check_result(state2, tmpdir, "alignement"):
            ok = False
        else:
            notes = state2.get("notes", [])
            if not notes:
                print("  ÉCHEC : aucune note reconnue après alignement")
                ok = False
            else:
                print(f"  [alignement] OK : {len(notes)} note(s) reconnue(s) "
                      "sur image redressée")
        if not ok:
            print(f"  journal :\n{state.get('log', '')}")
            failures += 1
    else:
        failures += 1
    app.destroy()

    # --- test 7 : MusicXML avec <divisions>0</divisions> (sortie Audiveris
    # observée sur les scans retournés/alignés) : ne doit pas planter
    print("Test 7 : MusicXML divisions=0 -> pas de division par zéro")
    from app.musicxml_io import read_score
    xml0 = os.path.join(tmpdir, "div0.xml")
    with open(xml0, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?>\n'
                '<score-partwise version="3.1">\n'
                '  <part-list><score-part id="P1"><part-name>P1</part-name>'
                '</score-part></part-list>\n'
                '  <part id="P1">\n'
                '    <measure number="1">\n'
                '      <attributes><divisions>0</divisions></attributes>\n'
                '      <note><pitch><step>C</step><octave>4</octave></pitch>'
                '<duration>4</duration></note>\n'
                '    </measure>\n'
                '  </part>\n'
                '</score-partwise>\n')
    try:
        sc = read_score(xml0)
        if len(sc.notes) == 1 and sc.notes[0].midi == 60:
            print("  [divisions=0] OK : note lue sans erreur")
        else:
            print(f"  ÉCHEC : note inattendue : {sc.notes}")
            failures += 1
    except ZeroDivisionError:
        print("  ÉCHEC : division par zéro avec <divisions>0</divisions>")
        failures += 1

    # --- test 8 : moteur Audiveris qui ne reconnaît presque rien -> repli
    # automatique sur le moteur interne (cas du scan photo : 2 notes seules)
    print("Test 8 : Audiveris peu de notes -> repli moteur interne")
    import app.audiveris as auv
    two = os.path.join(tmpdir, "two_staves8.png")
    build_two_staves(two)
    app = make_app(two)
    app.engine.set("Audiveris")
    fake_xml = os.path.join(tmpdir, "fake.xml")
    with open(fake_xml, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?>\n'
                '<score-partwise version="3.1">\n'
                '  <part-list><score-part id="P1"><part-name>P1</part-name>'
                '</score-part></part-list>\n'
                '  <part id="P1">\n'
                '    <measure number="1">\n'
                '      <attributes><divisions>1</divisions></attributes>\n'
                '      <note><pitch><step>C</step><octave>4</octave></pitch>'
                '<duration>1</duration></note>\n'
                '    </measure>\n'
                '  </part>\n'
                '</score-partwise>\n')
    orig_transcribe = auv.transcribe_all
    auv.transcribe_all = lambda image, outdir=None, home=None, timeout=600: \
        [fake_xml]
    try:
        state = run_until(app, lambda a: a._run(), recognition_done)
    finally:
        auv.transcribe_all = orig_transcribe
    if state.get("timed_out"):
        print("  ÉCHEC : reconnaissance jamais terminée")
        failures += 1
    else:
        notes = state.get("notes", [])
        log = state.get("log", "")
        if len(notes) >= 4 and "repli" in log:
            print(f"  [repli] OK : {len(notes)} note(s) via le moteur interne "
                  "après échec d'Audiveris")
        else:
            print(f"  ÉCHEC : notes={len(notes)}, "
                  f"repli_dans_journal={'repli' in log}")
            failures += 1
    app.destroy()

    # --- test 8b : Audiveris rend plusieurs scores (page découpée) ->
    # tous les MusicXML doivent être fusionnés (cas du scan photo : 3 .mxl)
    print("Test 8b : plusieurs MusicXML Audiveris -> fusion complète")
    fake_xml2 = os.path.join(tmpdir, "fake2.xml")
    with open(fake_xml2, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?>\n'
                '<score-partwise version="3.1">\n'
                '  <part-list><score-part id="P1"><part-name>P1</part-name>'
                '</score-part></part-list>\n'
                '  <part id="P1">\n'
                '    <measure number="1">\n'
                '      <attributes><divisions>1</divisions></attributes>\n'
                + "".join(
                    '      <note><pitch><step>%s</step><octave>4</octave>'
                    '</pitch><duration>1</duration></note>\n' % st
                    for st in ("C", "D", "E", "F"))
                + '    </measure>\n'
                '  </part>\n'
                '</score-partwise>\n')
    app = make_app(two)
    app.engine.set("Audiveris")
    auv.transcribe_all = lambda image, outdir=None, home=None, timeout=600: \
        [fake_xml, fake_xml2]
    try:
        state = run_until(app, lambda a: a._run(), recognition_done)
    finally:
        auv.transcribe_all = orig_transcribe
    if state.get("timed_out"):
        print("  ÉCHEC : reconnaissance jamais terminée")
        failures += 1
    else:
        notes = state.get("notes", [])
        log = state.get("log", "")
        # 1 note (fake_xml) + 4 notes (fake_xml2) = 5, sans repli
        if len(notes) == 5 and "fusionnés" in log and "repli" not in log:
            print(f"  [fusion] OK : {len(notes)} note(s) depuis 2 MusicXML")
        else:
            print(f"  ÉCHEC : notes={len(notes)}, "
                  f"fusion={'fusionnés' in log}, repli={'repli' in log}")
            failures += 1
    app.destroy()

    # --- test 9 : la sélection de portées doit être respectée par le moteur
    # Audiveris. Le recadrage spatial a été supprimé : les mesures montrent
    # qu'Audiveris rend bien mieux sur la page complète (193 notes) que sur
    # des bandes recadrées (83 notes). La page entière est donc envoyée, et
    # la sélection est appliquée en aval par filtrage des parties MusicXML
    # quand le nombre de parties correspond au nombre de portées détectées.
    print("Test 9 : sélection de portées -> page complète + filtrage aval")
    app = make_app(two)
    app.engine.set("Audiveris")
    state = run_until(app, lambda a: a._detect_staves(), detection_done)
    if state.get("busy"):
        print("  ÉCHEC : détection jamais terminée")
        failures += 1
    app.excluded = {1}          # ne garder que la portée du haut
    captured: dict = {}

    fake_sel = os.path.join(tmpdir, "fake_sel.xml")
    with open(fake_sel, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?>\n'
                '<score-partwise version="3.1">\n'
                '  <part-list><score-part id="P1"><part-name>P1</part-name>'
                '</score-part><score-part id="P2"><part-name>P2</part-name>'
                '</score-part></part-list>\n'
                '  <part id="P1">\n    <measure number="1">\n'
                '      <attributes><divisions>1</divisions></attributes>\n'
                + "".join('      <note><pitch><step>C</step><octave>4</octave>'
                          '</pitch><duration>1</duration></note>\n'
                          for _ in range(6))
                + '    </measure>\n  </part>\n'
                '  <part id="P2">\n    <measure number="1">\n'
                '      <attributes><divisions>1</divisions></attributes>\n'
                + "".join('      <note><pitch><step>G</step><octave>4</octave>'
                          '</pitch><duration>1</duration></note>\n'
                          for _ in range(6))
                + '    </measure>\n  </part>\n'
                '</score-partwise>\n')

    def fake_transcribe(image, outdir=None, home=None, timeout=600):
        captured["img"] = Image.open(image).convert("L")
        return [fake_sel]

    orig_transcribe = auv.transcribe_all
    auv.transcribe_all = fake_transcribe
    try:
        state = run_until(app, lambda a: a._run(), recognition_done)
    finally:
        auv.transcribe_all = orig_transcribe
    if state.get("timed_out"):
        print("  ÉCHEC : reconnaissance jamais terminée")
        failures += 1
    elif "img" not in captured:
        print("  ÉCHEC : Audiveris n'a jamais reçu d'image")
        failures += 1
    else:
        cap = captured["img"]
        orig = Image.open(two).convert("L")
        notes = state.get("notes", [])
        log = state.get("log", "")
        full_page = cap.height == orig.height
        only_top = len(notes) == 6 and all(n[0] == 60 for n in notes)
        if full_page and only_top and "ignorée" not in log:
            print(f"  [sélection] OK : page complète envoyée ({cap.height} "
                  "px) et filtrage aval : 6 notes de la portée du haut")
        else:
            print(f"  ÉCHEC : page_complete={full_page} "
                  f"(cap={cap.height}, orig={orig.height}), "
                  f"notes_haut_seules={only_top} ({len(notes)} notes), "
                  f"ignorée={'ignorée' in log}")
            failures += 1
    app.destroy()

    # --- test 10 : audio à la demande : la reconnaissance n'écrit pas le
    # WAV ; « Générer l'audio » le produit et réactive « Écouter »
    print("Test 10 : audio à la demande (« Générer l'audio » -> WAV)")
    app = make_app(src)
    stale = os.path.join(tmpdir, "src_export")
    if os.path.isdir(stale):
        shutil.rmtree(stale)
    state = run_until(app, lambda a: a._run(), recognition_done)
    if state.get("timed_out"):
        print("  ÉCHEC : reconnaissance jamais terminée")
        failures += 1
    elif not check_result(state, tmpdir, "audio-reconnaissance"):
        failures += 1
    else:
        state2 = run_until(app, lambda a: a._generate_audio(), audio_done)
        if state2.get("timed_out"):
            print("  ÉCHEC : génération audio jamais terminée")
            failures += 1
        elif not check_audio(state2, tmpdir, "audio"):
            failures += 1
    app.destroy()

    if failures:
        print(f"\n{failures} test(s) en échec.")
        sys.exit(1)
    print("\nTous les tests passent : pas de reconnaissance automatique "
          "après recadrage/détection, sélection de portée respectée par le "
          "moteur, MIDI + MusicXML à la reconnaissance et WAV à la "
          "demande OK.")


if __name__ == "__main__":
    main()