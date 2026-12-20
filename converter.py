import multiprocessing as mp

if __name__ == "__main__":
    mp.freeze_support()

from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import os
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject

import errno
from pypdf.errors import PdfReadError

def explain(exc):
    if isinstance(exc, MemoryError):
        return "Insufficient memory. Close other apps and retry this file separately."
    if isinstance(exc, PermissionError):
        return "Access denied. Check permissions or close the file in other apps."
    if isinstance(exc, FileNotFoundError):
        return "File or folder missing. Check the path and reconnect any external drive."
    if isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112)):
        return "Output drive full. Free space and retry."
    if isinstance(exc, PdfReadError):
        return "Unreadable PDF. Check for damage or export a fresh copy."
    return str(exc)[:350] or type(exc).__name__

def stamp(path):
    st = path.stat()
    return st.st_size, st.st_mtime_ns, st.st_ino

import json
from pypdf._page import Font

def segment(page, fonts, key, args, op):
    try:
        if key not in fonts:
            resource = page["/Resources"]["/Font"][key]
            fonts[key] = Font.from_font_resource(resource)
        font = fonts[key]
        parts = args[0] if op == b"TJ" else [args[-1]]
        chunks = []
        for part in parts:
            if not isinstance(part, (bytes, str)):
                continue
            raw = part.original_bytes if isinstance(part, str) else bytes(part)
            if isinstance(font.encoding, str):
                chars = raw.decode(font.encoding)
            else:
                chars = "".join(font.encoding.get(c, chr(c)) for c in raw)
            chunks.extend(font.character_map.get(c, c) for c in chars)
        return json.dumps("".join(chunks), ensure_ascii=False)
    except Exception:
        return "[Text unavailable for this font or encoding]"

