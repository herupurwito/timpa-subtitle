import json
import math
import os
import queue
import re
import shutil
import subprocess
import threading
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import colorchooser, filedialog, font as tkfont, messagebox, ttk


PROJECT_DIR = Path(__file__).resolve().parent
TEMP_DIR = PROJECT_DIR / ".temp"
RESUME_INDEX_PATH = TEMP_DIR / "resume_jobs.json"
RESUME_SEGMENT_SECONDS = 300


def _escape_ass_filter_path(path):
    filename = Path(path).as_posix().replace(":", "\\:")
    return filename.replace("'", "'\\''")


def _parse_ass_time(value):
    match = re.fullmatch(r"(\d+):(\d{2}):(\d{2})\.(\d{2})", value)
    if not match:
        raise ValueError(f"Waktu subtitle ASS tidak valid: {value}")
    hours, minutes, seconds, centiseconds = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 100 + centiseconds


def _format_ass_time(centiseconds):
    hours, remainder = divmod(max(0, centiseconds), 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centiseconds:02d}"


def _write_segment_ass(source_path, segment_path, offset, duration):
    source_path = Path(source_path)
    segment_path = Path(segment_path)
    segment_start = round(offset * 100)
    segment_end = segment_start + round(duration * 100)
    lines = []
    for line in source_path.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("Dialogue:"):
            lines.append(line)
            continue
        fields = line.split(",", 9)
        if len(fields) != 10:
            lines.append(line)
            continue
        cue_start = _parse_ass_time(fields[1])
        cue_end = _parse_ass_time(fields[2])
        if cue_end <= segment_start or cue_start >= segment_end:
            continue
        fields[1] = _format_ass_time(max(cue_start, segment_start) - segment_start)
        fields[2] = _format_ass_time(min(cue_end, segment_end) - segment_start)
        lines.append(",".join(fields))
    segment_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _concat_file_entry(path):
    filename = Path(path).as_posix().replace("'", "'\\''")
    return f"file '{filename}'"


def _is_disk_full_message(text):
    return bool(
        re.search(
            r"no space left|not enough space|disk full|error writing trailer",
            text,
            re.IGNORECASE,
        )
    )


def find_tool(name):
    executable = shutil.which(name)
    if executable:
        return executable
    suffix = ".exe" if os.name == "nt" else ""
    candidate = Path(__file__).resolve().parent / (name + suffix)
    return str(candidate) if candidate.is_file() else None


class BlurVideoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Blur Video - FFmpeg")
        self.root.geometry("920x780")
        self.root.minsize(720, 640)

        self.ffmpeg = find_tool("ffmpeg")
        self.ffprobe = find_tool("ffprobe")
        self.video_path = None
        self.subtitle_path = None
        self.subtitle_ass_content = None
        self.subtitle_position = (0.5, 0.88)
        self.subtitle_dragging = False
        self.subtitle_horizontal_center = tk.BooleanVar(value=False)
        self.subtitle2_path = None
        self.subtitle2_ass_content = None
        self.subtitle2_position = (0.5, 0.72)
        self.subtitle2_dragging = False
        self.subtitle2_horizontal_center = tk.BooleanVar(value=False)
        self.subtitle2_font_value = tk.StringVar(value="Arial")
        self.subtitle2_font_button_text = tk.StringVar()
        self.subtitle2_font_dropdown_open = False
        self.subtitle2_size_value = tk.IntVar(value=32)
        self.subtitle2_bold_value = tk.BooleanVar(value=False)
        self.subtitle2_italic_value = tk.BooleanVar(value=False)
        self.subtitle2_color = "#FFFFFF"
        self.subtitle2_outline_color = "#000000"
        self.subtitle2_outline_width_value = tk.DoubleVar(value=1.0)
        self.subtitle2_drag_mode = tk.BooleanVar(value=False)
        self.watermark_position = (0.9, 0.12)
        self.watermark_dragging = False
        self.watermark_horizontal_center = tk.BooleanVar(value=False)
        self.video_width = 0
        self.video_height = 0
        self.duration = 0.0
        self.preview_end = 0.0
        self.preview = None
        self.selection = None
        self.selection_start = None
        self.preview_time = 0.0
        self.preview_request = 0
        self.preview_after_id = None
        self.preview_files = set()
        self.closing = False
        self.message_check_id = None
        self.process = None
        self.worker = None
        self.resume_manifest_path = None
        self.messages = queue.Queue()
        self.preview_path = None
        self.subtitle_outline_color = "#000000"
        self.mirror_video = tk.BooleanVar(value=False)
        self.watermark_text_value = tk.StringVar()
        self.watermark_font_value = tk.StringVar(value="Arial")
        self.watermark_opacity_value = tk.DoubleVar(value=50)
        self.watermark_drag_mode = tk.BooleanVar(value=False)

        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        self._build_ui()
        self.canvas.bind("<Configure>", self._on_preview_canvas_configure)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._check_messages()

        if not self.ffmpeg or not self.ffprobe:
            missing = []
            if not self.ffmpeg:
                missing.append("ffmpeg")
            if not self.ffprobe:
                missing.append("ffprobe")
            messagebox.showwarning(
                "FFmpeg tidak ditemukan",
                "Pastikan " + " dan ".join(missing) + " tersedia di PATH, lalu buka ulang aplikasi.",
            )

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="Blur Video", font=("Segoe UI", 20, "bold")).pack(side="left")
        ttk.Button(header, text="Pilih video", command=self._choose_video).pack(side="right")

        self.video_label = ttk.Label(outer, text="Pilih video untuk memulai", foreground="#666")
        self.video_label.pack(anchor="w", pady=(8, 10))

        panels = ttk.Frame(outer)
        panels.pack(fill="both", expand=True)
        panels.grid_columnconfigure(0, weight=3, uniform="main-panels")
        panels.grid_columnconfigure(1, weight=2, uniform="main-panels")
        panels.grid_rowconfigure(0, weight=1)

        controls_panel = ttk.Frame(panels)
        controls_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        preview_panel = ttk.Frame(panels)
        preview_panel.grid(row=0, column=1, sticky="nsew")

        controls_scroll_frame = ttk.Frame(controls_panel)
        controls_scroll_frame.pack(fill="both", expand=True)
        self.controls_canvas = tk.Canvas(controls_scroll_frame, highlightthickness=0)
        self.controls_scrollbar = ttk.Scrollbar(
            controls_scroll_frame,
            orient="vertical",
            command=self.controls_canvas.yview,
        )
        self.controls_canvas.configure(yscrollcommand=self.controls_scrollbar.set)
        self.controls_canvas.pack(side="left", fill="both", expand=True)
        self.controls_scrollbar.pack(side="right", fill="y")
        self.controls_content = ttk.Frame(self.controls_canvas)
        self.controls_content_window = self.controls_canvas.create_window(
            (0, 0),
            window=self.controls_content,
            anchor="nw",
        )
        self.controls_content.bind("<Configure>", self._update_controls_scroll_region)
        self.controls_canvas.bind("<Configure>", self._resize_controls_content)
        self.root.bind_all("<MouseWheel>", self._scroll_controls)

        ttk.Label(preview_panel, text="Preview video").pack(anchor="w", pady=(0, 6))
        self.canvas = tk.Canvas(
            preview_panel,
            background="#17191d",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._start_selection)
        self.canvas.bind("<B1-Motion>", self._update_selection)
        self.canvas.bind("<ButtonRelease-1>", self._finish_selection)

        timeline = ttk.Frame(preview_panel)
        timeline.pack(fill="x", pady=(8, 0))
        self.timeline_value = tk.DoubleVar(value=0.0)
        self.timeline = ttk.Scale(
            timeline,
            from_=0,
            to=1,
            variable=self.timeline_value,
            orient="horizontal",
            command=self._on_timeline_changed,
            state="disabled",
        )
        self.timeline.pack(side="left", fill="x", expand=True)
        self.timeline_time_value = tk.StringVar(value="00:00.00")
        self.timeline_time_entry = ttk.Entry(
            timeline,
            textvariable=self.timeline_time_value,
            width=11,
            justify="center",
            state="disabled",
        )
        self.timeline_time_entry.bind("<Return>", self._on_timeline_time_commit)
        self.timeline_time_entry.bind("<FocusOut>", self._on_timeline_time_commit)
        self.timeline_time_entry.pack(side="right", padx=(8, 0))
        self.timeline_time_label = ttk.Label(timeline, text="/ 00:00.00", width=12)
        self.timeline_time_label.pack(side="right", padx=(8, 0))

        settings = ttk.Frame(self.controls_content)
        settings.pack(fill="x", pady=(0, 10))
        heading_style = ttk.Style(self.root)
        heading_style.configure("SectionHeading.TLabel", font=("Segoe UI", 11, "bold"))
        heading_style.configure(
            "SectionHeading.TLabelframe.Label",
            font=("Segoe UI", 11, "bold"),
        )
        blur_row = ttk.Frame(settings)
        blur_row.pack(fill="x")
        ttk.Label(
            blur_row,
            text="Kekuatan blur",
            style="SectionHeading.TLabel",
        ).pack(side="left")
        self.blur_value = tk.IntVar(value=20)
        ttk.Scale(
            blur_row,
            from_=5,
            to=40,
            variable=self.blur_value,
            orient="horizontal",
            length=180,
        ).pack(side="left", padx=10, fill="x", expand=True)
        self.blur_label = ttk.Label(blur_row, text="20")
        self.blur_label.pack(side="left")
        self.blur_value.trace_add("write", self._update_blur_label)

        toggle_row = ttk.Frame(settings)
        toggle_row.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(
            toggle_row,
            text="Cermin video (horizontal)",
            variable=self.mirror_video,
            command=self._on_mirror_changed,
        ).pack(side="left")

        self.lossless = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toggle_row,
            text="Lossless (kualitas sama, ukuran file bisa lebih besar)",
            variable=self.lossless,
        ).pack(side="left", padx=(10, 0))

        export_options_row = ttk.Frame(settings)
        export_options_row.pack(fill="x", pady=(6, 0))
        self.use_segments = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            export_options_row,
            text="Pakai segmen (bisa dilanjutkan jika gagal; lebih lambat)",
            variable=self.use_segments,
        ).pack(anchor="w")
        ttk.Label(
            export_options_row,
            text="Default nonaktif: ekspor biasa lebih cepat, tetapi harus diulang jika gagal.",
            foreground="#666",
            wraplength=500,
        ).pack(anchor="w", padx=(22, 0))

        self.subtitle_notebook = ttk.Notebook(
            self.controls_content,
            style="SubtitleNotebook.TNotebook",
        )
        self.subtitle_notebook.pack(fill="x", pady=(0, 10))
        subtitle_tab_style = ttk.Style(self.root)
        subtitle_tab_style.configure("SubtitleNotebook.TNotebook.Tab", font=("Segoe UI", 11, "bold"), padding=(14, 8))

        subtitle_settings = ttk.LabelFrame(
            self.controls_content,
            text="",
            style="Subtitle1.TLabelframe",
            padding=(10, 8),
        )
        self.subtitle_notebook.add(subtitle_settings, text="Subtitle 1")
        subtitle_file_row = ttk.Frame(subtitle_settings)
        subtitle_file_row.pack(fill="x")
        ttk.Button(
            subtitle_file_row,
            text="Pilih file .srt",
            command=self._choose_subtitle,
        ).pack(side="left")
        self.subtitle_label = ttk.Label(
            subtitle_file_row,
            text="Belum ada file subtitle",
            foreground="#666",
        )
        self.subtitle_label.pack(side="left", fill="x", expand=True, padx=8)
        self.clear_subtitle_button = ttk.Button(
            subtitle_file_row,
            text="Hapus",
            command=self._clear_subtitle,
            state="disabled",
        )
        self.clear_subtitle_button.pack(side="right")

        subtitle_font_row = ttk.Frame(subtitle_settings)
        subtitle_font_row.pack(fill="x", pady=(6, 0))
        ttk.Label(subtitle_font_row, text="Font").pack(side="left")
        self.subtitle_font_families = sorted(set(tkfont.families(self.root)) | {"Arial"})
        self.subtitle_font_value = tk.StringVar(value="Arial")
        self.subtitle_font_button_text = tk.StringVar()
        self.subtitle_font_style = ttk.Style(self.root)
        self.subtitle_font_dropdown_open = False
        self.subtitle_font = ttk.Button(
            subtitle_font_row,
            textvariable=self.subtitle_font_button_text,
            command=self._toggle_subtitle_font_dropdown,
            width=18,
        )
        self.subtitle_font.pack(side="left", padx=(8, 12))
        self._set_subtitle_font_display(self.subtitle_font_value.get())

        subtitle_controls_row = ttk.Frame(subtitle_settings)
        subtitle_controls_row.pack(fill="x", pady=(6, 0))
        ttk.Label(subtitle_controls_row, text="Ukuran").pack(side="left")
        self.subtitle_size_value = tk.IntVar(value=32)
        self.subtitle_size = ttk.Spinbox(
            subtitle_controls_row,
            from_=12,
            to=72,
            increment=2,
            textvariable=self.subtitle_size_value,
            state="readonly",
            width=5,
            command=self._on_subtitle_style_changed,
        )
        self.subtitle_size.pack(side="left", padx=(8, 10))
        self.subtitle_bold_value = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            subtitle_controls_row,
            text="Tebal",
            variable=self.subtitle_bold_value,
            command=self._on_subtitle_style_changed,
        ).pack(side="left", padx=(0, 4))
        self.subtitle_italic_value = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            subtitle_controls_row,
            text="Miring",
            variable=self.subtitle_italic_value,
            command=self._on_subtitle_style_changed,
        ).pack(side="left")

        subtitle_appearance_row = ttk.Frame(subtitle_settings)
        subtitle_appearance_row.pack(fill="x", pady=(6, 0))
        self.subtitle_color = "#FFFFFF"
        ttk.Button(
            subtitle_appearance_row,
            text="Warna…",
            command=self._choose_subtitle_color,
        ).pack(side="left")
        self.subtitle_color_swatch = tk.Label(
            subtitle_appearance_row,
            background=self.subtitle_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle_color_swatch.pack(side="left", padx=(5, 10))
        ttk.Label(subtitle_appearance_row, text="Kontur").pack(side="left", padx=(0, 4))
        self.subtitle_outline_width_value = tk.DoubleVar(value=1.0)
        self.subtitle_outline_width = ttk.Spinbox(
            subtitle_appearance_row,
            from_=0,
            to=10,
            increment=0.1,
            textvariable=self.subtitle_outline_width_value,
            width=5,
            command=self._on_subtitle_style_changed,
        )
        self.subtitle_outline_width.pack(side="left")
        self.subtitle_outline_width.bind("<FocusOut>", self._normalize_subtitle_outline_width)
        self.subtitle_outline_width.bind("<Return>", self._normalize_subtitle_outline_width)
        ttk.Label(subtitle_appearance_row, text="px").pack(side="left", padx=(4, 6))
        ttk.Button(
            subtitle_appearance_row,
            text="Warna kontur…",
            command=self._choose_subtitle_outline_color,
        ).pack(side="left")
        self.subtitle_outline_color_swatch = tk.Label(
            subtitle_appearance_row,
            background=self.subtitle_outline_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle_outline_color_swatch.pack(side="left", padx=(5, 0))

        self.subtitle_position_row = ttk.Frame(subtitle_settings)
        self.subtitle_position_row.pack(fill="x", pady=(6, 0))
        self.subtitle_font_dropdown_panel = ttk.Frame(subtitle_settings, padding=(4, 2))
        self.subtitle_font_search_value = tk.StringVar(value="")
        self.subtitle_font_search_row = ttk.Frame(self.subtitle_font_dropdown_panel)
        self.subtitle_font_search_row.pack(fill="x", pady=(0, 4))
        ttk.Label(self.subtitle_font_search_row, text="Cari font").pack(side="left")
        self.subtitle_font_search = ttk.Entry(
            self.subtitle_font_search_row,
            textvariable=self.subtitle_font_search_value,
        )
        self.subtitle_font_search.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.subtitle_font_search_value.trace_add("write", self._filter_subtitle_fonts)
        self.subtitle_font_canvas = tk.Canvas(
            self.subtitle_font_dropdown_panel,
            height=180,
            yscrollincrement=24,
            highlightthickness=1,
            highlightbackground="#999",
        )
        self.subtitle_font_scrollbar = ttk.Scrollbar(
            self.subtitle_font_dropdown_panel,
            orient="vertical",
            command=self.subtitle_font_canvas.yview,
        )
        self.subtitle_font_canvas.configure(yscrollcommand=self.subtitle_font_scrollbar.set)
        self.subtitle_font_canvas.pack(side="left", fill="both", expand=True)
        self.subtitle_font_scrollbar.pack(side="right", fill="y")
        self.subtitle_font_list = ttk.Frame(self.subtitle_font_canvas)
        self.subtitle_font_list_window = self.subtitle_font_canvas.create_window(
            (0, 0),
            window=self.subtitle_font_list,
            anchor="nw",
        )
        self.subtitle_font_list.bind("<Configure>", self._update_subtitle_font_scroll_region)
        self.subtitle_font_canvas.bind("<Configure>", self._resize_subtitle_font_list)
        self.subtitle_font_canvas.bind("<MouseWheel>", self._scroll_subtitle_fonts)
        self.subtitle_font_canvas.bind("<Button-4>", self._scroll_subtitle_fonts)
        self.subtitle_font_canvas.bind("<Button-5>", self._scroll_subtitle_fonts)
        self.subtitle_font_options = []
        for family in self.subtitle_font_families:
            option = tk.Label(
                self.subtitle_font_list,
                text=family,
                font=(family, 10),
                anchor="w",
                padx=8,
                pady=3,
                cursor="hand2",
            )
            option.pack(fill="x")
            option.bind(
                "<Button-1>",
                lambda _event, selected_family=family: self._select_subtitle_font(selected_family),
            )
            option.bind("<Enter>", lambda event: event.widget.configure(background="#e8e8e8"))
            option.bind("<Leave>", lambda event: event.widget.configure(background=self.root.cget("background")))
            option.bind("<MouseWheel>", self._scroll_subtitle_fonts)
            option.bind("<Button-4>", self._scroll_subtitle_fonts)
            option.bind("<Button-5>", self._scroll_subtitle_fonts)
            self.subtitle_font_options.append((family, option))
        self.subtitle_font_dropdown_panel.pack(fill="x", before=self.subtitle_position_row)
        self.subtitle_font_dropdown_panel.pack_forget()
        self.subtitle_drag_mode = tk.BooleanVar(value=False)
        self.subtitle_drag_checkbox = ttk.Checkbutton(
            self.subtitle_position_row,
            text="Atur posisi: seret tanda bidik di preview",
            variable=self.subtitle_drag_mode,
            command=self._on_subtitle_drag_mode_changed,
            state="disabled",
        )
        self.subtitle_drag_checkbox.pack(side="left")
        self.subtitle_horizontal_center_checkbox = ttk.Checkbutton(
            self.subtitle_position_row,
            text="Horizontal center",
            variable=self.subtitle_horizontal_center,
            command=self._on_subtitle_horizontal_center_changed,
            state="disabled",
        )
        self.subtitle_horizontal_center_checkbox.pack(side="left", padx=(12, 0))
        ttk.Label(
            subtitle_settings,
            text="Posisi tersimpan di hasil.",
            foreground="#666",
        ).pack(anchor="w", padx=(8, 0), pady=(2, 0))

        subtitle2_settings = ttk.LabelFrame(
            self.controls_content,
            text="",
            style="Subtitle2.TLabelframe",
            padding=(10, 8),
        )
        self.subtitle_notebook.add(subtitle2_settings, text="Subtitle 2")
        subtitle2_file_row = ttk.Frame(subtitle2_settings)
        subtitle2_file_row.pack(fill="x")
        ttk.Button(
            subtitle2_file_row,
            text="Pilih file .srt",
            command=self._choose_subtitle2,
        ).pack(side="left")
        self.subtitle2_label = ttk.Label(
            subtitle2_file_row,
            text="Belum ada file subtitle",
            foreground="#666",
        )
        self.subtitle2_label.pack(side="left", fill="x", expand=True, padx=8)
        self.clear_subtitle2_button = ttk.Button(
            subtitle2_file_row,
            text="Hapus",
            command=self._clear_subtitle2,
            state="disabled",
        )
        self.clear_subtitle2_button.pack(side="right")

        subtitle2_font_row = ttk.Frame(subtitle2_settings)
        subtitle2_font_row.pack(fill="x", pady=(6, 0))
        ttk.Label(subtitle2_font_row, text="Font").pack(side="left")
        self.subtitle2_font_style = ttk.Style(self.root)
        self.subtitle2_font = ttk.Button(
            subtitle2_font_row,
            textvariable=self.subtitle2_font_button_text,
            command=self._toggle_subtitle2_font_dropdown,
            width=18,
        )
        self.subtitle2_font.pack(side="left", padx=(8, 12))
        self._set_subtitle2_font_display(self.subtitle2_font_value.get())

        subtitle2_controls_row = ttk.Frame(subtitle2_settings)
        subtitle2_controls_row.pack(fill="x", pady=(6, 0))
        ttk.Label(subtitle2_controls_row, text="Ukuran").pack(side="left")
        self.subtitle2_size = ttk.Spinbox(
            subtitle2_controls_row,
            from_=12,
            to=72,
            increment=2,
            textvariable=self.subtitle2_size_value,
            state="readonly",
            width=5,
            command=self._on_subtitle2_style_changed,
        )
        self.subtitle2_size.pack(side="left", padx=(8, 10))
        ttk.Checkbutton(
            subtitle2_controls_row,
            text="Tebal",
            variable=self.subtitle2_bold_value,
            command=self._on_subtitle2_style_changed,
        ).pack(side="left", padx=(0, 4))
        ttk.Checkbutton(
            subtitle2_controls_row,
            text="Miring",
            variable=self.subtitle2_italic_value,
            command=self._on_subtitle2_style_changed,
        ).pack(side="left")

        subtitle2_appearance_row = ttk.Frame(subtitle2_settings)
        subtitle2_appearance_row.pack(fill="x", pady=(6, 0))
        ttk.Button(
            subtitle2_appearance_row,
            text="Warna…",
            command=self._choose_subtitle2_color,
        ).pack(side="left")
        self.subtitle2_color_swatch = tk.Label(
            subtitle2_appearance_row,
            background=self.subtitle2_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle2_color_swatch.pack(side="left", padx=(5, 10))
        ttk.Label(subtitle2_appearance_row, text="Kontur").pack(side="left", padx=(0, 4))
        self.subtitle2_outline_width = ttk.Spinbox(
            subtitle2_appearance_row,
            from_=0,
            to=10,
            increment=0.1,
            textvariable=self.subtitle2_outline_width_value,
            width=5,
            command=self._on_subtitle2_style_changed,
        )
        self.subtitle2_outline_width.pack(side="left")
        self.subtitle2_outline_width.bind("<FocusOut>", self._normalize_subtitle2_outline_width)
        self.subtitle2_outline_width.bind("<Return>", self._normalize_subtitle2_outline_width)
        ttk.Label(subtitle2_appearance_row, text="px").pack(side="left", padx=(4, 6))
        ttk.Button(
            subtitle2_appearance_row,
            text="Warna kontur…",
            command=self._choose_subtitle2_outline_color,
        ).pack(side="left")
        self.subtitle2_outline_color_swatch = tk.Label(
            subtitle2_appearance_row,
            background=self.subtitle2_outline_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle2_outline_color_swatch.pack(side="left", padx=(5, 0))

        self.subtitle2_position_row = ttk.Frame(subtitle2_settings)
        self.subtitle2_font_dropdown_panel = ttk.Frame(subtitle2_settings, padding=(4, 2))
        self.subtitle2_font_search_value = tk.StringVar(value="")
        self.subtitle2_font_search_row = ttk.Frame(self.subtitle2_font_dropdown_panel)
        self.subtitle2_font_search_row.pack(fill="x", pady=(0, 4))
        ttk.Label(self.subtitle2_font_search_row, text="Cari font").pack(side="left")
        self.subtitle2_font_search = ttk.Entry(
            self.subtitle2_font_search_row,
            textvariable=self.subtitle2_font_search_value,
        )
        self.subtitle2_font_search.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.subtitle2_font_search_value.trace_add("write", self._filter_subtitle2_fonts)
        self.subtitle2_font_canvas = tk.Canvas(
            self.subtitle2_font_dropdown_panel,
            height=180,
            yscrollincrement=24,
            highlightthickness=1,
            highlightbackground="#999",
        )
        self.subtitle2_font_scrollbar = ttk.Scrollbar(
            self.subtitle2_font_dropdown_panel,
            orient="vertical",
            command=self.subtitle2_font_canvas.yview,
        )
        self.subtitle2_font_canvas.configure(yscrollcommand=self.subtitle2_font_scrollbar.set)
        self.subtitle2_font_canvas.pack(side="left", fill="both", expand=True)
        self.subtitle2_font_scrollbar.pack(side="right", fill="y")
        self.subtitle2_font_list = ttk.Frame(self.subtitle2_font_canvas)
        self.subtitle2_font_list_window = self.subtitle2_font_canvas.create_window(
            (0, 0),
            window=self.subtitle2_font_list,
            anchor="nw",
        )
        self.subtitle2_font_list.bind("<Configure>", self._update_subtitle2_font_scroll_region)
        self.subtitle2_font_canvas.bind("<Configure>", self._resize_subtitle2_font_list)
        self.subtitle2_font_canvas.bind("<MouseWheel>", self._scroll_subtitle2_fonts)
        self.subtitle2_font_canvas.bind("<Button-4>", self._scroll_subtitle2_fonts)
        self.subtitle2_font_canvas.bind("<Button-5>", self._scroll_subtitle2_fonts)
        self.subtitle2_font_options = []
        for family in self.subtitle_font_families:
            option = tk.Label(
                self.subtitle2_font_list,
                text=family,
                font=(family, 10),
                anchor="w",
                padx=8,
                pady=3,
                cursor="hand2",
            )
            option.pack(fill="x")
            option.bind(
                "<Button-1>",
                lambda _event, selected_family=family: self._select_subtitle2_font(selected_family),
            )
            option.bind("<Enter>", lambda event: event.widget.configure(background="#e8e8e8"))
            option.bind("<Leave>", lambda event: event.widget.configure(background=self.root.cget("background")))
            option.bind("<MouseWheel>", self._scroll_subtitle2_fonts)
            option.bind("<Button-4>", self._scroll_subtitle2_fonts)
            option.bind("<Button-5>", self._scroll_subtitle2_fonts)
            self.subtitle2_font_options.append((family, option))

        self.subtitle2_position_row.pack(fill="x", pady=(6, 0))
        self.subtitle2_drag_checkbox = ttk.Checkbutton(
            self.subtitle2_position_row,
            text="Atur posisi: seret tanda bidik di preview",
            variable=self.subtitle2_drag_mode,
            command=self._on_subtitle2_drag_mode_changed,
            state="disabled",
        )
        self.subtitle2_drag_checkbox.pack(side="left")
        self.subtitle2_horizontal_center_checkbox = ttk.Checkbutton(
            self.subtitle2_position_row,
            text="Horizontal center",
            variable=self.subtitle2_horizontal_center,
            command=self._on_subtitle2_horizontal_center_changed,
            state="disabled",
        )
        self.subtitle2_horizontal_center_checkbox.pack(side="left", padx=(12, 0))
        self.subtitle2_font_dropdown_panel.pack(fill="x", before=self.subtitle2_position_row)
        self.subtitle2_font_dropdown_panel.pack_forget()
        ttk.Label(
            subtitle2_settings,
            text="Posisi tersimpan di hasil.",
            foreground="#666",
        ).pack(anchor="w", padx=(8, 0), pady=(2, 0))
        self._apply_subtitle_panel_style(subtitle_settings, "Subtitle1", "#F1F7FF")
        self._apply_subtitle_panel_style(subtitle2_settings, "Subtitle2", "#FFF6E8")

        watermark_settings = ttk.LabelFrame(
            self.controls_content,
            text="Watermark",
            style="SectionHeading.TLabelframe",
            padding=(10, 8),
        )
        watermark_settings.pack(fill="x")
        watermark_text_row = ttk.Frame(watermark_settings)
        watermark_text_row.pack(fill="x")
        ttk.Label(watermark_text_row, text="Teks").pack(side="left")
        self.watermark_text_entry = ttk.Entry(
            watermark_text_row,
            textvariable=self.watermark_text_value,
        )
        self.watermark_text_entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.watermark_text_value.trace_add("write", self._on_watermark_text_changed)

        watermark_style_row = ttk.Frame(watermark_settings)
        watermark_style_row.pack(fill="x", pady=(6, 0))
        ttk.Label(watermark_style_row, text="Font").pack(side="left")
        self.watermark_font_dropdown_open = False
        self.watermark_font_button_text = tk.StringVar()
        self.watermark_font_style = ttk.Style(self.root)
        self.watermark_font = ttk.Button(
            watermark_style_row,
            textvariable=self.watermark_font_button_text,
            command=self._toggle_watermark_font_dropdown,
            width=20,
        )
        self.watermark_font.pack(side="left", padx=(8, 12))
        self._set_watermark_font_display(self.watermark_font_value.get())

        watermark_opacity_row = ttk.Frame(watermark_settings)
        watermark_opacity_row.pack(fill="x", pady=(6, 0))
        ttk.Label(watermark_opacity_row, text="Opasitas").pack(side="left")
        self.watermark_opacity_scale = ttk.Scale(
            watermark_opacity_row,
            from_=0,
            to=100,
            variable=self.watermark_opacity_value,
            orient="horizontal",
            length=120,
            command=self._on_watermark_opacity_changed,
        )
        self.watermark_opacity_scale.pack(side="left", padx=(8, 4), fill="x", expand=True)
        self.watermark_opacity_label = ttk.Label(watermark_opacity_row, text="50%")
        self.watermark_opacity_label.pack(side="left")

        self.watermark_font_dropdown_panel = ttk.Frame(watermark_settings, padding=(4, 2))
        self.watermark_font_search_value = tk.StringVar(value="")
        self.watermark_font_search_row = ttk.Frame(self.watermark_font_dropdown_panel)
        self.watermark_font_search_row.pack(fill="x", pady=(0, 4))
        ttk.Label(self.watermark_font_search_row, text="Cari font").pack(side="left")
        self.watermark_font_search = ttk.Entry(
            self.watermark_font_search_row,
            textvariable=self.watermark_font_search_value,
        )
        self.watermark_font_search.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.watermark_font_search_value.trace_add("write", self._filter_watermark_fonts)
        self.watermark_font_canvas = tk.Canvas(
            self.watermark_font_dropdown_panel,
            height=180,
            yscrollincrement=24,
            highlightthickness=1,
            highlightbackground="#999",
        )
        self.watermark_font_scrollbar = ttk.Scrollbar(
            self.watermark_font_dropdown_panel,
            orient="vertical",
            command=self.watermark_font_canvas.yview,
        )
        self.watermark_font_canvas.configure(yscrollcommand=self.watermark_font_scrollbar.set)
        self.watermark_font_canvas.pack(side="left", fill="both", expand=True)
        self.watermark_font_scrollbar.pack(side="right", fill="y")
        self.watermark_font_list = ttk.Frame(self.watermark_font_canvas)
        self.watermark_font_list_window = self.watermark_font_canvas.create_window(
            (0, 0),
            window=self.watermark_font_list,
            anchor="nw",
        )
        self.watermark_font_list.bind("<Configure>", self._update_watermark_font_scroll_region)
        self.watermark_font_canvas.bind("<Configure>", self._resize_watermark_font_list)
        self.watermark_font_canvas.bind("<MouseWheel>", self._scroll_watermark_fonts)
        self.watermark_font_canvas.bind("<Button-4>", self._scroll_watermark_fonts)
        self.watermark_font_canvas.bind("<Button-5>", self._scroll_watermark_fonts)
        self.watermark_font_options = []
        for family in self.subtitle_font_families:
            option = tk.Label(
                self.watermark_font_list,
                text="",
                font=(family, 10),
                anchor="w",
                padx=8,
                pady=3,
                cursor="hand2",
            )
            option.pack(fill="x")
            option.bind(
                "<Button-1>",
                lambda _event, selected_family=family: self._select_watermark_font(selected_family),
            )
            option.bind("<Enter>", lambda event: event.widget.configure(background="#e8e8e8"))
            option.bind("<Leave>", lambda event: event.widget.configure(background=self.root.cget("background")))
            option.bind("<MouseWheel>", self._scroll_watermark_fonts)
            option.bind("<Button-4>", self._scroll_watermark_fonts)
            option.bind("<Button-5>", self._scroll_watermark_fonts)
            self.watermark_font_options.append((family, option))
        self._update_watermark_font_samples()
        self.watermark_font_dropdown_panel.pack(fill="x", before=watermark_opacity_row)
        self.watermark_font_dropdown_panel.pack_forget()

        watermark_position_row = ttk.Frame(watermark_settings)
        watermark_position_row.pack(fill="x", pady=(6, 0))
        self.watermark_position_checkbox = ttk.Checkbutton(
            watermark_position_row,
            text="Atur posisi: seret tanda bidik di preview",
            variable=self.watermark_drag_mode,
            command=self._on_watermark_drag_mode_changed,
            state="disabled",
        )
        self.watermark_position_checkbox.pack(side="left")
        self.watermark_horizontal_center_checkbox = ttk.Checkbutton(
            watermark_position_row,
            text="Horizontal center",
            variable=self.watermark_horizontal_center,
            command=self._on_watermark_horizontal_center_changed,
            state="disabled",
        )
        self.watermark_horizontal_center_checkbox.pack(side="left", padx=(12, 0))

        actions = ttk.Frame(controls_panel)
        actions.pack(fill="x", pady=(10, 0))
        self.process_button = ttk.Button(actions, text="Proses video", command=self._start_processing)
        self.process_button.pack(side="left")
        self.resume_button = ttk.Button(
            actions,
            text="Lanjutkan ekspor",
            command=self._resume_processing,
            state="disabled",
        )
        self.resume_button.pack(side="left", padx=(8, 0))
        self.cancel_button = ttk.Button(
            actions,
            text="Batalkan",
            command=self._cancel_processing,
            state="disabled",
        )
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=(14, 8))
        self.progress_label = ttk.Label(actions, text="")
        self.progress_label.pack(side="right")

        self.status = ttk.Label(
            controls_panel,
            text="Seret mouse pada video untuk memilih area blur, atau tambahkan subtitle dan watermark.",
            foreground="#555",
            wraplength=500,
        )
        self.status.pack(anchor="w", pady=(8, 0))
        ttk.Label(
            controls_panel,
            text="Catatan: blur, watermark, subtitle, dan pencerminan memerlukan encode ulang. Lossless menjaga frame hasil filter tanpa kehilangan kualitas, tetapi ukuran file dapat bertambah.",
            foreground="#666",
            wraplength=500,
        ).pack(anchor="w", pady=(4, 0))

    def _apply_subtitle_panel_style(self, panel, style_name, background):
        style = ttk.Style(self.root)
        style.configure(f"{style_name}.TLabelframe", background=background)
        style.configure(f"{style_name}.TFrame", background=background)
        style.configure(f"{style_name}.TLabel", background=background)
        style.configure(f"{style_name}.TCheckbutton", background=background)

        def style_children(parent):
            for child in parent.winfo_children():
                if isinstance(child, ttk.LabelFrame):
                    child.configure(style=f"{style_name}.TLabelframe")
                elif isinstance(child, ttk.Frame):
                    child.configure(style=f"{style_name}.TFrame")
                elif isinstance(child, ttk.Label):
                    child.configure(style=f"{style_name}.TLabel")
                elif isinstance(child, ttk.Checkbutton):
                    child.configure(style=f"{style_name}.TCheckbutton")
                elif isinstance(child, tk.Canvas):
                    child.configure(background=background)
                style_children(child)

        style_children(panel)

    def _update_controls_scroll_region(self, _event=None):
        self.controls_canvas.configure(
            scrollregion=self.controls_canvas.bbox("all")
        )

    def _resize_controls_content(self, event):
        self.controls_canvas.itemconfigure(
            self.controls_content_window,
            width=event.width,
        )

    def _scroll_controls(self, event):
        pointer_x, pointer_y = self.root.winfo_pointerxy()
        left = self.controls_canvas.winfo_rootx()
        top = self.controls_canvas.winfo_rooty()
        right = left + self.controls_canvas.winfo_width()
        bottom = top + self.controls_canvas.winfo_height()
        if not (left <= pointer_x <= right and top <= pointer_y <= bottom):
            return
        if getattr(event, "num", None) == 4:
            amount = -1
        elif getattr(event, "num", None) == 5:
            amount = 1
        else:
            amount = -1 if event.delta > 0 else 1
            amount *= max(1, abs(event.delta) // 120)
        self.controls_canvas.yview_scroll(amount, "units")
        return "break"

    def _update_blur_label(self, *_):
        self.blur_label.configure(text=str(int(float(self.blur_value.get()))))
        self._refresh_preview()

    def _on_mirror_changed(self):
        self.status.configure(
            text="Preview dan video hasil akan dicerminkan secara horizontal."
        )
        self.selection = None
        self.selection_start = None
        self._draw_preview()
        self._refresh_preview()

    def _choose_subtitle(self):
        path = filedialog.askopenfilename(
            title="Pilih subtitle SRT",
            filetypes=[("Subtitle SubRip", "*.srt"), ("Semua file", "*.*")],
        )
        if path:
            if not self.ffmpeg:
                messagebox.showerror("FFmpeg tidak tersedia", "ffmpeg harus tersedia di PATH.")
                return
            try:
                ass_content = self._convert_subtitle_to_ass(Path(path))
            except (OSError, ValueError, subprocess.CalledProcessError, UnicodeDecodeError) as error:
                detail = getattr(error, "stderr", None)
                if isinstance(detail, bytes):
                    detail = detail.decode("utf-8", errors="replace")
                messagebox.showerror(
                    "Gagal membuka subtitle",
                    detail.strip() if detail else str(error),
                )
                return
            self.subtitle_path = Path(path)
            self.subtitle_ass_content = ass_content
            self.subtitle_label.configure(text=self.subtitle_path.name, foreground="")
            self.clear_subtitle_button.configure(state="normal")
            self.subtitle_drag_checkbox.configure(state="normal")
            self.subtitle_horizontal_center_checkbox.configure(state="normal")
            self.status.configure(
                text="Subtitle siap. Blur area opsional; subtitle akan ditambahkan saat video diproses."
            )
            self._draw_preview()
            self._refresh_preview()

    def _clear_subtitle(self):
        self.subtitle_path = None
        self.subtitle_ass_content = None
        self.subtitle_drag_mode.set(False)
        self.subtitle_horizontal_center.set(False)
        self.subtitle_dragging = False
        self.canvas.configure(cursor="crosshair")
        self.subtitle_label.configure(text="Belum ada file subtitle", foreground="#666")
        self.clear_subtitle_button.configure(state="disabled")
        self.subtitle_drag_checkbox.configure(state="disabled")
        self.subtitle_horizontal_center_checkbox.configure(state="disabled")
        self._draw_preview()
        self._refresh_preview()

    def _choose_subtitle2(self):
        path = filedialog.askopenfilename(
            title="Pilih subtitle SRT kedua",
            filetypes=[("Subtitle SubRip", "*.srt"), ("Semua file", "*.*")],
        )
        if not path:
            return
        if not self.ffmpeg:
            messagebox.showerror("FFmpeg tidak tersedia", "ffmpeg harus tersedia di PATH.")
            return
        try:
            ass_content = self._convert_subtitle_to_ass(Path(path))
        except (OSError, ValueError, subprocess.CalledProcessError, UnicodeDecodeError) as error:
            detail = getattr(error, "stderr", None)
            if isinstance(detail, bytes):
                detail = detail.decode("utf-8", errors="replace")
            messagebox.showerror("Gagal membuka subtitle kedua", detail.strip() if detail else str(error))
            return
        self.subtitle2_path = Path(path)
        self.subtitle2_ass_content = ass_content
        self.subtitle2_label.configure(text=self.subtitle2_path.name, foreground="")
        self.clear_subtitle2_button.configure(state="normal")
        self.subtitle2_drag_checkbox.configure(state="normal")
        self.subtitle2_horizontal_center_checkbox.configure(state="normal")
        self.status.configure(text="Subtitle kedua siap dan akan ditambahkan ke video.")
        self._draw_preview()
        self._refresh_preview()

    def _clear_subtitle2(self):
        self.subtitle2_path = None
        self.subtitle2_ass_content = None
        self.subtitle2_drag_mode.set(False)
        self.subtitle2_horizontal_center.set(False)
        self.subtitle2_dragging = False
        self.subtitle2_label.configure(text="Belum ada file subtitle", foreground="#666")
        self.clear_subtitle2_button.configure(state="disabled")
        self.subtitle2_drag_checkbox.configure(state="disabled")
        self.subtitle2_horizontal_center_checkbox.configure(state="disabled")
        self._draw_preview()
        self._refresh_preview()

    def _on_subtitle_style_changed(self, _event=None):
        if self.subtitle_path:
            self.status.configure(text="Memperbarui preview sesuai gaya subtitle…")
            self._refresh_preview()

    def _normalize_subtitle_outline_width(self, _event=None):
        try:
            value = float(self.subtitle_outline_width_value.get())
        except (TypeError, ValueError):
            value = 1.0
        value = max(0.0, min(round(value, 2), 10.0))
        self.subtitle_outline_width_value.set(value)
        self._on_subtitle_style_changed()
        return "break" if _event and _event.keysym == "Return" else None

    def _normalize_subtitle2_outline_width(self, _event=None):
        try:
            value = float(self.subtitle2_outline_width_value.get())
        except (TypeError, ValueError):
            value = 1.0
        value = max(0.0, min(round(value, 2), 10.0))
        self.subtitle2_outline_width_value.set(value)
        self._on_subtitle2_style_changed()
        return "break" if _event and _event.keysym == "Return" else None

    def _set_subtitle_font_display(self, family):
        family_index = self.subtitle_font_families.index(family)
        style_name = f"SubtitleFont{family_index}.TButton"
        self.subtitle_font_style.configure(style_name, font=(family, 10))
        self.subtitle_font.configure(style=style_name)
        arrow = "▴" if self.subtitle_font_dropdown_open else "▾"
        self.subtitle_font_button_text.set(f"{family}  {arrow}")

    def _toggle_subtitle_font_dropdown(self):
        if self.subtitle_font_dropdown_open:
            self.subtitle_font_dropdown_panel.pack_forget()
            self.subtitle_font_dropdown_open = False
        else:
            self.subtitle_font_search_value.set("")
            self.subtitle_font_dropdown_panel.pack(
                fill="x",
                before=self.subtitle_position_row,
            )
            self.subtitle_font_dropdown_open = True
            self.subtitle_font_search.focus_set()
        self._set_subtitle_font_display(self.subtitle_font_value.get())

    def _filter_subtitle_fonts(self, *_):
        query = self.subtitle_font_search_value.get().strip().casefold()
        for family, option in self.subtitle_font_options:
            if query in family.casefold():
                option.pack(fill="x")
            else:
                option.pack_forget()
        self.root.after_idle(self._update_subtitle_font_scroll_region)
        self.subtitle_font_canvas.yview_moveto(0)

    def _update_subtitle_font_scroll_region(self, _event=None):
        self.subtitle_font_canvas.configure(
            scrollregion=self.subtitle_font_canvas.bbox("all")
        )

    def _resize_subtitle_font_list(self, event):
        self.subtitle_font_canvas.itemconfigure(
            self.subtitle_font_list_window,
            width=event.width,
        )

    def _scroll_subtitle_fonts(self, event):
        if getattr(event, "num", None) == 4:
            amount = -1
        elif getattr(event, "num", None) == 5:
            amount = 1
        else:
            amount = -1 if event.delta > 0 else 1
            amount *= max(1, abs(event.delta) // 120)
        self.subtitle_font_canvas.yview_scroll(amount, "units")
        return "break"

    def _select_subtitle_font(self, family):
        self.subtitle_font_value.set(family)
        if self.subtitle_font_dropdown_open:
            self.subtitle_font_dropdown_panel.pack_forget()
            self.subtitle_font_dropdown_open = False
        self._set_subtitle_font_display(family)
        self._on_subtitle_style_changed()

    def _set_subtitle2_font_display(self, family):
        family_index = self.subtitle_font_families.index(family)
        style_name = f"Subtitle2Font{family_index}.TButton"
        self.subtitle2_font_style.configure(style_name, font=(family, 10))
        self.subtitle2_font.configure(style=style_name)
        arrow = "▴" if self.subtitle2_font_dropdown_open else "▾"
        self.subtitle2_font_button_text.set(f"{family}  {arrow}")

    def _toggle_subtitle2_font_dropdown(self):
        if self.subtitle2_font_dropdown_open:
            self.subtitle2_font_dropdown_panel.pack_forget()
            self.subtitle2_font_dropdown_open = False
        else:
            self.subtitle2_font_search_value.set("")
            self.subtitle2_font_dropdown_panel.pack(
                fill="x",
                before=self.subtitle2_position_row,
            )
            self.subtitle2_font_dropdown_open = True
            self.subtitle2_font_search.focus_set()
        self._set_subtitle2_font_display(self.subtitle2_font_value.get())

    def _filter_subtitle2_fonts(self, *_):
        query = self.subtitle2_font_search_value.get().strip().casefold()
        for family, option in self.subtitle2_font_options:
            if query in family.casefold():
                option.pack(fill="x")
            else:
                option.pack_forget()
        self.root.after_idle(self._update_subtitle2_font_scroll_region)
        self.subtitle2_font_canvas.yview_moveto(0)

    def _update_subtitle2_font_scroll_region(self, _event=None):
        self.subtitle2_font_canvas.configure(
            scrollregion=self.subtitle2_font_canvas.bbox("all")
        )

    def _resize_subtitle2_font_list(self, event):
        self.subtitle2_font_canvas.itemconfigure(
            self.subtitle2_font_list_window,
            width=event.width,
        )

    def _scroll_subtitle2_fonts(self, event):
        if getattr(event, "num", None) == 4:
            amount = -1
        elif getattr(event, "num", None) == 5:
            amount = 1
        else:
            amount = -1 if event.delta > 0 else 1
            amount *= max(1, abs(event.delta) // 120)
        self.subtitle2_font_canvas.yview_scroll(amount, "units")
        return "break"

    def _select_subtitle2_font(self, family):
        self.subtitle2_font_value.set(family)
        if self.subtitle2_font_dropdown_open:
            self.subtitle2_font_dropdown_panel.pack_forget()
            self.subtitle2_font_dropdown_open = False
        self._set_subtitle2_font_display(family)
        self._on_subtitle2_style_changed()

    def _set_watermark_font_display(self, family):
        family_index = self.subtitle_font_families.index(family)
        style_name = f"WatermarkFont{family_index}.TButton"
        self.watermark_font_style.configure(style_name, font=(family, 10))
        self.watermark_font.configure(style=style_name)
        arrow = "▴" if self.watermark_font_dropdown_open else "▾"
        self.watermark_font_button_text.set(f"{family}  {arrow}")

    def _toggle_watermark_font_dropdown(self):
        if self.watermark_font_dropdown_open:
            self.watermark_font_dropdown_panel.pack_forget()
            self.watermark_font_dropdown_open = False
        else:
            self.watermark_font_search_value.set("")
            self.watermark_font_dropdown_panel.pack(
                fill="x",
                before=self.watermark_opacity_scale.master,
            )
            self.watermark_font_dropdown_open = True
            self.watermark_font_search.focus_set()
        self._set_watermark_font_display(self.watermark_font_value.get())

    def _filter_watermark_fonts(self, *_):
        query = self.watermark_font_search_value.get().strip().casefold()
        for family, option in self.watermark_font_options:
            if query in family.casefold():
                option.pack(fill="x")
            else:
                option.pack_forget()
        self.root.after_idle(self._update_watermark_font_scroll_region)
        self.watermark_font_canvas.yview_moveto(0)

    def _update_watermark_font_samples(self):
        sample = self.watermark_text_value.get().strip() or "Watermark"
        if len(sample) > 24:
            sample = sample[:21] + "..."
        for family, option in self.watermark_font_options:
            option.configure(text=f"{family}   {sample}")

    def _update_watermark_font_scroll_region(self, _event=None):
        self.watermark_font_canvas.configure(
            scrollregion=self.watermark_font_canvas.bbox("all")
        )

    def _resize_watermark_font_list(self, event):
        self.watermark_font_canvas.itemconfigure(
            self.watermark_font_list_window,
            width=event.width,
        )

    def _scroll_watermark_fonts(self, event):
        if getattr(event, "num", None) == 4:
            amount = -1
        elif getattr(event, "num", None) == 5:
            amount = 1
        else:
            amount = -1 if event.delta > 0 else 1
            amount *= max(1, abs(event.delta) // 120)
        self.watermark_font_canvas.yview_scroll(amount, "units")
        return "break"

    def _select_watermark_font(self, family):
        self.watermark_font_value.set(family)
        if self.watermark_font_dropdown_open:
            self.watermark_font_dropdown_panel.pack_forget()
            self.watermark_font_dropdown_open = False
        self._set_watermark_font_display(family)
        self._on_watermark_style_changed()

    def _choose_subtitle_color(self):
        _rgb, color = colorchooser.askcolor(
            color=self.subtitle_color,
            title="Pilih warna subtitle",
            parent=self.root,
        )
        if color:
            self.subtitle_color = color
            self.subtitle_color_swatch.configure(background=color)
            self._on_subtitle_style_changed()

    def _choose_subtitle_outline_color(self):
        _rgb, color = colorchooser.askcolor(
            color=self.subtitle_outline_color,
            title="Pilih warna kontur subtitle",
            parent=self.root,
        )
        if color:
            self.subtitle_outline_color = color
            self.subtitle_outline_color_swatch.configure(background=color)
            self._on_subtitle_style_changed()

    def _choose_subtitle2_color(self):
        _rgb, color = colorchooser.askcolor(
            color=self.subtitle2_color,
            title="Pilih warna subtitle kedua",
            parent=self.root,
        )
        if color:
            self.subtitle2_color = color
            self.subtitle2_color_swatch.configure(background=color)
            self._on_subtitle2_style_changed()

    def _choose_subtitle2_outline_color(self):
        _rgb, color = colorchooser.askcolor(
            color=self.subtitle2_outline_color,
            title="Pilih warna kontur subtitle kedua",
            parent=self.root,
        )
        if color:
            self.subtitle2_outline_color = color
            self.subtitle2_outline_color_swatch.configure(background=color)
            self._on_subtitle2_style_changed()

    def _on_subtitle_drag_mode_changed(self):
        if self.subtitle_drag_mode.get():
            self.watermark_drag_mode.set(False)
            self.subtitle2_drag_mode.set(False)
            self.canvas.configure(cursor="fleur")
            self.status.configure(text="Seret tanda bidik ke titik tengah subtitle.")
        else:
            self.subtitle_dragging = False
            self.canvas.configure(
                cursor="fleur" if self.watermark_drag_mode.get() else "crosshair"
            )
            self.status.configure(text="Seret tanda bidik watermark atau pilih area blur.")
        self._draw_preview()

    def _on_subtitle_horizontal_center_changed(self):
        if self.subtitle_horizontal_center.get():
            self.subtitle_position = (0.5, self.subtitle_position[1])
        self._draw_preview()
        self._refresh_preview()

    def _on_subtitle2_style_changed(self, _event=None):
        if self.subtitle2_path:
            self.status.configure(text="Memperbarui preview sesuai gaya subtitle kedua…")
            self._refresh_preview()

    def _on_subtitle2_drag_mode_changed(self):
        if self.subtitle2_drag_mode.get():
            self.subtitle_drag_mode.set(False)
            self.watermark_drag_mode.set(False)
            self.canvas.configure(cursor="fleur")
            self.status.configure(text="Seret tanda bidik ke titik tengah subtitle kedua.")
        else:
            self.subtitle2_dragging = False
            self.canvas.configure(cursor="crosshair")
            self.status.configure(text="Seret mouse untuk memilih area blur.")
        self._draw_preview()

    def _on_subtitle2_horizontal_center_changed(self):
        if self.subtitle2_horizontal_center.get():
            self.subtitle2_position = (0.5, self.subtitle2_position[1])
        self._draw_preview()
        self._refresh_preview()

    def _on_watermark_text_changed(self, *_):
        self._update_watermark_font_samples()
        has_text = bool(self.watermark_text_value.get().strip())
        self.watermark_position_checkbox.configure(
            state="normal" if has_text else "disabled"
        )
        self.watermark_horizontal_center_checkbox.configure(
            state="normal" if has_text else "disabled"
        )
        if not has_text:
            self.watermark_drag_mode.set(False)
            self.watermark_horizontal_center.set(False)
            self.watermark_dragging = False
            self.canvas.configure(
                cursor="fleur" if self.subtitle_drag_mode.get() else "crosshair"
            )
        self._refresh_preview()

    def _on_watermark_style_changed(self, _event=None):
        self._refresh_preview()

    def _on_watermark_opacity_changed(self, value):
        self.watermark_opacity_label.configure(text=f"{round(float(value))}%")
        self._refresh_preview()

    def _on_watermark_drag_mode_changed(self):
        if self.watermark_drag_mode.get():
            self.subtitle_drag_mode.set(False)
            self.subtitle2_drag_mode.set(False)
            self.canvas.configure(cursor="fleur")
            self.status.configure(text="Seret tanda bidik ke posisi watermark.")
        else:
            self.watermark_dragging = False
            self.canvas.configure(
                cursor="fleur" if self.subtitle_drag_mode.get() else "crosshair"
            )
            self.status.configure(text="Seret mouse untuk memilih area blur.")
        self._draw_preview()

    def _on_watermark_horizontal_center_changed(self):
        if self.watermark_horizontal_center.get():
            self.watermark_position = (0.5, self.watermark_position[1])
        self._draw_preview()
        self._refresh_preview()

    def _set_watermark_position(self, point):
        if not self.preview:
            return
        self.watermark_position = (
            0.5
            if self.watermark_horizontal_center.get()
            else max(0.0, min(point[0] / self.preview.width(), 1.0)),
            max(0.0, min(point[1] / self.preview.height(), 1.0)),
        )
        self._draw_preview()
        self._refresh_preview()

    def _refresh_preview(self):
        if self.video_path and self.duration:
            self._on_timeline_changed(self.preview_time)

    @staticmethod
    def _escape_filter_value(value):
        special_characters = "\\':,;[] "
        return "".join("\\" + character if character in special_characters else character for character in str(value))

    def _convert_subtitle_to_ass(self, path):
        result = subprocess.run(
            [
                self.ffmpeg,
                "-hide_banner", "-loglevel", "error",
                "-i", str(path),
                "-map", "0:s:0",
                "-c:s", "ass",
                "-f", "ass", "pipe:1",
            ],
            check=True,
            capture_output=True,
        )
        content = result.stdout.decode("utf-8-sig")
        if "[Events]" not in content:
            raise ValueError("File ini tidak berisi subtitle SRT yang valid.")
        return content

    def _write_positioned_ass(self, directory=None):
        if not self.subtitle_path or not self.subtitle_ass_content:
            return None
        playres_x_match = re.search(r"^PlayResX:\s*(\d+)", self.subtitle_ass_content, re.MULTILINE)
        playres_y_match = re.search(r"^PlayResY:\s*(\d+)", self.subtitle_ass_content, re.MULTILINE)
        playres_x = int(playres_x_match.group(1)) if playres_x_match else 384
        playres_y = int(playres_y_match.group(1)) if playres_y_match else 288
        x = round(self.subtitle_position[0] * playres_x)
        y = round(self.subtitle_position[1] * playres_y)
        position_tag = rf"{{\an5\pos({x},{y})}}"
        lines = []
        for line in self.subtitle_ass_content.splitlines():
            if line.startswith("Dialogue:"):
                fields = line.split(",", 9)
                if len(fields) == 10:
                    text = fields[9]
                    text = re.sub(
                        r"\{([^{}]*)\}",
                        lambda match: "{"
                        + re.sub(
                            r"\\(?:pos\([^)]*\)|move\([^)]*\)|an[1-9])",
                            "",
                            match.group(1),
                            flags=re.IGNORECASE,
                        )
                        + "}",
                        text,
                    )
                    text = position_tag + text
                    fields[9] = text
                    line = ",".join(fields)
            lines.append(line)
        ass_path = (
            Path(directory) / "subtitle.ass"
            if directory
            else TEMP_DIR / f"subtitle_{uuid.uuid4().hex}.ass"
        )
        ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return ass_path

    def _write_positioned_ass2(self, directory=None):
        if not self.subtitle2_path or not self.subtitle2_ass_content:
            return None
        playres_x_match = re.search(r"^PlayResX:\s*(\d+)", self.subtitle2_ass_content, re.MULTILINE)
        playres_y_match = re.search(r"^PlayResY:\s*(\d+)", self.subtitle2_ass_content, re.MULTILINE)
        playres_x = int(playres_x_match.group(1)) if playres_x_match else 384
        playres_y = int(playres_y_match.group(1)) if playres_y_match else 288
        x = round(self.subtitle2_position[0] * playres_x)
        y = round(self.subtitle2_position[1] * playres_y)
        position_tag = rf"{{\an5\pos({x},{y})}}"
        lines = []
        for line in self.subtitle2_ass_content.splitlines():
            if line.startswith("Dialogue:"):
                fields = line.split(",", 9)
                if len(fields) == 10:
                    text = fields[9]
                    text = re.sub(
                        r"\{([^{}]*)\}",
                        lambda match: "{"
                        + re.sub(
                            r"\\(?:pos\([^)]*\)|move\([^)]*\)|an[1-9])",
                            "",
                            match.group(1),
                            flags=re.IGNORECASE,
                        )
                        + "}",
                        text,
                    )
                    fields[9] = position_tag + text
                    line = ",".join(fields)
            lines.append(line)
        ass_path = (
            Path(directory) / "subtitle2.ass"
            if directory
            else TEMP_DIR / f"subtitle2_{uuid.uuid4().hex}.ass"
        )
        ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return ass_path

    def _subtitle_filter(self, ass_path):
        if not ass_path:
            return None
        filename = _escape_ass_filter_path(ass_path)
        font_name = self.subtitle_font_value.get()
        playres_y_match = re.search(r"^PlayResY:\s*(\d+)", self.subtitle_ass_content, re.MULTILINE)
        playres_y = int(playres_y_match.group(1)) if playres_y_match else 288
        font_size = max(1, round(self.subtitle_size_value.get() * playres_y / self.video_height))
        red, green, blue = (
            int(self.subtitle_color[index:index + 2], 16)
            for index in (1, 3, 5)
        )
        primary_color = f"&H00{blue:02X}{green:02X}{red:02X}"
        outline_red, outline_green, outline_blue = (
            int(self.subtitle_outline_color[index:index + 2], 16)
            for index in (1, 3, 5)
        )
        outline_color = f"&H00{outline_blue:02X}{outline_green:02X}{outline_red:02X}"
        outline_width = f"{float(self.subtitle_outline_width_value.get()):.2f}".rstrip("0").rstrip(".")
        style = (
            f"FontName={self._escape_filter_value(font_name)},"
            f"FontSize={font_size},Bold={-1 if self.subtitle_bold_value.get() else 0},"
            f"Italic={-1 if self.subtitle_italic_value.get() else 0},"
            f"PrimaryColour={primary_color},OutlineColour={outline_color},"
            f"BorderStyle=1,Outline={outline_width},Shadow=0,Alignment=5"
        )
        return (
            f"subtitles=filename='{filename}':"
            f"force_style={self._escape_filter_value(style)}"
        )

    def _subtitle2_filter(self, ass_path):
        if not ass_path:
            return None
        filename = _escape_ass_filter_path(ass_path)
        font_name = self.subtitle2_font_value.get()
        playres_y_match = re.search(r"^PlayResY:\s*(\d+)", self.subtitle2_ass_content, re.MULTILINE)
        playres_y = int(playres_y_match.group(1)) if playres_y_match else 288
        font_size = max(1, round(self.subtitle2_size_value.get() * playres_y / self.video_height))
        red, green, blue = (
            int(self.subtitle2_color[index:index + 2], 16)
            for index in (1, 3, 5)
        )
        primary_color = f"&H00{blue:02X}{green:02X}{red:02X}"
        outline_red, outline_green, outline_blue = (
            int(self.subtitle2_outline_color[index:index + 2], 16)
            for index in (1, 3, 5)
        )
        outline_color = f"&H00{outline_blue:02X}{outline_green:02X}{outline_red:02X}"
        outline_width = f"{float(self.subtitle2_outline_width_value.get()):.2f}".rstrip("0").rstrip(".")
        style = (
            f"FontName={self._escape_filter_value(font_name)},"
            f"FontSize={font_size},Bold={-1 if self.subtitle2_bold_value.get() else 0},"
            f"Italic={-1 if self.subtitle2_italic_value.get() else 0},"
            f"PrimaryColour={primary_color},OutlineColour={outline_color},"
            f"BorderStyle=1,Outline={outline_width},Shadow=0,Alignment=5"
        )
        return (
            f"subtitles=filename='{filename}':"
            f"force_style={self._escape_filter_value(style)}"
        )

    def _write_watermark_ass(self, directory=None):
        text = self.watermark_text_value.get()
        if not text.strip() or not self.video_width or not self.video_height:
            return None

        opacity = max(0.0, min(float(self.watermark_opacity_value.get()), 100.0))
        alpha = round((100 - opacity) * 255 / 100)
        font_size = max(12, round(self.video_height * 0.04))
        x = round(self.watermark_position[0] * self.video_width)
        y = round(self.watermark_position[1] * self.video_height)
        end_time = max(0.01, self.duration)
        hours = int(end_time // 3600)
        minutes = int(end_time % 3600 // 60)
        seconds = end_time % 60
        ass_text = (
            text.replace("\\", "\\\\")
            .replace("{", r"\{")
            .replace("}", r"\}")
            .replace("\r\n", r"\N")
            .replace("\r", "")
            .replace("\n", r"\N")
        )
        content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            f"PlayResX: {self.video_width}\n"
            f"PlayResY: {self.video_height}\n"
            "ScaledBorderAndShadow: yes\n"
            "\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Watermark,{self.watermark_font_value.get()},{font_size},"
            f"&H{alpha:02X}FFFFFF,&H000000FF,&H00000000,&H00000000,"
            "0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n"
            "\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
            "MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:00.00,{hours}:{minutes:02d}:{seconds:05.2f},"
            f"Watermark,,0,0,0,,{{\\an5\\pos({x},{y})}}{ass_text}\n"
        )
        ass_path = (
            Path(directory) / "watermark.ass"
            if directory
            else TEMP_DIR / f"watermark_{uuid.uuid4().hex}.ass"
        )
        ass_path.write_text(content, encoding="utf-8")
        return ass_path

    def _build_filter_graph(self, region, subtitle_ass_path, watermark_ass_path=None, preview=False, subtitle2_ass_path=None):
        if region:
            x, y, width, height = region
            strength = int(float(self.blur_value.get()))
            shortest_side = min(width, height)
            radius = min(strength, max(1, shortest_side // 2 - 1))
            chroma_radius = max(0, min(radius, shortest_side // 4 - 1))
            if self.mirror_video.get():
                graph = (
                    "[0:v]hflip[mirrored];"
                    "[mirrored]split=2[base][work];"
                    f"[work]crop={width}:{height}:{x}:{y},"
                    f"boxblur=luma_radius={radius}:luma_power=2:"
                    f"chroma_radius={chroma_radius}:chroma_power=2[blurred];"
                    f"[base][blurred]overlay={x}:{y}:shortest=1[outv]"
                )
            else:
                graph = (
                    "[0:v]split=2[base][work];"
                    f"[work]crop={width}:{height}:{x}:{y},"
                    f"boxblur=luma_radius={radius}:luma_power=2:"
                    f"chroma_radius={chroma_radius}:chroma_power=2[blurred];"
                    f"[base][blurred]overlay={x}:{y}:shortest=1[outv]"
                )
        else:
            graph = "[0:v]hflip[outv]" if self.mirror_video.get() else "[0:v]null[outv]"

        output_label = "[outv]"
        if watermark_ass_path:
            filename = _escape_ass_filter_path(watermark_ass_path)
            graph += f";{output_label}subtitles=filename='{filename}'[watermarked]"
            output_label = "[watermarked]"
        subtitle_filter = self._subtitle_filter(subtitle_ass_path)
        if subtitle_filter:
            graph += f";{output_label}{subtitle_filter}[subtitled]"
            output_label = "[subtitled]"
        subtitle2_filter = self._subtitle2_filter(subtitle2_ass_path)
        if subtitle2_filter:
            graph += f";{output_label}{subtitle2_filter}[subtitled2]"
            output_label = "[subtitled2]"
        if preview:
            preview_width = max(1, self.canvas.winfo_width() - 16)
            preview_height = max(1, self.canvas.winfo_height() - 16)
            graph += (
                f";{output_label}scale={preview_width}:{preview_height}:"
                "force_original_aspect_ratio=decrease[preview]"
            )
            output_label = "[preview]"
        return graph, output_label

    def _choose_video(self):
        path = filedialog.askopenfilename(
            title="Pilih video",
            filetypes=[
                ("Video", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v"),
                ("Semua file", "*.*"),
            ],
        )
        if path:
            self._load_video(Path(path))

    def _load_video(self, path):
        if not self.ffmpeg or not self.ffprobe:
            messagebox.showerror("FFmpeg tidak tersedia", "ffmpeg dan ffprobe harus tersedia di PATH.")
            return
        self.video_path = None
        self.resume_manifest_path = None
        self.resume_button.configure(state="disabled")
        self.preview = None
        self.selection = None
        old_preview_path = self.preview_path
        self.preview_path = None
        self.preview_request += 1
        if self.preview_after_id is not None:
            self.root.after_cancel(self.preview_after_id)
            self.preview_after_id = None
        self.timeline.configure(state="disabled", to=1)
        self.timeline_time_entry.configure(state="disabled")
        self.timeline_value.set(0)
        self.timeline_time_value.set("00:00.00")
        self.timeline_time_label.configure(text="/ 00:00.00")
        self.canvas.delete("all")
        self.video_label.configure(text="Memuat video…")
        try:
            result = subprocess.run(
                [
                    self.ffprobe,
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,duration,avg_frame_rate:format=duration",
                    "-of", "json",
                    str(path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            data = json.loads(result.stdout)
            stream = data["streams"][0]
            self.video_width = int(stream["width"])
            self.video_height = int(stream["height"])
            self.duration = float(stream.get("duration") or data.get("format", {}).get("duration") or 0)
            rate_parts = stream.get("avg_frame_rate", "0/0").split("/")
            try:
                frame_rate = float(rate_parts[0]) / float(rate_parts[1])
            except (ValueError, ZeroDivisionError):
                frame_rate = 0.0
            preview_end = max(0.0, self.duration - 1 / frame_rate) if frame_rate > 0 else max(0.0, self.duration - 0.05)
            self.preview_end = preview_end

            self.preview_request += 1
            preview_path = self._new_preview_path(self.preview_request)
            self.preview_files.add(preview_path)
            subtitle_ass_path = None
            subtitle2_ass_path = None
            watermark_ass_path = None
            try:
                subtitle_ass_path = self._write_positioned_ass()
                subtitle2_ass_path = self._write_positioned_ass2()
                watermark_ass_path = self._write_watermark_ass()
                graph, output_label = self._build_filter_graph(
                    None,
                    subtitle_ass_path,
                    watermark_ass_path,
                    preview=True,
                    subtitle2_ass_path=subtitle2_ass_path,
                )
                subprocess.run(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", "0", "-i", str(path),
                        "-filter_complex", graph, "-map", output_label, "-frames:v", "1",
                        str(preview_path),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            finally:
                for ass_path in (subtitle_ass_path, subtitle2_ass_path, watermark_ass_path):
                    if ass_path:
                        ass_path.unlink(missing_ok=True)
            self.preview = tk.PhotoImage(file=str(preview_path))
            self.preview_path = preview_path
            if old_preview_path and old_preview_path != preview_path:
                old_preview_path.unlink(missing_ok=True)
                self.preview_files.discard(old_preview_path)
            self.video_path = path
            self.selection = None
            self.selection_start = None
            self.preview_time = 0.0
            self.timeline.configure(to=max(preview_end, 0.1), state="normal")
            self.timeline_time_entry.configure(state="normal")
            self.timeline_value.set(0)
            self.timeline_time_value.set("00:00.00")
            self._update_timeline_label()
            self.video_label.configure(
                text=f"{path.name}  •  {self.video_width} × {self.video_height}  •  {self._format_duration(self.duration)}"
            )
            self.status.configure(
                text="Seret mouse untuk memilih area blur, atau tambahkan subtitle dan watermark."
            )
            self._draw_preview()
            self._refresh_resume_availability()
        except (OSError, subprocess.CalledProcessError, KeyError, ValueError, json.JSONDecodeError) as error:
            detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
            self.video_path = None
            self.timeline.configure(state="disabled")
            self.timeline_time_entry.configure(state="disabled")
            messagebox.showerror("Gagal membuka video", detail)

    def _new_preview_path(self, request_id):
        return TEMP_DIR / f"preview_{request_id}.png"

    def _on_timeline_changed(self, value):
        if not self.video_path or not self.duration:
            return
        seconds = max(0.0, min(float(value), self.preview_end))
        self.preview_time = seconds
        self.timeline_value.set(seconds)
        self._update_timeline_label()
        self.preview_request += 1
        request_id = self.preview_request
        if self.preview_after_id is not None:
            self.root.after_cancel(self.preview_after_id)
        self.status.configure(text=f"Mencari frame pada {self._format_timestamp(seconds)}…")
        self.preview_after_id = self.root.after(
            250,
            lambda: self._start_preview_request(request_id, seconds),
        )

    def _on_timeline_time_commit(self, _event=None):
        if not self.video_path or not self.duration:
            return "break"
        try:
            seconds = self._parse_timestamp(self.timeline_time_value.get())
        except ValueError as error:
            self.timeline_time_value.set(self._format_timestamp(self.preview_time))
            self.status.configure(text=str(error))
            messagebox.showwarning("Waktu tidak valid", str(error), parent=self.root)
            return "break"
        if seconds > self.preview_end:
            message = (
                "Waktu melebihi durasi preview. "
                f"Maksimum: {self._format_timestamp(self.preview_end)}."
            )
            self.timeline_time_value.set(self._format_timestamp(self.preview_time))
            self.status.configure(text=message)
            messagebox.showwarning("Waktu di luar video", message, parent=self.root)
            return "break"
        self.timeline_value.set(seconds)
        self._on_timeline_changed(seconds)
        return "break"

    def _update_timeline_label(self):
        self.timeline_time_value.set(self._format_timestamp(self.preview_time))
        self.timeline_time_label.configure(
            text=f"/ {self._format_timestamp(self.duration)}"
        )

    def _start_preview_request(self, request_id, seconds):
        self.preview_after_id = None
        if self.closing or request_id != self.preview_request or not self.video_path:
            return
        video_path = self.video_path
        preview_path = self._new_preview_path(request_id)
        self.preview_files.add(preview_path)
        subtitle_ass_path = None
        subtitle2_ass_path = None
        watermark_ass_path = None
        try:
            subtitle_ass_path = self._write_positioned_ass()
            subtitle2_ass_path = self._write_positioned_ass2()
            watermark_ass_path = self._write_watermark_ass()
            graph, output_label = self._build_filter_graph(
                self._get_source_region(),
                subtitle_ass_path,
                watermark_ass_path,
                preview=True,
                subtitle2_ass_path=subtitle2_ass_path,
            )
        except OSError as error:
            for ass_path in (subtitle_ass_path, subtitle2_ass_path, watermark_ass_path):
                if ass_path:
                    ass_path.unlink(missing_ok=True)
            self.status.configure(text="Gagal menyiapkan preview.")
            messagebox.showerror("Gagal memuat preview", str(error))
            return
        self.worker = threading.Thread(
            target=self._extract_preview,
            args=(
                request_id,
                video_path,
                seconds,
                preview_path,
                graph,
                output_label,
                subtitle_ass_path,
                subtitle2_ass_path,
                watermark_ass_path,
            ),
            daemon=True,
        )
        self.worker.start()

    def _extract_preview(
        self,
        request_id,
        video_path,
        seconds,
        preview_path,
        graph,
        output_label,
        subtitle_ass_path,
        subtitle2_ass_path,
        watermark_ass_path,
    ):
        try:
            subprocess.run(
                [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", f"{seconds:.3f}", "-copyts", "-i", str(video_path),
                    "-filter_complex", graph, "-map", output_label, "-frames:v", "1",
                    str(preview_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            if self.closing:
                preview_path.unlink(missing_ok=True)
            else:
                self.messages.put(("preview", (request_id, seconds, preview_path)))
        except (OSError, subprocess.CalledProcessError) as error:
            if self.closing:
                preview_path.unlink(missing_ok=True)
            else:
                detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
                self.messages.put(("preview_error", (request_id, detail)))
        finally:
            for ass_path in (subtitle_ass_path, subtitle2_ass_path, watermark_ass_path):
                if ass_path:
                    ass_path.unlink(missing_ok=True)

    @staticmethod
    def _format_duration(seconds):
        total = max(0, int(seconds))
        return f"{total // 60:02d}:{total % 60:02d}"

    @staticmethod
    def _format_timestamp(seconds):
        hours, remainder = divmod(max(0.0, seconds), 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{int(hours):02d}:{int(minutes):02d}:{seconds:05.2f}"
        return f"{int(minutes):02d}:{seconds:05.2f}"

    @staticmethod
    def _parse_timestamp(value):
        timestamp = str(value).strip().replace(",", ".")
        try:
            parts = timestamp.split(":")
            if len(parts) == 1:
                seconds = float(parts[0])
            elif len(parts) == 2:
                minutes = int(parts[0])
                remainder = float(parts[1])
                if minutes < 0 or remainder < 0 or remainder >= 60:
                    raise ValueError
                seconds = minutes * 60 + remainder
            elif len(parts) == 3:
                hours = int(parts[0])
                minutes = int(parts[1])
                remainder = float(parts[2])
                if hours < 0 or not 0 <= minutes < 60 or not 0 <= remainder < 60:
                    raise ValueError
                seconds = hours * 3600 + minutes * 60 + remainder
            else:
                raise ValueError
        except (OverflowError, ValueError):
            raise ValueError(
                "Format waktu tidak valid. Gunakan detik, MM:SS, atau HH:MM:SS."
            ) from None
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError(
                "Format waktu tidak valid. Gunakan detik, MM:SS, atau HH:MM:SS."
            )
        return seconds

    def _image_bounds(self):
        if not self.preview:
            return None
        width, height = self.preview.width(), self.preview.height()
        canvas_width = max(1, self.canvas.winfo_width())
        canvas_height = max(1, self.canvas.winfo_height())
        left = (canvas_width - width) / 2
        top = (canvas_height - height) / 2
        return left, top, left + width, top + height

    def _draw_preview(self, *_):
        self.canvas.delete("all")
        bounds = self._image_bounds()
        if not bounds:
            return
        left, top, right, bottom = bounds
        self.canvas.create_image(left, top, anchor="nw", image=self.preview)
        if self.watermark_text_value.get().strip() and self.watermark_drag_mode.get():
            x = left + self.watermark_position[0] * self.preview.width()
            y = top + self.watermark_position[1] * self.preview.height()
            marker_radius = 8
            self.canvas.create_oval(
                x - marker_radius,
                y - marker_radius,
                x + marker_radius,
                y + marker_radius,
                outline="#20e0d0",
                width=2,
            )
            self.canvas.create_line(x - 12, y, x + 12, y, fill="#20e0d0", width=2)
            self.canvas.create_line(x, y - 12, x, y + 12, fill="#20e0d0", width=2)
        if self.subtitle_path and self.subtitle_drag_mode.get():
            x = left + self.subtitle_position[0] * self.preview.width()
            y = top + self.subtitle_position[1] * self.preview.height()
            marker_radius = 8
            self.canvas.create_oval(
                x - marker_radius,
                y - marker_radius,
                x + marker_radius,
                y + marker_radius,
                outline="#20e0d0",
                width=2,
            )
            self.canvas.create_line(x - 12, y, x + 12, y, fill="#20e0d0", width=2)
            self.canvas.create_line(x, y - 12, x, y + 12, fill="#20e0d0", width=2)
        if self.subtitle2_path and self.subtitle2_drag_mode.get():
            x = left + self.subtitle2_position[0] * self.preview.width()
            y = top + self.subtitle2_position[1] * self.preview.height()
            marker_radius = 8
            self.canvas.create_oval(
                x - marker_radius,
                y - marker_radius,
                x + marker_radius,
                y + marker_radius,
                outline="#ffb000",
                width=2,
            )
            self.canvas.create_line(x - 12, y, x + 12, y, fill="#ffb000", width=2)
            self.canvas.create_line(x, y - 12, x, y + 12, fill="#ffb000", width=2)
        if self.selection:
            x1, y1, x2, y2 = self.selection
            self.canvas.create_rectangle(
                left + x1, top + y1, left + x2, top + y2,
                outline="#ff4242",
                width=2,
                fill="#ff4242",
                stipple="gray25",
            )

    def _on_preview_canvas_configure(self, event=None):
        self._draw_preview()
        self._refresh_preview()

    def _clamp_to_image(self, x, y):
        bounds = self._image_bounds()
        if not bounds:
            return None
        left, top, right, bottom = bounds
        if not (left <= x <= right and top <= y <= bottom):
            return None
        return max(left, min(x, right)) - left, max(top, min(y, bottom)) - top

    def _start_selection(self, event):
        if self.watermark_drag_mode.get():
            point = self._clamp_to_image(event.x, event.y)
            if point and self.watermark_text_value.get().strip():
                self.watermark_dragging = True
                self._set_watermark_position(point)
            return
        if self.subtitle_drag_mode.get():
            point = self._clamp_to_image(event.x, event.y)
            if point and self.subtitle_path:
                self.subtitle_dragging = True
                self._set_subtitle_position(point)
            return
        if self.subtitle2_drag_mode.get():
            point = self._clamp_to_image(event.x, event.y)
            if point and self.subtitle2_path:
                self.subtitle2_dragging = True
                self._set_subtitle2_position(point)
            return
        point = self._clamp_to_image(event.x, event.y)
        if point:
            self.selection_start = point
            self.selection = (point[0], point[1], point[0], point[1])
            self._draw_preview()

    def _update_selection(self, event):
        if self.watermark_dragging:
            point = self._clamp_to_image(event.x, event.y)
            if not point:
                bounds = self._image_bounds()
                left, top, right, bottom = bounds
                point = (
                    max(left, min(event.x, right)) - left,
                    max(top, min(event.y, bottom)) - top,
                )
            self._set_watermark_position(point)
            return
        if self.subtitle_dragging:
            point = self._clamp_to_image(event.x, event.y)
            if not point:
                bounds = self._image_bounds()
                left, top, right, bottom = bounds
                point = (
                    max(left, min(event.x, right)) - left,
                    max(top, min(event.y, bottom)) - top,
                )
            self._set_subtitle_position(point)
            return
        if self.subtitle2_dragging:
            point = self._clamp_to_image(event.x, event.y)
            if not point:
                bounds = self._image_bounds()
                left, top, right, bottom = bounds
                point = (
                    max(left, min(event.x, right)) - left,
                    max(top, min(event.y, bottom)) - top,
                )
            self._set_subtitle2_position(point)
            return
        if self.selection_start:
            point = self._clamp_to_image(event.x, event.y)
            if not point:
                bounds = self._image_bounds()
                left, top, right, bottom = bounds
                point = (
                    max(left, min(event.x, right)) - left,
                    max(top, min(event.y, bottom)) - top,
                )
            self.selection = (
                self.selection_start[0],
                self.selection_start[1],
                point[0],
                point[1],
            )
            self._draw_preview()
            self._refresh_preview()

    def _finish_selection(self, _event):
        if self.watermark_dragging:
            self.watermark_dragging = False
            return
        if self.subtitle_dragging:
            self.subtitle_dragging = False
            return
        if self.subtitle2_dragging:
            self.subtitle2_dragging = False
            return
        if self.selection_start and self.selection:
            x1, y1, x2, y2 = self.selection
            if abs(x2 - x1) < 4 or abs(y2 - y1) < 4:
                self.selection = None
                self.status.configure(text="Area terlalu kecil. Seret untuk memilih area yang lebih besar.")
            else:
                self.status.configure(text="Area blur siap. Tekan “Proses video” untuk melanjutkan.")
            self._draw_preview()
        self.selection_start = None
        self._refresh_preview()

    def _set_subtitle_position(self, point):
        if not self.preview:
            return
        self.subtitle_position = (
            0.5
            if self.subtitle_horizontal_center.get()
            else max(0.0, min(point[0] / self.preview.width(), 1.0)),
            max(0.0, min(point[1] / self.preview.height(), 1.0)),
        )
        self._draw_preview()
        self._refresh_preview()

    def _set_subtitle2_position(self, point):
        if not self.preview:
            return
        self.subtitle2_position = (
            0.5
            if self.subtitle2_horizontal_center.get()
            else max(0.0, min(point[0] / self.preview.width(), 1.0)),
            max(0.0, min(point[1] / self.preview.height(), 1.0)),
        )
        self._draw_preview()
        self._refresh_preview()

    def _get_source_region(self):
        if not self.selection or not self.preview:
            return None
        x1, y1, x2, y2 = self.selection
        scale_x = self.video_width / self.preview.width()
        scale_y = self.video_height / self.preview.height()
        x = round(min(x1, x2) * scale_x)
        y = round(min(y1, y2) * scale_y)
        width = round(abs(x2 - x1) * scale_x)
        height = round(abs(y2 - y1) * scale_y)

        x = max(0, min(x, self.video_width - 2))
        y = max(0, min(y, self.video_height - 2))
        width = max(2, min(width, self.video_width - x))
        height = max(2, min(height, self.video_height - y))
        x -= x % 2
        y -= y % 2
        width -= width % 2
        height -= height % 2
        if width < 4 or height < 4:
            return None
        return x, y, width, height

    @staticmethod
    def _source_fingerprint(path):
        stat = Path(path).stat()
        return {
            "source_path": str(Path(path).resolve()),
            "source_size": stat.st_size,
            "source_mtime_ns": stat.st_mtime_ns,
        }

    def _read_resume_index(self):
        try:
            data = json.loads(RESUME_INDEX_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(data, dict) or any(
            not isinstance(source, str) or not isinstance(manifest, str)
            for source, manifest in data.items()
        ):
            raise ValueError("Daftar checkpoint ekspor tidak valid.")
        return data

    def _write_resume_index(self, data):
        temporary_path = RESUME_INDEX_PATH.with_name(RESUME_INDEX_PATH.name + ".tmp")
        temporary_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, RESUME_INDEX_PATH)

    def _read_resume_manifest(self, manifest_path):
        manifest_path = Path(manifest_path)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        required = (
            "source_path", "source_size", "source_mtime_ns", "output_path",
            "duration", "segment_seconds", "filter_graph", "video_output",
            "subtitle_ass_path", "watermark_ass_path", "crf",
        )
        if not isinstance(manifest, dict) or any(key not in manifest for key in required):
            raise ValueError("Data checkpoint ekspor tidak lengkap.")
        if (
            not isinstance(manifest["source_path"], str)
            or not isinstance(manifest["output_path"], str)
            or not isinstance(manifest["filter_graph"], str)
            or not isinstance(manifest["video_output"], str)
            or any(
                path is not None and not isinstance(path, str)
                for path in (
                    manifest["subtitle_ass_path"],
                    manifest["watermark_ass_path"],
                    manifest.get("subtitle2_ass_path"),
                )
            )
            or not isinstance(manifest["duration"], (int, float))
            or not isinstance(manifest["segment_seconds"], (int, float))
            or manifest["duration"] <= 0
            or manifest["segment_seconds"] <= 0
            or manifest["crf"] not in (0, 18)
        ):
            raise ValueError("Data checkpoint ekspor tidak valid.")
        output_path = Path(manifest["output_path"]).resolve()
        if not output_path.name or manifest_path.resolve() != Path(
            str(output_path) + ".resume", "manifest.json"
        ).resolve():
            raise ValueError("Lokasi checkpoint ekspor tidak valid.")
        return manifest

    def _find_resume_manifest(self, video_path):
        source_key = str(Path(video_path).resolve())
        index = self._read_resume_index()
        manifest_value = index.get(source_key)
        if not manifest_value:
            return None
        manifest_path = Path(manifest_value)
        if not manifest_path.is_file():
            del index[source_key]
            self._write_resume_index(index)
            return None
        manifest = self._read_resume_manifest(manifest_path)
        current_source = self._source_fingerprint(video_path)
        if any(manifest.get(key) != value for key, value in current_source.items()):
            raise ValueError(
                "Video sumber sudah berubah sejak checkpoint dibuat; ekspor ini tidak dapat dilanjutkan."
            )
        if Path(manifest["source_path"]).resolve() != Path(video_path).resolve():
            raise ValueError("Checkpoint ini milik video sumber yang berbeda.")
        return manifest_path

    def _refresh_resume_availability(self):
        if not self.video_path:
            return
        try:
            self.resume_manifest_path = self._find_resume_manifest(self.video_path)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            self.resume_manifest_path = None
            messagebox.showwarning("Checkpoint tidak dapat dibaca", str(error))
        self.resume_button.configure(
            state="normal" if self.resume_manifest_path else "disabled"
        )
        if self.resume_manifest_path:
            try:
                manifest = self._read_resume_manifest(self.resume_manifest_path)
                self.status.configure(
                    text=f"Checkpoint ditemukan untuk {Path(manifest['output_path']).name}. "
                    "Klik “Lanjutkan ekspor” setelah ruang penyimpanan tersedia."
                )
            except (OSError, ValueError, json.JSONDecodeError) as error:
                self.resume_button.configure(state="disabled")
                self.resume_manifest_path = None
                messagebox.showwarning("Checkpoint tidak dapat dibaca", str(error))

    def _register_resume_manifest(self, source_path, manifest_path):
        index = self._read_resume_index()
        index[str(Path(source_path).resolve())] = str(Path(manifest_path).resolve())
        self._write_resume_index(index)

    def _remove_resume_manifest(self, source_path, manifest_path):
        index = self._read_resume_index()
        source_key = str(Path(source_path).resolve())
        if index.get(source_key) == str(Path(manifest_path).resolve()):
            del index[source_key]
            self._write_resume_index(index)

    def _discard_resume_checkpoint(self, manifest_path):
        try:
            manifest = self._read_resume_manifest(manifest_path)
            shutil.rmtree(Path(manifest_path).parent)
            self._remove_resume_manifest(manifest["source_path"], manifest_path)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            if not Path(manifest_path).exists():
                self.resume_manifest_path = None
                self.resume_button.configure(state="disabled")
            messagebox.showerror("Gagal menghapus checkpoint", str(error))
            return
        self.resume_manifest_path = None
        self.resume_button.configure(state="disabled")

    def _resume_processing(self):
        if not self.resume_manifest_path:
            return
        try:
            manifest = self._read_resume_manifest(self.resume_manifest_path)
            current_source = self._source_fingerprint(manifest["source_path"])
            if any(manifest.get(key) != value for key, value in current_source.items()):
                raise ValueError(
                    "Video sumber sudah berubah sejak checkpoint dibuat; ekspor ini tidak dapat dilanjutkan."
                )
            if Path(manifest["output_path"]).resolve() == Path(manifest["source_path"]).resolve():
                raise ValueError("Checkpoint mencoba menimpa video sumber.")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror("Tidak dapat melanjutkan ekspor", str(error))
            return
        self._launch_segmented_export(self.resume_manifest_path, resuming=True)

    def _launch_segmented_export(self, manifest_path, resuming=False):
        self.progress["value"] = 0
        self.progress_label.configure(text="0%")
        status = "Melanjutkan ekspor bertahap…" if resuming else "Memproses video dalam segmen…"
        self.status.configure(text=status)
        self.process_button.configure(state="disabled")
        self.resume_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.worker = threading.Thread(
            target=self._run_segmented_export,
            args=(Path(manifest_path),),
            daemon=True,
        )
        self.worker.start()

    def _start_processing(self):
        if self.resume_manifest_path:
            resume = messagebox.askyesnocancel(
                "Checkpoint ditemukan",
                "Lanjutkan ekspor yang tersimpan?\n\n"
                "Pilih Tidak untuk membuang checkpoint dan memulai ekspor baru.",
            )
            if resume is None:
                return
            if resume:
                self._resume_processing()
                return
            if not messagebox.askyesno(
                "Buang checkpoint?",
                "Segmen ekspor yang tersimpan akan dihapus permanen. Lanjutkan?",
            ):
                return
            self._discard_resume_checkpoint(self.resume_manifest_path)
            if self.resume_manifest_path:
                return

        if not self.video_path:
            messagebox.showinfo("Pilih video", "Pilih video terlebih dahulu.")
            return
        region = self._get_source_region()
        has_watermark = bool(self.watermark_text_value.get().strip())
        if not region and not self.mirror_video.get() and not self.subtitle_path and not has_watermark:
            messagebox.showinfo(
                "Pilih efek",
                "Pilih area blur, tambahkan watermark atau subtitle, atau aktifkan pencerminan video.",
            )
            return

        output_suffix = []
        if self.mirror_video.get():
            output_suffix.append("mirrored")
        if region:
            output_suffix.append("blurred")
        if self.subtitle_path:
            output_suffix.append("subtitled")
        if has_watermark:
            output_suffix.append("watermarked")
        output_path = filedialog.asksaveasfilename(
            title="Simpan video hasil",
            initialdir=str(self.video_path.parent),
            initialfile=f"{self.video_path.stem}_{'_'.join(output_suffix)}.mkv",
            defaultextension=".mkv",
            filetypes=[("Video Matroska", "*.mkv"), ("Semua file", "*.*")],
        )
        if not output_path:
            return
        output = Path(output_path)
        if output.resolve() == self.video_path.resolve():
            messagebox.showerror("Lokasi tidak valid", "File hasil tidak boleh menimpa video sumber.")
            return

        if not self.use_segments.get():
            self._start_single_export(output, region)
            return

        checkpoint_dir = Path(str(output) + ".resume")
        if checkpoint_dir.exists():
            messagebox.showerror(
                "Checkpoint sudah ada",
                f"Folder checkpoint sudah ada:\n{checkpoint_dir}\n"
                "Pilih lokasi hasil lain atau lanjutkan ekspor yang tersimpan.",
            )
            return
        checkpoint_created = False
        try:
            checkpoint_dir.mkdir(parents=True)
            checkpoint_created = True
            subtitle_ass_path = self._write_positioned_ass(checkpoint_dir)
            subtitle2_ass_path = self._write_positioned_ass2(checkpoint_dir)
            watermark_ass_path = self._write_watermark_ass(checkpoint_dir)
            graph, video_output = self._build_filter_graph(
                region,
                subtitle_ass_path,
                watermark_ass_path,
                subtitle2_ass_path=subtitle2_ass_path,
            )
            manifest = {
                **self._source_fingerprint(self.video_path),
                "output_path": str(output.resolve()),
                "duration": self.duration,
                "segment_seconds": RESUME_SEGMENT_SECONDS,
                "filter_graph": graph,
                "video_output": video_output,
                "subtitle_ass_path": str(subtitle_ass_path) if subtitle_ass_path else None,
                "subtitle2_ass_path": str(subtitle2_ass_path) if subtitle2_ass_path else None,
                "watermark_ass_path": str(watermark_ass_path) if watermark_ass_path else None,
                "crf": 0 if self.lossless.get() else 18,
            }
            manifest_path = checkpoint_dir / "manifest.json"
            temporary_manifest_path = checkpoint_dir / "manifest.json.tmp"
            temporary_manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary_manifest_path, manifest_path)
            self._register_resume_manifest(self.video_path, manifest_path)
        except (OSError, ValueError) as error:
            detail = str(error)
            if checkpoint_created:
                try:
                    shutil.rmtree(checkpoint_dir)
                except OSError as cleanup_error:
                    detail += f"\n\nFolder checkpoint tidak dapat dibersihkan: {cleanup_error}"
            messagebox.showerror("Gagal menyiapkan ekspor", detail)
            return
        self.resume_manifest_path = manifest_path
        self._launch_segmented_export(manifest_path)

    def _start_single_export(self, output, region):
        subtitle_ass_path = None
        subtitle2_ass_path = None
        watermark_ass_path = None
        try:
            subtitle_ass_path = self._write_positioned_ass()
            subtitle2_ass_path = self._write_positioned_ass2()
            watermark_ass_path = self._write_watermark_ass()
            graph, video_output = self._build_filter_graph(
                region,
                subtitle_ass_path,
                watermark_ass_path,
                subtitle2_ass_path=subtitle2_ass_path,
            )
        except (OSError, ValueError) as error:
            for ass_path in (subtitle_ass_path, subtitle2_ass_path, watermark_ass_path):
                if ass_path:
                    ass_path.unlink(missing_ok=True)
            messagebox.showerror("Gagal menyiapkan efek", str(error))
            return

        command = [
            self.ffmpeg,
            "-hide_banner", "-y", "-i", str(self.video_path),
            "-filter_complex", graph,
            "-map", video_output, "-map", "0:a?",
            "-map_metadata", "0",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "0" if self.lossless.get() else "18",
            "-c:a", "copy", "-progress", "pipe:1", "-nostats", str(output),
        ]
        self.progress["value"] = 0
        self.progress_label.configure(text="0%")
        self.status.configure(text="Memproses video tanpa segmen…")
        self.process_button.configure(state="disabled")
        self.resume_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.worker = threading.Thread(
            target=self._run_ffmpeg,
            args=(command, output, subtitle_ass_path, watermark_ass_path, subtitle2_ass_path),
            daemon=True,
        )
        self.worker.start()

    def _run_ffmpeg(self, command, output, subtitle_ass_path=None, watermark_ass_path=None, subtitle2_ass_path=None):
        lines = []
        disk_full = False
        try:
            self.process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            for line in self.process.stdout:
                line = line.strip()
                if line.startswith("out_time_ms=") and self.duration > 0:
                    try:
                        percent = min(
                            99,
                            int(int(line.split("=", 1)[1]) / 1_000_000 / self.duration * 100),
                        )
                        self.messages.put(("progress", percent))
                    except ValueError:
                        pass
                elif line and not line.startswith(
                    (
                        "frame=", "fps=", "stream_", "bitrate=", "total_size=",
                        "out_time=", "dup_frames=", "drop_frames=", "speed=", "progress=",
                    )
                ):
                    lines.append(line)
                    lines = lines[-20:]
                    disk_full = disk_full or _is_disk_full_message(line)
            return_code = self.process.wait()
            if return_code == 0:
                self.messages.put(("single_done", str(output)))
            else:
                cleanup_detail = ""
                try:
                    output.unlink(missing_ok=True)
                except OSError as error:
                    cleanup_detail = f"\n\nFile hasil sementara tidak dapat dihapus: {error}"
                self.messages.put(
                    (
                        "single_error",
                        {
                            "detail": (
                                "\n".join(lines)
                                or f"FFmpeg keluar dengan kode {return_code}."
                            )
                            + cleanup_detail,
                            "disk_full": disk_full,
                        },
                    )
                )
        except OSError as error:
            self.messages.put(
                (
                    "single_error",
                    {
                        "detail": str(error),
                        "disk_full": getattr(error, "winerror", None) == 112
                        or getattr(error, "errno", None) == 28,
                    },
                )
            )
        finally:
            for ass_path in (subtitle_ass_path, subtitle2_ass_path, watermark_ass_path):
                if ass_path:
                    ass_path.unlink(missing_ok=True)
            self.process = None

    def _make_segment_filter_graph(self, manifest, checkpoint_dir, offset, duration):
        graph = manifest["filter_graph"]
        for key, prefix in (
            ("subtitle_ass_path", "subtitle"),
            ("subtitle2_ass_path", "subtitle2"),
            ("watermark_ass_path", "watermark"),
        ):
            source_path = manifest.get(key)
            if not source_path:
                continue
            if offset == 0:
                segment_path = Path(source_path)
            else:
                segment_path = checkpoint_dir / f"{prefix}_segment.ass"
                _write_segment_ass(source_path, segment_path, offset, duration)
                graph = graph.replace(
                    _escape_ass_filter_path(source_path),
                    _escape_ass_filter_path(segment_path),
                )
        return graph

    def _run_segmented_export(self, manifest_path):
        checkpoint_dir = manifest_path.parent
        output = None
        assembling_path = None
        active_segment_path = None
        try:
            manifest = self._read_resume_manifest(manifest_path)
            source = Path(manifest["source_path"])
            output = Path(manifest["output_path"])
            duration = float(manifest["duration"])
            segment_seconds = float(manifest["segment_seconds"])
            segment_count = math.ceil(duration / segment_seconds)
            completed_segments = 0

            for index in range(segment_count):
                offset = index * segment_seconds
                segment_duration = min(segment_seconds, duration - offset)
                segment_path = checkpoint_dir / f"segment_{index:05d}.mkv"
                marker_path = checkpoint_dir / f"segment_{index:05d}.done"
                try:
                    marked_size = int(marker_path.read_text(encoding="ascii"))
                    if segment_path.is_file() and segment_path.stat().st_size == marked_size and marked_size > 0:
                        completed_segments += 1
                        self.messages.put(
                            ("progress", min(99, int((offset + segment_duration) / duration * 100)))
                        )
                        continue
                except (OSError, ValueError):
                    pass
                segment_path.unlink(missing_ok=True)
                marker_path.unlink(missing_ok=True)
                active_segment_path = segment_path

                graph = self._make_segment_filter_graph(
                    manifest,
                    checkpoint_dir,
                    offset,
                    segment_duration,
                )
                command = [
                    self.ffmpeg,
                    "-hide_banner", "-y",
                    "-ss", f"{offset:.3f}", "-copyts",
                    "-i", str(source), "-start_at_zero",
                    "-t", f"{segment_duration:.3f}",
                    "-filter_complex", graph,
                    "-map", manifest["video_output"], "-map", "0:a?",
                    "-map_metadata", "0",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", str(manifest["crf"]),
                    "-c:a", "copy",
                    "-progress", "pipe:1", "-nostats",
                    str(segment_path),
                ]
                lines = []
                disk_full = False
                self.process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
                for line in self.process.stdout:
                    line = line.strip()
                    if line.startswith("out_time_ms="):
                        try:
                            segment_progress = min(
                                segment_duration,
                                int(line.split("=", 1)[1]) / 1_000_000,
                            )
                            percent = min(
                                99,
                                int((offset + segment_progress) / duration * 100),
                            )
                            self.messages.put(("progress", percent))
                        except ValueError:
                            pass
                    elif line and not line.startswith(
                        (
                            "frame=", "fps=", "stream_", "bitrate=", "total_size=",
                            "out_time=", "dup_frames=", "drop_frames=", "speed=", "progress=",
                        )
                    ):
                        lines.append(line)
                        lines = lines[-20:]
                        disk_full = disk_full or _is_disk_full_message(line)
                return_code = self.process.wait()
                if return_code:
                    segment_path.unlink(missing_ok=True)
                    active_segment_path = None
                    detail = "\n".join(lines) or f"FFmpeg keluar dengan kode {return_code}."
                    self.messages.put(
                        (
                            "resume_error",
                            {
                                "detail": detail,
                                "disk_full": disk_full,
                                "completed_segments": completed_segments,
                                "segment_count": segment_count,
                            },
                        )
                    )
                    return
                marker_path.write_text(str(segment_path.stat().st_size), encoding="ascii")
                active_segment_path = None
                completed_segments += 1

            list_path = checkpoint_dir / "concat.txt"
            list_path.write_text(
                "\n".join(
                    _concat_file_entry(checkpoint_dir / f"segment_{index:05d}.mkv")
                    for index in range(segment_count)
                ),
                encoding="utf-8",
            )
            assembling_path = output.with_name(
                output.stem + ".assembling" + output.suffix
            )
            self.messages.put(("status", "Menggabungkan segmen menjadi video akhir…"))
            self.messages.put(("progress", 99))
            concat_command = [
                self.ffmpeg,
                "-hide_banner", "-y",
                "-f", "concat", "-safe", "0", "-i", str(list_path),
                "-map", "0", "-map_metadata", "0", "-c", "copy",
                "-progress", "pipe:1", "-nostats",
                str(assembling_path),
            ]
            lines = []
            disk_full = False
            self.process = subprocess.Popen(
                concat_command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            for line in self.process.stdout:
                line = line.strip()
                if line and not line.startswith(
                    (
                        "frame=", "fps=", "stream_", "bitrate=", "total_size=",
                        "out_time_ms=", "out_time=", "dup_frames=", "drop_frames=",
                        "speed=", "progress=",
                    )
                ):
                    lines.append(line)
                    lines = lines[-20:]
                    disk_full = disk_full or _is_disk_full_message(line)
            return_code = self.process.wait()
            if return_code:
                assembling_path.unlink(missing_ok=True)
                detail = "\n".join(lines) or f"FFmpeg keluar dengan kode {return_code}."
                self.messages.put(
                    (
                        "resume_error",
                        {
                            "detail": detail,
                            "disk_full": disk_full,
                            "completed_segments": completed_segments,
                            "segment_count": segment_count,
                        },
                    )
                )
                return
            probe_result = subprocess.run(
                [
                    self.ffprobe, "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1",
                    str(assembling_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            if float(probe_result.stdout.strip()) <= 0:
                raise ValueError("Video hasil gabungan tidak memiliki durasi yang valid.")
            os.replace(assembling_path, output)
            self.messages.put(("done", (str(output), str(checkpoint_dir), str(manifest_path))))
        except (OSError, ValueError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
            if active_segment_path:
                active_segment_path.unlink(missing_ok=True)
            if assembling_path:
                assembling_path.unlink(missing_ok=True)
            self.messages.put(
                (
                    "resume_error",
                    {
                        "detail": str(error),
                        "disk_full": getattr(error, "winerror", None) == 112
                        or getattr(error, "errno", None) == 28,
                        "completed_segments": locals().get("completed_segments", 0),
                        "segment_count": locals().get("segment_count", 0),
                    },
                )
            )
        finally:
            self.process = None

    def _check_messages(self):
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == "progress":
                    self.progress["value"] = value
                    self.progress_label.configure(text=f"{value}%")
                elif kind == "preview":
                    request_id, seconds, preview_path = value
                    if request_id != self.preview_request or self.closing:
                        preview_path.unlink(missing_ok=True)
                        self.preview_files.discard(preview_path)
                        continue
                    try:
                        self.preview = tk.PhotoImage(file=str(preview_path))
                    except tk.TclError as error:
                        self.status.configure(text="Gagal menampilkan frame preview.")
                        self.preview_files.discard(preview_path)
                        preview_path.unlink(missing_ok=True)
                        messagebox.showerror("Gagal menampilkan preview", str(error))
                        continue
                    old_preview_path = self.preview_path
                    self.preview_path = preview_path
                    self.preview_time = seconds
                    self._draw_preview()
                    features = []
                    if self.selection:
                        features.append("blur")
                    if self.watermark_text_value.get().strip():
                        features.append("watermark")
                    if self.subtitle_path:
                        features.append("subtitle")
                    status = "Preview siap"
                    if features:
                        status += " dengan " + ", ".join(features)
                    status += "."
                    self.status.configure(text=status)
                    if old_preview_path and old_preview_path != preview_path:
                        old_preview_path.unlink(missing_ok=True)
                        self.preview_files.discard(old_preview_path)
                elif kind == "preview_error":
                    request_id, detail = value
                    if request_id == self.preview_request and not self.closing:
                        self.status.configure(text="Gagal memuat frame preview.")
                        messagebox.showerror("Gagal memuat preview", detail)
                elif kind == "status":
                    self.status.configure(text=value)
                elif kind == "single_done":
                    self.progress["value"] = 100
                    self.progress_label.configure(text="100%")
                    self.status.configure(text=f"Selesai: {value}")
                    self._set_idle()
                    messagebox.showinfo("Selesai", f"Video hasil tersimpan di:\n{value}")
                elif kind == "single_error":
                    self._set_idle()
                    if value["disk_full"]:
                        self.status.configure(
                            text="Ruang penyimpanan penuh. Mode biasa harus diulang setelah ruang ditambah."
                        )
                        messagebox.showwarning(
                            "Ruang penyimpanan penuh",
                            "Ekspor tanpa segmen tidak dapat dilanjutkan dari titik berhenti. "
                            "Kosongkan ruang lalu ulangi ekspor, atau aktifkan "
                            "“Pakai segmen” agar ekspor berikutnya bisa dilanjutkan.\n\n"
                            f"Detail FFmpeg:\n{value['detail']}",
                        )
                    else:
                        self.status.configure(text="Proses gagal atau dibatalkan.")
                        messagebox.showerror("Gagal memproses video", value["detail"])
                elif kind == "done":
                    output_path, checkpoint_dir, manifest_path = value
                    self.progress["value"] = 100
                    self.progress_label.configure(text="100%")
                    self._set_idle()
                    self.resume_manifest_path = None
                    self.resume_button.configure(state="disabled")
                    try:
                        manifest = self._read_resume_manifest(manifest_path)
                        shutil.rmtree(checkpoint_dir)
                        self._remove_resume_manifest(
                            manifest["source_path"],
                            manifest_path,
                        )
                    except (OSError, ValueError, json.JSONDecodeError) as error:
                        self.status.configure(text=f"Selesai: {output_path}. Checkpoint belum terhapus.")
                        messagebox.showwarning(
                            "Ekspor selesai",
                            f"Video hasil tersimpan di:\n{output_path}\n\n"
                            f"Checkpoint tidak dapat dibersihkan:\n{error}",
                        )
                    else:
                        self.status.configure(text=f"Selesai: {output_path}")
                        messagebox.showinfo("Selesai", f"Video hasil tersimpan di:\n{output_path}")
                elif kind == "resume_error":
                    self._set_idle()
                    detail = value["detail"]
                    completed = value["completed_segments"]
                    total = value["segment_count"]
                    if value["disk_full"]:
                        self.status.configure(
                            text="Ruang penyimpanan penuh. Kosongkan ruang, lalu klik “Lanjutkan ekspor”."
                        )
                        messagebox.showwarning(
                            "Ruang penyimpanan penuh",
                            "Ekspor berhenti karena ruang penyimpanan habis.\n"
                            f"Segmen aman: {completed} dari {total}.\n\n"
                            "Kosongkan ruang pada drive hasil, lalu klik “Lanjutkan ekspor”. "
                            "Segmen yang sudah selesai akan dipakai kembali. Penggabungan akhir "
                            "membutuhkan ruang tambahan kira-kira sebesar ukuran video hasil; "
                            "jangan hapus folder checkpoint .resume.\n\n"
                            f"Detail FFmpeg:\n{detail}",
                        )
                    else:
                        self.status.configure(
                            text="Ekspor berhenti; segmen yang sudah selesai tersimpan untuk dilanjutkan."
                        )
                        messagebox.showerror(
                            "Ekspor terhenti",
                            "Segmen yang sudah selesai tetap tersimpan. Perbaiki masalah berikut, "
                            "lalu klik “Lanjutkan ekspor”.\n\n"
                            f"Detail FFmpeg:\n{detail}",
                        )
                elif kind == "error":
                    self.status.configure(text="Proses gagal atau dibatalkan.")
                    self._set_idle()
                    messagebox.showerror("Gagal memproses video", value)
        except queue.Empty:
            pass
        if not self.closing:
            self.message_check_id = self.root.after(100, self._check_messages)

    def _set_idle(self):
        self.process_button.configure(state="normal")
        self.resume_button.configure(
            state="normal" if self.resume_manifest_path else "disabled"
        )
        self.cancel_button.configure(state="disabled")

    def _cancel_processing(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.status.configure(text="Membatalkan proses…")

    def _close(self):
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno("Proses berjalan", "Batalkan proses dan tutup aplikasi?"):
                return
            self.process.terminate()
        self.closing = True
        if self.preview_after_id is not None:
            self.root.after_cancel(self.preview_after_id)
            self.preview_after_id = None
        if self.message_check_id is not None:
            self.root.after_cancel(self.message_check_id)
            self.message_check_id = None
        for preview_path in self.preview_files:
            preview_path.unlink(missing_ok=True)
        self.root.destroy()


def main():
    root = tk.Tk()
    BlurVideoApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
