from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SELECTION_FILE = BASE_DIR / "data" / "selection.json"

APP_OVERHEAD_GB = 0.8
RAM_USABLE_FRAC = 0.75
AVAIL_FRAC = 0.90
VRAM_USABLE_FRAC = 0.90
CPU_SLOW_PARAMS_B = 4.0


@dataclass(frozen=True)
class EmbModel:
    key: str
    repo: str
    dim: int
    params: str
    size_gb: float

    def need_gb(self) -> float:
        return self.size_gb * 1.3 + 0.25


@dataclass(frozen=True)
class LLMModel:
    name: str
    params_b: float
    size_gb: float
    repo: str
    filename: str | None = None

    def need_gb(self) -> float:
        return self.size_gb * 1.1 + 0.3 + 0.08 * self.params_b


EMBEDDERS = [
    EmbModel("multilingual-e5-small", "intfloat/multilingual-e5-small", 384, "118M", 0.47),
    EmbModel("multilingual-e5-base",  "intfloat/multilingual-e5-base",  768, "278M", 1.11),
    EmbModel("multilingual-e5-large", "intfloat/multilingual-e5-large", 1024, "560M", 2.24),
]
EMB_RECOMMEND_MAX = "multilingual-e5-base"

LLMS = [
    LLMModel("Qwen2.5-0.5B-Instruct", 0.5, 0.40, "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
             "qwen2.5-0.5b-instruct-q4_k_m.gguf"),
    LLMModel("Qwen2.5-1.5B-Instruct", 1.5, 1.12, "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
             "qwen2.5-1.5b-instruct-q4_k_m.gguf"),
    LLMModel("Qwen2.5-3B-Instruct", 3.0, 2.10, "Qwen/Qwen2.5-3B-Instruct-GGUF",
             "qwen2.5-3b-instruct-q4_k_m.gguf"),
    LLMModel("Qwen2.5-7B-Instruct", 7.6, 4.68, "bartowski/Qwen2.5-7B-Instruct-GGUF",
             "Qwen2.5-7B-Instruct-Q4_K_M.gguf"),
    LLMModel("Qwen3.5-0.8B", 0.8, 0.55, "unsloth/Qwen3.5-0.8B-GGUF"),
    LLMModel("Qwen3.5-2B", 2.0, 1.30, "unsloth/Qwen3.5-2B-GGUF"),
    LLMModel("Qwen3.5-4B", 4.0, 2.70, "unsloth/Qwen3.5-4B-GGUF"),
    LLMModel("Qwen3.5-9B", 9.0, 5.70, "unsloth/Qwen3.5-9B-GGUF"),
]
COMFORT_LLM = "Qwen2.5-1.5B-Instruct"


if os.name == "nt":
    os.system("")

_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def bold(t): return _c("1", t)
def dim(t): return _c("2", t)
def green(t): return _c("32", t)
def red(t): return _c("31", t)
def yellow(t): return _c("33", t)
def cyan(t): return _c("36", t)


def _box(title: str, lines: list[str], width: int = 68) -> None:
    import re
    strip = lambda s: re.sub(r"\033\[[0-9;]*m", "", s)
    print(cyan("╔" + "═" * (width - 2) + "╗"))
    t = f" {title} "
    pad = width - 2 - len(t)
    print(cyan("║") + bold(t) + " " * pad + cyan("║"))
    print(cyan("╟" + "─" * (width - 2) + "╢"))
    for ln in lines:
        pad = width - 3 - len(strip(ln))
        print(cyan("║") + " " + ln + " " * max(pad, 0) + cyan("║"))
    print(cyan("╚" + "═" * (width - 2) + "╝"))


def _gb(x: float) -> str:
    return f"{x:.1f} GB"


@dataclass
class Hardware:
    ram_total: float
    ram_avail: float
    cores: int
    gpu_name: str | None
    vram_total: float
    vram_free: float
    gpu_available: bool
    gpu_note: str = ""
    cuda_tag: str | None = None
    gpu_usable: bool = False

    @property
    def safe_ram(self) -> float:
        usable = min(self.ram_avail * AVAIL_FRAC, self.ram_total * RAM_USABLE_FRAC)
        return max(usable - APP_OVERHEAD_GB, 0.0)

    @property
    def safe_vram(self) -> float:
        return max(self.vram_free * VRAM_USABLE_FRAC - 0.2, 0.0)


def _psutil():
    try:
        import psutil
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "psutil"])
        import psutil
    return psutil


def _nvidia() -> tuple[str, float, float] | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
             "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL, timeout=8, text=True,
        )
    except Exception:
        return None
    best = None
    for line in out.strip().splitlines():
        try:
            name, tot, free = [p.strip() for p in line.split(",")]
            row = (name, float(tot) / 1024, float(free) / 1024)
        except ValueError:
            continue
        if best is None or row[2] > best[2]:
            best = row
    return best


CUDA_TAGS = ["cu125", "cu124", "cu123", "cu122", "cu121"]


