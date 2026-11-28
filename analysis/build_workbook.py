"""Build calculations.xlsx: every number in the note as a live Excel formula.

All inputs sit on one sheet and carry Excel names (vram_gb, chats_result_day,
...), so formulas read like the note:  =FLOOR(free_gb_L / kv_seq_gb_L16, 1).
Change a blue cell and the workbook re-plans. analysis/check_workbook.py
recalculates this file independently and compares it with capacity/model.py.

    python analysis/build_workbook.py      (needs openpyxl)
"""
from __future__ import annotations

import sys
from dataclasses import fields
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from capacity.model import MODELS, Inputs  # noqa: E402

OUT = ROOT / "deliverables" / "calculations.xlsx"
BLUE = Font(color="1F4E9E", bold=True)
HEAD = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1D2B4F")
SECTION = Font(bold=True, size=12, color="1D2B4F")
INPUT_FILL = PatternFill("solid", fgColor="EEF3FB")
KEY_FILL = PatternFill("solid", fgColor="FBF0D6")
THIN = Border(bottom=Side(style="hair", color="D3CDC0"))

SOURCES = {
    "vram_gb": ("GB", "Exhibit 1"), "runtime_overhead_frac": ("share of VRAM", "Case B1"),
    "fp16_tflops_dense": ("TFLOPS", "RTX 6000 Ada datasheet, dense FP16 tensor"),
    "mfu_prefill": ("share", "Assumption: typical vLLM prefill efficiency (least certain input)"),
    "chats_normal": ("chats/day", "Exhibit 2"), "chats_season": ("chats/day", "Exhibit 2"),
    "chats_result_day": ("chats/day", "Exhibit 2"), "evening_share": ("share", "Exhibit 2"),
    "evening_hours": ("h", "Exhibit 2 (7-11 PM)"), "worst_hour_peak_factor": ("x", "Assumption: flat inside window"),
    "turns_per_chat": ("turns", "Exhibit 2"), "prompt_tokens": ("tokens", "Exhibit 2"),
    "output_tokens": ("tokens", "Exhibit 2"), "ttft_p95_s": ("s", "Exhibit 2"),
    "full_answer_p95_s": ("s", "Exhibit 2"), "p95_output_tokens": ("tokens", "Assumption: max_tokens cap"),
    "ttft_budget_s": ("s", "Assumption: TTFT share of the 9 s"), "max_utilisation": ("share", "Assumption: queueing headroom"),
    "opt_prompt_tokens": ("tokens", "Redesign: 350 sys + 300 summary + 4x220 chunks + 70 q"),
    "opt_prefix_hit": ("share", "Redesign: sys + summary cached"), "deterministic_share": ("share", "Assumption: fee/bond/seat turns from tables"),
    "rerank_pairs_per_turn": ("pairs", "Design"), "rerank_tokens_per_pair": ("tokens", "Design"),
    "encoder_params_b": ("B params", "bge-m3 / bge-reranker-v2-m3"), "kv_cache_bytes": ("bytes", "FP8 KV in production"),
    "backlog_resumes": ("resumes", "Exhibit 2"), "open_jobs": ("jobs", "Exhibit 2"),
    "new_resumes_week": ("resumes/week", "Exhibit 2"), "new_jobs_week": ("jobs/week", "Assumption"),
    "resume_tokens": ("tokens", "Exhibit 2"), "jd_tokens": ("tokens", "Exhibit 2"),
    "extract_out_tokens": ("tokens", "Design: JSON profile"), "profile_tokens": ("tokens", "Design"),
    "jd_summary_tokens": ("tokens", "Design"), "rerank_candidates_per_job": ("candidates", "Design"),
    "eligible_jobs_per_new_resume": ("jobs", "Assumption"), "night_window_h": ("h", "Exhibit 2"),
    "night_usable_h": ("h", "Assumption: swap, backup, warm-up"), "workstation_inr": ("INR", "Exhibit 1 (sunk)"),
    "ups_cooling_inr": ("INR", "Exhibit 1"), "upkeep_month_inr": ("INR/month", "Exhibit 1"),
    "second_gpu_inr": ("INR", "Exhibit 1"), "tariff_inr_kwh": ("INR/kWh", "Exhibit 1"),
    "load_kw": ("kW", "Exhibit 1"), "idle_kw": ("kW", "Exhibit 1"), "second_gpu_load_kw": ("kW", "Datasheet 300 W"),
    "second_gpu_idle_kw": ("kW", "Assumption"), "pue": ("x", "Assumption: split AC on top of IT load"),
    "my_ctc_month_inr": ("INR/month", "PLACEHOLDER - put your real CTC here"), "junior_month_inr": ("INR/month", "Exhibit 1"),
    "junior_start_month": ("month no.", "Apr-27 = month 5 of Dec-26 start"), "months": ("months", "3 years"),
    "cloud_in_inr_per_m": ("INR / 1M", "Exhibit 1"), "cloud_out_inr_per_m": ("INR / 1M", "Exhibit 1"),
    "cloud_junior_share": ("share", "Assumption: less ops if we rent tokens"), "gpu_fail_prob_3y": ("probability", "Assumption"),
    "load_h_normal": ("h/day", "Assumption"), "load_h_season": ("h/day", "Assumption"), "load_h_result": ("h/day", "Assumption"),
    "season_days": ("days", "June-September"), "rent_price_inr_h": ("INR/h", "Assumption: below marketplace L40S-class rates"),
    "rent_occupancy": ("share", "Assumption"), "rent_hours_per_night": ("h", "00:30-05:30 block"),
}


