import json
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
        self.messages = queue.Queue()
        self.preview_path = None
        self.subtitle_outline_color = "#000000"
        self.mirror_video = tk.BooleanVar(value=False)

        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        self._build_ui()
        self.canvas.bind("<Configure>", self._draw_preview)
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

        preview_frame = ttk.Frame(outer)
        preview_frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(
            preview_frame,
            background="#17191d",
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._start_selection)
        self.canvas.bind("<B1-Motion>", self._update_selection)
        self.canvas.bind("<ButtonRelease-1>", self._finish_selection)

        timeline = ttk.Frame(outer)
        timeline.pack(fill="x", pady=(8, 0))
        ttk.Label(timeline, text="Posisi preview").pack(side="left")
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
        self.timeline.pack(side="left", fill="x", expand=True, padx=10)
        self.timeline_time_label = ttk.Label(timeline, text="00:00.00 / 00:00.00", width=22)
        self.timeline_time_label.pack(side="right")

        settings = ttk.Frame(outer)
        settings.pack(fill="x", pady=(12, 0))
        ttk.Label(settings, text="Kekuatan blur").pack(side="left")
        self.blur_value = tk.IntVar(value=20)
        ttk.Scale(
            settings,
            from_=5,
            to=40,
            variable=self.blur_value,
            orient="horizontal",
            length=220,
        ).pack(side="left", padx=10)
        self.blur_label = ttk.Label(settings, text="20")
        self.blur_label.pack(side="left")
        self.blur_value.trace_add("write", self._update_blur_label)

        ttk.Checkbutton(
            settings,
            text="Cermin video (horizontal)",
            variable=self.mirror_video,
            command=self._on_mirror_changed,
        ).pack(side="left", padx=(18, 0))

        self.lossless = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            settings,
            text="Lossless (kualitas sama, ukuran file bisa lebih besar)",
            variable=self.lossless,
        ).pack(side="left", padx=(18, 0))

        subtitle_settings = ttk.LabelFrame(outer, text="Subtitle SRT", padding=(8, 6))
        subtitle_settings.pack(fill="x", pady=(12, 0))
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

        subtitle_style_row = ttk.Frame(subtitle_settings)
        subtitle_style_row.pack(fill="x", pady=(6, 0))
        ttk.Label(subtitle_style_row, text="Font").pack(side="left")
        self.subtitle_font_families = sorted(set(tkfont.families(self.root)) | {"Arial"})
        self.subtitle_font_value = tk.StringVar(value="Arial")
        self.subtitle_font_button_text = tk.StringVar()
        self.subtitle_font_style = ttk.Style(self.root)
        self.subtitle_font_dropdown_open = False
        self.subtitle_font = ttk.Button(
            subtitle_style_row,
            textvariable=self.subtitle_font_button_text,
            command=self._toggle_subtitle_font_dropdown,
            width=22,
        )
        self.subtitle_font.pack(side="left", padx=(8, 18))
        self._set_subtitle_font_display(self.subtitle_font_value.get())
        ttk.Label(subtitle_style_row, text="Ukuran (px)").pack(side="left")
        self.subtitle_size_value = tk.IntVar(value=32)
        self.subtitle_size = ttk.Spinbox(
            subtitle_style_row,
            from_=12,
            to=72,
            increment=2,
            textvariable=self.subtitle_size_value,
            state="readonly",
            width=5,
            command=self._on_subtitle_style_changed,
        )
        self.subtitle_size.pack(side="left", padx=(8, 14))
        self.subtitle_bold_value = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            subtitle_style_row,
            text="Tebal",
            variable=self.subtitle_bold_value,
            command=self._on_subtitle_style_changed,
        ).pack(side="left", padx=(0, 8))
        self.subtitle_italic_value = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            subtitle_style_row,
            text="Miring",
            variable=self.subtitle_italic_value,
            command=self._on_subtitle_style_changed,
        ).pack(side="left", padx=(0, 10))
        self.subtitle_color = "#FFFFFF"
        ttk.Button(
            subtitle_style_row,
            text="Warna…",
            command=self._choose_subtitle_color,
        ).pack(side="left")
        self.subtitle_color_swatch = tk.Label(
            subtitle_style_row,
            background=self.subtitle_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle_color_swatch.pack(side="left", padx=(5, 0))
        ttk.Label(subtitle_style_row, text="Kontur").pack(side="left", padx=(14, 4))
        self.subtitle_outline_width_value = tk.IntVar(value=1)
        ttk.Spinbox(
            subtitle_style_row,
            from_=0,
            to=10,
            increment=1,
            textvariable=self.subtitle_outline_width_value,
            state="readonly",
            width=5,
            command=self._on_subtitle_style_changed,
        ).pack(side="left")
        ttk.Label(subtitle_style_row, text="px").pack(side="left", padx=(4, 6))
        ttk.Button(
            subtitle_style_row,
            text="Warna kontur…",
            command=self._choose_subtitle_outline_color,
        ).pack(side="left")
        self.subtitle_outline_color_swatch = tk.Label(
            subtitle_style_row,
            background=self.subtitle_outline_color,
            width=3,
            relief="solid",
            borderwidth=1,
        )
        self.subtitle_outline_color_swatch.pack(side="left", padx=(5, 0))

        self.subtitle_position_row = ttk.Frame(subtitle_settings)
        self.subtitle_position_row.pack(fill="x", pady=(6, 0))
        self.subtitle_font_dropdown_panel = ttk.Frame(subtitle_settings, padding=(4, 2))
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
        ttk.Label(
            self.subtitle_position_row,
            text="Posisi yang dipilih ikut tersimpan di video hasil.",
            foreground="#666",
        ).pack(side="left", padx=(10, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(12, 0))
        self.process_button = ttk.Button(actions, text="Proses video", command=self._start_processing)
        self.process_button.pack(side="left")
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
            outer,
            text="Seret mouse pada video untuk memilih area blur (opsional), atau tambahkan subtitle.",
            foreground="#555",
        )
        self.status.pack(anchor="w", pady=(8, 0))
        ttk.Label(
            outer,
            text="Catatan: blur, subtitle, dan pencerminan memerlukan encode ulang. Lossless menjaga frame hasil filter tanpa kehilangan kualitas, tetapi ukuran file dapat bertambah.",
            foreground="#666",
            wraplength=860,
        ).pack(anchor="w", pady=(4, 0))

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
            self.status.configure(
                text="Subtitle siap. Blur area opsional; subtitle akan ditambahkan saat video diproses."
            )
            self._draw_preview()
            self._refresh_preview()

    def _clear_subtitle(self):
        self.subtitle_path = None
        self.subtitle_ass_content = None
        self.subtitle_drag_mode.set(False)
        self.subtitle_dragging = False
        self.canvas.configure(cursor="crosshair")
        self.subtitle_label.configure(text="Belum ada file subtitle", foreground="#666")
        self.clear_subtitle_button.configure(state="disabled")
        self.subtitle_drag_checkbox.configure(state="disabled")
        self._draw_preview()
        self._refresh_preview()

    def _on_subtitle_style_changed(self, _event=None):
        if self.subtitle_path:
            self.status.configure(text="Memperbarui preview sesuai gaya subtitle…")
            self._refresh_preview()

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
            self.subtitle_font_dropdown_panel.pack(
                fill="x",
                before=self.subtitle_position_row,
            )
            self.subtitle_font_dropdown_open = True
        self._set_subtitle_font_display(self.subtitle_font_value.get())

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

    def _on_subtitle_drag_mode_changed(self):
        if self.subtitle_drag_mode.get():
            self.canvas.configure(cursor="fleur")
            self.status.configure(text="Seret tanda bidik ke titik tengah subtitle.")
        else:
            self.subtitle_dragging = False
            self.canvas.configure(cursor="crosshair")
            self.status.configure(
                text="Seret mouse untuk memilih area blur (opsional), atau tambahkan subtitle."
            )
        self._draw_preview()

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

    def _write_positioned_ass(self):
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
                    if text.startswith("{") and "}" in text:
                        closing_brace = text.find("}")
                        text = text[:closing_brace] + r"\an5\pos(" + f"{x},{y}" + ")" + text[closing_brace:]
                    else:
                        text = position_tag + text
                    fields[9] = text
                    line = ",".join(fields)
            lines.append(line)
        ass_path = TEMP_DIR / f"subtitle_{uuid.uuid4().hex}.ass"
        ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return ass_path

    def _subtitle_filter(self, ass_path):
        if not ass_path:
            return None
        filename = ass_path.as_posix().replace(":", "\\:")
        filename = filename.replace("'", "'\\''")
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
        style = (
            f"FontName={self._escape_filter_value(font_name)},"
            f"FontSize={font_size},Bold={-1 if self.subtitle_bold_value.get() else 0},"
            f"Italic={-1 if self.subtitle_italic_value.get() else 0},"
            f"PrimaryColour={primary_color},OutlineColour={outline_color},"
            f"Outline={self.subtitle_outline_width_value.get()},Shadow=1"
        )
        return (
            f"subtitles=filename='{filename}':"
            f"force_style={self._escape_filter_value(style)}"
        )

    def _build_filter_graph(self, region, subtitle_ass_path, preview=False):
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
        subtitle_filter = self._subtitle_filter(subtitle_ass_path)
        if subtitle_filter:
            graph += f";[outv]{subtitle_filter}[subtitled]"
            output_label = "[subtitled]"
        if preview:
            graph += (
                f";{output_label}scale=640:360:"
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
        self.preview = None
        self.selection = None
        old_preview_path = self.preview_path
        self.preview_path = None
        self.preview_request += 1
        if self.preview_after_id is not None:
            self.root.after_cancel(self.preview_after_id)
            self.preview_after_id = None
        self.timeline.configure(state="disabled", to=1)
        self.timeline_value.set(0)
        self.timeline_time_label.configure(text="00:00.00 / 00:00.00")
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
            subtitle_ass_path = self._write_positioned_ass()
            graph, output_label = self._build_filter_graph(None, subtitle_ass_path, preview=True)
            try:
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
                if subtitle_ass_path:
                    subtitle_ass_path.unlink(missing_ok=True)
            self.preview = tk.PhotoImage(file=str(preview_path))
            self.preview_path = preview_path
            if old_preview_path and old_preview_path != preview_path:
                old_preview_path.unlink(missing_ok=True)
                self.preview_files.discard(old_preview_path)
            self.video_path = path
            self.selection = None
            self.selection_start = None
            self.timeline.configure(to=max(preview_end, 0.1), state="normal")
            self.timeline_value.set(0)
            self._update_timeline_label()
            self.video_label.configure(
                text=f"{path.name}  •  {self.video_width} × {self.video_height}  •  {self._format_duration(self.duration)}"
            )
            self.status.configure(
                text="Seret mouse untuk memilih area blur (opsional), atau tambahkan subtitle."
            )
            self._draw_preview()
        except (OSError, subprocess.CalledProcessError, KeyError, ValueError, json.JSONDecodeError) as error:
            detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
            self.video_path = None
            self.timeline.configure(state="disabled")
            messagebox.showerror("Gagal membuka video", detail)

    def _new_preview_path(self, request_id):
        return TEMP_DIR / f"preview_{request_id}.png"

    def _on_timeline_changed(self, value):
        if not self.video_path or not self.duration:
            return
        seconds = max(0.0, min(float(value), self.preview_end))
        self.preview_time = seconds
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

    def _update_timeline_label(self):
        self.timeline_time_label.configure(
            text=f"{self._format_timestamp(self.preview_time)} / {self._format_timestamp(self.duration)}"
        )

    def _start_preview_request(self, request_id, seconds):
        self.preview_after_id = None
        if self.closing or request_id != self.preview_request or not self.video_path:
            return
        video_path = self.video_path
        preview_path = self._new_preview_path(request_id)
        self.preview_files.add(preview_path)
        subtitle_ass_path = None
        try:
            subtitle_ass_path = self._write_positioned_ass()
            graph, output_label = self._build_filter_graph(
                self._get_source_region(),
                subtitle_ass_path,
                preview=True,
            )
        except OSError as error:
            if subtitle_ass_path:
                subtitle_ass_path.unlink(missing_ok=True)
            self.status.configure(text="Gagal menyiapkan preview.")
            messagebox.showerror("Gagal memuat preview", str(error))
            return
        self.worker = threading.Thread(
            target=self._extract_preview,
            args=(request_id, video_path, seconds, preview_path, graph, output_label, subtitle_ass_path),
            daemon=True,
        )
        self.worker.start()

    def _extract_preview(self, request_id, video_path, seconds, preview_path, graph, output_label, subtitle_ass_path):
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
            if subtitle_ass_path:
                subtitle_ass_path.unlink(missing_ok=True)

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
        if self.selection:
            x1, y1, x2, y2 = self.selection
            self.canvas.create_rectangle(
                left + x1, top + y1, left + x2, top + y2,
                outline="#ff4242",
                width=2,
                fill="#ff4242",
                stipple="gray25",
            )

    def _clamp_to_image(self, x, y):
        bounds = self._image_bounds()
        if not bounds:
            return None
        left, top, right, bottom = bounds
        if not (left <= x <= right and top <= y <= bottom):
            return None
        return max(left, min(x, right)) - left, max(top, min(y, bottom)) - top

    def _start_selection(self, event):
        if self.subtitle_drag_mode.get():
            point = self._clamp_to_image(event.x, event.y)
            if point and self.subtitle_path:
                self.subtitle_dragging = True
                self._set_subtitle_position(point)
            return
        point = self._clamp_to_image(event.x, event.y)
        if point:
            self.selection_start = point
            self.selection = (point[0], point[1], point[0], point[1])
            self._draw_preview()

    def _update_selection(self, event):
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
        if self.subtitle_dragging:
            self.subtitle_dragging = False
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
            max(0.0, min(point[0] / self.preview.width(), 1.0)),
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

    def _start_processing(self):
        if not self.video_path:
            messagebox.showinfo("Pilih video", "Pilih video terlebih dahulu.")
            return
        region = self._get_source_region()
        if not region and not self.mirror_video.get() and not self.subtitle_path:
            messagebox.showinfo(
                "Pilih efek",
                "Pilih area blur, tambahkan subtitle, atau aktifkan pencerminan video.",
            )
            return

        output_suffix = []
        if self.mirror_video.get():
            output_suffix.append("mirrored")
        if region:
            output_suffix.append("blurred")
        if self.subtitle_path:
            output_suffix.append("subtitled")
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

        try:
            subtitle_ass_path = self._write_positioned_ass()
        except OSError as error:
            messagebox.showerror("Gagal menyiapkan subtitle", str(error))
            return
        graph, video_output = self._build_filter_graph(region, subtitle_ass_path)
        command = [
            self.ffmpeg,
            "-hide_banner", "-y", "-i", str(self.video_path),
            "-filter_complex", graph,
            "-map", video_output, "-map", "0:a?",
            "-map_metadata", "0",
            "-c:v", "libx264", "-preset", "ultrafast",
        ]
        if self.lossless.get():
            command.extend(["-crf", "0"])
        else:
            command.extend(["-crf", "18"])
        command.extend(["-c:a", "copy", "-progress", "pipe:1", "-nostats", str(output)])

        self.progress["value"] = 0
        self.progress_label.configure(text="0%")
        self.status.configure(text="Sedang memproses video…")
        self.process_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.worker = threading.Thread(
            target=self._run_ffmpeg,
            args=(command, output, subtitle_ass_path),
            daemon=True,
        )
        self.worker.start()

    def _run_ffmpeg(self, command, output, subtitle_ass_path=None):
        lines = []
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
                        percent = min(99, int(int(line.split("=", 1)[1]) / 1_000_000 / self.duration * 100))
                        self.messages.put(("progress", percent))
                    except ValueError:
                        pass
                elif line and not line.startswith(("frame=", "fps=", "stream_", "bitrate=", "total_size=", "out_time=", "dup_frames=", "drop_frames=", "speed=", "progress=")):
                    lines.append(line)
                    lines = lines[-8:]
            return_code = self.process.wait()
            if return_code == 0:
                self.messages.put(("done", str(output)))
            else:
                self.messages.put(("error", "\n".join(lines) or f"FFmpeg keluar dengan kode {return_code}."))
                try:
                    output.unlink(missing_ok=True)
                except OSError:
                    pass
        except OSError as error:
            self.messages.put(("error", str(error)))
        finally:
            if subtitle_ass_path:
                subtitle_ass_path.unlink(missing_ok=True)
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
                    if self.subtitle_path and self.selection:
                        status = "Preview siap dengan blur dan subtitle."
                    elif self.subtitle_path:
                        status = "Preview siap dengan subtitle."
                    elif self.selection:
                        status = "Preview siap dengan blur."
                    else:
                        status = "Preview siap."
                    self.status.configure(text=status)
                    if old_preview_path and old_preview_path != preview_path:
                        old_preview_path.unlink(missing_ok=True)
                        self.preview_files.discard(old_preview_path)
                elif kind == "preview_error":
                    request_id, detail = value
                    if request_id == self.preview_request and not self.closing:
                        self.status.configure(text="Gagal memuat frame preview.")
                        messagebox.showerror("Gagal memuat preview", detail)
                elif kind == "done":
                    self.progress["value"] = 100
                    self.progress_label.configure(text="100%")
                    self.status.configure(text=f"Selesai: {value}")
                    messagebox.showinfo("Selesai", f"Video hasil tersimpan di:\n{value}")
                    self._set_idle()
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