def _cuda_tag() -> tuple[str | None, str]:
    try:
        out = subprocess.check_output(["nvidia-smi"], stderr=subprocess.DEVNULL,
                                      timeout=8, text=True)
    except Exception:
        return None, ""
    m = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", out)
    if not m:
        return None, ""
    ver = (int(m.group(1)), int(m.group(2)))
    for tag in CUDA_TAGS:
        if ver >= (int(tag[2:4]), int(tag[4:])):
            return tag, f"{ver[0]}.{ver[1]}"
    return None, f"{ver[0]}.{ver[1]}"


def detect_hardware() -> Hardware:
    ps = _psutil()
    vm = ps.virtual_memory()
    gpu = _nvidia()
    gpu_name, vt, vf, usable, note, tag = None, 0.0, 0.0, False, "", None
    if gpu:
        gpu_name, vt, vf = gpu
        tag, drv = _cuda_tag()
        if tag:
            usable = True
        else:
            note = f"driver supports CUDA {drv or '?'} (need 12.1+)"
    return Hardware(
        ram_total=vm.total / 1024**3, ram_avail=vm.available / 1024**3,
        cores=os.cpu_count() or 1, gpu_name=gpu_name,
        vram_total=vt, vram_free=vf, gpu_available=usable, gpu_note=note, cuda_tag=tag,
    )


@dataclass
class Row:
    item: object
    ok: bool
    need: float
    budget: float
    tags: list[str]
    forced: bool = False


def plan_embedders(hw: Hardware) -> tuple[list[Row], list[Row]]:
    min_llm = min(m.need_gb() for m in LLMS)
    comfort = next(m for m in LLMS if m.name == COMFORT_LLM).need_gb()
    gpu = hw.gpu_usable
    rows = []
    for e in EMBEDDERS:
        need = e.need_gb() + (0 if gpu else min_llm)
        rows.append(Row(e, need <= hw.safe_ram, need, hw.safe_ram, []))

    ok = [r for r in rows if r.ok]
    bad = [r for r in rows if not r.ok]
    if not ok:
        r = bad.pop(0)
        r.ok, r.forced = True, True
        ok = [r]

    cap = next(e for e in EMBEDDERS if e.key == EMB_RECOMMEND_MAX).size_gb
    cands = [r for r in ok if r.item.size_gb <= cap and
             (gpu or hw.safe_ram - r.item.need_gb() >= comfort)]
    rec = max(cands or ok[:1], key=lambda r: r.item.size_gb) if cands else ok[0]
    rest = sorted((r for r in ok if r is not rec), key=lambda r: -r.item.size_gb)
    ordered = [rec] + rest
    rec.tags.append("RECOMMENDED")
    for r in ordered:
        if r.forced:
            r.tags.append("below safe margin")
    return ordered, bad


def plan_llms(hw: Hardware, emb: EmbModel) -> tuple[list[Row], list[Row], float]:
    gpu = hw.gpu_usable
    budget = hw.safe_vram if gpu else hw.safe_ram - emb.need_gb()
    budget = max(budget, 0.0)
    rows = [Row(m, m.need_gb() <= budget, m.need_gb(), budget, []) for m in LLMS]
    ok = [r for r in rows if r.ok]
    bad = [r for r in rows if not r.ok]
    if not ok:
        r = min(bad, key=lambda r: r.need)
        bad.remove(r)
        r.ok, r.forced = True, True
        ok = [r]

    prefer = lambda r: (-r.item.params_b, 0 if r.item.name.startswith("Qwen3.5") else 1)
    ok.sort(key=prefer)
    rec = ok[0]
    if not gpu:
        fast = [r for r in ok if r.item.params_b <= CPU_SLOW_PARAMS_B]
        if fast:
            rec = fast[0]
    ordered = [rec] + [r for r in ok if r is not rec]
    rec.tags.append("RECOMMENDED")
    for r in ordered:
        if not gpu and r.item.params_b > CPU_SLOW_PARAMS_B:
            r.tags.append("slow on CPU")
        if r.forced:
            r.tags.append("below safe margin")
    bad.sort(key=prefer)
    return ordered, bad, budget


def _label(item) -> tuple[str, str]:
    if isinstance(item, EmbModel):
        return item.key, f"{item.params} params · ~{_gb(item.size_gb)}"
    return item.name, f"{item.params_b:g}B params · ~{_gb(item.size_gb)}"


def _show_hardware(hw: Hardware) -> None:
    lines = [
        f"{bold('CPU cores')}   {hw.cores}",
        f"{bold('RAM')}         total {_gb(hw.ram_total)} · free {_gb(hw.ram_avail)}",
    ]
    if hw.gpu_name:
        lines.append(f"{bold('GPU')}         {hw.gpu_name} · VRAM {_gb(hw.vram_total)} (free {_gb(hw.vram_free)})")
    else:
        lines.append(f"{bold('GPU')}         none detected (CPU mode)")
    lines.append("")
    lines.append(f"{bold('Safe RAM')}    {green(_gb(hw.safe_ram))}  {dim('(after OS + app overhead)')}")
    if hw.gpu_available:
        lines.append(f"{bold('Safe VRAM')}   {green(_gb(hw.safe_vram))}  {dim('(if you run the LLM on GPU)')}")
    _box("YOUR HARDWARE", lines)