class Sheet:
    """Vertical 'name = formula' layout; every value cell gets an Excel name."""

    def __init__(self, wb: Workbook, title: str, intro: str) -> None:
        self.wb, self.ws = wb, wb.create_sheet(title)
        self.ws["A1"] = title.replace("_", " ")
        self.ws["A1"].font = Font(bold=True, size=14, color="1D2B4F")
        self.ws["A2"] = intro
        self.ws["A2"].alignment = Alignment(wrap_text=True)
        self.ws.merge_cells("A2:E2")
        self.ws.row_dimensions[2].height = 45
        for col, w in zip("ABCDE", (44, 16, 14, 60, 4)):
            self.ws.column_dimensions[col].width = w
        self.row = 4

    def section(self, text: str) -> None:
        self.row += 1
        self.ws.cell(self.row, 1, text).font = SECTION
        self.row += 1

    def add(self, name: str, label: str, formula: str | float, unit: str = "", note: str = "",
            fmt: str = "#,##0.00", key: bool = False) -> None:
        r = self.row
        self.ws.cell(r, 1, label)
        c = self.ws.cell(r, 2, formula)
        c.number_format = fmt
        self.ws.cell(r, 3, unit).font = Font(color="6F6A60")
        self.ws.cell(r, 4, note).font = Font(color="6F6A60", italic=True)
        for col in range(1, 5):
            self.ws.cell(r, col).border = THIN
        if key:
            for col in range(1, 4):
                self.ws.cell(r, col).fill = KEY_FILL
            self.ws.cell(r, 1).font = Font(bold=True)
        self.wb.defined_names[name] = DefinedName(name, attr_text=f"'{self.ws.title}'!$B${r}")
        self.row += 1


