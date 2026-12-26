# -*- coding: utf-8 -*-
"""Partition Studio — application complète « partition → audio ».

Importer une partition (photo de scan, image, PDF multi-pages), reconnaître
les notes (OMR), écouter le résultat en lecture dans l'application, et
exporter WAV / MIDI / MusicXML.

Lancement :
    python -m app.studio
ou, par double-clic sur « Lancer Partition Studio.bat » à la racine du projet.

Architecture : la logique métier (process_page, recognize_pages) est
détachée de l'interface pour être testable sans fenêtre.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

from .omr import detect_clef, recognize
from .preprocess import deskew_and_binarize
from .score import Note, Score
from .staff import detect_staves
from . import soundfont
from .synth import render_wav

APP_TITLE = "Partition Studio — partition → audio"
MAX_WIDTH = 2400          # largeur de travail max (px)
PREVIEW_W, PREVIEW_H = 880, 560
ROLL_W, ROLL_H = 420, 240
VOICE_COLORS = {0: "#2b6cb0", 1: "#2f855a", 2: "#c05621"}
IMAGE_TYPES = [("Images et PDF", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.pdf"),
               ("Tous les fichiers", "*.*")]


# ---------------------------------------------------------------------------
# Logique métier (sans interface)
# ---------------------------------------------------------------------------

def _resize_max(img: Image.Image) -> Image.Image:
    """Réduit une image à MAX_WIDTH maximum (conserve le ratio)."""
    if img.width > MAX_WIDTH:
        r = MAX_WIDTH / img.width
        img = img.resize((MAX_WIDTH, max(1, int(img.height * r))),
                         Image.LANCZOS)
    return img


def load_pages(path: str, dpi: int = 200) -> list[Image.Image]:
    """Ouvre un PDF (toutes les pages) ou une image ; retourne une liste
    d'images PIL en niveau de gris, redimensionnées à MAX_WIDTH max."""
    if path.lower().endswith(".pdf"):
        try:
            import pymupdf
        except ImportError as e:
            # RuntimeError (et non SystemExit) : SystemExit hérite de
            # BaseException et ne serait pas capté par « except Exception »
            # dans l'interface — l'application planterait au lieu d'afficher
            # une boîte de dialogue.
            raise RuntimeError(
                "PDF : installez la librairie 'pymupdf' (pip install pymupdf)"
            ) from e
        doc = pymupdf.open(path)
        imgs: list[Image.Image] = []
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            imgs.append(img.convert("L"))
    else:
        imgs = [Image.open(path).convert("L")]
    out = []
    for img in imgs:
        if img.width > MAX_WIDTH:
            r = MAX_WIDTH / img.width
            img = img.resize((MAX_WIDTH, max(1, int(img.height * r))),
                             Image.LANCZOS)
        out.append(img)
    return out


def process_page(gray_img: Image.Image, log=print,
                 staff_sel: list[int] | None = None,
                 force_pair: bool = False):
    """Traite une page : redressement, binarisation, portées, notes.

    `staff_sel` (indices de portées) permet de limiter la reconnaissance à
    un sous-ensemble (sélection utilisateur) ; `force_pair` précise que le
    morceau se joue en double portée (paires consécutives). Retourne
    (score, ink, toutes_les_portées, heads, kept) où `kept` donne les
    indices réellement utilisés — l'aperçu garde ainsi la page complète.
    """
    gray = np.asarray(gray_img, dtype=np.uint8)
    log("Redressement et binarisation…")
    ink, angle = deskew_and_binarize(gray)
    if angle:
        log(f"Redressement automatique : {angle}°")
    log("Détection des portées…")
    all_staves = detect_staves(ink)
    log(f"{len(all_staves)} portée(s) détectée(s)")
    kept = list(range(len(all_staves)))
    if staff_sel is not None:
        kept = [i for i in staff_sel if 0 <= i < len(all_staves)]
        log(f"{len(kept)} portée(s) sélectionnée(s) par l'utilisateur")
    if not kept:
        return Score(), ink, all_staves, [], []
    log("Reconnaissance des notes…")
    heads: list = []
    score = recognize(ink, [all_staves[i] for i in kept], debug=heads,
                      force_pair=force_pair)
    log(f"{len(score.notes)} note(s) reconnue(s)")
    return score, ink, all_staves, heads, kept


def recognize_pages(images: list[Image.Image], page_indices: list[int],
                    log=print, staff_sel: dict[int, list[int]] | None = None,
                    force_pair: bool = False):
    """Reconnaît les pages choisies et concatène les partitions (décalage
    temporel cumulé). `staff_sel` : {numéro de page : indices de portées à
    conserver}. Retourne (score fusionné, dernier résultat de page
    (pno, gray_img, ink, staves, heads, systems, kept) pour l'aperçu)."""
    merged = Score()
    offset = 0.0
    last = None
    for pno in page_indices:
        log(f"— Page {pno + 1}/{len(images)} —")
        sel = staff_sel.get(pno) if staff_sel else None
        score, ink, staves, heads, kept = process_page(
            images[pno], log=log, staff_sel=sel, force_pair=force_pair)
        for n in score.notes:
            merged.add(Note(midi=n.midi, start=n.start + offset,
                            duration=n.duration, voice=n.voice,
                            velocity=n.velocity))
        offset += score.total_beats()
        last = (pno, images[pno], ink, staves, heads, list(score.systems),
                kept)
    merged.tempo = 100  # écrasé par l'appelant
    return merged, last


def export_all(score: Score, out_dir: str, prefix: str = "partition",
               debug_img: tuple | None = None,
               use_soundfont: bool = False,
               want_wav: bool = True, want_midi: bool = True,
               want_musicxml: bool = True) -> list[str]:
    """Écrit les formats demandés (WAV / MIDI / MusicXML + aperçu debug)
    dans out_dir. Retourne la liste des fichiers écrits.

    `use_soundfont` : rendu WAV via FluidSynth + banque .sf2 (timbre
    échantillonné). En cas d'échec (moteur ou banque introuvable),
    retombe sur le synthétiseur additif interne.

    Le WAV est coûteux (rendu complet) : la reconnaissance n'écrit que
    MIDI + MusicXML, l'audio se fait à la demande via want_wav."""
    os.makedirs(out_dir, exist_ok=True)
    written: list[str] = []
    if want_wav:
        wav = os.path.join(out_dir, prefix + ".wav")
        if use_soundfont:
            try:
                soundfont.render_wav(score, wav)
            except Exception:  # noqa: BLE001
                render_wav(score, wav)
        else:
            render_wav(score, wav)
        written.append(wav)
    if want_midi:
        mid = os.path.join(out_dir, prefix + ".mid")
        score.to_midi(mid)
        written.append(mid)
    if want_musicxml:
        xml = os.path.join(out_dir, prefix + ".musicxml")
        score.to_musicxml(xml)
        written.append(xml)
    if debug_img is not None:
        try:
            png = os.path.join(out_dir, prefix + "_debug.png")
            draw_debug_image(*debug_img, png)
            written.append(png)
        except Exception:  # noqa: BLE001
            pass
    return written


def draw_debug_image(gray_img: Image.Image, ink: np.ndarray, staves,
                     heads, out_path: str) -> None:
    """Aperçu : page en noir et blanc + portées (bleu) + têtes (rouge)."""
    base = np.where(ink, 40, 255).astype(np.uint8)
    img = Image.fromarray(base).convert("RGB")
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    for s in staves:
        d.rectangle([s.x_start, s.y_top, s.x_end, s.y_bottom],
                    outline=(0, 120, 255), width=2)
    for hd in heads:
        x, y = hd["x"], hd["y"]
        d.ellipse([x - 10, y - 7, x + 10, y + 7], outline=(255, 0, 0), width=2)
    img.save(out_path)


def open_with_system(path: str) -> None:
    """Ouvre un fichier ou un dossier avec le logiciel par défaut du système."""
    if not os.path.exists(path):
        return
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ---------------------------------------------------------------------------
# Interface
# ---------------------------------------------------------------------------