def convert(source, target, log=None):
    original = stamp(source)
    if not original[0]:
        raise ValueError("Empty file. Select a valid PDF.")
    if source.resolve() == target.resolve() or (target.exists() and source.samefile(target)):
        raise ValueError("Choose a different file to keep the original PDF safe.")
    reader = PdfReader(str(source))
    if reader.is_encrypted:
        raise ValueError("Please select a PDF without password protection.")
    if not len(reader.pages):
        raise ValueError("PDF contains no pages.")
    writer = PdfWriter(clone_from=reader)
    count = 0
    
    if log:
        log.write(f"Pages: {len(reader.pages)}\nScope: RGB text fills, in PDF drawing order.\n")
    for number, page in enumerate(writer.pages, 1):
        font = None
        fonts = {}
        stream = page.get_contents()
        if stream is None:
            continue
    
        color = None
        stack = []
        result = []
    
        for args, op in stream.operations:
            if op == b"q":
                stack.append((color, font))
            elif op == b"Q":
                color, font = stack.pop() if stack else (None, None)
            elif op == b"Tf":
                font = args[0]
            elif op == b"rg":
                color = args
            elif op in (b"g", b"k", b"cs", b"sc", b"scn"):
                color = None
    
            if color and op in (b"Tj", b"TJ", b"'", b'"'):
                r, g, b = map(float, color)
                if b > max(r, g) + 0.1:
                    result.append(([FloatObject(0)] * 3, b"rg"))
                    result.append((args, op))
                    result.append((color, b"rg"))
                    count += 1
                    if log:
                        blue = "#{:02X}{:02X}{:02X}".format(*(round(v * 255) for v in (r,g,b)))
                        text = segment(page, fonts, font, args, op)
                        log.write(f"\n{count}. Page {number} | {blue} -> #000000 (black)\n   Text: {text}\n")
                    continue
    
            result.append((args, op))
    
        stream.operations = result
        page.replace_contents(stream)
    if not count:
        return 0
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with tmp.open("wb") as output:
            writer.write(output)
        with tmp.open("rb") as saved:
            if len(PdfReader(saved).pages) != len(reader.pages):
                raise ValueError("Output page count changed. File discarded.")
        if stamp(source) != original:
            raise ValueError("Source changed during conversion. Retry.")
        publish(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return count

from tkinter import ttk
from queue import Queue, Empty
from threading import Thread
import shutil
import gc
import logging

MAX_FILES = 100
MAX_BYTES = 1_000_000_000  # Decimal GB, inclusive

def validate(files):
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError(f"Selected {len(files)} files. Choose 1 to {MAX_FILES} PDFs.")
    total = 0
    names = set()
    for path in files:
        if path.suffix.lower() != ".pdf" or not path.is_file():
            raise ValueError(f"Select PDF files only. Check {path.name}")
        key = path.name.casefold()
        if key in names:
            raise ValueError(f"Duplicate filename: {path.name}. Run these files separately.")
        names.add(key)
        total += path.stat().st_size
    if total > MAX_BYTES:
        raise ValueError(f"Selected {total:,} bytes. The combined limit is {MAX_BYTES:,} bytes (1 GB).")
    return total

def publish(tmp, target):
    if os.name == "nt":
        os.rename(tmp, target)  # Windows refuses existing destinations
    else:
        os.link(tmp, target)

def process(source, target, report_path):
    before = stamp(source)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        pdf = Path(work) / "result.pdf"
        txt = Path(work) / "changes.txt"
        with txt.open("w", encoding="utf-8-sig", errors="replace") as log:
            log.write(f"BlueToBlack change report\nFile: {source.name}\n")
            count = convert(source, pdf, log)
            if not count:
                shutil.copyfile(source, pdf)
                if pdf.stat().st_size != before[0]:
                    raise ValueError("Copy incomplete.")
                log.write("\nNo supported blue text detected. Copied unchanged.\n")
            log.write(f"\nChanged text segments: {count}\n")
        if stamp(source) != before:
            raise ValueError("Source changed during processing. Retry.")
        publish(txt, report_path)
        try:
            publish(pdf, target)
        except Exception:
            report_path.unlink(missing_ok=True)
            raise
        return count

def note(path, source, message):
    try:
        with path.open("x", encoding="utf-8-sig", errors="replace") as log:
            log.write(f"BlueToBlack change report\nFile: {source.name}\n{message}\nNo changes saved by this run.\n")
    except FileExistsError:
        pass

GIB = 1024 ** 3
LARGE_FILE = 100_000_000
MAX_WORKERS = 4

def available_ram():
    # Available physical memory, excluding swap. Unknown means serial mode.
    try:
        if os.name == "nt":
            import ctypes as ct
            class Memory(ct.Structure):
                _fields_ = [("length", ct.c_uint32), ("load", ct.c_uint32),
                            ("total", ct.c_uint64), ("available", ct.c_uint64),
                            ("rest", ct.c_uint64 * 5)]
            info = Memory()
            info.length = ct.sizeof(info)
            if ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(info)):
                return info.available
        elif Path("/proc/meminfo").exists():
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, AttributeError, IndexError, ImportError):
        pass
    return 0