def _show_list(title: str, ok: list[Row], bad: list[Row], budget: float, unit: str) -> None:
    print()
    print(bold(f" {title}") + dim(f"   (safe budget: {_gb(budget)} {unit})"))
    print(dim(" " + "─" * 66))
    w = max(len(_label(r.item)[0]) for r in ok + bad) + 2
    for i, r in enumerate(ok, 1):
        name, info = _label(r.item)
        tags = ""
        for t in r.tags:
            tags += "  " + (green("★ recommended") if t == "RECOMMENDED"
                            else yellow(f"⚠ {t}"))
        print(f"  {cyan(str(i) + '.')} {bold(name.ljust(w))} {info}  {dim('needs ~' + _gb(r.need))}{tags}")
    if bad:
        print()
        print(dim("  Not available on this machine:"))
        for r in bad:
            name, info = _label(r.item)
            print(red("  x ") + dim(f"{name.ljust(w)} {info}  needs ~{_gb(r.need)}"))
    print()


def _ask(n: int) -> int:
    if not sys.stdin.isatty() or os.environ.get("DOCQA_AUTO") == "1":
        print(dim("  (non-interactive → using recommended)"))
        return 1
    while True:
        try:
            raw = input(f"  Select {cyan('[1-' + str(n) + ']')} {dim('(Enter = 1)')}: ").strip()
        except EOFError:
            return 1
        if raw == "":
            return 1
        if raw.isdigit() and 1 <= int(raw) <= n:
            return int(raw)
        print(red(f"  Enter a number from 1 to {n}."))


def _resolve_filename(m: LLMModel) -> str:
    if m.filename:
        return m.filename
    llm_dir = BASE_DIR / "data" / "models" / "llm"
    try:
        from huggingface_hub import list_repo_files
        files = [f for f in list_repo_files(m.repo)
                 if f.lower().endswith(".gguf") and "q4_k_m" in f.lower()
                 and "mmproj" not in f.lower() and "-of-" not in f.lower()]
        if files:
            return sorted(files)[0]
    except Exception:
        pass
    token = m.name.lower()
    for f in sorted(llm_dir.glob("*.gguf")) if llm_dir.exists() else []:
        if token in f.name.lower() and "q4_k_m" in f.name.lower():
            return f.name
    raise SystemExit(f"Could not determine the GGUF filename for {m.name} (no internet?)")


def choose_device(hw: Hardware) -> bool:
    print()
    print(bold(" SELECT DEVICE") + dim("   (where the LLM will run)"))
    print(dim(" " + "─" * 66))
    cpu = f"CPU  · system RAM · safe {_gb(hw.safe_ram)}"
    if hw.gpu_available:
        gpu = f"GPU  · {hw.gpu_name} · safe VRAM {_gb(hw.safe_vram)}"
        order = [("gpu", gpu, True), ("cpu", cpu, False)]
    else:
        order = [("cpu", cpu, True)]
    for i, (_, text, rec) in enumerate(order, 1):
        print(f"  {cyan(str(i) + '.')} {bold(text)}" + (f"  {green('★ recommended')}" if rec else ""))
    if not hw.gpu_available:
        print()
        print(dim("  Not available on this machine:"))
        reason = hw.gpu_note or ("no NVIDIA GPU detected" if not hw.gpu_name
                                 else "GPU not usable")
        print(red("  x ") + dim(f"GPU  ({reason})"))
    print()
    kind = order[_ask(len(order)) - 1][0]
    print(green(f"  ✓ Device: {kind.upper()}"))
    return kind == "gpu"


def choose_models() -> dict:
    hw = detect_hardware()
    print()
    _show_hardware(hw)

    hw.gpu_usable = choose_device(hw)

    ok, bad = plan_embedders(hw)
    _show_list("SELECT EMBEDDING MODEL", ok, bad, hw.safe_ram, "RAM")
    emb = ok[_ask(len(ok)) - 1].item
    print(green(f"  ✓ Embedding: {emb.key}"))

    ok, bad, budget = plan_llms(hw, emb)
    unit = "VRAM" if hw.gpu_usable else "RAM left"
    _show_list("SELECT LLM (Qwen)", ok, bad, budget, unit)
    llm = ok[_ask(len(ok)) - 1].item
    print(green(f"  ✓ LLM: {llm.name}"))
    print()

    selection = {
        "device": "gpu" if hw.gpu_usable else "cpu",
        "cuda_tag": hw.cuda_tag if hw.gpu_usable else None,
        "embedder": {"key": emb.key, "repo": emb.repo, "dim": emb.dim},
        "llm": {
            "name": llm.name, "repo": llm.repo,
            "filename": _resolve_filename(llm),
            "n_gpu_layers": -1 if hw.gpu_usable else 0,
        },
    }
    SELECTION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SELECTION_FILE.write_text(json.dumps(selection, indent=2), encoding="utf-8")
    return selection


if __name__ == "__main__":
    choose_models()