class ScanDialog(tk.Toplevel):
    """Fenêtre de réglages du scan (WIA). Appelle `on_scan(settings, append)`
    quand l'utilisateur lance l'acquisition, puis se ferme."""

    _MODES = [("Niveaux de gris (recommandé)", "gris"),
              ("Couleur", "couleur"),
              ("Noir et blanc (texte)", "noir_blanc")]

    def __init__(self, master, scanners: list[dict], on_scan,
                 append_default: bool = False) -> None:
        super().__init__(master)
        self.title("Scanner une partition")
        self.resizable(False, False)
        self.transient(master)
        self.on_scan = on_scan
        self.result = None          # ScanSettings remplis à la validation

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        # --- scanner
        ttk.Label(frm, text="Scanner :").grid(row=0, column=0,
                                              sticky="w", pady=2)
        self._names = [s["name"] for s in scanners]
        self.device = tk.StringVar(value=self._names[0])
        ttk.Combobox(frm, textvariable=self.device, state="readonly",
                     values=self._names, width=44).grid(
                         row=0, column=1, columnspan=3, sticky="we",
                         pady=2)

        # --- résolution
        ttk.Label(frm, text="Résolution :").grid(row=1, column=0,
                                                 sticky="w", pady=2)
        self.dpi = tk.IntVar(value=300)
        ttk.Combobox(frm, textvariable=self.dpi, state="readonly",
                     values=[150, 200, 300, 400, 600],
                     width=8).grid(row=1, column=1, sticky="w", pady=2)
        ttk.Label(frm, foreground="#777",
                  text="300 dpi : bon compromis netteté / taille "
                       "pour la lecture des portées").grid(
                          row=1, column=2, columnspan=2, sticky="w")

        # --- mode image
        ttk.Label(frm, text="Mode image :").grid(row=2, column=0,
                                                 sticky="w", pady=2)
        self.mode = tk.StringVar(value=self._MODES[0][0])
        ttk.Combobox(frm, textvariable=self.mode, state="readonly",
                     values=[m[0] for m in self._MODES],
                     width=30).grid(row=2, column=1, columnspan=2,
                                    sticky="w", pady=2)
        ttk.Label(frm, foreground="#777",
                  text="Le gris convient le mieux à la reconnaissance").grid(
                      row=2, column=3, sticky="w")

        # --- luminosité / contraste
        ttk.Label(frm, text="Luminosité :").grid(row=3, column=0,
                                                 sticky="w", pady=2)
        self.brightness = tk.IntVar(value=0)
        ttk.Spinbox(frm, from_=-100, to=100, textvariable=self.brightness,
                    width=6).grid(row=3, column=1, sticky="w", pady=2)
        ttk.Label(frm, text="Contraste :").grid(row=3, column=2,
                                                sticky="e", pady=2)
        self.contrast = tk.IntVar(value=0)
        ttk.Spinbox(frm, from_=-100, to=100, textvariable=self.contrast,
                    width=6).grid(row=3, column=3, sticky="w", pady=2)

        # --- options
        self.deskew = tk.BooleanVar(value=True)
        ttk.Checkbutton(frm, variable=self.deskew, text=(
            "Redressement automatique du scanner (si supporté)")).grid(
                row=4, column=0, columnspan=3, sticky="w", pady=(8, 2))
        self.append = tk.BooleanVar(value=append_default)
        ttk.Checkbutton(frm, variable=self.append, text=(
            "Ajouter à la fin du document (sinon la page est remplacée)"
        )).grid(row=5, column=0, columnspan=3, sticky="w")
        self.wizard = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, variable=self.wizard, text=(
            "Utiliser l'assistant Windows (si le scan direct échoue)")).grid(
                row=6, column=0, columnspan=3, sticky="w")

        # --- boutons
        btns = ttk.Frame(frm)
        btns.grid(row=7, column=0, columnspan=4, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Annuler", command=self.destroy).pack(
            side="left")
        ttk.Button(btns, text="Scanner", command=self._validate).pack(
            side="left", padx=(8, 0))

        self.bind("<Escape>", lambda e: self.destroy())

    def _validate(self) -> None:
        from .scan import ScanSettings
        mode_key = dict(self._MODES)[self.mode.get()]
        try:
            idx = self._names.index(self.device.get())
        except ValueError:
            idx = 0
        self.result = ScanSettings(
            device_index=idx,
            dpi=int(self.dpi.get()),
            mode=mode_key,
            brightness=int(self.brightness.get()),
            contrast=int(self.contrast.get()),
            auto_deskew=bool(self.deskew.get()),
            use_wizard=bool(self.wizard.get()),
        )
        append = bool(self.append.get())
        self.destroy()
        self.on_scan(self.result, append)


class StudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1360x820")
        self.minsize(1080, 640)

        self.images: list[Image.Image] = []
        self.source_path = ""
        self.page_idx = 0
        self.all_pages = tk.BooleanVar(value=False)
        self.bpm = tk.IntVar(value=100)
        self.score: Score | None = None
        self.preview = None          # (pno, gray, ink, staves, heads)
        self.wav_path = ""
        self.export_files: list[str] = []
        self.playing = False
        self._play_job = None         # id du after() d'arrêt automatique
        self._photo = None           # référence PhotoImage (anti-GC)
        self._busy = False
        self.staff_vars: list[tk.BooleanVar] = []
        self.detected_page = -1
        self.last_systems: list[list[int]] = []
        self._tempo_job = None
        self.excluded: set[int] = set()   # portées ignorées (clics/checkboxs)
        self.force_pair = tk.BooleanVar(value=False)  # morceau en double portée
        # moteur OMR : "Interne" (rapide, PDF propres) ou "Audiveris" (scans bruités)
        _def_eng = ("Interne"
                    if os.environ.get("PARTITION_OMR_ENGINE", "").lower() == "custom"
                    else "Audiveris")
        self.engine = tk.StringVar(value=_def_eng)
        # timbre : synthétiseur additif interne ou SoundFont (FluidSynth)
        _def_timbre = "SoundFont" if soundfont.is_available() else "Synthétiseur"
        self.timbre = tk.StringVar(value=_def_timbre)
        # instrument GM par voix (voix 0 = portée haute, voix 1 = portée basse)
        self.inst_high = tk.StringVar(value="Violon")
        self.inst_low = tk.StringVar(value="Violon")
        # choix unique d'instrument pour l'écoute rapide (appliqué aux 2 voix)
        self.inst_single = tk.StringVar(value="Violon")
        # sélection rectangulaire à la souris pour recadrer la zone à analyser
        self.crop_mode = tk.BooleanVar(value=False)
        self._sel_rect: tuple[int, int, int, int] | None = None
        self._sel_item: int | None = None
        self._sel_start: tuple[int, int] | None = None
        self._staff_rects: list[tuple] = []  # (k, x0, y0, x1, y1) canevas
        self._sys_rects: list[tuple] = []    # (indices, x, y0, y1) accolades

        self._build()
        self._set_status("Ouvrez une partition (photo, scan ou PDF) pour commencer.")

    # ---------------------------------------------------------- construction
    def _style(self) -> None:
        """Thème ttk moderne (clam) : palette sobre et polices cohérentes."""
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        bg = "#f4f5f7"
        accent = "#2b6cb0"
        self.configure(bg=bg)
        style.configure(".", background=bg, font=("Segoe UI", 9))
        style.configure("TFrame", background=bg)
        style.configure("TLabelframe", background=bg)
        style.configure("TLabelframe.Label", background=bg,
                        font=("Segoe UI", 9, "bold"))
        style.configure("TLabel", background=bg)
        style.configure("Hint.TLabel", foreground="#777")
        style.configure("TButton", padding=(10, 4))
        style.configure("Accent.TButton", background=accent,
                        foreground="white", font=("Segoe UI", 10, "bold"),
                        padding=(16, 6))
        style.map("Accent.TButton",
                  background=[("disabled", "#a0aec0"),
                              ("active", "#2c5282"),
                              ("pressed", "#2c5282")])
        style.configure("TNotebook", background=bg, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 5),
                        font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab",
                  background=[("selected", "white")],
                  foreground=[("selected", accent)])
        style.configure("Header.TFrame", background="#1a2733")
        style.configure("Header.TLabel", background="#1a2733",
                        foreground="white", font=("Segoe UI", 13, "bold"))
        style.configure("HeaderSub.TLabel", background="#1a2733",
                        foreground="#9fb3c8", font=("Segoe UI", 9))
        style.configure("Status.TLabel", background="#e2e6ea",
                        font=("Segoe UI", 9))

    def _build(self) -> None:
        self._style()
        # --- en-tête : titre + actions d'import
        header = ttk.Frame(self, style="Header.TFrame", padding=(14, 10))
        header.pack(fill="x")
        ttk.Label(header, text="♬  Partition Studio",
                  style="Header.TLabel").pack(side="left")
        ttk.Label(header, text="partition → audio",
                  style="HeaderSub.TLabel").pack(side="left", padx=(10, 0),
                                                 pady=(7, 0))
        ttk.Button(header, text="Scanner…",
                   command=self._scan_dialog).pack(side="right")
        ttk.Button(header, text="Ouvrir une partition…",
                   command=self._browse).pack(side="right", padx=(0, 8))

        # --- barre document : pages, moteur, timbre
        top = ttk.Frame(self, padding=(10, 8, 10, 2))
        top.pack(fill="x")
        self.page_btn_prev = ttk.Button(top, text="◀", width=3,
                                        command=lambda: self._goto_page(-1),
                                        state="disabled")
        self.page_btn_prev.pack(side="left", padx=(14, 2))
        self.page_lbl = ttk.Label(top, text="Page –/–", width=10,
                                  anchor="center")
        self.page_lbl.pack(side="left")
        self.page_btn_next = ttk.Button(top, text="▶", width=3,
                                        command=lambda: self._goto_page(1),
                                        state="disabled")
        self.page_btn_next.pack(side="left", padx=(2, 14))
        ttk.Checkbutton(top, text="Toutes les pages",
                        variable=self.all_pages).pack(side="left", padx=(0, 14))
        ttk.Label(top, text="Moteur :").pack(side="left")
        ttk.Combobox(top, textvariable=self.engine, state="readonly",
                     values=["Interne", "Audiveris"], width=10).pack(
                         side="left", padx=(4, 14))
        ttk.Label(top, text="Timbre :").pack(side="left")
        cb_timbre = ttk.Combobox(top, textvariable=self.timbre,
                                 state="readonly",
                                 values=["Synthétiseur", "SoundFont"],
                                 width=12)
        cb_timbre.pack(side="left", padx=(4, 14))
        # changer le timbre/instrument met à jour le MIDI ; l'audio se
        # régénère à la demande (bouton « Générer l'audio »)
        cb_timbre.bind("<<ComboboxSelected>>", self._on_instrument_change)

        # ligne 2 : actions d'analyse — le bouton de reconnaissance est
        # TOUJOURS visible (il était coupé de l'écran quand la barre
        # tenait sur une seule ligne trop étroite)
        top2 = ttk.Frame(self, padding=(10, 2, 10, 4))
        top2.pack(fill="x")
        ttk.Button(top2, text="Détecter les portées",
                   command=self._detect_staves).pack(side="left")
        ttk.Checkbutton(top2, text="Recadrage à la souris",
                        variable=self.crop_mode).pack(side="left", padx=(14, 0))
        ttk.Button(top2, text="Valider le recadrage",
                   command=self._validate_crop).pack(side="left", padx=(14, 0))
        ttk.Button(top2, text="↻ 90°", width=6,
                   command=lambda: self._rotate_current(90)).pack(
                       side="left", padx=(14, 0))
        ttk.Button(top2, text="↕ 180°", width=6,
                   command=lambda: self._rotate_current(180)).pack(
                       side="left", padx=(6, 0))
        ttk.Button(top2, text="⟲ Aligner", width=8,
                   command=self._deskew_current).pack(side="left", padx=(6, 0))
        # tempo : réglé avant la reconnaissance (il est écrit dans le score
        # et le MIDI) ; le modifier ensuite met le MIDI à jour tout seul.
        # Placé juste avant « Reconnaître » pour éviter toute ambiguïté.
        ttk.Label(top2, text="Tempo (BPM) :").pack(side="right", padx=(14, 0))
        ttk.Spinbox(top2, from_=40, to=220, textvariable=self.bpm,
                    width=5).pack(side="right", padx=(4, 0))
        self.bpm.trace_add("write", self._on_tempo_change)
        self.btn_run = ttk.Button(top2, text="▶  Convertir en MIDI",
                                   style="Accent.TButton",
                                  command=self._run)
        self.btn_run.pack(side="right")

        self.file_lbl = ttk.Label(self, text="", padding=(12, 0, 12, 4),
                                  foreground="#555")
        self.file_lbl.pack(fill="x")

        # --- corps : aperçu à gauche, résultats à droite
        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.Frame(body)
        body.add(left, weight=3)
        self.canvas = tk.Canvas(left, width=PREVIEW_W, height=PREVIEW_H,
                                bg="#e8e8e8", highlightthickness=1,
                                highlightbackground="#bbb")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_text(PREVIEW_W // 2, PREVIEW_H // 2,
                                text="Aperçu de la partition",
                                fill="#999", font=("Segoe UI", 14))
        self.canvas.bind("<Button-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._crop_drag)
        self.canvas.bind("<ButtonRelease-1>", self._crop_release)

        right = ttk.Frame(body)
        body.add(right, weight=2)

        # --- onglets : portées / MIDI / audio
        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True, padx=4, pady=2)

        # onglet « Portées » : sélection des portées de la page courante
        tab_st = ttk.Frame(nb)
        nb.add(tab_st, text="  Portées  ")
        self.staff_box = ttk.LabelFrame(
            tab_st, text="Sélection des portées (page courante)")
        self.staff_box.pack(fill="x", padx=6, pady=6)
        self.staff_frame = ttk.Frame(self.staff_box)
        self.staff_frame.pack(fill="x", padx=4, pady=2)
        ttk.Label(self.staff_frame, style="Hint.TLabel", wraplength=380,
                  text="Cliquez sur une portée (ou sur son accolade S…) dans "
                       "l'aperçu pour l'exclure/inclure, ou décochez ici.").pack(
                           anchor="w")
        ttk.Checkbutton(self.staff_box,
                        text="Pièce en double portée (2 portées par système)",
                        variable=self.force_pair).pack(anchor="w", padx=4,
                                                       pady=(0, 4))

        # onglet « MIDI » : piano roll + infos (l'audio se gère dans « Audio »)
        tab_res = ttk.Frame(nb)
        nb.add(tab_res, text="  MIDI  ")
        ttk.Label(tab_res, text="Notes reconnues (hauteur × temps)",
                  padding=(4, 2)).pack(anchor="w")
        self.roll = tk.Canvas(tab_res, width=ROLL_W, height=ROLL_H,
                              bg="white", highlightthickness=1,
                              highlightbackground="#bbb")
        self.roll.pack(fill="x", padx=4, pady=2)
        self.roll.create_text(ROLL_W // 2, ROLL_H // 2,
                              text="—", fill="#999")
        self.info_lbl = ttk.Label(tab_res, text="", padding=(4, 4),
                                  justify="left", wraplength=420)
        self.info_lbl.pack(anchor="w")

        # onglet « Audio » : conversion audio, écoute et choix de l'instrument
        tab_ins = ttk.Frame(nb)
        nb.add(tab_ins, text="  Audio  ")
        # lecture — le WAV est une sortie explicite, générée à la demande
        play = ttk.Frame(tab_ins)
        play.pack(fill="x", padx=4, pady=6)
        self.btn_gen = ttk.Button(play, text="♪  Générer l'audio", width=18,
                                  command=self._generate_audio)
        self.btn_gen.pack(side="left")
        self.btn_play = ttk.Button(play, text="▶  Écouter", width=12,
                                   command=self._toggle_play, state="disabled")
        self.btn_play.pack(side="left", padx=6)
        ttk.Button(play, text="Exporter",
                   command=self._open_export_dir).pack(side="left", padx=2)
        inst = ttk.LabelFrame(tab_ins, text="Instrument (écoute rapide)")
        inst.pack(fill="x", padx=6, pady=6)
        row1 = ttk.Frame(inst)
        row1.pack(fill="x", padx=4, pady=(2, 0))
        ttk.Label(row1, text="Instrument :").pack(side="left")
        cb_hi = ttk.Combobox(row1, textvariable=self.inst_single,
                             state="readonly",
                             values=[name for _, name
                                     in soundfont.GM_INSTRUMENTS],
                             width=24)
        cb_hi.pack(side="left", padx=4)
        # changer d'instrument met à jour le MIDI ; l'audio se régénère
        # à la demande (bouton « Générer l'audio »)
        cb_hi.bind("<<ComboboxSelected>>", self._on_single_instrument)
        ttk.Label(inst, style="Hint.TLabel",
                  text="Choix unique, suffisant pour une écoute rapide ; "
                       "le MIDI exporté peut ensuite être affiné (instruments, "
                       "voix) dans un autre logiciel. « Générer l'audio » "
                       "produit le nouveau WAV.").pack(
                           anchor="w", padx=4, pady=(0, 2))

        # journal (sous les onglets)
        ttk.Label(right, text="Journal", padding=(4, 2)).pack(anchor="w")
        self.log = tk.Text(right, height=8, state="disabled", wrap="word",
                           font=("Consolas", 9))
        self.log.pack(fill="x", padx=4, pady=(0, 4))

        # --- barre d'état
        self.status = ttk.Label(self, text="", anchor="w",
                                padding=(12, 4), style="Status.TLabel")
        self.status.pack(fill="x", side="bottom")

    # ------------------------------------------------------------- utilitaires
    def _log(self, msg: str) -> None:
        def _do():
            self.log.configure(state="normal")
            self.log.insert("end", msg + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")
        self.after(0, _do)

    def _set_status(self, msg: str) -> None:
        self.after(0, lambda: self.status.configure(text=msg))

    def _bpm(self) -> int:
        """BPM saisi, ramené dans la plage autorisée (40-220). La zone de
        saisie accepte n'importe quelle valeur : un tempo 0 (ou négatif)
        ferait planter les exports (division par zéro), et un tempo très
        élevé ferait déborder le champ tempo du MIDI."""
        try:
            v = int(self.bpm.get())
        except (ValueError, tk.TclError):
            v = 100
        if not 40 <= v <= 220:
            v = max(40, min(220, v))
            self.bpm.set(v)
        return v

    # ----------------------------------------------------------------- import
    def _browse(self) -> None:
        path = filedialog.askopenfilename(title="Choisir une partition",
                                          filetypes=IMAGE_TYPES)
        if not path:
            return
        try:
            # 300 dpi : en dessous, l'espacement des lignes de portée devient
            # trop faible pour Audiveris (seuil ~15 px entre lignes, d'où ses
            # rejets de page « interline too low »)
            self.images = load_pages(path, dpi=300)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Erreur", f"Impossible d'ouvrir le fichier :\n{e}")
            return
        self.source_path = path
        self.page_idx = 0
        self.score = None
        self.preview = None
        self.wav_path = ""
        self.export_files = []
        self.staff_vars = []
        self.detected_page = -1
        self.last_systems = []
        self.excluded = set()
        self._staff_rects = []
        self._sys_rects = []
        self._reset_staff_panel()
        self.file_lbl.configure(text=path)
        n = len(self.images)
        self.page_lbl.configure(text=f"Page 1/{n}" if n > 1 else "Page unique")
        state = "normal" if n > 1 else "disabled"
        self.page_btn_prev.configure(state=state)
        self.page_btn_next.configure(state=state)
        self.btn_play.configure(state="disabled")
        self.btn_gen.configure(state="disabled")
        self._show_page()
        self._log(f"Fichier ouvert : {os.path.basename(path)} ({n} page(s))")

    # ----------------------------------------------------------------- scan
    def _scan_dialog(self) -> None:
        """Ouvre la fenêtre de réglages du scan (WIA)."""
        from .scan import ScanError, list_scanners
        try:
            scanners = list_scanners()
        except ScanError as e:
            messagebox.showerror("Scanner", str(e))
            return
        if not scanners:
            messagebox.showwarning(
                "Scanner",
                "Aucun scanner WIA détecté.\n\n"
                "Branchez un scanner ou installez son pilote WIA : il doit "
                "apparaître dans « Windows Fax et Scanner ».")
            return
        ScanDialog(self, scanners, self._start_scan,
                   append_default=bool(self.images))

    def _start_scan(self, settings, append: bool) -> None:
        if self._busy:
            return
        self._busy = True
        self._set_status("Scan en cours…")
        if settings.use_wizard:
            # l'assistant Windows est une boîte modale : thread principal
            self.after(0, lambda: self._scan_main(settings, append))
        else:
            threading.Thread(target=self._scan_worker,
                             args=(settings, append), daemon=True).start()

    def _do_scan(self, settings):
        """Acquisition effective (commune aux deux chemins)."""
        from .scan import scan as wia_scan
        save_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "scans")
        images, saved, notes = wia_scan(settings, save_dir=save_dir)
        return [_resize_max(im) for im in images], saved, notes

    def _scan_main(self, settings, append: bool) -> None:
        """Chemin « assistant Windows » : thread principal (UI modale)."""
        try:
            images, saved, notes = self._do_scan(settings)
        except Exception as e:  # noqa: BLE001
            self._scan_failed(e)
            return
        self._on_scan_done(images, saved, notes, append)

    def _scan_worker(self, settings, append: bool) -> None:
        """Chemin direct : thread de fond, retour au fil principal."""
        try:
            images, saved, notes = self._do_scan(settings)
        except Exception as e:  # noqa: BLE001
            self._busy = False
            self._set_status("Scan interrompu.")
            self._log(f"Erreur de scan : {e}")
            self.after(0, lambda: messagebox.showerror("Scanner", str(e)))
            return
        self.after(0, lambda: self._on_scan_done(images, saved, notes,
                                                 append))

    def _scan_failed(self, e: Exception) -> None:
        self._busy = False
        self._set_status("Scan interrompu.")
        self._log(f"Erreur de scan : {e}")
        messagebox.showerror("Scanner", str(e))

    def _on_scan_done(self, images, saved, notes, append) -> None:
        self._busy = False
        if append and self.images:
            self.images.extend(images)
        else:
            self.images = images
            self.page_idx = 0
            self.score = None
            self.preview = None
            self.wav_path = ""
            self.export_files = []
            self.staff_vars = []
            self.detected_page = -1
            self.last_systems = []
            self.excluded = set()
            self._staff_rects = []
            self._sys_rects = []
            self._reset_staff_panel()
            self.file_lbl.configure(text="Scan du scanner")
        n = len(self.images)
        self.page_lbl.configure(
            text=f"Page {self.page_idx + 1}/{n}" if n > 1 else "Page unique")
        state = "normal" if n > 1 else "disabled"
        self.page_btn_prev.configure(state=state)
        self.page_btn_next.configure(state=state)
        self.btn_play.configure(state="disabled")
        self.btn_gen.configure(state="disabled")
        self._show_page()
        for note in notes:
            self._log(note)
        self._log(f"Scan terminé : {len(images)} page(s).")
        self._set_status("Scan terminé — vérifiez l'aperçu puis lancez la "
                         "reconnaissance.")

    def _goto_page(self, delta: int) -> None:
        if not self.images:
            return
        self.page_idx = max(0, min(len(self.images) - 1,
                                   self.page_idx + delta))
        n = len(self.images)
        self.page_lbl.configure(text=f"Page {self.page_idx + 1}/{n}")
        # la sélection de portées est propre à chaque page ; la détection
        # reste manuelle (« Détecter les portées »)
        self.excluded = set()
        self.staff_vars = []
        self.detected_page = -1
        self._reset_staff_panel()
        self._show_page()

    def _show_page(self) -> None:
        """Affiche la page courante (avec superposition des détections si
        déjà reconnues)."""
        if not self.images:
            return
        img = self.images[self.page_idx]
        scale = min(PREVIEW_W / img.width, PREVIEW_H / img.height, 1.0)
        disp = img.resize((max(1, int(img.width * scale)),
                           max(1, int(img.height * scale))), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        ox = (PREVIEW_W - disp.width) // 2
        oy = (PREVIEW_H - disp.height) // 2
        self.canvas.create_image(ox, oy, anchor="nw", image=self._photo)
        # superpositions si la page courante a été reconnue
        self._staff_rects = []
        self._sys_rects = []
        if self.preview and self.preview[0] == self.page_idx:
            _p, _g, _ink, staves, heads = self.preview[:5]
            systems = self.preview[5] if len(self.preview) > 5 else []
            kept = (self.preview[6] if len(self.preview) > 6
                    else list(range(len(staves))))
            for k, s in enumerate(staves):
                x0, y0 = ox + s.x_start * scale, oy + s.y_top * scale
                x1, y1 = ox + s.x_end * scale, oy + s.y_bottom * scale
                self._staff_rects.append((k, x0, y0, x1, y1))
                if k in self.excluded:
                    self.canvas.create_rectangle(x0, y0, x1, y1,
                                                 outline="#999", width=2,
                                                 dash=(6, 4))
                    self.canvas.create_text(
                        x0 + 6, max(10.0, y0 - 7),
                        text=f"Portée {k + 1} exclue", fill="#c53030",
                        anchor="w", font=("Segoe UI", 8, "bold"))
                else:
                    self.canvas.create_rectangle(x0, y0, x1, y1,
                                                 outline="#1e90ff", width=2)
            for hd in heads:
                x, y = hd["x"] * scale, hd["y"] * scale
                self.canvas.create_oval(ox + x - 8, oy + y - 6,
                                        ox + x + 8, oy + y + 6,
                                        outline="#e53e3e", width=2)
            # accolades de systèmes : vert = 2 portées+, orange = 1 portée
            for k, sys_st in enumerate(systems):
                full = [kept[j] for j in sys_st if j < len(kept)]
                if not full or max(full) >= len(staves):
                    continue
                y0 = min(staves[j].y_top for j in full)
                y1 = max(staves[j].y_bottom for j in full)
                x = max(8.0, min(staves[j].x_start for j in full) - 16)
                color = "#2f855a" if len(full) >= 2 else "#dd6b20"
                cx = ox + x * scale
                self.canvas.create_line(cx, oy + y0 * scale,
                                        cx, oy + y1 * scale,
                                        fill=color, width=3)
                self.canvas.create_text(
                    cx - 5, oy + (y0 + y1) / 2 * scale,
                    text=f"S{k + 1}", fill=color, anchor="e",
                    font=("Segoe UI", 8, "bold"))
                self._sys_rects.append((full, cx, oy + y0 * scale,
                                        oy + y1 * scale, k))

    def _on_canvas_click(self, event) -> None:
        """Clic dans l'aperçu : exclut/inclut une portée ; clic sur une
        accolade (barre S…) : exclut/inclut tout le système."""
        if self.crop_mode.get():
            return  # mode recadrage : le clic sert à tracer un rectangle
        if not self.preview or self.preview[0] != self.page_idx:
            return
        x, y = event.x, event.y
        for full, bx, by0, by1, k_sys in self._sys_rects:
            if abs(x - bx) <= 14 and by0 - 10 <= y <= by1 + 10:
                turn_off = all(kk in self.excluded for kk in full)
                for kk in full:
                    if turn_off:
                        self.excluded.discard(kk)
                    else:
                        self.excluded.add(kk)
                self._sync_staff_vars()
                self._show_page()
                self._set_status(
                    f"Système S{k_sys + 1} "
                    + ("inclus" if turn_off else "exclu")
                    + " — relancez « Convertir en MIDI ».")
                return
        for k, x0, y0, x1, y1 in self._staff_rects:
            if x0 - 4 <= x <= x1 + 4 and y0 - 6 <= y <= y1 + 6:
                if k in self.excluded:
                    self.excluded.discard(k)
                    msg = f"Portée {k + 1} incluse"
                else:
                    self.excluded.add(k)
                    msg = f"Portée {k + 1} exclue"
                self._sync_staff_vars()
                self._show_page()
                self._set_status(msg + " — relancez « Convertir en MIDI » pour appliquer.")
                return

    def _sync_staff_vars(self) -> None:
        for k, var in enumerate(self.staff_vars):
            var.set(k not in self.excluded)

    def _on_staff_check(self, k: int, checked: bool) -> None:
        if checked:
            self.excluded.discard(k)
        else:
            self.excluded.add(k)
        self._show_page()

    # ------------------------------------------------------------- reconnaissance
    def _run(self) -> None:
        if not self.images or self._busy:
            return
        self._busy = True
        self.btn_run.configure(state="disabled")
        self.btn_gen.configure(state="disabled")
        self.btn_play.configure(state="disabled")
        self._set_status("Conversion en cours…")
        pages = (list(range(len(self.images))) if self.all_pages.get()
                 else [self.page_idx])
        bpm = self._bpm()
        staff_sel = None
        kept = None
        if self.excluded and self.preview and self.preview[0] == self.page_idx:
            n = len(self.preview[3])
            kept = [k for k in range(n) if k not in self.excluded]
            staff_sel = {self.page_idx: kept}
        force_pair = bool(self.force_pair.get())
        engine = self.engine.get()
        # capturés ici (thread principal) : les variables Tk ne doivent pas
        # être lues depuis le thread de travail
        use_sf = self.timbre.get() == "SoundFont"
        programs = {0: soundfont.GM_PROGRAMS.get(self.inst_high.get(), 40),
                    1: soundfont.GM_PROGRAMS.get(self.inst_low.get(), 40)}
        threading.Thread(target=self._worker,
                         args=(pages, bpm, staff_sel, force_pair, engine,
                               kept, use_sf, programs),
                         daemon=True).start()

    def _crop_music(self, img, keep: list[int] | None = None):
        """Ne conserve que des bandes autour de chaque portée détectée (titre,
        illustrations et écritures manuscrites sont effacés) pour aider
        Audiveris sur les scans bruités. `keep` : indices des portées à
        conserver (None = toutes les portées détectées). Retourne l'image
        d'origine si aucune portée n'est détectée."""
        import numpy as np
        from PIL import Image as _Img
        gray = np.asarray(img, dtype=np.uint8)
        ink, _ = deskew_and_binarize(gray)
        staves = detect_staves(ink)
        if not staves:
            return img
        if keep is None:
            keep = list(range(len(staves)))
        h, _w = gray.shape
        row_ink = ink.any(axis=1)
        out = np.full_like(gray, 255)
        for k in keep:
            if not (0 <= k < len(staves)):
                continue
            s = staves[k]
            sp = s.spacing
            m = max(8, int(sp * 1.3))
            y0 = max(0, s.y_top - m)
            y1 = min(h, s.y_bottom + m)
            # étend la bande vers le haut/bas pour capter les notes, tiges
            # et clés situées hors de la portée ; on s'arrête sur un vide
            # net (>= 1,5 espaces) ou après 4 espaces de portée
            gap = max(4, int(sp * 1.5))
            cap_up = max(0, s.y_top - int(sp * 4))
            y, empty = y0, 0
            while y > cap_up:
                if row_ink[y - 1]:
                    y -= 1
                    empty = 0
                else:
                    empty += 1
                    if empty >= gap:
                        break
            y0 = y
            cap_dn = min(h, s.y_bottom + int(sp * 4))
            y, empty = y1, 0
            while y < cap_dn:
                if row_ink[y]:
                    y += 1
                    empty = 0
                else:
                    empty += 1
                    if empty >= gap:
                        break
            y1 = y
            out[y0:y1, :] = gray[y0:y1, :]
        # rogne les marges blanches inutiles (l'image extraite ne contient
        # que les bandes de portées sélectionnées)
        dark = np.where((out < 200).any(axis=1))[0]
        if dark.size:
            pad = 8
            out = out[max(0, int(dark[0]) - pad):
                      min(h, int(dark[-1]) + pad + 1), :]
        return _Img.fromarray(out)

    def _rotate_current(self, angle: int) -> None:
        """Fait pivoter l'image de la page courante (90° ou 180°, sens horaire)
        pour redresser une photo à l'envers ou de travers. L'état d'analyse est
        réinitialisé (les portées ont changé de place) ; la détection puis la
        reconnaissance restent manuelles (« Détecter les portées », puis
        « Reconnaître »)."""
        if not self.images:
            self._set_status("Ouvrez d'abord une partition.")
            return
        if self._busy:
            self._set_status("Analyse en cours — patientez avant de pivoter.")
            return
        img = self.images[self.page_idx]
        tr = getattr(Image, "Transpose", Image)
        rot = {90: tr.ROTATE_270, 180: tr.ROTATE_180}[angle]
        img = img.transpose(rot)
        self.images[self.page_idx] = img
        self._reset_analysis()
        self._show_page()
        self._log(f"Image pivotée de {angle}°.")
        self._set_status(f"Image pivotée de {angle}° — cliquez sur « Détecter "
                         "les portées » pour relancer la détection.")

    def _deskew_current(self) -> None:
        """Estime l'inclinaison de la page (photo/scan penché) et fait pivoter
        l'image pour que les portées soient bien horizontales — les rectangles
        de détection s'alignent alors sur la musique. Utilisable après
        l'ouverture, une rotation ou un recadrage ; la reconnaissance reste
        manuelle."""
        if not self.images:
            self._set_status("Ouvrez d'abord une partition.")
            return
        if self._busy:
            self._set_status("Analyse en cours — patientez avant d'aligner.")
            return
        img = self.images[self.page_idx]
        gray = np.asarray(img, dtype=np.uint8)
        self._log("Alignement : estimation de l'angle d'inclinaison…")
        self._set_status("Alignement : estimation de l'angle…")
        _ink, angle = deskew_and_binarize(gray)
        if not angle:
            self._log("Alignement : image déjà droite (aucune correction).")
            self._set_status("Image déjà alignée — aucune correction "
                             "nécessaire.")
            return
        img = img.rotate(angle, resample=Image.BILINEAR, expand=True,
                         fillcolor=255)
        self.images[self.page_idx] = img
        self._reset_analysis()
        self._show_page()
        self._log(f"Image redressée de {angle}° (portées horizontales).")
        self._set_status(f"Image redressée de {angle}° — cliquez sur « "
                         "Détecter les portées » pour relancer la détection.")

    def _reset_analysis(self) -> None:
        """Remet à zéro l'état d'analyse (portées, score, audio, cases à
        cocher) après un changement d'image (rotation, alignement…)."""
        self.score = None
        self.preview = None
        self.wav_path = ""
        self.export_files = []
        self.staff_vars = []
        self.detected_page = -1
        self.last_systems = []
        self.excluded = set()
        self._staff_rects = []
        self._sys_rects = []
        for w in self.staff_frame.winfo_children():
            w.destroy()
        self.btn_play.configure(state="disabled")
        self.btn_gen.configure(state="disabled")

    # --- recadrage manuel à la souris ------------------------------------
    def _on_canvas_press(self, event) -> None:
        """Point d'entrée du clic : recadrage à la souris ou exclusion de portée."""
        if self.crop_mode.get():
            self._crop_press(event)
        else:
            self._on_canvas_click(event)

    def _crop_press(self, event) -> None:
        if not self.images:
            return
        self._sel_start = (event.x, event.y)
        if self._sel_item is not None:
            self.canvas.delete(self._sel_item)
        self._sel_item = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y,
            outline="#e53e3e", width=2, dash=(4, 3))

    def _crop_drag(self, event) -> None:
        if (self.crop_mode.get() and self._sel_item is not None
                and self._sel_start is not None):
            x0, y0 = self._sel_start
            self.canvas.coords(self._sel_item, x0, y0, event.x, event.y)

    def _crop_release(self, event) -> None:
        if not (self.crop_mode.get() and self._sel_item is not None
                and self._sel_start is not None):
            return
        x0, y0 = self._sel_start
        x1, y1 = event.x, event.y
        if abs(x1 - x0) < 6 or abs(y1 - y0) < 6:
            return  # clic simple : on conserve la sélection précédente
        self._sel_rect = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self._set_status("Zone sélectionnée — cliquez « Valider le recadrage ».")

    def _validate_crop(self) -> None:
        """Convertit la sélection rectangle (canevas) en pixels image, découpe,
        enregistre un PNG et fait de cette zone la nouvelle image à analyser."""
        if not self.images or self._sel_rect is None:
            self._set_status("Cochez « Recadrage à la souris », tracez un "
                             "rectangle dans l'aperçu, puis validez.")
            return
        img = self.images[self.page_idx]
        scale = min(PREVIEW_W / img.width, PREVIEW_H / img.height, 1.0)
        dw = max(1, int(img.width * scale))
        dh = max(1, int(img.height * scale))
        ox = (PREVIEW_W - dw) // 2
        oy = (PREVIEW_H - dh) // 2
        x0, y0, x1, y1 = self._sel_rect
        ix0 = int(max(0, min(img.width, (x0 - ox) / scale)))
        iy0 = int(max(0, min(img.height, (y0 - oy) / scale)))
        ix1 = int(max(0, min(img.width, (x1 - ox) / scale)))
        iy1 = int(max(0, min(img.height, (y1 - oy) / scale)))
        if ix1 - ix0 < 8 or iy1 - iy0 < 8:
            self._set_status("Sélection trop petite — tracez un rectangle plus grand.")
            return
        crop = img.crop((ix0, iy0, ix1, iy1))
        base = os.path.splitext(os.path.basename(self.source_path))[0] or "partition"
        out = os.path.join(os.path.dirname(self.source_path) or ".",
                           base + "_recadre.png")
        try:
            crop.save(out)
        except OSError as e:  # noqa: BLE001
            messagebox.showerror("Erreur", f"Impossible d'enregistrer :\n{e}")
            return
        # la zone devient la nouvelle image à analyser
        self.images = [crop]
        self.source_path = out
        self.page_idx = 0
        self.preview = None
        self.excluded = set()
        self._sel_rect = None
        if self._sel_item is not None:
            self.canvas.delete(self._sel_item)
            self._sel_item = None
        self.score = None
        self.wav_path = ""
        self.export_files = []
        self.staff_vars = []
        self.detected_page = -1
        self.last_systems = []
        self._staff_rects = []
        self._sys_rects = []
        for w in self.staff_frame.winfo_children():
            w.destroy()
        self.file_lbl.configure(text=out)
        self.page_lbl.configure(text="Page unique")
        self.page_btn_prev.configure(state="disabled")
        self.page_btn_next.configure(state="disabled")
        self.btn_play.configure(state="disabled")
        self.btn_gen.configure(state="disabled")
        self._show_page()
        self._log(f"Recadrage validé : {out}")
        # la détection des portées reste manuelle (« Détecter les portées »)
        self._reset_staff_panel()

    def _recognize_audiveris(self, pages: list[int], bpm: int,
                             kept: list[int] | None = None) -> Score:
        """Moteur Audiveris : chaque page -> MusicXML -> Score fusionné.

        `kept` : indices des portées à conserver (sélection utilisateur). La
        page courante est alors recadrée spatialement — seules les bandes des
        portées gardées sont envoyées à Audiveris — ce qui respecte la
        sélection quelle que soit la disposition de la page (plusieurs
        systèmes, portées superposées…)."""
        import tempfile

        from .audiveris import transcribe_all
        from .musicxml_io import read_score as read_musicxml

        home = os.environ.get("AUDIVERIS_HOME")
        if not home:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            cand = os.path.join(root, "tests", "debug", "audiveris_console",
                                "SourceDir", "Audiveris")
            if os.path.isdir(cand):
                home = cand
            else:
                # Version gelée (exe PyInstaller) : Audiveris livré à côté
                # du code, dans _internal/Audiveris (ou à côté de l'exe).
                for cand in (os.path.join(root, "Audiveris"),
                             os.path.join(os.path.dirname(
                                 os.path.abspath(sys.executable)), "Audiveris")):
                    if os.path.isdir(cand):
                        home = cand
                        break
        merged = Score()
        offset = 0.0
        for pno in pages:
            self._log(f"— Page {pno + 1}/{len(pages)} : Audiveris …")
            fd, tmp = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            # Pas de recadrage spatial : les mesures montrent qu'Audiveris
            # rend bien mieux sur la page complète (193 notes) que sur des
            # bandes recadrées (83 notes, voire 44). La sélection de
            # portées est appliquée en aval, par filtrage des parties
            # MusicXML, quand le nombre de parties correspond au nombre de
            # portées détectées.
            img = self.images[pno]
            img.save(tmp)
            try:
                # Audiveris peut découper la page en plusieurs scores
                # (systems indentés…) : on fusionne tous les MusicXML.
                xmls = transcribe_all(tmp, home=home)
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            page_notes = 0
            for xml in xmls:
                # sélection utilisateur -> filtrage des parties MusicXML,
                # seulement si le nombre de parties correspond au nombre de
                # portées détectées (sinon Audiveris a regroupé/découpé les
                # portées et le filtrage serait faux).
                parts_filter = None
                if (kept is not None and pno == self.page_idx
                        and self.preview and self.preview[0] == pno):
                    import xml.etree.ElementTree as _ET
                    n_st = len(self.preview[3])
                    try:
                        ids = [p.get("id") for p in
                               _ET.parse(xml).getroot().findall("part")]
                    except _ET.ParseError:
                        ids = []
                    if len(ids) == n_st:
                        parts_filter = [ids[k] for k in kept]
                    else:
                        self._log("      sélection ignorée par Audiveris "
                                  f"({len(ids)} partie(s) pour {n_st} "
                                  "portée(s) détectée(s))")
                sc = read_musicxml(xml, title="Partition (Audiveris)",
                                   tempo=bpm, parts=parts_filter)
                page_notes += len(sc.notes)
                # Audiveris ajoute parfois un long repos en tête (page
                # complète avec titre/illustrations) : on le retire pour
                # éviter un grand blanc au début du morceau.
                lead = min((n.start for n in sc.notes), default=0.0)
                for n in sc.notes:
                    merged.add(Note(midi=n.midi, start=n.start - lead + offset,
                                    duration=n.duration, voice=n.voice,
                                    velocity=n.velocity))
                offset += sc.total_beats() - lead
            self._log(f"      {page_notes} note(s) reconnue(s)"
                      + (f" ({len(xmls)} scores fusionnés)"
                         if len(xmls) > 1 else ""))
        merged.tempo = bpm
        return merged

    def _worker(self, pages: list[int], bpm: int,
                staff_sel: dict[int, list[int]] | None = None,
                force_pair: bool = False, engine: str = "Interne",
                kept: list[int] | None = None,
                use_sf: bool = False,
                programs: dict[int, int] | None = None) -> None:
        try:
            last = None
            if engine == "Audiveris":
                score = None
                try:
                    if kept is not None:
                        self._log(f"Sélection : {len(kept)} portée(s) "
                                  "conservée(s) (page complète envoyée à "
                                  "Audiveris, filtrage en aval).")
                    score = self._recognize_audiveris(pages, bpm, kept)
                except Exception as exc:  # noqa: BLE001
                    self._log(f"Audiveris en échec ({exc}) — repli sur le "
                              "moteur interne.")
                if score is not None and len(score.notes) < 5:
                    # Audiveris bute parfois sur les scans (photos, fond
                    # sombre, page bruitée…) et ne rend que quelques notes :
                    # très peu de notes = échec probable, on retente avec le
                    # moteur interne qui lit alors la page correctement.
                    self._log("Audiveris a reconnu très peu de notes — "
                              "repli sur le moteur interne.")
                    score = None
                if score is None:
                    score, last = recognize_pages(
                        self.images, pages, log=self._log,
                        staff_sel=staff_sel, force_pair=force_pair)
            else:
                score, last = recognize_pages(self.images, pages, log=self._log,
                                              staff_sel=staff_sel,
                                              force_pair=force_pair)
            score.tempo = bpm
            if not score.notes:
                self._set_status("Aucune note reconnue — image illisible "
                                 "ou portées non détectées.")
                self._log("Aucune note reconnue.")
                return
            # le score est affiché (onglet MIDI) même si l'export échoue
            self.score = score
            # aperçu de la dernière page traitée
            if last is not None:
                self.last_systems = last[5]
            if last is not None and (self.all_pages.get()
                                     or last[0] == self.page_idx):
                self.preview = last
                self.after(0, self._show_page)
            # export
            base = os.path.splitext(os.path.basename(self.source_path))[0]
            out_dir = os.path.join(os.path.dirname(self.source_path),
                                   base + "_export")
            debug_img = None
            if last is not None:
                debug_img = (last[1], last[2], last[3], last[4])
            if programs:
                score.programs = programs
            # la reconnaissance n'écrit plus le WAV (trop coûteux et souvent
            # périmé si on change d'instruments ensuite) : MIDI + MusicXML
            # sont les livrables, l'audio se fait à la demande
            written: list[str] = []
            try:
                written = export_all(score, out_dir, "partition", debug_img,
                                     use_soundfont=use_sf, want_wav=False)
            except Exception as e:  # noqa: BLE001
                self._log(f"Export échoué ({type(e).__name__}: {e}) — le "
                          "score reste affiché ; l'audio peut être généré.")
            self.wav_path = ""
            self.export_files = written
            total_s = score.total_beats() * 60.0 / bpm
            if written:
                self._log(f"Export terminé dans : {out_dir}")
                for f in written:
                    self._log("  " + os.path.basename(f))
            self.after(0, lambda: self._on_success(total_s, len(score.notes),
                                                    len(written)))
        except Exception as e:  # noqa: BLE001
            self._log(f"Erreur : {type(e).__name__}: {e}")
            self._set_status(f"Erreur : {e}")
        finally:
            self._busy = False
            self.after(0, lambda: self.btn_run.configure(state="normal"))
            # si la reconnaissance échoue, on réactive quand même « Générer
            # l'audio » (l'utilisateur pourra réessayer ou partir d'un score
            # précédent) ; en cas de succès, _on_success le réactive aussi
            self.after(0, lambda: self.btn_gen.configure(state="normal"))

    def _on_success(self, total_s: float, n_notes: int, n_files: int) -> None:
        self._draw_roll()
        voices = sorted({n.voice for n in self.score.notes}) if self.score else []
        n_sys = len(self.last_systems)
        n_two = sum(1 for s in self.last_systems if len(s) >= 2)
        self.info_lbl.configure(
            text=(f"{n_notes} notes · {n_sys} systèmes (dont {n_two} à "
                  f"2 portées) · {len(voices)} voix · "
                  f"durée ≈ {total_s:.0f} s · tempo {self.bpm.get()} BPM · "
                  f"{n_files} fichiers exportés"))
        self.btn_gen.configure(state="normal")
        # pas de WAV tant que la génération n'a pas été demandée
        self.btn_play.configure(state="disabled", text="▶  Écouter")
        self._set_status("Terminé — MIDI + MusicXML exportés. Cliquez sur "
                         "« Générer l'audio » pour écouter.")

    # ------------------------------------------------------ détection portées
    def _reset_staff_panel(self) -> None:
        """Vide le panneau de sélection des portées et affiche le rappel par
        défaut. La détection n'est jamais automatique : elle se lance via le
        bouton « Détecter les portées »."""
        for w in self.staff_frame.winfo_children():
            w.destroy()
        ttk.Label(self.staff_frame, foreground="#777", wraplength=380,
                  text="Cliquez sur une portée (ou sur son accolade S…) dans "
                       "l'aperçu pour l'exclure/inclure, ou décochez ici. "
                       "« Détecter les portées » lance l'analyse."
                       ).pack(anchor="w")

    def _detect_staves(self) -> None:
        if not self.images or self._busy:
            return
        self._busy = True
        self._set_status("Détection des portées…")
        pno = self.page_idx
        threading.Thread(target=self._detect_worker, args=(pno,),
                         daemon=True).start()

    def _detect_worker(self, pno: int) -> None:
        try:
            gray = np.asarray(self.images[pno], dtype=np.uint8)
            ink, _angle = deskew_and_binarize(gray)
            staves = detect_staves(ink)
            clefs = [detect_clef(ink, s) for s in staves]
            self.preview = (pno, self.images[pno], ink, staves, [], [],
                            list(range(len(staves))))
            self.after(0, lambda: self._show_staves(pno, staves, clefs))
        except Exception as e:  # noqa: BLE001
            self._log(f"Erreur de détection : {e}")
            self._set_status(f"Erreur : {e}")
        finally:
            self._busy = False

    def _show_staves(self, pno: int, staves, clefs) -> None:
        for w in self.staff_frame.winfo_children():
            w.destroy()
        self.staff_vars = []
        self.detected_page = pno
        if not staves:
            ttk.Label(self.staff_frame, foreground="#777",
                      text="Aucune portée détectée sur cette page.").pack(
                          anchor="w")
            self._show_page()
            return
        grid = ttk.Frame(self.staff_frame)
        grid.pack(fill="x")
        for k, c in enumerate(clefs):
            var = tk.BooleanVar(value=k not in self.excluded)
            self.staff_vars.append(var)
            name = "clé de sol" if c == "treble" else "clé de fa"
            ttk.Checkbutton(grid, text=f"Portée {k + 1} ({name})",
                            variable=var,
                            command=lambda kk=k, vv=var:
                                self._on_staff_check(kk, vv.get())).grid(
                                    row=k // 2, column=k % 2,
                                    sticky="w", padx=4, pady=1)
        self._set_status(f"{len(staves)} portée(s) détectée(s) — décochez "
                         "celles à ignorer, puis « Convertir en MIDI ».")
        self._show_page()

    # ------------------------------------------ tempo / instruments
    def _on_tempo_change(self, *_args) -> None:
        if self._busy or self.score is None:
            return
        if self._tempo_job is not None:
            self.after_cancel(self._tempo_job)
        self._tempo_job = self.after(700, self._rerender_tempo)

    def _rerender_tempo(self) -> None:
        self._tempo_job = None
        if self.score is None or not self.export_files:
            return
        bpm = self._bpm()
        if bpm == self.score.tempo:
            return
        self.score.tempo = bpm
        # le tempo est encodé dans le MIDI : on resynchronise le MIDI ;
        # le WAV se régénère à la demande via « Générer l'audio »
        self._sync_midi()
        dur = self.score.total_beats() * 60.0 / max(1, bpm)
        self._set_status(f"Tempo {bpm} BPM — durée ≈ {dur:.0f} s. "
                         "MIDI mis à jour automatiquement ; cliquez sur "
                         "« Générer l'audio » pour écouter.")

    def _on_single_instrument(self, *_args) -> None:
        """Choix unique d'instrument : appliqué aux deux voix, puis le MIDI
        est mis à jour (même mécanique qu'avant avec Haut/Bas)."""
        self.inst_high.set(self.inst_single.get())
        self.inst_low.set(self.inst_single.get())
        self._on_instrument_change()

    def _on_instrument_change(self, *_args) -> None:
        """Instrument ou timbre modifié : le MIDI est mis à jour
        instantanément ; le nouveau WAV se fait via « Générer l'audio »,
        sans repasser par la reconnaissance."""
        if self._busy or self.score is None:
            return
        self._sync_midi()
        self._set_status(f"MIDI mis à jour (instrument : "
                         f"{self.inst_high.get()}). "
                         "Cliquez sur « Générer l'audio » pour écouter.")

    def _sync_midi(self) -> None:
        """Réécrit le MIDI avec les réglages courants (instruments + tempo).
        Instantané : aucun rendu audio. Oublie le WAV, désormais obsolète."""
        if self.score is None:
            return
        programs = {0: soundfont.GM_PROGRAMS.get(self.inst_high.get(), 40),
                    1: soundfont.GM_PROGRAMS.get(self.inst_low.get(), 40)}
        self.score.programs = programs
        if self.export_files:
            mid = os.path.join(os.path.dirname(self.export_files[0]),
                               "partition.mid")
            try:
                self.score.to_midi(mid)
            except Exception as e:  # noqa: BLE001
                self._log(f"Erreur de mise à jour du MIDI : {e}")
        self._invalidate_audio()

    def _invalidate_audio(self) -> None:
        """Le WAV courant (s'il existe) ne reflète plus les réglages :
        on l'oublie et on désactive « Écouter » jusqu'à la prochaine
        génération."""
        if self.playing:
            self._stop_play()
        self.wav_path = ""
        self.btn_play.configure(state="disabled")

    def _generate_audio(self) -> None:
        """Rend le WAV à la demande avec les réglages courants (instruments,
        timbre, tempo) et resynchronise le MIDI. Le rendu peut prendre
        quelques secondes : il tourne dans un thread séparé."""
        if self.score is None or not self.export_files:
            messagebox.showinfo("Info", "Convertir d'abord une partition "
                                        "(bouton « Convertir en MIDI »).")
            return
        if self._busy:
            return
        if self.playing:
            self._stop_play()
        self._set_status("Génération de l'audio…")
        # capturés ici (thread principal) : les variables Tk ne doivent pas
        # être lues depuis le thread de travail
        use_sf = self.timbre.get() == "SoundFont"
        programs = {0: soundfont.GM_PROGRAMS.get(self.inst_high.get(), 40),
                    1: soundfont.GM_PROGRAMS.get(self.inst_low.get(), 40)}
        out_dir = os.path.dirname(self.export_files[0])

        def work() -> None:
            try:
                self.score.programs = programs
                export_all(self.score, out_dir, "partition", None,
                           use_soundfont=use_sf, want_wav=True,
                           want_midi=True, want_musicxml=False)
                wav = os.path.join(out_dir, "partition.wav")
                self.after(0, lambda: self._on_audio_ready(wav))
            except Exception as e:  # noqa: BLE001
                self._log(f"Erreur de génération audio : {e}")
                self.after(0, lambda: self._set_status(f"Erreur : {e}"))

        threading.Thread(target=work, daemon=True).start()

    def _on_audio_ready(self, wav: str) -> None:
        self.wav_path = wav
        self.btn_play.configure(state="normal")
        self._set_status("Audio généré — cliquez sur « Écouter ». "
                         "(partition.wav dans le dossier d'export)")

    # ------------------------------------------------------------- piano roll
    def _draw_roll(self) -> None:
        c = self.roll
        c.delete("all")
        notes = self.score.notes if self.score else []
        if not notes:
            c.create_text(ROLL_W // 2, ROLL_H // 2, text="—", fill="#999")
            return
        lo = min(n.midi for n in notes) - 2
        hi = max(n.midi for n in notes) + 2
        span = max(1, hi - lo)
        total = max(n.end for n in notes) or 1.0
        # graduations hauteur (toutes les octaves)
        for m in range(lo - lo % 12, hi + 1, 12):
            if lo <= m <= hi:
                y = ROLL_H - 12 - (m - lo) / span * (ROLL_H - 24)
                c.create_line(0, y, ROLL_W, y, fill="#eee")
        for n in notes:
            x0 = 6 + (n.start / total) * (ROLL_W - 12)
            x1 = max(x0 + 2, 6 + (n.end / total) * (ROLL_W - 12))
            yc = ROLL_H - 12 - (n.midi - lo) / span * (ROLL_H - 24)
            color = VOICE_COLORS.get(n.voice, "#805ad5")
            c.create_rectangle(x0, yc - 2, x1, yc + 2, fill=color,
                               outline="")
        c.create_text(30, 10, text=f"aigu : MIDI {hi}", anchor="w",
                      fill="#888", font=("Segoe UI", 8))
        c.create_text(30, ROLL_H - 10, text=f"grave : MIDI {lo}", anchor="w",
                      fill="#888", font=("Segoe UI", 8))

    # ------------------------------------------------------------- lecture
    def _toggle_play(self) -> None:
        if self.playing:
            self._stop_play()
            return
        if not self.wav_path or not os.path.isfile(self.wav_path):
            messagebox.showinfo("Info", "Aucun audio à jour — cliquez "
                                        "sur « Générer l'audio ».")
            return
        try:
            import winsound
            winsound.PlaySound(self.wav_path,
                               winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.playing = True
            self.btn_play.configure(text="■  Stop")
            # durée RÉELLE du fichier WAV : la queue de réverbération de
            # FluidSynth dépasse la durée calculée du score ; un minuteur
            # trop court coupait la lecture de façon aléatoire
            try:
                import wave
                with wave.open(self.wav_path, "rb") as w:
                    dur = w.getnframes() / max(1, w.getframerate())
            except Exception:  # noqa: BLE001
                dur = (self.score.total_beats()
                       * 60.0 / max(1, self.score.tempo))
            self._play_job = self.after(int(dur * 1000) + 400,
                                        self._stop_play)
        except Exception:  # winsound absent (non-Windows) : lecteur système
            open_with_system(self.wav_path)
            self._set_status("Lecture ouverte dans le lecteur système.")

    def _stop_play(self) -> None:
        # annule toujours le minuteur d'arrêt en attente : sinon un
        # minuteur laissé d'une écoute précédente coupait la lecture
        # suivante de façon aléatoire
        if self._play_job is not None:
            self.after_cancel(self._play_job)
            self._play_job = None
        if not self.playing:
            return
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:  # noqa: BLE001
            pass
        self.playing = False
        self.btn_play.configure(text="▶  Écouter")

    # ----------------------------------------------------------------- exports
    def _open_export_dir(self) -> None:
        if self.export_files:
            open_with_system(os.path.dirname(self.export_files[0]))
        elif self.source_path:
            open_with_system(os.path.dirname(self.source_path))


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass
    StudioApp().mainloop()


if __name__ == "__main__":
    main()