def capacity(n, cpus, ram):
    # Reserve one logical CPU and 1 GiB. Budget 1.5 GiB per process.
    return max(1, min(MAX_WORKERS, n, (cpus or 1) - 1, (ram - GIB) // (3 * GIB // 2)))

def worker_limit(n):
    cpus = getattr(os, "process_cpu_count", os.cpu_count)()
    if hasattr(os, "sched_getaffinity"):
        try:
            cpus = len(os.sched_getaffinity(0))
        except OSError:
            pass
    return capacity(n, cpus, available_ram())

def handle_one(source, folder):
    logging.basicConfig(handlers=[logging.NullHandler()])
    target = folder / source.name
    txt = target.with_suffix(".txt")
    try:
        if os.path.lexists(txt) or os.path.lexists(target):
            note(txt, source, "Skipped: output already exists.")
            return "skipped", ""
        return ("changed" if process(source, target, txt) else "copied"), ""
    except FileExistsError:
        return "skipped", ""
    except Exception as exc:
        reason = explain(exc)
        try:
            note(txt, source, "Failed: " + reason)
        except OSError as problem:
            reason += " | Report unavailable: " + explain(problem)
        return "failed", reason
    finally:
        if mp.current_process().name != "MainProcess":
            gc.collect()

def execute(files, folder, report):
    small, serial = [], []
    for source in files:
        try:
            large = source.stat().st_size >= LARGE_FILE
        except OSError:
            large = True
        (serial if large else small).append(source)
    limit = worker_limit(len(small))
    if limit == 1:
        serial = small + serial
    else:
        report(0, f"Starting up to {limit} workers")
        waiting = iter(small)
        pending = {}
        try:
            with ProcessPoolExecutor(max_workers=limit, mp_context=mp.get_context("spawn")) as pool:
                while True:
                    # Stop adding work under memory pressure. Let active jobs finish.
                    slots = 1 if available_ram() < 2 * GIB else limit
                    while len(pending) < slots:
                        source = next(waiting, None)
                        if source is None:
                            break
                        try:
                            pending[pool.submit(handle_one, source, folder)] = source
                        except (RuntimeError, OSError):
                            serial.append(source)
                            serial.extend(waiting)
                            break
                    if not pending:
                        break
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for job in done:
                        source = pending.pop(job)
                        try:
                            result = job.result()
                        except Exception as exc:
                            result = ("failed", "Worker stopped. Check output before retrying. " + explain(exc))
                        yield source, result
        except (RuntimeError, OSError) as exc:
            for source in pending.values():
                yield source, ("failed", "Worker interrupted. Check output. " + explain(exc))
            serial.extend(waiting)
    # Release the pool before opening large files.
    for source in serial:
        yield source, handle_one(source, folder)

def run_batch(files, parent, report):
    validate(files)
    folder = Path(parent)
    if not folder.is_dir():
        raise ValueError("Select an existing output folder.")
    if any(folder.samefile(p.parent) for p in files):
        raise ValueError("Use a different output folder to protect the originals.")
    with tempfile.NamedTemporaryFile(dir=folder):
        pass
    counts = dict(changed=0, copied=0, skipped=0, failed=0)
    failures = []
    report(0, "Preparing PDFs")
    for i, (source, (kind, reason)) in enumerate(execute(files, folder, report), 1):
        counts[kind] += 1
        if kind == "failed":
            failures.append(f"{source.name} - {reason}")
        report(i, f"{source.name} ({kind})")
    changed, copied, skipped = counts["changed"], counts["copied"], counts["skipped"]
    summary = f"Converted: {changed}    Copied unchanged: {copied}    Skipped existing: {skipped}    Failed: {len(failures)}"
    if failures:
        try:
            with tempfile.NamedTemporaryFile(mode="w", prefix="Failed files-", suffix=".txt", dir=folder, delete=False, encoding="utf-8") as log:
                log.write("\n".join(failures))
            summary += f"\nSee {Path(log.name).name} for details."
        except OSError:
            summary += "\nCould not save failure report. First errors:\n" + "\n".join(failures[:3])
    return folder, summary

def main():
    root = tk.Tk()
    root.title("BlueToBlack")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=22)
    frame.pack()
    ttk.Label(frame, text="Convert blue PDF text to black", font=("Segoe UI", 15, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Up to 100 PDFs per batch  |  1 GB combined\nEach PDF gets a TXT report containing changed text.\nExisting PDF or TXT names are skipped.").pack(anchor="w", pady=10)
    status = tk.StringVar(value="Select files with Ctrl or Shift.")
    ttk.Label(frame, textvariable=status, wraplength=420).pack(anchor="w")
    bar = ttk.Progressbar(frame, length=420)
    bar.pack(pady=12)
    events = Queue()

    def work(files, parent):
        try:
            result = run_batch(files, parent, lambda i, name: events.put(("progress", (i, name))))
            events.put(("done", result))
        except Exception as exc:
            events.put(("error", explain(exc)))

    def poll():
        try:
            while True:
                kind, data = events.get_nowait()
                if kind == "progress":
                    i, name = data
                    status.set(f"Completed {i} of {int(float(bar['maximum']))} - {name}")
                    bar["value"] = i
                    continue
                button.configure(state="normal")
                root.protocol("WM_DELETE_WINDOW", root.destroy)
                if kind == "error":
                    status.set("Batch stopped.")
                    messagebox.showerror("Batch stopped", data)
                else:
                    folder, summary = data
                    bar["value"] = bar["maximum"]
                    status.set(summary)
                    if messagebox.askyesno("Batch finished", f"{summary}\n\n{folder}\n\nOpen output folder?"):
                        try:
                            os.startfile(str(folder))
                        except OSError as exc:
                            messagebox.showerror("Cannot open folder", str(exc))
                return
        except Empty:
            root.after(100, poll)

    def select():
        try:
            choose_and_start()
        except Exception as exc:
            button.configure(state="normal")
            root.protocol("WM_DELETE_WINDOW", root.destroy)
            status.set("Could not start batch.")
            messagebox.showerror("Cannot start", explain(exc))

    def choose_and_start():
        files = [Path(p) for p in filedialog.askopenfilenames(title="Select up to 100 PDFs", filetypes=[("PDF documents", "*.pdf")])]
        if not files:
            return
        try:
            total = validate(files)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Check selection", explain(exc))
            return
        parent = filedialog.askdirectory(title=f"{len(files)} PDFs, {total/1e6:.2f} MB - select output folder", initialdir=str(files[0].parent), mustexist=True)
        if not parent:
            return
        if any(Path(parent).samefile(p.parent) for p in files):
            messagebox.showwarning("Choose another folder", "Select an output folder different from the source folder.")
            return
        button.configure(state="disabled")
        root.protocol("WM_DELETE_WINDOW", lambda: messagebox.showinfo("Processing", "Please wait for the batch to finish."))
        bar.configure(maximum=len(files), value=0)
        Thread(target=work, args=(files, Path(parent))).start()
        root.after(100, poll)

    button = ttk.Button(frame, text="Select PDFs", command=select)
    button.pack(fill="x")
    root.mainloop()

def self_test():
    if [capacity(100, c, g * GIB) for c, g in [(1, 32), (8, 0), (3, 32), (8, 4), (16, 32)]] != [1, 1, 2, 2, 4]:
        raise RuntimeError("Worker limit test failed")
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "test output.pdf"
        sample = Path("mixed.pdf")
        if convert(sample, out) != 15:
            raise RuntimeError("Unexpected conversion count")
        if PdfReader(str(out)).pages[0].extract_text() != PdfReader(str(sample)).pages[0].extract_text():
            raise RuntimeError("Text changed")
        if convert(out, Path(directory) / "second.pdf") != 0:
            raise RuntimeError("Blue text remains")

        dest = Path(directory) / "test destination"
        dest.mkdir()
        folder, summary = run_batch([sample, out], dest, lambda *_: None)
        if folder != dest or len(list(dest.iterdir())) != 4:
            raise RuntimeError(summary)
        if not (folder / sample.name).exists() or (folder / out.name).read_bytes() != out.read_bytes():
            raise RuntimeError(summary)

        details = (dest / "mixed.txt").read_text(encoding="utf-8-sig")
        if details.count("-> #000000") != 15 or "240 orders" not in details:
            raise RuntimeError("Incorrect change report")
        if "Copied unchanged" not in (dest / "test output.txt").read_text(encoding="utf-8-sig"):
            raise RuntimeError("Missing unchanged report")
        bad = Path(directory) / "broken.pdf"
        bad.write_bytes(b"invalid pdf")
        empty = Path(directory) / "empty.pdf"
        empty.touch()
        protected = Path(directory) / "encrypted.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("test")
        writer.write(str(protected))
        fresh = Path(directory) / "fresh.pdf"
        shutil.copyfile(sample, fresh)
        existing = dest / sample.name
        existing.write_bytes(b"keep this file")
        _, summary = run_batch([bad, empty, protected, sample, fresh], dest, lambda *_: None)
        if ("Failed: 3" not in summary or "Skipped existing: 1" not in summary
                or existing.read_bytes() != b"keep this file" or not (dest / fresh.name).exists()
                or len(list(dest.glob("Failed files-*.txt"))) != 1):
            raise RuntimeError(summary)

if __name__ == '__main__':
    logging.basicConfig(handlers=[logging.NullHandler()])
    import sys
    if sys.argv[1:] == ['--self-test']:
        try:
            self_test()
        except Exception:
            import traceback
            Path('test-error.txt').write_text(traceback.format_exc(), encoding='utf-8')
            sys.exit(1)
    else:
        try:
            main()
        except Exception as exc:
            if os.name == "nt":
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, explain(exc), "BlueToBlack startup error", 16)
            else:
                raise
            sys.exit(1)