def build() -> Path:
    wb = Workbook()
    readme = wb.active
    readme.title = "README"
    lines = [
        ("Calculations appendix - Private LLM platform on one RTX 6000 (48 GB)", Font(bold=True, size=14, color="1D2B4F")),
        ("Blue cells on 'Inputs' are the only numbers typed in. Everything else is a formula that refers to them by name.", None),
        ("To re-plan (as the panel will ask): change vram_gb, chats_result_day, cloud prices or tariff on Inputs. Nothing else needs editing.", None),
        ("Yellow rows are the figures quoted in the design note.", None),
        ("The same model runs as code: python -m capacity.model --vram 96 --result-day 90000. analysis/check_workbook.py recalculates this", None),
        ("workbook independently and asserts every named cell equals the Python value.", None),
        ("GB = 10^9 bytes throughout. Case data per the brief; assumptions are labelled on the Inputs sheet.", None),
        ("Sheets: Inputs > Models > B1_KV_cache > B2_Load > B2_Serving > B3_Hirrx > B4_Decision > F1_TCO > F2_Rental", None),
    ]
    for i, (t, f) in enumerate(lines, start=1):
        readme.cell(i, 1, t)
        if f:
            readme.cell(i, 1).font = f
    readme.column_dimensions["A"].width = 130

    # ------------------------------------------------------------------ Inputs
    ws = wb.create_sheet("Inputs")
    for col, (h, w) in enumerate((("Name", 30), ("Value", 16), ("Unit", 16), ("Source / assumption", 70)), start=1):
        c = ws.cell(1, col, h); c.font = HEAD; c.fill = HEAD_FILL
        ws.column_dimensions["ABCD"[col - 1]].width = w
    defaults = Inputs()
    for r, f in enumerate(fields(Inputs), start=2):
        unit, src = SOURCES.get(f.name, ("", ""))
        ws.cell(r, 1, f.name)
        v = ws.cell(r, 2, getattr(defaults, f.name)); v.font = BLUE; v.fill = INPUT_FILL
        v.number_format = "#,##0.00" if isinstance(getattr(defaults, f.name), float) and getattr(defaults, f.name) < 100 else "#,##0"
        ws.cell(r, 3, unit); ws.cell(r, 4, src)
        if "PLACEHOLDER" in src:
            ws.cell(r, 4).font = Font(bold=True, color="A3361F")
        wb.defined_names[f.name] = DefinedName(f.name, attr_text=f"'Inputs'!$B${r}")
    ws.freeze_panes = "A2"

    # ------------------------------------------------------------------ Models
    s = Sheet(wb, "Models", "Exhibit 3 (case data). Effective bandwidth is derived from the measured single-stream speed: "
              "at batch 1 every token reads all weights once, so tokens/s x weight GB = GB/s actually achieved on our card.")
    for k, m in MODELS.items():
        s.section(m.name)
        s.add(f"p_{k}", "Parameters", m.params_b, "B")
        s.add(f"layers_{k}", "Layers", m.layers, "", fmt="0")
        s.add(f"kvh_{k}", "KV heads", m.kv_heads, "", fmt="0")
        s.add(f"hd_{k}", "Head dim", m.head_dim, "", fmt="0")
        s.add(f"w4_{k}", "Weights at 4-bit", m.w4_gb, "GB")
        s.add(f"tps_{k}", "Single-stream decode, 4-bit", m.decode_tps_1, "tok/s", fmt="0")
        s.add(f"q_{k}", "Quality on 300 questions", m.quality, "", fmt="0%")
        s.add(f"bw_{k}", "Effective bandwidth", f"=tps_{k}*w4_{k}", "GB/s", "= decode tok/s x weight GB")
        s.add(f"kv16_{k}", "KV bytes / token, 16-bit", f"=2*layers_{k}*kvh_{k}*hd_{k}*2", "bytes", "2 (K,V) x layers x KV heads x head dim x 2 bytes", fmt="#,##0")
        s.add(f"kv8_{k}", "KV bytes / token, 8-bit", f"=2*layers_{k}*kvh_{k}*hd_{k}*1", "bytes", fmt="#,##0")
    s.section("Usable compute")
    s.add("f_eff", "Effective prefill FLOP/s", "=fp16_tflops_dense*1000000000000*mfu_prefill", "FLOP/s", "datasheet x MFU", fmt="0.00E+00", key=True)

    # ------------------------------------------------------------------ B1
    s = Sheet(wb, "B1_KV_cache", "B1. KV cache per token and concurrent 3,500-token chats in 48 GB after 4-bit weights and a 10% runtime "
              "overhead (taken as 10% of VRAM). The alternative reading (10% of the weights) is shown underneath.")
    for k in ("L", "XL"):
        s.section(MODELS[k].name)
        s.add(f"free_{k}", "Free for KV cache", f"=vram_gb-w4_{k}-runtime_overhead_frac*vram_gb", "GB", "VRAM - weights - 10% of VRAM")
        for bits in (16, 8):
            s.add(f"kvkib{bits}_{k}", f"KV per token, {bits}-bit", f"=kv{bits}_{k}/1024", "KiB", fmt="#,##0")
            s.add(f"seq{bits}_{k}", f"KV per 3,500-token chat, {bits}-bit", f"=kv{bits}_{k}*3500/1000000000", "GB", fmt="0.000")
            s.add(f"conc{bits}_{k}", f"Concurrent chats, {bits}-bit KV", f"=MAX(0,FLOOR(free_{k}/seq{bits}_{k},1))", "chats", key=True, fmt="0")
        s.add(f"freealt_{k}", "Free if overhead = 10% of weights", f"=vram_gb-w4_{k}*(1+runtime_overhead_frac)", "GB")
        s.add(f"concalt16_{k}", "  concurrent, 16-bit", f"=MAX(0,FLOOR(freealt_{k}/seq16_{k},1))", "chats", fmt="0")
        s.add(f"concalt8_{k}", "  concurrent, 8-bit", f"=MAX(0,FLOOR(freealt_{k}/seq8_{k},1))", "chats", fmt="0")

    # ------------------------------------------------------------------ B2 load
    s = Sheet(wb, "B2_Load", "B2. Worst hour: 70% of a day's chats in the 4-hour evening window, spread flat (peak factor 1.0 "
              "- raise worst_hour_peak_factor to stress it). Every chat has 6 turns of 3,200 prompt + 280 output tokens.")
    for k, inp in (("normal", "chats_normal"), ("season", "chats_season"), ("result", "chats_result_day")):
        s.section(k.capitalize() + " day")
        s.add(f"ch_{k}", "Chats in worst hour", f"={inp}*evening_share/evening_hours*worst_hour_peak_factor", "chats/h", fmt="#,##0", key=k == "result")
        s.add(f"rps_{k}", "Requests per second", f"=ch_{k}*turns_per_chat/3600", "req/s", key=k == "result")
        s.add(f"pts_{k}", "Prompt tokens per second", f"=rps_{k}*prompt_tokens", "tok/s", fmt="#,##0", key=k == "result")
        s.add(f"ots_{k}", "Output tokens per second", f"=rps_{k}*output_tokens", "tok/s", fmt="#,##0", key=k == "result")
    s.section("Result-day prefill compute vs. what the card can do")
    for k in ("S", "M", "L"):
        s.add(f"pf_need_{k}", f"Prefill needed, {MODELS[k].name}", f"=pts_result*2*p_{k}*1000000000/1000000000000", "TFLOPS", fmt="#,##0")
        s.add(f"pf_ratio_{k}", f"  times over usable compute", f"=pf_need_{k}*1000000000000/f_eff", "x", fmt="0.0", key=k == "L")

    # ------------------------------------------------------------------ B2 serving
    s = Sheet(wb, "B2_Serving", "Capacity per card under the p95 targets. 'spec' = the brief's request (3,200-token prompt, FP16 KV, "
              "every turn through the LLM). 'opt' = my redesign. Batch is capped by memory AND by latency: a p95 answer of "
              "p95_output_tokens must finish decoding in (9 s - TTFT budget). Decode step = max(memory time, compute time).")
    s.section("Shared")
    s.add("max_step", "Max decode step for the p95 answer", "=(full_answer_p95_s-ttft_budget_s)/p95_output_tokens", "s", fmt="0.0000")
    s.add("retr_s", "Retrieval GPU time per turn (opt)", "=rerank_pairs_per_turn*rerank_tokens_per_pair*2*encoder_params_b*1000000000/f_eff", "s", fmt="0.0000")
    configs = [(k, o) for k in ("S", "M", "L", "XL") for o in ("spec", "opt")] + [("M", "prod")]
    for k, o in configs:
        n = f"{k}_{o}"
        opt = o != "spec"
        s.section(f"{MODELS[k].name} - {o}" + (" (with embedder + re-ranker resident, 2.4 GB)" if o == "prod" else ""))
        s.add(f"prompt_{n}", "Prompt tokens", "=opt_prompt_tokens" if opt else "=prompt_tokens", "tokens", fmt="#,##0")
        s.add(f"newpf_{n}", "New (uncached) prefill tokens", f"=prompt_{n}*(1-opt_prefix_hit)" if opt else f"=prompt_{n}", "tokens", fmt="#,##0")
        s.add(f"llm_{n}", "Share of turns that use the LLM", "=1-deterministic_share" if opt else 1, "", fmt="0%")
        s.add(f"kvb_{n}", "KV bytes per element", "=kv_cache_bytes" if opt else 2, "bytes", fmt="0")
        s.add(f"kvpt_{n}", "KV bytes per token", f"=2*layers_{k}*kvh_{k}*hd_{k}*kvb_{n}", "bytes", fmt="#,##0")
        s.add(f"ctx_{n}", "Average context during decode", f"=prompt_{n}+output_tokens/2", "tokens", fmt="#,##0")
        extra = "2.4" if o == "prod" else "0"
        s.add(f"bmem_{n}", "Batch allowed by memory",
              f"=MAX(0,FLOOR((vram_gb*(1-runtime_overhead_frac)-w4_{k}-{extra})/((prompt_{n}+p95_output_tokens)*kvpt_{n}/1000000000),1))", "streams", fmt="0")
        s.add(f"blatm_{n}", "Batch allowed by latency (memory-bound)",
              f"=(max_step*bw_{k}*1000000000-w4_{k}*1000000000)/(ctx_{n}*kvpt_{n})", "streams", fmt="0.0")
        s.add(f"blatc_{n}", "Batch allowed by latency (compute-bound)", f"=max_step*f_eff/(2*p_{k}*1000000000)", "streams", fmt="0.0")
        s.add(f"blat_{n}", "Batch allowed by latency", f"=MAX(0,MIN(512,FLOOR(MIN(blatm_{n},blatc_{n}),1)))", "streams", fmt="0")
        s.add(f"batch_{n}", "Batch used", f"=MIN(bmem_{n},blat_{n})", "streams", fmt="0", key=True)
        s.add(f"step1_{n}", "Decode step at batch 1",
              f"=MAX((w4_{k}*1000000000+ctx_{n}*kvpt_{n})/(bw_{k}*1000000000),2*p_{k}*1000000000/f_eff)", "s", fmt="0.0000")
        s.add(f"p95b1_{n}", "p95 answer time at batch 1", f"=p95_output_tokens*step1_{n}+ttft_budget_s", "s", fmt="0.0", key=True)
        s.add(f"meets_{n}", "Meets latency SLO? (1 = yes)", f"=IF(batch_{n}>=1,1,0)", "", fmt="0")
        s.add(f"stepb_{n}", "Decode step at chosen batch",
              f"=MAX((w4_{k}*1000000000+MAX(1,batch_{n})*ctx_{n}*kvpt_{n})/(bw_{k}*1000000000),MAX(1,batch_{n})*2*p_{k}*1000000000/f_eff)", "s", fmt="0.0000")
        s.add(f"pfs_{n}", "Prefill GPU-s per LLM turn", f"=newpf_{n}*2*p_{k}*1000000000/f_eff", "s", fmt="0.000")
        s.add(f"dcs_{n}", "Decode GPU-s per LLM turn", f"=output_tokens*stepb_{n}/MAX(1,batch_{n})", "s", fmt="0.000")
        s.add(f"gpc_{n}", "GPU-s per chat (no overlap)",
              f"=turns_per_chat*(llm_{n}*(pfs_{n}+dcs_{n})+{'retr_s' if opt else '0'})", "s", fmt="0.000", key=o == "prod")
        s.add(f"cap_{n}", "Chats/hour, conservative", f"=IF(meets_{n}=1,3600*max_utilisation/gpc_{n},0)", "chats/h", fmt="#,##0", key=True)
        s.add(f"dts_{n}", "Decode-limited LLM turns/s", f"=batch_{n}/stepb_{n}/output_tokens", "turns/s", fmt="0.00")
        s.add(f"flt_{n}", "FLOPs per turn (avg)",
              f"=llm_{n}*(newpf_{n}+output_tokens)*2*p_{k}*1000000000+{'retr_s*f_eff' if opt else '0'}", "FLOP", fmt="0.00E+00")
        s.add(f"cts_{n}", "Compute-limited turns/s", f"=f_eff/flt_{n}", "turns/s", fmt="0.00")
        s.add(f"capo_{n}", "Chats/hour, expected (chunked prefill)",
              f"=IF(meets_{n}=1,MIN(dts_{n}/llm_{n},cts_{n})*max_utilisation*3600/turns_per_chat,0)", "chats/h", fmt="#,##0", key=True)
        s.add(f"gpco_{n}", "GPU-s per chat, expected", f"=IF(capo_{n}>0,3600*max_utilisation/capo_{n},0)", "s", fmt="0.000")

    # ------------------------------------------------------------------ B3
    s = Sheet(wb, "B3_Hirrx", "B3. Backlog of 2,40,000 resumes. LLM step = structured extraction (Model S, swapped in at night, batch 128). "
              "Embeddings and re-ranking with ~0.57 B-parameter encoders. Explanations are templated from score parts: 0 GPU.")
    s.add("enc_flop", "Encoder FLOPs per token", "=2*encoder_params_b*1000000000", "FLOP", fmt="0.00E+00")
    s.add("x_pf_tps", "Extraction prefill rate (Model S)", "=f_eff/(2*p_S*1000000000)", "tok/s", fmt="#,##0")
    s.add("x_ctx", "Extraction context", "=resume_tokens+extract_out_tokens/2", "tokens", fmt="#,##0")
    s.add("x_step", "Decode step at batch 128", "=MAX((w4_S*1000000000+128*x_ctx*kv8_S)/(bw_S*1000000000),128*2*p_S*1000000000/f_eff)", "s", fmt="0.0000")
    s.add("x_dc_tps", "Extraction decode rate", "=128/x_step", "tok/s", fmt="#,##0")
    s.add("x_s_per", "GPU-s per resume extracted", "=resume_tokens/x_pf_tps+extract_out_tokens/x_dc_tps", "s", fmt="0.000")
    s.section("Backlog")
    s.add("bk_ext", "Extraction", "=backlog_resumes*x_s_per/3600", "GPU-h", fmt="0.0")
    s.add("bk_emb", "Embeddings (resumes + jobs)", "=(backlog_resumes*resume_tokens+open_jobs*jd_tokens)*enc_flop/f_eff/3600", "GPU-h", fmt="0.00")
    s.add("bk_rr", "Cross-encoder re-rank, 200 per job", "=open_jobs*rerank_candidates_per_job*(profile_tokens+jd_summary_tokens)*enc_flop/f_eff/3600", "GPU-h", fmt="0.00")
    s.add("bk_tot", "Backlog total", "=bk_ext+bk_emb+bk_rr", "GPU-h", fmt="0.0", key=True)
    s.add("bk_nights", "Nights needed", "=ROUNDUP(bk_tot/night_usable_h,0)", "nights", fmt="0", key=True)
    s.section("Every night afterwards")
    s.add("nt_res", "New resumes per night", "=ROUND(new_resumes_week/7,0)", "resumes", fmt="0")
    s.add("nt_jobs", "New jobs per night", "=ROUND(new_jobs_week/7,0)", "jobs", fmt="0")
    s.add("nt_tot", "Nightly GPU time",
          "=(nt_res*x_s_per+(nt_res*resume_tokens+nt_jobs*jd_tokens)*enc_flop/f_eff"
          "+(new_resumes_week/7*eligible_jobs_per_new_resume+new_jobs_week/7*rerank_candidates_per_job)*(profile_tokens+jd_summary_tokens)*enc_flop/f_eff)/3600",
          "GPU-h", fmt="0.00", key=True)

    # ------------------------------------------------------------------ B4
    s = Sheet(wb, "B4_Decision", "Cards of Model M (production layout) needed per worst hour, and the measured number that triggers the "
              "second GPU: GPU-seconds per chat above which one card cannot carry the season worst hour at 75% utilisation.")
    for k in ("normal", "season", "result"):
        s.add(f"cards_c_{k}", f"Cards needed, {k}, conservative", f"=ch_{k}/cap_M_prod", "cards", fmt="0.00", key=k != "normal")
        s.add(f"cards_e_{k}", f"Cards needed, {k}, expected", f"=ch_{k}/capo_M_prod", "cards", fmt="0.00", key=k != "normal")
    s.add("trigger", "Second-GPU trigger", "=3600*max_utilisation/ch_season", "GPU-s / chat", fmt="0.00", key=True)

    # ------------------------------------------------------------------ F1
    s = Sheet(wb, "F1_TCO", "F1. Three years from Dec-2026. Power = load hours x load kW + idle hours x idle kW, x PUE for the AC, "
              "x tariff. People counted in every plan (they dominate). Cloud plan = Exhibit 1 token prices on the same volumes.")
    s.add("years", "Years", "=months/12", "years", fmt="0.0")
    s.add("chats_y", "Chats per year", "=(365-season_days)*chats_normal+(season_days-1)*chats_season+chats_result_day", "chats", fmt="#,##0", key=True)
    s.add("res_y", "New resumes per year", "=new_resumes_week*52", "resumes", fmt="#,##0")
    s.add("load_h_y", "Load hours per year", "=(365-season_days)*load_h_normal+(season_days-1)*load_h_season+load_h_result", "h", fmt="#,##0")
    s.add("idle_h_y", "Idle hours per year", "=365*24-load_h_y", "h", fmt="#,##0")
    s.add("jr_months", "Junior months", "=MAX(0,months-junior_start_month+1)", "months", fmt="0")
    s.add("people", "People, on-prem", "=my_ctc_month_inr*months+junior_month_inr*jr_months", "INR", fmt="#,##0")
    for g, two in (("1", False), ("2", True)):
        s.section(f"On-prem, {g} GPU")
        lk = "load_kw+second_gpu_load_kw" if two else "load_kw"
        ik = "idle_kw+second_gpu_idle_kw" if two else "idle_kw"
        s.add(f"hw_{g}", "Hardware", "=workstation_inr+ups_cooling_inr" + ("+second_gpu_inr" if two else ""), "INR", fmt="#,##0")
        s.add(f"up_{g}", "UPS and AC upkeep", "=upkeep_month_inr*months", "INR", fmt="#,##0")
        s.add(f"pw_{g}", "Power and cooling",
              f"=((load_h_y*({lk})+idle_h_y*({ik}))*years+bk_tot*(({lk})-({ik})))*pue*tariff_inr_kwh", "INR", fmt="#,##0")
        s.add(f"rk_{g}", "Replacement risk (expected)", f"=gpu_fail_prob_3y*second_gpu_inr*{2 if two else 1}", "INR", fmt="#,##0")
        s.add(f"infra_{g}", "Infrastructure subtotal", f"=hw_{g}+up_{g}+pw_{g}+rk_{g}", "INR", fmt="#,##0")
        s.add(f"tco_{g}", "Total incl. people", f"=infra_{g}+people", "INR", fmt="#,##0", key=True)
    for c, opt in (("spec", False), ("opt", True)):
        s.section("Cloud, " + ("brief's token budget" if not opt else "redesigned prompts"))
        if opt:
            s.add(f"tin_{c}", "Input tokens per chat", "=turns_per_chat*(1-deterministic_share)*opt_prompt_tokens", "tokens", fmt="#,##0")
            s.add(f"tout_{c}", "Output tokens per chat", "=turns_per_chat*(1-deterministic_share)*output_tokens", "tokens", fmt="#,##0")
        else:
            s.add(f"tin_{c}", "Input tokens per chat", "=turns_per_chat*prompt_tokens", "tokens", fmt="#,##0")
            s.add(f"tout_{c}", "Output tokens per chat", "=turns_per_chat*output_tokens", "tokens", fmt="#,##0")
        s.add(f"cpc_{c}", "INR per chat", f"=(tin_{c}*cloud_in_inr_per_m+tout_{c}*cloud_out_inr_per_m)/1000000", "INR", fmt="0.0000")
        s.add(f"cpk_{c}", "INR per 1,000 chats", f"=cpc_{c}*1000", "INR", fmt="#,##0", key=True)
        s.add(f"cpr_{c}", "INR per resume (extraction)", "=(resume_tokens*cloud_in_inr_per_m+extract_out_tokens*cloud_out_inr_per_m)/1000000", "INR", fmt="0.0000")
        s.add(f"tok_{c}", "Token spend, 3 years", f"=cpc_{c}*chats_y*years+cpr_{c}*(res_y*years+backlog_resumes)", "INR", fmt="#,##0")
        s.add(f"cpeople_{c}", "People", "=my_ctc_month_inr*months+junior_month_inr*jr_months*cloud_junior_share", "INR", fmt="#,##0")
        s.add(f"ctco_{c}", "Total incl. people", f"=tok_{c}+cpeople_{c}", "INR", fmt="#,##0", key=True)
    s.section("Unit costs, on-prem (people 70% chat / 30% Hirrx; infra by GPU-hours)")
    s.add("hirrx_gpu_h", "Hirrx GPU-hours, 3 years", "=bk_tot+nt_tot*365*years", "h", fmt="#,##0")
    s.add("chat_share", "Chat share of infra", "=load_h_y*years/(load_h_y*years+hirrx_gpu_h)", "", fmt="0.0%")
    for g in ("1", "2"):
        s.add(f"u_chat_{g}", f"INR per 1,000 chats, {g} GPU, fully loaded", f"=(infra_{g}*chat_share+people*0.7)/(chats_y*years)*1000", "INR", fmt="#,##0", key=True)
        s.add(f"u_res_{g}", f"INR per resume ranked, {g} GPU", f"=(infra_{g}*(1-chat_share)+people*0.3)/(res_y*years+backlog_resumes)", "INR", fmt="0.00", key=True)
    s.section("Break-even against cloud tokens (redesigned prompts)")
    s.add("be_incl", "Chats/day, counting the workstation", "=infra_1/years/cpc_opt/365", "chats/day", fmt="#,##0", key=True)
    s.add("be_sunk", "Chats/day, workstation treated as sunk", "=(infra_1-workstation_inr)/years/cpc_opt/365", "chats/day", fmt="#,##0", key=True)
    s.add("avg_day", "Forecast average", "=chats_y/365", "chats/day", fmt="#,##0")

    # ------------------------------------------------------------------ F2
    s = Sheet(wb, "F2_Rental", "F2. Night rental. Only the 00:30-05:30 block, only on nights the backlog isn't running.")
    s.add("rent_h", "Spare hours per year", "=(365-bk_nights)*rent_hours_per_night", "h", fmt="#,##0")
    s.add("rent_sold", "Hours sold", "=rent_h*rent_occupancy", "h", fmt="#,##0")
    s.add("rent_rev", "Revenue", "=rent_sold*rent_price_inr_h", "INR", fmt="#,##0", key=True)
    s.add("rent_marg", "Marginal power per hour", "=(load_kw-idle_kw)*pue*tariff_inr_kwh", "INR/h", fmt="0.00")
    s.add("rent_contrib", "Contribution", "=rent_sold*(rent_price_inr_h-rent_marg)", "INR", fmt="#,##0", key=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    return OUT


if __name__ == "__main__":
    print("wrote", build())
